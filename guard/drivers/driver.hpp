// Between limiter and control board (section 11.1). One driver for each kind of control board.
#pragma once

#include <array>
#include <optional>
#include <span>
#include <string>
#include <string_view>
#include <vector>

#include "core/safe_targets.hpp"
#include "core/types.hpp"

namespace rospider::guard {

enum class What : std::uint8_t { position, temperature, voltage, holding, offset, switch_off, limits };
constexpr std::size_t kWhats = 7;

struct Reading {
  JointIndex joint = 0;
  What what = What::position;
  std::optional<double> value;  // rad before the calibration, C, V, 0 or 1, counts, C. Empty: no answer
  Time taken = 0;
  bool lost = false;  // empty because nothing came. Of a silent servo the board says so itself
  double high = 0;    // of `limits`, whose lower one is the value: rad before the calibration
};
struct Wanted {
  JointIndex joint = 0;
  What what = What::position;
};
using ReadOrder = std::vector<Wanted>;  // most urgent first

struct ImuSample {
  Time taken;
  std::array<double, 3> turn, acceleration;  // rad/s and m/s2, body axes, not calibrated
};
struct Gamepad {
  Time taken;
  std::vector<double> axes;
  std::vector<bool> buttons;
};
enum class Supply : std::uint8_t { on, off, not_known };  // of the servos
enum class Fault : std::uint8_t { bad_checksum, bytes_lost };
struct Sound {   // one tone
  double pitch;  // Hz
  double seconds;
  bool operator==(const Sound&) const = default;
};
// What a buzzer is asked for at most. The ROSpider's counts in steps of 30 ms and lasts at most a second.
constexpr Sound kLeastSound{100, 0.03}, kMostSound{5000, 0.99};

class EventSink {  // what the driver tells the guard
 public:
  EventSink() = default;
  EventSink(const EventSink&) = delete;
  EventSink& operator=(const EventSink&) = delete;
  virtual ~EventSink() = default;
  virtual void heard(Time now) = 0;  // the board sent a good packet
  virtual void reading(const Reading&) = 0;
  virtual void imu(const ImuSample&) = 0;
  virtual void battery(double volts, Time taken) = 0;
  virtual void supply(Supply) = 0;
  virtual void stop_button(Time now) = 0;
  virtual void gamepad(const Gamepad&) = 0;
  virtual void fault(Fault) = 0;
};

class BoardDriver {
 public:
  BoardDriver() = default;
  BoardDriver(const BoardDriver&) = delete;
  BoardDriver& operator=(const BoardDriver&) = delete;
  virtual ~BoardDriver() = default;

  virtual int fd() const = 0;                   // the guard's loop waits on it; -1 while the port is not open
  virtual Time deadline() const = 0;            // when on_data must be called even without data
  virtual bool open(std::string& why_not) = 0;  // must not move, reset or release anything
  virtual void close() = 0;
  // Readings, IMU, battery, supply, buttons, faults. False: the port has gone and is closed.
  virtual bool on_data(EventSink& out) = 0;
  // One round: send targets, then read as much as fits, most urgent first.
  virtual void begin_round(const SafeTargets& targets, const ReadOrder& wanted) = 0;
  virtual void brake(const SafeTargets& targets) = 0;  // send now, ahead of everything not yet sent
  virtual void let_go(const JointSet& joints, const LimpPermit& permit) = 0;
  // These servos may be limp. An unchanged target is not worth sending again, but to them it is.
  virtual void forget(const JointSet& joints) = 0;
  virtual void sound(Sound sound) = 0;
  virtual void show(std::string_view line1, std::string_view line2) = 0;
};

}  // namespace rospider::guard
