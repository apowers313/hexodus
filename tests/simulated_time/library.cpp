// Gives a program simulated time: preloaded, it answers every question for the time and every wait with an end from
// the clock that the conductor moves (conductor.cpp). The program itself knows nothing of it.
#include <dlfcn.h>
#include <fcntl.h>
#include <linux/futex.h>
#include <netinet/in.h>
#include <poll.h>
#include <pthread.h>
#include <pty.h>
#include <semaphore.h>
#include <signal.h>
#include <spawn.h>
#include <sys/epoll.h>
#include <sys/mman.h>
#include <sys/select.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/sysmacros.h>
#include <sys/time.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#include <algorithm>
#include <cerrno>
#include <charconv>
#include <cstdarg>
#include <cstdio>
#include <cstdlib>
#include <iterator>
#include <string>
#include <string_view>

#include "shared.hpp"

using namespace simulated_time;

namespace {

Shared* shared = nullptr;
volatile const std::int64_t* shift = nullptr;  // seconds: a test moves the wall clock of the programs it starts
thread_local pthread_cond_t* condition = nullptr;
thread_local Wait* waits = nullptr;
thread_local volatile sig_atomic_t has_come = 0;
struct Me {
  int process, thread;
};
thread_local Me me{};

// A question for the time takes a little of it, as on a real computer: a loop that only looks at the clock ends.
constexpr Nanoseconds kLook = 50;

// What a function of this library stands in front of.
template <auto* own>
auto* real(const char* name) {
  static auto* const found = reinterpret_cast<decltype(own)>(::dlsym(RTLD_NEXT, name));
  return found;
}
#define REAL(name) real<&::name>(#name)

// At the start, because who asks later may wait for somebody who loads a library, and who waits for him.
void find_all() {
  REAL(clock_gettime), REAL(clock_nanosleep), REAL(close), REAL(epoll_pwait), REAL(epoll_wait), REAL(fork);
  REAL(nanosleep), REAL(openpty), REAL(poll), REAL(posix_spawn), REAL(posix_spawnp), REAL(ppoll);
  REAL(pthread_cond_clockwait), REAL(pthread_cond_timedwait), REAL(pthread_create), REAL(pthread_mutex_clocklock),
      REAL(pthread_mutex_timedlock), REAL(pthread_sigmask), REAL(select), REAL(sem_clockwait);
  REAL(sem_timedwait), REAL(sem_trywait), REAL(sem_wait), REAL(setsockopt), REAL(sleep), REAL(syscall), REAL(write);
}

void moment_has_come(int /*signal*/) {
  Nanoseconds come = kCome;
  if (waits == nullptr || !waits->until.compare_exchange_strong(come, kNever)) return;  // of a wait that has ended
  has_come = 1;
  // A wait for a condition is not ended by a signal. All sleep when this one comes, so nobody is at work on it.
  if (condition != nullptr) ::pthread_cond_broadcast(condition);
}

void add_process(int process) {
  for (auto& place : shared->processes)
    if (place.load() == process) return;
  for (auto& place : shared->processes) {
    int free = 0;
    if (!place.compare_exchange_strong(free, process)) continue;
    ++shared->births;  // afterward: whoever has seen this number finds the process in the list
    return;
  }
  std::abort();
}

// The numbers of this thread as the conductor sees them: in a name space of its own a program knows others.
Me who() {
  if (me.thread == 0) {
    char link[64]{};  // "12/task/34"
    const std::string_view text(&link[0], std::max<ssize_t>(::readlink("/proc/thread-self", &link[0], sizeof link), 0));
    std::from_chars(text.data(), text.data() + text.size(), me.process);
    std::from_chars(text.data() + text.rfind('/') + 1, text.data() + text.size(), me.thread);
    if (me.process == 0 || me.thread == 0) {
      (void)std::fputs("simulated time: no /proc of the computer here\n", stderr);
      std::_Exit(125);
    }
  }
  return me;
}

// A child that this program knows by the number of its own name space. Nothing when it is gone.
void add_child(int child) {
  const int handle = static_cast<int>(::syscall(SYS_pidfd_open, child, 0));
  if (handle < 0) return;
  const std::string path = "/proc/self/fdinfo/" + std::to_string(handle);
  const int file = ::open(path.c_str(), O_RDONLY | O_CLOEXEC);
  char told[256]{};
  const std::string_view text(&told[0],
                              static_cast<std::size_t>(std::max<ssize_t>(::read(file, &told[0], sizeof told), 0)));
  constexpr std::string_view kName = "Pid:\t";
  int found = 0;
  if (const std::size_t place = text.find(kName); place != std::string_view::npos)
    std::from_chars(text.data() + place + kName.size(), text.data() + text.size(), found);
  if (found > 0) add_process(found);
  REAL(close)(file);
  REAL(close)(handle);
}

void* see(const char* path, std::size_t size, bool writes) {
  const int file = ::open(path, writes ? O_RDWR | O_CLOEXEC : O_RDONLY | O_CLOEXEC);
  void* place =
      file < 0 ? MAP_FAILED : ::mmap(nullptr, size, writes ? PROT_READ | PROT_WRITE : PROT_READ, MAP_SHARED, file, 0);
  if (place == MAP_FAILED) {
    std::perror("simulated time");
    std::_Exit(125);
  }
  ::close(file);
  return place;
}

// This runs before all others (CMakeLists.txt), and an older C library does not know the environment yet.
const char* setting(const char* const* environment, std::string_view name) {
  for (; *environment != nullptr; ++environment) {
    const std::string_view line(*environment);
    if (line.starts_with(name) && line.substr(name.size()).starts_with('=')) return *environment + name.size() + 1;
  }
  return nullptr;
}

__attribute__((constructor)) void begin(int /*count*/, char** /*words*/, char** environment) {
  find_all();
  const char* path = setting(environment, kVariable);
  if (path == nullptr) return;
  if (const char* other = setting(environment, kShift))
    shift = static_cast<std::int64_t*>(see(other, sizeof *shift, false));
  shared = static_cast<Shared*>(see(path, sizeof(Shared), true));
  struct sigaction action{};
  action.sa_handler = moment_has_come;
  ::sigaction(shared->signal, &action, nullptr);
  add_process(who().process);
}

// What the wall clock is ahead of the never-jumping one.
Nanoseconds wall() { return shared->wall + (shift != nullptr ? *shift * kSecond : 0); }

Nanoseconds in_nanoseconds(const timespec& time) { return time.tv_sec * kSecond + time.tv_nsec; }
timespec as_timespec(Nanoseconds time) { return {time / kSecond, time % kSecond}; }
Nanoseconds now() { return shared->now.load(); }
Nanoseconds after(Nanoseconds time) {
  const Nanoseconds begin = now();
  return time >= kNever - begin ? kNever : begin + time;
}

// This thread waits until then, unless what it waits for comes before.
class Waiting {
 public:
  explicit Waiting(Nanoseconds until) {
    const Me mine = who();
    for (auto i = static_cast<std::size_t>(mine.thread);; ++i) {
      Wait& place = shared->waits[i % std::size(shared->waits)];
      int free = 0;
      if (!place.thread.compare_exchange_strong(free, mine.thread)) continue;
      place.process = mine.process;
      has_come = 0;
      waits = &place;
      place.until = until;  // last: from here on the moment may come
      return;
    }
  }
  ~Waiting() {
    Wait& place = *waits;
    waits = before_;
    place.until = kNever;
    place.thread = 0;
  }
  Waiting(const Waiting&) = delete;
  Waiting& operator=(const Waiting&) = delete;
  static bool over() { return has_come != 0; }

 private:
  Wait* const before_ = waits;  // of a program whose handler of a signal waits, too
};

// `forever` waits without an end, `look` does not wait at all.
template <typename Forever, typename Look>
auto wait(Nanoseconds time, Forever forever, Look look) {
  const int error = errno;
  const Waiting waiting(after(time));
  const auto result = forever();
  if (result >= 0 || errno != EINTR || !waiting.over()) return result;
  errno = error;  // Python takes an EINTR that is left here for the answer
  return look();
}

int sleep_until(Nanoseconds until) {  // 0, or EINTR
  if (until <= now()) return 0;
  const Waiting waiting(until);
  const int error = errno;
  REAL(ppoll)(nullptr, 0, nullptr, nullptr);
  errno = error;
  return waiting.over() ? 0 : EINTR;
}

int sleep_for(const timespec* time, timespec* left) {
  const Nanoseconds until = now() + in_nanoseconds(*time);
  const int result = sleep_until(until);
  if (result != 0 && left != nullptr) *left = as_timespec(until > now() ? until - now() : 0);
  return result;
}

int semaphore(sem_t* it, Nanoseconds until) {
  if (REAL(sem_trywait)(it) == 0) return 0;
  const Waiting waiting(until);
  if (until > now()) {
    if (REAL(sem_wait)(it) == 0) return 0;
    if (!waiting.over()) return -1;
    if (REAL(sem_trywait)(it) == 0) return 0;
  }
  errno = ETIMEDOUT;
  return -1;
}

// No signal ends this wait. But whoever holds the lock is at work, and until that is done the time stands still; it
// goes on by these steps only while the holder itself waits.
int lock(pthread_mutex_t* it, Nanoseconds until) {
  constexpr Nanoseconds kStep = kSecond / 10'000;
  for (;;) {
    if (const int result = ::pthread_mutex_trylock(it); result != EBUSY) return result;
    if (now() >= until) return ETIMEDOUT;
    (void)sleep_until(std::min(until, now() + kStep));
  }
}

void wrote(int file) {
  const int error = errno;
  struct stat about{};
  if (::fstat(file, &about) == 0 && S_ISCHR(about.st_mode)) {
    const unsigned int kind = major(about.st_rdev);
    if (kind == 5 || (kind >= 136 && kind <= 143)) ++shared->written;
  }
  errno = error;
}

}  // namespace

extern "C" {

// ---------------------------------------------------------------- what time it is

int clock_gettime(clockid_t which, timespec* time) noexcept {
  if (shared != nullptr) switch (which) {
      case CLOCK_MONOTONIC:
      case CLOCK_MONOTONIC_RAW:
      case CLOCK_MONOTONIC_COARSE:
      case CLOCK_BOOTTIME:
        *time = as_timespec(shared->now += kLook);
        return 0;
      case CLOCK_REALTIME:
      case CLOCK_REALTIME_COARSE:
        *time = as_timespec((shared->now += kLook) + wall());
        return 0;
      default:
        break;
    }
  return REAL(clock_gettime)(which, time);
}

int gettimeofday(timeval* __restrict time, void* __restrict /*zone*/) noexcept {
  timespec found{};
  const int result = ::clock_gettime(CLOCK_REALTIME, &found);
  *time = {found.tv_sec, found.tv_nsec / 1000};
  return result;
}

time_t time(time_t* place) noexcept {
  timespec found{};
  ::clock_gettime(CLOCK_REALTIME, &found);
  if (place != nullptr) *place = found.tv_sec;
  return found.tv_sec;
}

// ---------------------------------------------------------------- waits

int nanosleep(const timespec* time, timespec* left) {
  if (shared == nullptr) return REAL(nanosleep)(time, left);
  errno = sleep_for(time, left);
  return errno == 0 ? 0 : -1;
}

int clock_nanosleep(clockid_t which, int flags, const timespec* time, timespec* left) {
  if (shared == nullptr) return REAL(clock_nanosleep)(which, flags, time, left);
  if (flags != TIMER_ABSTIME) return sleep_for(time, left);
  return sleep_until(in_nanoseconds(*time) - (which == CLOCK_REALTIME ? wall() : 0));
}

unsigned int sleep(unsigned int seconds) {
  if (shared == nullptr) return REAL(sleep)(seconds);
  timespec left{static_cast<time_t>(seconds), 0};
  return sleep_for(&left, &left) == 0 ? 0 : static_cast<unsigned int>(left.tv_sec) + 1;
}

int usleep(useconds_t time) {
  const timespec asked = as_timespec(Nanoseconds{time} * 1000);
  return ::nanosleep(&asked, nullptr);
}

int poll(pollfd* files, nfds_t count, int milliseconds) {
  if (shared == nullptr || milliseconds <= 0) return REAL(poll)(files, count, milliseconds);
  return wait(
      Nanoseconds{milliseconds} * 1'000'000, [&] { return REAL(poll)(files, count, -1); },
      [&] { return REAL(poll)(files, count, 0); });
}

int ppoll(pollfd* files, nfds_t count, const timespec* time, const sigset_t* mask) {
  if (shared == nullptr || time == nullptr || in_nanoseconds(*time) <= 0) return REAL(ppoll)(files, count, time, mask);
  constexpr timespec kNone{};
  return wait(
      in_nanoseconds(*time), [&] { return REAL(ppoll)(files, count, nullptr, mask); },
      [&] { return REAL(ppoll)(files, count, &kNone, mask); });
}

int select(int count, fd_set* __restrict in, fd_set* __restrict out, fd_set* __restrict other,
           timeval* __restrict time) {
  if (shared == nullptr || time == nullptr || (time->tv_sec == 0 && time->tv_usec == 0))
    return REAL(select)(count, in, out, other, time);
  const auto copy = [](const fd_set* set) { return set != nullptr ? *set : fd_set{}; };
  const fd_set asked[] = {copy(in), copy(out), copy(other)};
  return wait(
      time->tv_sec * kSecond + time->tv_usec * 1000, [&] { return REAL(select)(count, in, out, other, nullptr); },
      [&] {
        timeval none{};
        if (in != nullptr) *in = asked[0];
        if (out != nullptr) *out = asked[1];
        if (other != nullptr) *other = asked[2];
        return REAL(select)(count, in, out, other, &none);
      });
}

int epoll_wait(int file, epoll_event* events, int most, int milliseconds) {
  if (shared == nullptr || milliseconds <= 0) return REAL(epoll_wait)(file, events, most, milliseconds);
  return wait(
      Nanoseconds{milliseconds} * 1'000'000, [&] { return REAL(epoll_wait)(file, events, most, -1); },
      [&] { return REAL(epoll_wait)(file, events, most, 0); });
}

int epoll_pwait(int file, epoll_event* events, int most, int milliseconds, const sigset_t* mask) {
  if (shared == nullptr || milliseconds <= 0) return REAL(epoll_pwait)(file, events, most, milliseconds, mask);
  return wait(
      Nanoseconds{milliseconds} * 1'000'000, [&] { return REAL(epoll_pwait)(file, events, most, -1, mask); },
      [&] { return REAL(epoll_pwait)(file, events, most, 0, mask); });
}

int sem_timedwait(sem_t* __restrict it, const timespec* __restrict until) {
  if (shared == nullptr) return REAL(sem_timedwait)(it, until);
  return semaphore(it, in_nanoseconds(*until) - wall());
}

int sem_clockwait(sem_t* __restrict it, clockid_t which, const timespec* __restrict until) {
  if (shared == nullptr) return REAL(sem_clockwait)(it, which, until);
  return semaphore(it, in_nanoseconds(*until) - (which == CLOCK_REALTIME ? wall() : 0));
}

// Of std::condition_variable::wait_for.
int pthread_cond_clockwait(pthread_cond_t* it, pthread_mutex_t* mutex, clockid_t which, const timespec* until) {
  if (shared == nullptr) return REAL(pthread_cond_clockwait)(it, mutex, which, until);
  const Nanoseconds end = in_nanoseconds(*until) - (which == CLOCK_REALTIME ? wall() : 0);
  if (end <= now()) return ETIMEDOUT;
  const Waiting waiting(end);
  condition = it;
  const int result = ::pthread_cond_wait(it, mutex);
  condition = nullptr;
  return waiting.over() ? ETIMEDOUT : result;
}

// Python waits so for its own lock, to ask whoever holds it for a turn: that is work between threads, and the one that
// holds it may run for long while simulated time stands still. So this one wait lasts as long on the real clock.
int pthread_cond_timedwait(pthread_cond_t* __restrict it, pthread_mutex_t* __restrict mutex,
                           const timespec* __restrict until) {
  if (shared == nullptr) return REAL(pthread_cond_timedwait)(it, mutex, until);
  const Nanoseconds end = in_nanoseconds(*until);
  const bool on_wall = end > wall() / 2;
  const Nanoseconds left = end - now() - (on_wall ? wall() : 0);
  timespec begin{};
  REAL(clock_gettime)(on_wall ? CLOCK_REALTIME : CLOCK_MONOTONIC, &begin);
  const timespec then = as_timespec(in_nanoseconds(begin) + (left > 0 ? left : 0));
  return REAL(pthread_cond_timedwait)(it, mutex, &then);
}

// Of the memory that Fast DDS shares between programs, and of std::timed_mutex.
int pthread_mutex_timedlock(pthread_mutex_t* __restrict it, const timespec* __restrict until) noexcept {
  if (shared == nullptr) return REAL(pthread_mutex_timedlock)(it, until);
  return lock(it, in_nanoseconds(*until) - wall());
}

int pthread_mutex_clocklock(pthread_mutex_t* __restrict it, clockid_t which,
                            const timespec* __restrict until) noexcept {
  if (shared == nullptr) return REAL(pthread_mutex_clocklock)(it, which, until);
  return lock(it, in_nanoseconds(*until) - (which == CLOCK_REALTIME ? wall() : 0));
}

// Rust waits so, and with it Zenoh: for a change of a number, until a moment or for so long.
long syscall(long number, ...) noexcept {
  constexpr unsigned int kOnWall = FUTEX_CLOCK_REALTIME, kFlags = FUTEX_PRIVATE_FLAG | FUTEX_CLOCK_REALTIME;
  va_list given;
  va_start(given, number);
  const long a = va_arg(given, long), b = va_arg(given, long), c = va_arg(given, long);
  const auto* time = va_arg(given, const timespec*);
  const long e = va_arg(given, long), f = va_arg(given, long);
  va_end(given);
  const auto flags = static_cast<unsigned int>(b), kind = flags & ~kFlags;
  if (shared == nullptr || number != SYS_futex || (kind != FUTEX_WAIT && kind != FUTEX_WAIT_BITSET) || time == nullptr)
    return REAL(syscall)(number, a, b, c, time, e, f);
  Nanoseconds until = in_nanoseconds(*time);
  if (kind == FUTEX_WAIT)
    until += now();
  else if ((flags & kOnWall) != 0)
    until -= wall();
  const Waiting waiting(until);
  if (until > now()) {
    const long result = REAL(syscall)(number, a, b, c, nullptr, e, f);
    if (result == 0 || errno != EINTR || !waiting.over()) return result;
  }
  errno = ETIMEDOUT;
  return -1;
}

// A thread that refuses all signals, such as Python's faulthandler, still gets the one that says its moment has come.
int pthread_sigmask(int how, const sigset_t* __restrict set, sigset_t* __restrict before) noexcept {
  if (shared == nullptr || set == nullptr || how == SIG_UNBLOCK) return REAL(pthread_sigmask)(how, set, before);
  sigset_t but_ours = *set;
  ::sigdelset(&but_ours, shared->signal);
  return REAL(pthread_sigmask)(how, &but_ours, before);
}

int sigprocmask(int how, const sigset_t* __restrict set, sigset_t* __restrict before) noexcept {
  errno = ::pthread_sigmask(how, set, before);
  return errno == 0 ? 0 : -1;
}

// ---------------------------------------------------------------- new programs. The one that starts them goes on when
// they are in the list: so there is no moment in which all seem to sleep because a new one is not known yet

pid_t fork() noexcept {
  if (shared == nullptr) return REAL(fork)();
  const std::uint32_t turn = ++shared->forks;
  auto& answer = shared->forked[turn % std::size(shared->forked)];
  const pid_t child = REAL(fork)();
  if (child == 0) {
    me = {};
    add_process(who().process);
    answer = turn;
  } else if (child > 0) {
    siginfo_t ended{};
    while (answer != turn && ::waitid(P_PID, static_cast<id_t>(child), &ended, WEXITED | WNOHANG | WNOWAIT) == 0 &&
           ended.si_pid == 0)
      ::sched_yield();
  }
  return child;
}

int pthread_create(pthread_t* __restrict thread, const pthread_attr_t* __restrict attributes, void* (*begin)(void*),
                   void* __restrict given) noexcept {
  const int result = REAL(pthread_create)(thread, attributes, begin, given);
  if (shared != nullptr) ++shared->births;
  return result;
}

pid_t vfork() noexcept { return ::fork(); }

int posix_spawn(pid_t* __restrict child, const char* __restrict path, const posix_spawn_file_actions_t* actions,
                const posix_spawnattr_t* __restrict attributes, char* const* __restrict words,
                char* const* __restrict environment) {
  pid_t found = 0;
  const int result = REAL(posix_spawn)(&found, path, actions, attributes, words, environment);
  if (result == 0 && shared != nullptr) add_child(found);
  if (child != nullptr) *child = found;
  return result;
}

int posix_spawnp(pid_t* __restrict child, const char* __restrict path, const posix_spawn_file_actions_t* actions,
                 const posix_spawnattr_t* __restrict attributes, char* const* __restrict words,
                 char* const* __restrict environment) {
  pid_t found = 0;
  const int result = REAL(posix_spawnp)(&found, path, actions, attributes, words, environment);
  if (result == 0 && shared != nullptr) add_child(found);
  if (child != nullptr) *child = found;
  return result;
}

// ---------------------------------------------------------------- terminals. The kernel hands on what was written
// there a little later, by a worker of its own. The conductor asks it to be done before time goes on

int openpty(int* ours, int* theirs, char* name, const termios* settings, const winsize* size) noexcept {
  const int result = REAL(openpty)(ours, theirs, name, settings, size);
  if (result != 0 || shared == nullptr) return result;
  for (Terminal& place : shared->terminals) {
    int free = 0;
    if (!place.process.compare_exchange_strong(free, -1)) continue;
    place.ends[0] = *ours;
    place.ends[1] = *theirs;
    place.process = who().process;
    return result;
  }
  std::abort();
}

// A connection with small buffers waits for timers of the kernel, which know nothing of simulated time.
int setsockopt(int file, int level, int name, const void* value, socklen_t size) noexcept {
  const int result = REAL(setsockopt)(file, level, name, value, size);
  if (result != 0 || shared == nullptr || level != SOL_SOCKET || (name != SO_RCVBUF && name != SO_SNDBUF))
    return result;
  int protocol = 0;
  socklen_t room = sizeof protocol;
  if (::getsockopt(file, SOL_SOCKET, SO_PROTOCOL, &protocol, &room) != 0 || protocol != IPPROTO_TCP) return 0;
  for (Narrow& place : shared->narrow) {
    int free = 0;
    if (!place.process.compare_exchange_strong(free, -1)) continue;
    place.file = file;
    place.process = who().process;
    return 0;
  }
  std::abort();
}

int close(int file) {
  if (shared != nullptr) {
    const auto mine = [](const std::atomic<int>& process) { return process > 0 && process == who().process; };
    for (Terminal& place : shared->terminals)
      if (mine(place.process) && (place.ends[0] == file || place.ends[1] == file)) place.process = 0;
    for (Narrow& place : shared->narrow)
      if (mine(place.process) && place.file == file) place.process = 0;
  }
  return REAL(close)(file);
}

ssize_t write(int file, const void* data, size_t size) {
  const ssize_t result = REAL(write)(file, data, size);
  if (shared != nullptr) wrote(file);
  return result;
}

}  // extern "C"
