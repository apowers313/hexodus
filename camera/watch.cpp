#include "watch.hpp"

#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>

#include <cstddef>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <iomanip>
#include <utility>

#include "picture.hpp"

namespace rospider::camera {

Watch::Watch(std::function<void(Call)> hung) : hung_(std::move(hung)), thread_([this] { run(); }) {}

Watch::~Watch() {
  {
    const std::lock_guard lock(mutex_);
    end_ = true;
  }
  ending_.notify_all();
  thread_.join();
}

Watch::Limit::Limit(Watch& watch, Call call, double seconds) : until_(watch.until_.at(call)) {
  until_ = now() + seconds;
}

void Watch::run() {
  std::unique_lock lock(mutex_);
  while (!ending_.wait_for(lock, std::chrono::milliseconds(200), [this] { return end_; })) {
    for (const Call call : {kSource, kGpu}) {
      const double until = until_.at(call);
      if (until != 0 && now() > until) hung_(call);
    }
  }
}

void HangNotes::add() const {
  std::ofstream(path_, std::ios::app) << std::fixed << std::setprecision(3) << now() << '\n';
}

bool HangNotes::too_many() const {
  constexpr double kWithin = 600;
  std::ifstream file(path_);
  int count = 0;
  for (double when = 0; file >> when;) {
    // One in the future is from before a restart of the computer. A second for the rounding in the file.
    if (when <= now() + 1 && when > now() - kWithin) ++count;
  }
  return count >= 2;
}

void tell_systemd(const char* message) {
  const char* const name = std::getenv("NOTIFY_SOCKET");  // NOLINT(concurrency-mt-unsafe)
  sockaddr_un address{};
  if (name == nullptr || std::strlen(name) >= sizeof(address.sun_path)) return;
  address.sun_family = AF_UNIX;
  const std::size_t length = std::strlen(name);
  std::memcpy(address.sun_path, name, length);
  if (address.sun_path[0] == '@') address.sun_path[0] = '\0';  // a name without a file
  const int sender = ::socket(AF_UNIX, SOCK_DGRAM | SOCK_CLOEXEC, 0);
  if (sender < 0) return;
  (void)::sendto(sender, message, std::strlen(message), MSG_NOSIGNAL, reinterpret_cast<const sockaddr*>(&address),
                 static_cast<socklen_t>(offsetof(sockaddr_un, sun_path) + length));
  ::close(sender);
}

}  // namespace rospider::camera
