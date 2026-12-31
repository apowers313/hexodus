#include "drivers/rospider_board/board.hpp"

#include <fcntl.h>
#include <sys/ioctl.h>
#include <termios.h>
#include <unistd.h>

#include <algorithm>
#include <cerrno>
#include <cmath>
#include <cstring>
#include <limits>
#include <nlohmann/json.hpp>
#include <numbers>
#include <stdexcept>

namespace rospider::guard {

using namespace board;

namespace {

constexpr double kCount = 240.0 / 1000 * std::numbers::pi / 180;  // radians in one count
constexpr double kGravity = 9.80665;
constexpr double kDegree = std::numbers::pi / 180;

// The servo wire, 115200 bit/s: calculated, or read in the specification (8.1).
constexpr double kMoveSeconds = 0.001;  // measured on a robot
constexpr double kReleaseSeconds = 0.0006;
constexpr double kReadSeconds = 0.0035;   // a good answer, with some reserve
constexpr double kSilentSeconds = 0.005;  // the board's own limit for a servo that does not answer
constexpr double kAnswerLate = 0.010;     // on top of that: reports in front of the answer, USB, our own delay
constexpr int kLongestMove = 100;         // ms; safe to finish when the computer dies (rule 4)
constexpr double kShowAgain = 10;         // a display line whose packet was lost must not stay wrong
constexpr int kBrakes = 3;                // sets of targets that Stop may send without an answer (9.2)
constexpr double kMostVolts = 20;         // more than any pack for these servos has: a damaged report
constexpr double kSupplyVolts = 4.5;      // below it no servo works, by its stored limit; 3.4 V come from USB alone

constexpr std::array<std::uint8_t, kWhats> kReads = {kReadPosition, kReadTemperature, kReadVoltage, kReadHolding,
                                                     kReadOffset,   kReadSwitchOff,   kReadLimits};

int word(std::span<const std::uint8_t> bytes, std::size_t at) { return bytes[at] + 256 * bytes[at + 1]; }

}  // namespace

RospiderBoard::RospiderBoard(const Clock& clock, std::string port, const nlohmann::json& robot,
                             std::vector<double> zeros)
    : clock_(clock),
      port_(std::move(port)),
      round_(1 / robot.at("rounds_per_second").get<double>()),
      imu_axes_{{{0, 1}, {1, 1}, {2, 1}}} {
  const auto axes = robot.at("device").at("board").at("imu_axes").get<std::array<std::string, 3>>();
  std::array<bool, 3> used{};
  for (std::size_t i = 0; i < 3; ++i) {
    const std::string& name = axes.at(i);
    const bool minus = name.size() == 2 && name[0] == '-';
    const std::size_t axis = name.empty() ? 3 : std::string_view("xyz").find(name.back());
    if (axis > 2 || name.size() > (minus ? 2U : 1U) || used.at(axis))
      throw std::runtime_error("imu_axes must name x, y and z once, each perhaps with a minus");
    used.at(axis) = true;
    imu_axes_.at(i) = {axis, minus ? -1.0 : 1.0};
  }
  for (const auto& joint : robot.at("joint")) {
    const auto& wire = joint.at("wire");
    const int number = wire.at("servo").get<int>();
    Servo servo{static_cast<std::uint8_t>(number), wire.at("zero_count").get<double>(),
                wire.at("direction").get<double>(), zeros.at(servos_.size())};
    if (number < 1 || number > 253 || std::abs(servo.direction) != 1 ||
        std::ranges::any_of(servos_, [&](const Servo& other) { return other.number == servo.number; }))
      throw std::runtime_error("wrong or repeated servo number or direction");
    // The control board cuts a count to 0 to 1000 without a word, so no limit may lie beyond.
    for (const auto& limit : joint.at("limits")) {
      const double count = servo.zero_count + servo.direction * (limit.get<double>() + servo.zero) / kCount;
      if (count < 0 || count > 1000) throw std::runtime_error("a joint limit lies outside the servo's range");
    }
    servos_.push_back(servo);
  }
}

Time RospiderBoard::deadline() const { return asked_ ? asked_->until : std::numeric_limits<double>::infinity(); }

bool RospiderBoard::open(std::string& why_not) {
  close();
  const auto failed = [&](const char* step) {
    why_not = port_ + ": " + step + ": " + std::strerror(errno);
    close();
    return false;
  };
  fd_ = ::open(port_.c_str(), O_RDWR | O_NOCTTY | O_NONBLOCK | O_CLOEXEC);
  if (fd_ < 0) return failed("open");
  // Both control lines off in one call: RTS on with DTR off is the board's reset.
  int lines = 0;
  if (ioctl(fd_, TIOCMGET, &lines) == 0) {
    lines = static_cast<int>(static_cast<unsigned>(lines) &
                             ~static_cast<unsigned>(TIOCM_DTR | TIOCM_RTS));  // NOLINT(bugprone-signed-bitwise)
    if (ioctl(fd_, TIOCMSET, &lines) != 0) return failed("control lines");
  } else if (errno != EINVAL && errno != ENOTTY) {  // a pseudo terminal has no such lines
    return failed("control lines");
  }
  if (ioctl(fd_, TIOCEXCL) != 0) return failed("exclusive use");
  termios settings{};
  if (tcgetattr(fd_, &settings) != 0) return failed("settings");
  cfmakeraw(&settings);
  settings.c_cflag &= ~static_cast<tcflag_t>(HUPCL | CSTOPB | CRTSCTS | PARENB);  // closing leaves the lines alone
  settings.c_cflag |= CLOCAL | CREAD;
  settings.c_cc[VMIN] = 1;  // so that a read of nothing means that the port has gone
  settings.c_cc[VTIME] = 0;
  if (cfsetspeed(&settings, B1000000) != 0 || tcsetattr(fd_, TCSANOW, &settings) != 0) return failed("settings");
  tcflush(fd_, TCIFLUSH);
  reader_.clear();
  shown_ = {};
  imu_seen_ = -1e9;
  return true;
}

void RospiderBoard::close() {
  if (fd_ >= 0) ::close(fd_);
  fd_ = -1;
  asked_.reset();
  wanted_.clear();
  held_back_.reset();
  dropped_ = 0;
  unproven_ = 0;
  wire_free_ = 0;
  stop_down_ = false;
  forget(~JointSet{});
}

bool RospiderBoard::on_data(EventSink& out) {
  if (fd_ < 0) return false;
  std::array<std::uint8_t, 4096> buffer;  // NOLINT(cppcoreguidelines-pro-type-member-init): filled by read
  for (int i = 0; i < 16; ++i) {
    const ssize_t count = ::read(fd_, buffer.data(), buffer.size());
    if (count > 0) {
      const int bad = reader_.feed(std::span(buffer).first(static_cast<std::size_t>(count)),
                                   [&](std::uint8_t function, std::span<const std::uint8_t> payload) {
                                     out.heard(clock_.now());
                                     on_packet(function, payload, out);
                                   });
      for (int k = 0; k < bad; ++k) out.fault(Fault::bad_checksum);
      if (static_cast<std::size_t>(count) == buffer.size()) continue;
      break;
    }
    if (count < 0 && errno == EINTR) continue;
    if (count == 0 || (errno != EAGAIN && errno != EWOULDBLOCK)) {  // the cable was pulled
      close();
      return false;
    }
    break;
  }
  if (asked_ && clock_.now() >= asked_->until) give_up(out);
  return true;
}

void RospiderBoard::give_up(EventSink& out) {
  if (!asked_) return;
  const Wanted what = asked_->what;
  asked_.reset();
  // The answer was lost on its way, or the board is behind. Either way the time it had is over.
  out.reading({what.joint, what.what, std::nullopt, clock_.now(), true});
  if (held_back_) {
    move(*held_back_);
    held_back_.reset();
  }
  ask_next();
}

void RospiderBoard::send(std::uint8_t function, const Bytes& payload) {
  const Bytes bytes = packet(function, payload);
  if (bytes.empty() || fd_ < 0) return;
  // The computer's side of the line is ten times faster than the servo wire. If it does not take a packet, the board
  // has stopped reading; the next round corrects a lost one.
  [[maybe_unused]] const ssize_t written = ::write(fd_, bytes.data(), bytes.size());
}

// The limiter counts these targets as sent, so the next set may be one step farther from what the servos know.
void RospiderBoard::drop_held_back() {
  if (held_back_) ++dropped_;
  held_back_.reset();
}

void RospiderBoard::move(const SafeTargets& targets) {
  if (targets.targets().empty()) return;
  // A servo that was forgotten may be somewhere else, so it gets the longest time that is safe, and does not jerk.
  // After sets that never left, the way is several steps long and gets the time of as many rounds.
  const int round = std::clamp(static_cast<int>(std::lround((1 + dropped_) * round_ * 1000)), 1, kLongestMove);
  dropped_ = 0;
  Bytes usual = {kMove, static_cast<std::uint8_t>(round), 0, 0};
  Bytes gentle = {kMove, static_cast<std::uint8_t>(kLongestMove), 0, 0};
  for (const SafeTargets::Target& target : targets.targets()) {
    Servo& servo = servos_[target.joint];
    const double exact = servo.zero_count + servo.direction * (target.angle + servo.zero) / kCount;
    const int count = std::clamp(static_cast<int>(std::lround(exact)), 0, 1000);
    Bytes& payload = servo.count < 0 ? gentle : usual;
    // A target that stays is sent twice, in case the first packet was damaged, and then no more.
    if (count != servo.count) servo.repeats = 2;
    servo.count = count;
    if (servo.repeats == 0) continue;
    --servo.repeats;
    payload.insert(payload.end(),
                   {servo.number, static_cast<std::uint8_t>(count % 256), static_cast<std::uint8_t>(count / 256)});
    ++payload[3];
  }
  for (const Bytes& payload : {usual, gentle}) {
    if (payload[3] == 0) continue;
    send(kServoBus, payload);
    wire_free_ = std::max(wire_free_, clock_.now()) + kMoveSeconds * payload[3];
    moved_ = true;
  }
}

void RospiderBoard::begin_round(const SafeTargets& targets, const ReadOrder& wanted) {
  if (fd_ < 0) return;
  round_ends_ = clock_.now() + round_;
  moved_ = wire_free_ > clock_.now();
  wanted_.assign(wanted.begin(), wanted.end());
  if (asked_ && !targets.targets().empty()) {
    drop_held_back();  // nobody needs yesterday's target
    held_back_ = targets;
    moved_ = true;
  } else {
    move(targets);
  }
  ask_next();
}

void RospiderBoard::brake(const SafeTargets& targets) {
  if (fd_ < 0) return;
  drop_held_back();
  if (asked_ && unproven_ >= kBrakes) {
    held_back_ = targets;
    return;
  }
  if (asked_) ++unproven_;
  move(targets);
  if (asked_) asked_->until = std::max(asked_->until, wire_free_ + kSilentSeconds + kAnswerLate);
}

void RospiderBoard::ask_next() {
  if (asked_ || wanted_.empty()) return;
  const Time start = std::max(clock_.now(), wire_free_);
  // With moves a silent servo must still fit in, or it would hold back the next ones.
  if (start + (moved_ ? kSilentSeconds : kReadSeconds) > round_ends_) return;
  const Wanted next = wanted_.front();
  wanted_.pop_front();
  const std::uint8_t command = kReads.at(static_cast<std::size_t>(next.what));
  send(kServoBus, {command, servos_[next.joint].number});
  asked_ = {next, command, start + kSilentSeconds + kAnswerLate};
  wire_free_ = start;
}

void RospiderBoard::let_go(const JointSet& joints, const LimpPermit& /*permit*/) {
  drop_held_back();
  forget(joints);
  for (JointIndex j = 0; j < servos_.size(); ++j) {
    if (!joints[j]) continue;
    send(kServoBus, {kRelease, servos_[j].number});
    wire_free_ = std::max(wire_free_, clock_.now()) + kReleaseSeconds;
  }
  if (asked_) asked_->until = std::max(asked_->until, wire_free_ + kSilentSeconds + kAnswerLate);
}

void RospiderBoard::forget(const JointSet& joints) {
  if (held_back_) held_back_->leave_out(joints);  // a target from before would make a limp servo hold again
  for (JointIndex j = 0; j < servos_.size(); ++j)
    if (joints[j]) servos_[j].count = -1;
}

void RospiderBoard::sound(Sound sound) {
  const auto pitch = static_cast<unsigned>(std::lround(std::clamp(sound.pitch, kLeastSound.pitch, kMostSound.pitch)));
  const auto on =
      static_cast<unsigned>(std::lround(std::clamp(sound.seconds, kLeastSound.seconds, kMostSound.seconds) * 1000));
  Bytes payload;
  for (const unsigned value : {pitch, on, 1000 - on, 1U}) {  // the pause after it must not be 0, or it never ends
    payload.push_back(static_cast<std::uint8_t>(value & 0xFFU));
    payload.push_back(static_cast<std::uint8_t>(value >> 8U));
  }
  send(kBuzzer, payload);
}

void RospiderBoard::show(std::string_view line1, std::string_view line2) {
  const std::array lines = {line1.substr(0, 18), line2.substr(0, 18)};  // as many as fit in the width
  for (std::size_t i = 0; i < 2; ++i) {
    auto& [text, sent] = shown_.at(i);
    if (sent > 0 && text == lines.at(i) && clock_.now() - sent < kShowAgain) continue;
    text = lines.at(i);
    sent = clock_.now();
    Bytes payload = {static_cast<std::uint8_t>(i + 1), static_cast<std::uint8_t>(lines.at(i).size())};
    payload.insert(payload.end(), lines.at(i).begin(), lines.at(i).end());
    send(kDisplay, payload);
  }
}

void RospiderBoard::on_packet(std::uint8_t function, std::span<const std::uint8_t> payload, EventSink& out) {
  switch (function) {
    case kSystem:
      if (payload[0] == 0x04) on_battery(word(payload, 1), out);
      break;
    case kServoBus:
      on_answer(payload, out);
      break;
    case kButtons:
      // K2 means nothing here: held for 1.5 s, it makes the board move the legs by itself (seen on 2026-12-30).
      if (payload[0] == 1) on_stop_button(payload[1], out);
      break;
    case kImu: {
      std::array<float, 6> raw;  // NOLINT(cppcoreguidelines-pro-type-member-init): filled by memcpy
      std::memcpy(raw.data(), payload.data(), sizeof raw);  // little endian on both sides
      if (!std::ranges::all_of(raw, [](float value) { return std::isfinite(value); })) break;
      ImuSample sample{clock_.now(), {}, {}};
      for (std::size_t i = 0; i < 3; ++i) {
        const auto [axis, sign] = imu_axes_.at(i);
        sample.acceleration.at(i) = sign * kGravity * static_cast<double>(raw.at(axis));
        sample.turn.at(i) = sign * kDegree * static_cast<double>(raw.at(3 + axis));
      }
      imu_seen_ = sample.taken;
      out.imu(sample);
      break;
    }
    case kGamepad: {
      Gamepad pad{clock_.now(), {}, {}};
      for (std::size_t i = 3; i < 7; ++i)
        pad.axes.push_back(std::clamp(static_cast<double>(static_cast<std::int8_t>(payload[i])) / 127, -1.0, 1.0));
      // The direction pad as two more axes: 15 up, 11 down, 9 left, 13 right, corners between them.
      const int hat = payload[2];
      pad.axes.push_back(hat == 8 || hat == 9 || hat == 10 ? -1 : hat >= 12 && hat <= 14 ? 1 : 0);
      pad.axes.push_back(hat == 8 || hat == 14 || hat == 15 ? 1 : hat >= 10 && hat <= 12 ? -1 : 0);
      for (unsigned bit = 0; bit < 16; ++bit)
        pad.buttons.push_back((static_cast<unsigned>(word(payload, 0)) >> bit & 1U) != 0);
      out.gamepad(pad);
      break;
    }
    default:
      break;
  }
}

// One press makes several reports: pressed, perhaps held, released, and directly after that a click. The first that
// arrives stops the robot, whichever it is, because any of them may be lost.
void RospiderBoard::on_stop_button(std::uint8_t event, EventSink& out) {
  constexpr double kTogether = 0.1;
  const Time now = clock_.now();
  if (event == 0x01 || (!stop_down_ && now - stop_told_ > kTogether)) out.stop_button(now);
  stop_down_ = event == 0x01 || event == 0x02 || event == 0x04;  // the rest tell of a release or a click
  stop_told_ = now;
}

void RospiderBoard::on_battery(int millivolts, EventSink& out) {
  const Time now = clock_.now();
  const double volts = millivolts / 1000.0;
  if (volts > kMostVolts) return;
  if (volts >= kSupplyVolts) {
    out.supply(Supply::on);
    out.battery(volts, now);
  } else if (now - imu_seen_ > 0.5) {
    out.supply(Supply::off);  // low voltage and no motion data: the board runs from USB alone
  }
}

void RospiderBoard::on_answer(std::span<const std::uint8_t> payload, EventSink& out) {
  if (!asked_ || payload[0] != servos_[asked_->what.joint].number || payload[1] != asked_->command) return;
  const Wanted what = asked_->what;
  asked_.reset();
  unproven_ = 0;
  wire_free_ = clock_.now();

  std::optional<double> value;
  double high = 0;
  const bool two = what.what == What::position || what.what == What::voltage;
  if (payload[2] == 0 && payload.size() == (what.what == What::limits ? 7U : two ? 5U : 4U)) {
    const Servo& servo = servos_[what.joint];
    const int raw = two ? word(payload, 3) : payload[3];
    // The board may pass on an answer with bytes missing, so what cannot be is no answer.
    switch (what.what) {
      case What::position: {
        const int count = static_cast<std::int16_t>(raw);
        if (count >= -500 && count <= 1500) value = servo.direction * (count - servo.zero_count) * kCount;
        break;
      }
      case What::voltage:
        if (raw >= 2000 && raw <= 1000 * kMostVolts) value = raw / 1000.0;
        break;
      case What::temperature:
        if (raw >= 1 && raw <= 150) value = raw;
        break;
      case What::holding:
        if (raw <= 1) value = raw;
        break;
      case What::offset:
        value = static_cast<std::int8_t>(raw);
        break;
      case What::switch_off:
        if (raw >= 50 && raw <= 120) value = raw;
        break;
      case What::limits:
        if (const int most = word(payload, 5), least = word(payload, 3); least < most && most <= 1000) {
          value = servo.direction * ((servo.direction > 0 ? least : most) - servo.zero_count) * kCount;
          high = servo.direction * ((servo.direction > 0 ? most : least) - servo.zero_count) * kCount;
        }
        break;
    }
  }
  out.reading({what.joint, what.what, value, clock_.now(), false, high});
  if (held_back_) {
    move(*held_back_);
    held_back_.reset();
  }
  ask_next();
}

}  // namespace rospider::guard
