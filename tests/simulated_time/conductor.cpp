// simulated-time COMMAND...: runs a command, and all programs that it starts, in simulated time.
//
// Time stands still while anybody works, and goes on to the next moment that somebody waits for when all sleep. So no
// deadline is missed because this computer is slow or busy, and nobody waits for a moment that is only far away.
//
// simulated-time --beside-real COMMAND...: for programs that somebody outside uses, such as a browser. The time is
// never ahead of the real one. It still waits for everybody who works, and is behind then.
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <sys/mman.h>
#include <sys/prctl.h>
#include <sys/syscall.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#include <algorithm>
#include <cerrno>
#include <charconv>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <map>
#include <optional>
#include <sstream>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

#include "shared.hpp"

namespace {

using namespace simulated_time;
namespace fs = std::filesystem;

constexpr Nanoseconds kTell = 600 * kSecond;     // real
constexpr Nanoseconds kCaughtUp = kSecond / 20;  // real: what is lost beyond this stays lost, so that nothing runs fast

Nanoseconds real_time(clockid_t which) {
  timespec time{};
  ::clock_gettime(which, &time);
  return time.tv_sec * kSecond + time.tv_nsec;
}

void nap(Nanoseconds time) {
  const timespec asked{time / kSecond, time % kSecond};
  ::nanosleep(&asked, nullptr);
}

// The kernel refuses to tell about a thread also when it has ended between two of our questions. Only if it still
// exists, this computer, or a program with the rights of another user, does not let us see it.
void must_be_gone(int number, const std::string& what) {
  if (::kill(number, 0) != 0 && errno == ESRCH) return;
  std::string name;
  std::ifstream("/proc/" + std::to_string(number) + "/comm") >> name;
  throw std::runtime_error("this computer does not let us see " + what + " " + std::to_string(number) + " " + name);
}

// A file of the kernel that is read again and again.
class Source {
 public:
  explicit Source(const std::string& path) : file_(::open(path.c_str(), O_RDONLY | O_CLOEXEC)) {}
  ~Source() {
    if (file_ >= 0) ::close(file_);
  }
  Source(Source&& other) noexcept : file_(std::exchange(other.file_, -1)) {}
  Source(const Source&) = delete;
  Source& operator=(const Source&) = delete;
  Source& operator=(Source&&) = delete;
  std::string_view read() {
    errno = 0;
    const ssize_t size = ::pread(file_, &text_[0], sizeof text_, 0);
    return {&text_[0], static_cast<std::size_t>(std::max<ssize_t>(size, 0))};
  }

 private:
  int file_;
  char text_[512]{};
};

// Who started it: 0 for one from outside, nothing when it is gone.
std::optional<int> parent_of(int number) {
  Source file("/proc/" + std::to_string(number) + "/stat");
  const std::string_view text = file.read();
  const std::size_t end = text.rfind(')');
  if (end == std::string_view::npos) return std::nullopt;
  int found = 0;
  std::from_chars(text.data() + end + 4, text.data() + text.size(), found);
  return found;
}

// Whether this program or one below it started that one; empty when it is gone. The numbers in the shared memory come
// from the programs, and one may have gone to somebody else since. A stranger must be left alone.
std::optional<bool> below_us(int number) {
  for (int at = number; at != ::getpid();) {
    std::optional<int> parent = parent_of(at);
    // The kernel also says 0 of one that it is just striking off its list. Asked anew, it knows it no more.
    if (parent == 0) parent = parent_of(at);
    if (parent == 0) return false;
    if (!parent && at == number) return std::nullopt;
    at = parent.value_or(number);  // gone: whoever it had started has another parent now
  }
  return true;
}

// kEnded: still in the list of the kernel. kGone: no more, and its number may be another's.
enum class Does : std::uint8_t { kWork, kSleep, kStandStill, kEnded, kGone };

class Thread {
 public:
  explicit Thread(const std::string& folder)
      : number_(std::stoi(folder.substr(folder.rfind('/') + 1))),
        state_(folder + "/stat"),
        turns_(folder + "/schedstat"),
        call_(folder + "/syscall") {}

  Does does() {
    const std::string_view text = state_.read();
    const std::size_t end = text.rfind(')');
    if (end == std::string_view::npos || end + 2 >= text.size()) return Does::kGone;
    switch (text[end + 2]) {
      case 'S':
      case 'I':
        return Does::kSleep;
      case 'T':
      case 't':
        return Does::kStandStill;
      case 'Z':
      case 'X':
        return Does::kEnded;
      default:
        return Does::kWork;
    }
  }
  // How often it has had its turn on a processor.
  std::uint64_t turns() {
    const std::string_view text = turns_.read();
    std::uint64_t found = 0;
    if (const std::size_t place = text.rfind(' '); place != std::string_view::npos)
      std::from_chars(text.data() + place + 1, text.data() + text.size(), found);
    return found;
  }

  // Notes what it does now. One that the kernel calls asleep may still be on its way there or back: it calls itself so
  // before it looks whether there is anything to wait for, and while it clears up after a child that has ended. This
  // file of the kernel says for certain whether it has left the processor.
  void look() {
    const std::uint64_t now = turns();
    then = does();
    if (then == Does::kSleep && !(certain_ && now == before)) {
      const std::string_view call = call_.read();
      if (call.empty() && (errno == EPERM || errno == EACCES)) must_be_gone(number_, "what a program waits for:");
      if (call.empty() || call.starts_with("running")) then = Does::kWork;
    }
    certain_ = then == Does::kSleep;
    before = now;
  }
  // Whether it has done the same since the last look without a turn in between. If not, the next look is a full one.
  bool same() {
    if (then == Does::kEnded) return true;
    const bool is = does() == then && turns() == before;
    certain_ = certain_ && is;
    return is;
  }
  // It slept for certain at the last look: `same` tells whether it has slept ever since, and no new look is needed.
  bool certain() const { return certain_; }

  std::uint64_t before = 0;
  Does then = Does::kWork;

 private:
  int number_;
  bool certain_ = false;
  Source state_, turns_, call_;
};

class Conductor {
 public:
  Conductor(Shared& shared, bool beside_real)
      : shared_(shared), beside_real_(beside_real), ahead_(real_time(CLOCK_MONOTONIC) - shared.now) {
    for (const auto& entry : fs::directory_iterator("/proc")) {
      std::string name;
      std::ifstream(entry.path() / "comm") >> name;
      if (name.starts_with("ksoftirqd/")) network_.emplace_back(entry.path());
    }
  }

  // Lets the time go on by one step when all sleep. Returns whether it did.
  bool step() {
    if (!all_sleep()) return false;
    Wait* next = nullptr;
    Nanoseconds moment = kNever;
    for (Wait& wait : shared_.waits) {
      const int number = wait.thread;
      if (number == 0) continue;
      const auto thread = threads_.find(number);
      if (thread == threads_.end() || thread->second.then == Does::kEnded) {
        if (::kill(number, 0) == 0) continue;  // it began a moment ago, or is about to go
        wait.until = kNever;                   // killed while it waited
        wait.thread = 0;
      } else if (const Nanoseconds until = wait.until; thread->second.then == Does::kSleep && until < moment) {
        next = &wait;
        moment = until;
      }
    }
    if (next == nullptr) return false;
    if (beside_real_) {
      const Nanoseconds late = real_time(CLOCK_MONOTONIC) - ahead_ - moment;
      if (late < 0) return false;
      ahead_ += std::max<Nanoseconds>(0, late - kCaughtUp);
    }
    if (Nanoseconds still = moment; !next->until.compare_exchange_strong(still, kCome)) return false;
    if (shared_.now < moment) shared_.now = moment;
    ::syscall(SYS_tgkill, next->process, next->thread.load(), shared_.signal);
    ++steps;
    return true;
  }

  void tell() {
    for (auto& [number, thread] : threads_) {
      std::string name;
      std::ifstream("/proc/" + std::to_string(number) + "/comm") >> name;
      std::cerr << "  " << number << " " << name << (thread.does() == Does::kWork ? " works" : " sleeps") << "\n";
    }
  }

  std::uint64_t steps = 0, looks = 0;

 private:
  // Whether there was a moment in which every thread slept and nothing was on its way to one. Somebody who slept at two
  // looks, and had no turn in between, slept all the time; if that holds for all, they slept together between the
  // looks.
  bool all_sleep() {
    ++looks;
    if (last_ != 0) {  // most often this one still works: a quick way to a no
      const auto last = threads_.find(last_);
      if (last != threads_.end() && last->second.does() == Does::kWork) return false;
    }
    hand_on();
    const std::uint32_t births = shared_.births;
    if (!list(births)) return false;
    for (auto& [number, thread] : threads_) {
      if (thread.certain()) continue;
      thread.look();
      if (thread.then == Does::kWork || thread.then == Does::kGone) {
        last_ = number;
        return false;
      }
    }
    for (Thread& one : network_)
      if (one.does() == Does::kWork) return false;
    for (auto& [number, thread] : threads_) {
      if (!thread.same()) {
        last_ = number;
        return false;
      }
    }
    if (kernel_still_sends()) return false;
    for (const Wait& wait : shared_.waits)
      if (wait.until == kCome) {
        const auto thread = threads_.find(wait.thread);
        if (thread != threads_.end() && thread->second.then == Does::kSleep) return false;
      }
    return shared_.written == seen_ && shared_.births == births;
  }

  // Whether the kernel holds back what is wanted at the other end: it gives small pieces to a small buffer only after a
  // while on the real clock. Looked at only while there are such buffers, because this takes two milliseconds.
  bool kernel_still_sends() {
    bool any = false;
    for (Narrow& one : shared_.narrow) {
      const int process = one.process;
      if (process > 0 && ::kill(process, 0) != 0) one.process = 0;
      any = any || one.process > 0;
    }
    if (!any) return false;
    std::map<std::string, std::uint64_t> sending, unread;  // ends of connections: bytes
    std::ifstream table("/proc/net/tcp");
    std::string line, number, ours, theirs, state, bytes, skipped;
    std::getline(table, line);
    while (std::getline(table, line)) {
      unsigned int user = 0;
      if (!(std::istringstream(line) >> number >> ours >> theirs >> state >> bytes >> skipped >> skipped >> user) ||
          user != ::getuid() || state == "0A" || state == "06")
        continue;
      unread[ours + theirs] = std::stoull(bytes.substr(9), nullptr, 16);
      if (const auto left = std::stoull(bytes.substr(0, 8), nullptr, 16); left > 0) sending[theirs + ours] = left;
    }
    return std::ranges::any_of(sending, [&](const auto& one) {
      const auto there = unread.find(one.first);
      return there != unread.end() && there->second == 0;
    });
  }

  // The threads of all programs. Returns whether all are known: the kernel may pass over one while another one ends.
  // So one is forgotten only when its own file says that it is gone. A process that still has as many as it had, and
  // nobody has started one since, has the same ones: to read its list again would take most of a look.
  bool list(std::uint32_t births) {
    std::erase_if(threads_, [](const auto& entry) { return entry.second.then == Does::kGone; });
    const bool started = births != listed_;
    bool all = true;
    for (std::size_t i = 0; i < std::size(shared_.processes); ++i) {
      auto& place = shared_.processes[i];
      const int process = place;
      if (process == 0) continue;
      if (!threads_.contains(process) && below_us(process) == false) {  // ours has ended, and its number is another's
        std::cerr << "simulated time: the program " << process << " is none of ours, and is left alone\n";
        place = 0;
        continue;
      }
      const std::string folder = "/proc/" + std::to_string(process) + "/task";
      std::error_code gone;
      auto& [known, links] = known_[i];
      if (!started && known == process && fs::hard_link_count(folder, gone) == links) continue;
      known = 0;
      std::uintmax_t found = 2;  // links of a folder: two, and one for each in it
      for (const auto& entry : fs::directory_iterator(folder, gone)) {
        const int number = std::stoi(entry.path().filename());
        threads_.try_emplace(number, entry.path().string());
        ++found;
      }
      if (gone)
        place = 0;
      else if (fs::hard_link_count(folder, gone) == found)
        known = process, links = found;
      else
        all = false;
    }
    if (all) listed_ = births;
    return all;
  }

  // The kernel gives what was written to a terminal to its other end when somebody asks there.
  void hand_on() {
    const std::uint32_t written = shared_.written;
    if (written == seen_) return;
    seen_ = written;
    for (Terminal& terminal : shared_.terminals) {
      const int process = terminal.process;
      if (process <= 0) continue;
      const int handle = static_cast<int>(::syscall(SYS_pidfd_open, process, 0));
      for (const int end : terminal.ends) {
        const int file = static_cast<int>(::syscall(SYS_pidfd_getfd, handle, end, 0));
        if (file < 0 && errno == EPERM) must_be_gone(process, "the terminal of");
        pollfd entry{file, POLLIN, 0};
        ::poll(&entry, 1, 0);
        if (file >= 0) ::close(file);
      }
      if (handle < 0)
        terminal.process = 0;
      else
        ::close(handle);
    }
  }

  Shared& shared_;
  bool beside_real_;
  Nanoseconds ahead_;  // what the real clock is ahead of ours, without what we can still catch up
  std::map<int, Thread> threads_;
  std::vector<Thread> network_;  // the kernel's own threads that carry packets when a processor has much to do
  int last_ = 0;
  std::uint32_t seen_ = 0;
  std::uint32_t listed_ = 0;                     // how many births there had been at the last complete list
  std::pair<int, std::uintmax_t> known_[256]{};  // for each of the processes: its number, links of its folder
};

}  // namespace

int main(int argc, char** argv) {
  ++argv;
  const bool beside_real = argc > 1 && std::string_view(argv[0]) == "--beside-real";
  if (beside_real) ++argv;
  if (argv[0] == nullptr) {
    std::cerr << "simulated-time [--beside-real] COMMAND...\n";
    return 2;
  }
  // A file with a name, because programs in name spaces of their own must find it, too.
  const std::string place = "/dev/shm/simulated-time-" + std::to_string(::getpid());
  for (const auto& entry : fs::directory_iterator("/dev/shm"))  // of a conductor that was killed
    if (const std::string path = entry.path();
        path.starts_with("/dev/shm/simulated-time-") && !fs::exists("/proc/" + path.substr(path.rfind('-') + 1)))
      fs::remove(path);
  const int file = ::open(place.c_str(), O_RDWR | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
  if (file < 0 || ::ftruncate(file, sizeof(Shared)) != 0) return 125;
  auto* shared = static_cast<Shared*>(::mmap(nullptr, sizeof(Shared), PROT_READ | PROT_WRITE, MAP_SHARED, file, 0));
  shared->now = real_time(CLOCK_MONOTONIC);
  shared->wall = real_time(CLOCK_REALTIME) - shared->now;
  shared->signal = SIGRTMAX - 5;
  for (Wait& wait : shared->waits) wait.until = kNever;

  const std::string library = fs::read_symlink("/proc/self/exe").parent_path() / "libsimulated_time.so";
  const char* others = std::getenv("LD_PRELOAD");
  ::prctl(PR_SET_CHILD_SUBREAPER, 1);  // who loses his parent becomes our child: we may look only at those below us
  const pid_t child = ::fork();
  if (child == 0) {
    ::prctl(PR_SET_PDEATHSIG, SIGKILL);  // nobody would move its clock
    ::setenv(kVariable, place.c_str(), 1);
    ::setenv("LD_PRELOAD", (library + (others != nullptr ? std::string(":") + others : "")).c_str(), 1);
    ::execvp(argv[0], argv);  // NOLINT(clang-analyzer-optin.taint.GenericTaint): to run what it is given is its task
    std::perror(argv[0]);
    std::_Exit(127);
  }
  shared->processes[0] = child;
  ::prctl(PR_SET_TIMERSLACK, 1000);
  (void)::signal(SIGINT, SIG_IGN);  // Ctrl-C is for the command
  static pid_t told;
  told = child;
  for (const int number : {SIGTERM, SIGHUP}) (void)::signal(number, [](int got) { ::kill(told, got); });

  Conductor conductor(*shared, beside_real);
  Nanoseconds moved = real_time(CLOCK_MONOTONIC);
  const Nanoseconds begun = moved, simulated = shared->now;
  const auto end = [&](int gone) {
    ::unlink(place.c_str());
    for (const int left : shared->processes) {  // nobody moves their clock any more: they would wait for ever
      if (left == 0 || left == gone) continue;
      const int handle =
          static_cast<int>(::syscall(SYS_pidfd_open, left, 0));  // of this one, whoever has its number next
      if (handle >= 0 && below_us(left) == true) ::syscall(SYS_pidfd_send_signal, handle, SIGKILL, nullptr, 0);
      if (handle >= 0) ::close(handle);
    }
  };
  for (int idle = 0;;) try {
      int status = 0;
      if (conductor.looks % 64 == 0 && ::waitpid(-1, &status, WNOHANG) == child) {
        if (std::getenv("SIMULATED_TIME_TELL") != nullptr)
          std::cerr << "simulated " << static_cast<double>(shared->now - simulated) * 1e-9 << " s in "
                    << static_cast<double>(real_time(CLOCK_MONOTONIC) - begun) * 1e-9 << " s, steps " << conductor.steps
                    << ", looks " << conductor.looks << "\n";
        end(child);
        if (WIFSIGNALED(status)) {
          (void)::signal(WTERMSIG(status), SIG_DFL);
          (void)::raise(WTERMSIG(status));
        }
        return WEXITSTATUS(status);
      }
      if (conductor.step()) {
        idle = 0;
        moved = real_time(CLOCK_MONOTONIC);
        continue;
      }
      nap(std::min(1'000'000, 10'000 * (1 + idle++ / 8)));
      if (!shared->idle && real_time(CLOCK_MONOTONIC) - moved > kTell) {
        std::cerr
            << "simulated time: it has stood still for ten minutes, because somebody works, or all wait for ever:\n";
        conductor.tell();
        moved = real_time(CLOCK_MONOTONIC);
      }
    } catch (const std::runtime_error& problem) {
      std::cerr << "simulated time: " << problem.what() << "\n";
      end(0);
      return 125;
    }
}
