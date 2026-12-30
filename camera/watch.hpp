// Ends the program when a call into a library that is not ours hangs. systemd then starts it again.
#pragma once

#include <array>
#include <atomic>
#include <condition_variable>
#include <cstdint>
#include <functional>
#include <mutex>
#include <string>
#include <thread>

namespace rospider::camera {

class Watch {
 public:
  enum Call : uint8_t { kSource, kGpu };

  // `hung` is called from a thread of its own and must not return.
  explicit Watch(std::function<void(Call)> hung);
  ~Watch();
  Watch(const Watch&) = delete;
  Watch& operator=(const Watch&) = delete;

  // As long as this lives, the call may still go on for `seconds`.
  class Limit {
   public:
    Limit(Watch& watch, Call call, double seconds);
    ~Limit() { until_ = 0; }
    Limit(const Limit&) = delete;
    Limit& operator=(const Limit&) = delete;

   private:
    std::atomic<double>& until_;
  };

 private:
  void run();

  std::function<void(Call)> hung_;
  std::array<std::atomic<double>, 2> until_{};  // 0: no call is going on
  std::mutex mutex_;
  std::condition_variable ending_;
  bool end_ = false;
  std::thread thread_;
};

// Remembers in a file, across restarts of the program, that the graphics processor hung.
class HangNotes {
 public:
  explicit HangNotes(std::string path) : path_(std::move(path)) {}
  void add() const;
  [[nodiscard]] bool too_many() const;  // two within the last 10 minutes

 private:
  std::string path_;
};

// READY=1, WATCHDOG=1: sd_notify without its library. Does nothing where no systemd listens.
void tell_systemd(const char* message);

}  // namespace rospider::camera
