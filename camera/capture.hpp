// Runs the source in a thread of its own while somebody asks for pictures, and keeps the newest set.
#pragma once

#include <condition_variable>
#include <mutex>
#include <string>
#include <string_view>
#include <thread>

#include "event.hpp"
#include "source.hpp"
#include "watch.hpp"

namespace rospider::camera {

class Capture {
 public:
  struct Newest {
    uint64_t number = 0;     // counts the sets since the start of the program
    Set set;                 // null before the first one, and after an error
    std::string_view error;  // a code of errors.hpp, or empty
    std::string text;
  };

  // `rest_after`: seconds without a request after which the source is stopped.
  Capture(MakeSource make, Watch& watch, double rest_after = 30);
  ~Capture();
  Capture(const Capture&) = delete;
  Capture& operator=(const Capture&) = delete;

  void ask();  // somebody wants pictures
  [[nodiscard]] Newest newest() const;
  [[nodiscard]] const Event& event() const { return event_; }  // set after a change
  [[nodiscard]] bool resting() const;

 private:
  void run();
  void play();                        // opens the source and takes sets from it until nobody asks; throws SourceError
  [[nodiscard]] bool wanted() const;  // with the lock held
  void publish(Newest newest);

  MakeSource make_;
  Watch& watch_;
  double rest_after_;
  Event event_;
  mutable std::mutex mutex_;
  std::condition_variable wake_;
  Newest newest_;
  double asked_ = -1e9;
  bool end_ = false;
  bool resting_ = true;
  std::thread thread_;
};

}  // namespace rospider::camera
