// Words that every part of the guard uses.
#pragma once

#include <bitset>
#include <chrono>
#include <cstddef>
#include <cstdint>
#include <string>
#include <vector>

namespace rospider::guard {

using Time = double;  // seconds of the computer's never-jumping clock
using RoundNumber = std::int64_t;
using JointIndex = std::size_t;
constexpr std::size_t kMaxJoints = 64;
using JointSet = std::bitset<kMaxJoints>;
using Angles = std::vector<double>;  // radians, one for each joint in the order of the robot file

// The only source of time. Tests hand in one that they move themselves.
class Clock {
 public:
  Clock() = default;
  Clock(const Clock&) = delete;
  Clock& operator=(const Clock&) = delete;
  virtual ~Clock() = default;
  virtual Time now() const = 0;
};

class SteadyClock final : public Clock {
 public:
  Time now() const override {
    return std::chrono::duration<double>(std::chrono::steady_clock::now().time_since_epoch()).count();
  }
};

struct Party {  // who: the kind and the name of a computer or program, never of a person
  std::string kind, name;
};

}  // namespace rospider::guard
