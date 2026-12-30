// Wakes a poll() from another thread.
#pragma once

#include <sys/eventfd.h>
#include <unistd.h>

#include <cstdint>
#include <stdexcept>

namespace rospider::camera {

class Event {
 public:
  Event() : descriptor_(::eventfd(0, EFD_CLOEXEC | EFD_NONBLOCK)) {
    if (descriptor_ < 0) throw std::runtime_error("No event descriptor");
  }
  ~Event() { ::close(descriptor_); }
  Event(const Event&) = delete;
  Event& operator=(const Event&) = delete;

  [[nodiscard]] int descriptor() const { return descriptor_; }  // readable after set(), until clear()
  void set() const {
    const uint64_t one = 1;
    (void)!::write(descriptor_, &one, sizeof(one));
  }
  void clear() const {
    uint64_t count = 0;
    (void)!::read(descriptor_, &count, sizeof(count));
  }

 private:
  int descriptor_;
};

}  // namespace rospider::camera
