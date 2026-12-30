#include "program/door.hpp"

#include <fcntl.h>
#include <grp.h>
#include <sys/file.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <unistd.h>

#include <algorithm>
#include <array>
#include <cerrno>
#include <cstring>
#include <stdexcept>

namespace rospider::guard {

namespace {

constexpr std::size_t kMostWaiting = 100;     // lines; whoever is that far behind is disconnected
constexpr std::size_t kMostAtOnce = 100'000;  // bytes read from one client in one go: more than 20 of the longest lines
constexpr int kSendBuffer = 16 * 1024;        // small, so that a slow client gets the newest state and not an old one

bool has(short events, int wanted) { return (static_cast<unsigned>(events) & static_cast<unsigned>(wanted)) != 0; }

}  // namespace

Doors::Doors(const std::filesystem::path& folder) {
  // Two guards would both send targets.
  lock_ = ::open((folder / "guard.lock").c_str(), O_RDWR | O_CREAT | O_CLOEXEC, 0600);
  if (lock_ < 0) throw std::runtime_error(folder.string() + ": " + std::strerror(errno));
  if (::flock(lock_, LOCK_EX | LOCK_NB) != 0) {
    ::close(lock_);
    throw std::runtime_error("another guard uses " + folder.string());
  }
  try {
    open(folder, "web", Door::web);
    open(folder, "ros", Door::ros);
    open(folder, "service", Door::service);
    open(folder, "watch", Door::watch);
    open(folder, "motion", Door::motion);
  } catch (...) {
    close_all();
    throw;
  }
}

Doors::~Doors() { close_all(); }

void Doors::close_all() {
  std::error_code ignored;
  for (const auto& [number, connection] : connections_) ::close(connection.file);
  connections_.clear();
  for (const Listener& listener : listeners_) {
    ::close(listener.file);
    std::filesystem::remove(listener.path, ignored);
  }
  listeners_.clear();
  if (lock_ >= 0) ::close(lock_);
  lock_ = -1;
}

void Doors::open(const std::filesystem::path& folder, const char* name, Door door) {
  const auto path = folder / (std::string(name) + ".sock");
  sockaddr_un address{};
  address.sun_family = AF_UNIX;
  if (path.native().size() >= sizeof address.sun_path) throw std::runtime_error("path too long: " + path.string());
  path.native().copy(address.sun_path, sizeof address.sun_path - 1);
  std::filesystem::remove(path);  // left by a guard that was killed

  const int file = ::socket(AF_UNIX, SOCK_STREAM | SOCK_NONBLOCK | SOCK_CLOEXEC, 0);
  if (file < 0) throw std::runtime_error(std::string("socket: ") + std::strerror(errno));
  listeners_.push_back({file, door, path});
  // Nobody else may connect before the group is set. Who that is, each group's members say; the service socket has no
  // group and stays with this account and the administrator.
  const mode_t before = ::umask(0177);
  const int bound = ::bind(file, reinterpret_cast<const sockaddr*>(&address), sizeof address);
  ::umask(before);
  if (bound != 0 || ::listen(file, 16) != 0) throw std::runtime_error(path.string() + ": " + std::strerror(errno));
  const std::string group_name = std::string("rospider-") + name;
  if (const group* found = ::getgrnam(group_name.c_str());  // NOLINT(concurrency-mt-unsafe): there is one thread
      found != nullptr &&
      (::chown(path.c_str(), static_cast<uid_t>(-1), found->gr_gid) != 0 || ::chmod(path.c_str(), 0660) != 0))
    log(path.string() + ": group " + group_name + " not set: " + std::strerror(errno));
}

void Doors::watch(std::vector<pollfd>& list) const {
  for (const Listener& listener : listeners_) list.push_back({listener.file, POLLIN, 0});
  for (const auto& [number, connection] : connections_)
    list.push_back({connection.file, static_cast<short>(connection.out.empty() ? POLLIN : POLLIN | POLLOUT), 0});
}

void Doors::serve(const std::vector<pollfd>& list, std::size_t first, Core& core, const Clock& clock) {
  std::vector<ClientNumber> gone;
  std::vector<ClientNumber> too_long;
  batch_.clear();
  std::size_t at = first + listeners_.size();
  for (auto& [number, connection] : connections_) {
    const short events = list.at(at++).revents;
    if (has(events, POLLOUT)) flush(connection);
    if (!has(events, POLLIN | POLLHUP | POLLERR)) continue;
    std::array<char, 4096> buffer;  // NOLINT(cppcoreguidelines-pro-type-member-init): filled by recv
    for (std::size_t total = 0; total < kMostAtOnce;) {
      const ssize_t count = ::recv(connection.file, buffer.data(), buffer.size(), 0);
      if (count < 0 && errno == EINTR) continue;
      if (count == 0 || (count < 0 && errno != EAGAIN && errno != EWOULDBLOCK)) gone.push_back(number);
      if (count <= 0) break;
      connection.in.append(buffer.data(), static_cast<std::size_t>(count));
      total += static_cast<std::size_t>(count);
    }
    std::size_t begin = 0;
    for (std::size_t end = 0; (end = connection.in.find('\n', begin)) != std::string::npos; begin = end + 1) {
      if (end - begin >= kMaxLine) {
        begin = connection.in.size();
        too_long.push_back(number);
        break;
      }
      batch_.emplace_back(number, connection.in.substr(begin, end - begin));
    }
    connection.in.erase(0, begin);
    if (connection.in.size() >= kMaxLine) too_long.push_back(number);
  }
  // What came is read before a leave is taken: a client may send a Stop and close.
  if (!batch_.empty()) core.lines(batch_, clock.now());
  for (const ClientNumber number : too_long) core.line_too_long(number, clock.now());
  for (const ClientNumber number : gone) {
    core.disconnected(number, clock.now());
    close(number);
  }
  for (std::size_t i = 0; i < listeners_.size(); ++i)
    if (has(list.at(first + i).revents, POLLIN)) welcome(listeners_[i], core, clock.now());
  sweep(core, clock.now());
}

void Doors::welcome(const Listener& listener, Core& core, Time now) {
  for (int i = 0; i < 16; ++i) {
    const int file = ::accept4(listener.file, nullptr, nullptr, SOCK_NONBLOCK | SOCK_CLOEXEC);
    if (file < 0) return;
    ::setsockopt(file, SOL_SOCKET, SO_SNDBUF, &kSendBuffer, sizeof kSendBuffer);
    const ClientNumber number = ++last_;
    connections_[number].file = file;
    if (core.connected(number, listener.door, now)) continue;
    send(number, R"({"t":"result","now":)" + std::to_string(now) + R"(,"ok":false,"error":"busy"})", Kind::event);
    close(number);
  }
}

void Doors::flush(Connection& connection) {
  while (!connection.out.empty() && !connection.broken) {
    const std::string& line = connection.out.front();
    const ssize_t count =
        ::send(connection.file, line.data() + connection.sent, line.size() - connection.sent, MSG_NOSIGNAL);
    if (count < 0) {
      if (errno == EINTR) continue;
      if (errno != EAGAIN && errno != EWOULDBLOCK) connection.broken = true;
      return;
    }
    connection.sent += static_cast<std::size_t>(count);
    if (connection.sent < line.size()) continue;
    connection.out.pop_front();
    connection.sent = 0;
  }
}

void Doors::send(ClientNumber client, const std::string& line, Kind kind) {
  const auto found = connections_.find(client);
  if (found == connections_.end() || found->second.broken) return;
  Connection& connection = found->second;
  if (!connection.out.empty()) {
    if (kind == Kind::state) {
      ++skipped_;
      return;
    }
    if (connection.out.size() >= kMostWaiting) {
      connection.broken = true;
      return;
    }
  }
  connection.out.push_back(line + "\n");
  flush(connection);
}

void Doors::close(ClientNumber client) {
  const auto found = connections_.find(client);
  if (found == connections_.end()) return;
  flush(found->second);
  ::close(found->second.file);
  connections_.erase(found);
}

void Doors::sweep(Core& core, Time now) {
  for (bool again = true; again;) {  // taking leave of one may send events, on which another breaks
    again = false;
    for (const auto& [number, connection] : connections_) {
      if (!connection.broken) continue;
      const ClientNumber broken = number;
      core.disconnected(broken, now);
      close(broken);
      again = true;
      break;
    }
  }
}

void Doors::log(const std::string& line) {
  // Never waits: a log that does not take a line loses it.
  pollfd standard_error{STDERR_FILENO, POLLOUT, 0};
  if (::poll(&standard_error, 1, 0) != 1 || !has(standard_error.revents, POLLOUT)) {
    ++log_lost_;
    return;
  }
  std::string text = log_lost_ > 0 ? "(" + std::to_string(log_lost_) + " lines lost) " : "";
  log_lost_ = 0;
  text += line.substr(0, 1000) + "\n";
  [[maybe_unused]] const ssize_t written = ::write(STDERR_FILENO, text.data(), text.size());
}

}  // namespace rospider::guard
