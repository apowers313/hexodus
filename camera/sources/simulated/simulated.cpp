// Reads the sets of the simulator from camera-sim.sock; the format is in src/rospider_os/sim/README.md.
#include <poll.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>

#include <algorithm>
#include <cerrno>
#include <cstring>
#include <nlohmann/json.hpp>

#include "../../lens_json.hpp"
#include "../../source.hpp"
#include "errors.hpp"

namespace rospider::camera {
namespace {

constexpr std::size_t kLongestLine = 1024;

[[noreturn]] void gone(const std::string& text) { throw SourceError(error::sensor_missing, text); }

class Simulated : public Source {
 public:
  explicit Simulated(const std::string& path) : socket_(::socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0)) {
    if (socket_ < 0) gone("No socket");
    sockaddr_un address{};
    address.sun_family = AF_UNIX;
    if (path.size() >= sizeof(address.sun_path)) {
      ::close(socket_);
      gone("The path is too long: " + path);
    }
    path.copy(address.sun_path, path.size());
    if (::connect(socket_, reinterpret_cast<const sockaddr*>(&address), sizeof(address)) != 0) {
      const int reason = errno;
      ::close(socket_);
      gone("The simulator has no camera at " + path + ": " + std::generic_category().message(reason));
    }
  }
  ~Simulated() override { ::close(socket_); }

  Set next(double seconds) override {
    const double until = now() + seconds;
    while (!set_) {
      if (!line_.empty() && line_.back() == '\n') {
        begin_set();
      } else if (line_.size() > kLongestLine) {
        gone("The simulator sent a line that is too long");
      } else if (!receive_line(until)) {
        return nullptr;
      }
    }
    while (color_read_ < set_->color.size()) {
      if (!receive(set_->color, color_read_, until)) return nullptr;
    }
    while (depth_read_ < set_->depth.size()) {
      if (!receive(set_->depth, depth_read_, until)) return nullptr;
    }
    return std::move(set_);
  }

 private:
  // Makes room for the set that the line announces.
  void begin_set() {
    auto set = std::make_shared<PictureSet>();
    try {
      const auto about = nlohmann::json::parse(line_);
      set->taken = about.at("taken").get<double>();
      set->width = about.at("width").get<int>();
      set->height = about.at("height").get<int>();
      set->lens = lens_from_json(about.at("lens"));
      if (set->width < 1 || set->width > kMaxSide || set->height < 1 || set->height > kMaxSide) gone("wrong size");
      set->color.resize(set->pixels() * 3 / 2);
      set->depth.resize(set->pixels() * 2);
      if (!well_formed(*set) || about.at("color").get<std::size_t>() != set->color.size() ||
          about.at("depth").get<std::size_t>() != set->depth.size()) {
        gone("wrong size");
      }
    } catch (const std::exception& error) {
      gone(std::string("The simulator sent a line that is not understood: ") + error.what());
    }
    color_read_ = 0;
    depth_read_ = 0;
    line_.clear();
    set_ = std::move(set);
  }

  // Takes nothing after the end of the line: that belongs to the pictures.
  bool receive_line(double until) {
    std::array<uint8_t, kLongestLine> ahead{};
    const std::size_t count = receive_some(ahead.data(), ahead.size(), until, MSG_PEEK);
    const auto* const end = std::find(ahead.begin(), ahead.begin() + count, '\n');
    const auto take = std::min(count, static_cast<std::size_t>(end - ahead.begin()) + 1);
    if (take == 0) return false;
    line_.resize(line_.size() + take);
    (void)receive_some(line_.data() + line_.size() - take, take, until, 0);
    return true;
  }

  bool receive(Bytes& bytes, std::size_t& read, double until) {
    const std::size_t count = receive_some(bytes.data() + read, bytes.size() - read, until, 0);
    read += count;
    return count > 0;
  }

  // 0 when nothing came in time.
  std::size_t receive_some(uint8_t* to, std::size_t most, double until, int flags) {
    pollfd waiting{socket_, POLLIN, 0};
    const int wait = static_cast<int>(std::clamp(until - now(), 0.0, 10.0) * 1000);
    if (::poll(&waiting, 1, wait) <= 0) return 0;
    const ssize_t count = ::recv(socket_, to, most, flags);
    if (count <= 0) gone("The simulated camera was unplugged");
    return static_cast<std::size_t>(count);
  }

  int socket_;
  Bytes line_;                       // as far as it has come, its end included
  std::shared_ptr<PictureSet> set_;  // being received
  std::size_t color_read_ = 0;
  std::size_t depth_read_ = 0;
};

}  // namespace

std::unique_ptr<Source> open_simulated(const std::string& run_folder) {
  return std::make_unique<Simulated>(run_folder + "/camera-sim.sock");
}

}  // namespace rospider::camera
