// What the library in every program and the conductor share: the time, and who waits for which moment.
#pragma once

#include <atomic>
#include <climits>
#include <cstdint>

namespace simulated_time {

using Nanoseconds = std::int64_t;
constexpr Nanoseconds kSecond = 1'000'000'000;
constexpr Nanoseconds kNever = INT64_MAX;
constexpr Nanoseconds kCome = INT64_MIN;
// In the environment of a program: where it finds the shared memory, and a number of seconds that its wall clock is
// wrong.
constexpr const char* kVariable = "SIMULATED_TIME";
constexpr const char* kShift = "SIMULATED_TIME_SHIFT";

// One thread that waits for a moment. Something real, such as a timer of the kernel, may end the wait while the
// conductor is about to. So whether the moment comes or the wait ends is settled by an exchange of this one number: the
// conductor writes kCome in place of the moment that it has chosen, or finds that it is no longer there.
struct Wait {
  std::atomic<int> thread;  // 0: this place is free
  int process;
  std::atomic<Nanoseconds> until;  // kCome: the thread does not know yet. kNever: it does, or has ended its wait
};

struct Terminal {  // both ends of a pseudo terminal, as numbers of files in that process
  std::atomic<int> process;
  int ends[2];
};

struct Narrow {  // a connection with a buffer made small, as a number of a file in that process
  std::atomic<int> process;
  int file;
};

struct Shared {
  std::atomic<bool> idle;        // pytest has no test to run; written from client/tests/session.py, so it is the first
  std::atomic<Nanoseconds> now;  // of the never-jumping clock
  Nanoseconds wall;              // what the wall clock is ahead of it
  int signal;                    // ends a wait
  std::atomic<int> processes[256];
  Wait waits[512];
  Terminal terminals[64];
  Narrow narrow[64];
  std::atomic<std::uint32_t> written;  // how often anybody has written to a terminal
  std::atomic<std::uint32_t> births;   // of threads and processes
  std::atomic<std::uint32_t> forks;
  std::atomic<std::uint32_t> forked[64];  // the last of them that is known, by number
};

}  // namespace simulated_time
