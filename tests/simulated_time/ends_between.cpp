// For a test of the conductor, which gets this library before its own. A thread may end after the conductor has read
// that it sleeps, and before it asks for more; the kernel then answers that this is not permitted (the security module
// Yama does, for a thread that is no longer in the list). Here that happens every time, for programs with one of two
// names: "ends" ends at that moment, "hidden" lives on. And one may be struck off the list of the kernel while the
// conductor asks who started it: then the kernel says 0, as of one from outside. Here "struck" is, when first asked
// about.
#include <dlfcn.h>
#include <signal.h>
#include <sys/syscall.h>
#include <unistd.h>

#include <cerrno>
#include <cstdarg>
#include <cstdlib>
#include <fstream>
#include <string>
#include <string_view>

namespace {

// Ends the program if it has this name.
bool ended(int number, std::string_view asked) {
  if (std::getenv("SIMULATED_TIME") != nullptr) return false;  // this is one of the programs, not the conductor
  std::string name;
  std::ifstream("/proc/" + std::to_string(number) + "/comm") >> name;
  if (name != asked) return false;
  if (name != "hidden") {
    ::kill(number, SIGKILL);
    while (::kill(number, 0) == 0) ::usleep(100);  // until its parent has seen it
  }
  return true;
}

bool refused(int number) {
  if (!ended(number, "ends") && !ended(number, "hidden")) return false;
  errno = EPERM;
  return true;
}

}  // namespace

extern "C" {

ssize_t pread(int file, void* data, size_t size, off_t from) {
  char link[64]{};  // "/proc/12/task/34/syscall"
  const std::string own = "/proc/self/fd/" + std::to_string(file);
  if (::readlink(own.c_str(), &link[0], sizeof link - 1) > 0) {
    const std::string path = &link[0];
    if (path.ends_with("/stat") && path.find("/task/") == std::string::npos &&
        ended(std::stoi(path.substr(6)), "struck")) {
      constexpr std::string_view kTold = "1 (struck) X 0 ";
      return static_cast<ssize_t>(kTold.copy(static_cast<char*>(data), size));
    }
    if (path.ends_with("/syscall") && refused(std::stoi(path.substr(path.find("/task/") + 6)))) return -1;
  }
  static const auto real = reinterpret_cast<decltype(&pread)>(::dlsym(RTLD_NEXT, "pread"));
  return real(file, data, size, from);
}

long syscall(long number, ...) noexcept {
  static int process = 0;
  va_list given;
  va_start(given, number);
  const long a = va_arg(given, long), b = va_arg(given, long), c = va_arg(given, long), d = va_arg(given, long);
  va_end(given);
  if (number == SYS_pidfd_open) process = static_cast<int>(a);
  if (number == SYS_pidfd_getfd && refused(process)) return -1;
  static const auto real = reinterpret_cast<long (*)(long, ...)>(::dlsym(RTLD_NEXT, "syscall"));
  return real(number, a, b, c, d);
}

}  // extern "C"
