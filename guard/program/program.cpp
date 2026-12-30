#include "program/program.hpp"

#include <poll.h>
#include <sys/mman.h>
#include <sys/resource.h>
#include <sys/signalfd.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>

#include <algorithm>
#include <array>
#include <cmath>
#include <csignal>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <memory>
#include <nlohmann/json.hpp>
#include <stdexcept>

#include "core/core.hpp"
#include "drivers/rospider_board/board.hpp"
#include "program/door.hpp"

namespace rospider::guard {

namespace {

// Tells systemd "ready" and "alive". The whole protocol is one datagram, so no library is needed.
class ServiceManager {
 public:
  ServiceManager() {
    const char* path = std::getenv("NOTIFY_SOCKET");  // NOLINT(concurrency-mt-unsafe): there is one thread
    if (path == nullptr || (path[0] != '/' && path[0] != '@')) return;
    const std::size_t length = std::strlen(path);
    if (length >= sizeof address_.sun_path) return;
    address_.sun_family = AF_UNIX;
    std::copy_n(path, length, &address_.sun_path[0]);
    if (path[0] == '@') address_.sun_path[0] = '\0';
    size_ = static_cast<socklen_t>(offsetof(sockaddr_un, sun_path) + length);
    file_ = ::socket(AF_UNIX, SOCK_DGRAM | SOCK_NONBLOCK | SOCK_CLOEXEC, 0);
  }
  ~ServiceManager() {
    if (file_ >= 0) ::close(file_);
  }
  ServiceManager(const ServiceManager&) = delete;
  ServiceManager& operator=(const ServiceManager&) = delete;

  void tell(std::string_view text) const {
    if (file_ < 0) return;
    ::sendto(file_, text.data(), text.size(), MSG_NOSIGNAL, reinterpret_cast<const sockaddr*>(&address_), size_);
  }

 private:
  sockaddr_un address_{};
  socklen_t size_ = 0;
  int file_ = -1;
};

std::string boot_id() {
  std::ifstream stream("/proc/sys/kernel/random/boot_id");
  std::string id;
  std::getline(stream, id);
  if (id.size() != 36) throw std::runtime_error("cannot read the boot number of the computer");
  return id;
}

std::unique_ptr<BoardDriver> make_driver(const Clock& clock, const std::string& port, const Robot& robot,
                                         const nlohmann::json& file) {
  if (robot.driver != "rospider_board") throw std::runtime_error("no driver named " + robot.driver);
  std::vector<double> zeros;
  zeros.reserve(robot.joints.size());
  for (const Joint& joint : robot.joints) zeros.push_back(joint.zero);
  return std::make_unique<RospiderBoard>(clock, port, file, std::move(zeros));
}

// The signals that end the guard, as something to wait for beside the sockets.
int end_signals() {
  sigset_t set;
  sigemptyset(&set);
  sigaddset(&set, SIGTERM);
  sigaddset(&set, SIGINT);
  if (::pthread_sigmask(SIG_BLOCK, &set, nullptr) != 0) throw std::runtime_error("cannot block signals");
  const int file = ::signalfd(-1, &set, SFD_NONBLOCK | SFD_CLOEXEC);
  if (file < 0) throw std::runtime_error("cannot watch signals");
  return file;
}

void wait(std::vector<pollfd>& list, double seconds) {
  const double left = std::clamp(seconds, 0.0, 1.0);
  const double whole = std::floor(left);
  const timespec time{static_cast<time_t>(whole), static_cast<long>((left - whole) * 1e9)};
  if (::ppoll(list.data(), list.size(), &time, nullptr) < 0)
    for (pollfd& entry : list) entry.revents = 0;
}

}  // namespace

void run_guard(const Options& options) {
  nlohmann::json file;
  const Robot robot = load_robot(options.robot, options.settings, file);
  const SteadyClock clock;
  const auto driver = make_driver(clock, options.port, robot, file);
  const std::string boot = boot_id();
  const int signals = end_signals();
  std::filesystem::create_directories(options.run);  // on the robot the host has made it, for this account
  Doors doors(options.run);
  Notes notes(options.run, boot);
  Core core(robot, *driver, doors, notes, {boot, ROSPIDER_VERSION});

  // Memory that was swapped out would come back too late. Without the right to do so, as on a laptop, it goes without.
  rlimit limit{};
  if (::getrlimit(RLIMIT_MEMLOCK, &limit) == 0 && limit.rlim_cur == RLIM_INFINITY &&
      ::mlockall(MCL_CURRENT | MCL_FUTURE) != 0)
    doors.log("memory not locked");

  const ServiceManager service;
  service.tell("READY=1");
  const std::filesystem::path trial = options.run.parent_path() / "on-trial";  // made by the host
  RoundNumber told = -1;
  std::vector<pollfd> list;
  while (!core.ended()) {
    list.assign({{signals, POLLIN, 0}, {driver->fd(), POLLIN, 0}});
    doors.watch(list);
    wait(list, std::min(core.next(), driver->deadline()) - clock.now());

    if (list[0].revents != 0) {
      signalfd_siginfo info;  // NOLINT(cppcoreguidelines-pro-type-member-init): filled by read
      if (::read(signals, &info, sizeof info) > 0) {
        service.tell("STOPPING=1");
        core.end(clock.now());
      }
    }
    if (driver->fd() >= 0 && (list[1].revents != 0 || clock.now() >= driver->deadline()) && !driver->on_data(core))
      core.port_gone(clock.now());
    doors.serve(list, 2, core, clock);
    if (clock.now() >= core.next()) core.step(clock.now());
    doors.sweep(core, clock.now());
    if (core.round() != told) {
      told = core.round();
      std::error_code ignored;
      core.set_on_trial(std::filesystem::exists(trial, ignored));
      service.tell("WATCHDOG=1");
    }
  }
  ::close(signals);
}

}  // namespace rospider::guard
