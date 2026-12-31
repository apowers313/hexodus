// Driver of the ROSpider's control board (section 11.1): packets, servo numbers, counts, and the plan of the servo
// wire.
#pragma once

#include <array>
#include <deque>
#include <nlohmann/json.hpp>
#include <string>
#include <vector>

#include "drivers/driver.hpp"
#include "drivers/rospider_board/packets.hpp"

namespace rospider::guard {

class RospiderBoard final : public BoardDriver {
 public:
  // `robot`: robot.json. `zeros`: the zero point of each joint from the calibration. Throws std::runtime_error when the
  // file does not fit this board.
  RospiderBoard(const Clock& clock, std::string port, const nlohmann::json& robot, std::vector<double> zeros);
  ~RospiderBoard() override { close(); }

  int fd() const override { return fd_; }
  Time deadline() const override;
  bool open(std::string& why_not) override;
  void close() override;
  bool on_data(EventSink& out) override;
  void begin_round(const SafeTargets& targets, const ReadOrder& wanted) override;
  void brake(const SafeTargets& targets) override;
  void let_go(const JointSet& joints, const LimpPermit& permit) override;
  void forget(const JointSet& joints) override;
  void sound(Sound sound) override;
  void show(std::string_view line1, std::string_view line2) override;

 private:
  struct Servo {
    std::uint8_t number = 0;
    double zero_count = 0, direction = 1, zero = 0;
    int count = -1;  // sent last; -1: none
    int repeats = 0;
  };
  struct Asked {
    Wanted what;
    std::uint8_t command = 0;
    Time until = 0;
  };

  void send(std::uint8_t function, const board::Bytes& payload);
  void move(const SafeTargets& targets);
  void drop_held_back();
  void ask_next();
  void give_up(EventSink& out);
  void on_packet(std::uint8_t function, std::span<const std::uint8_t> payload, EventSink& out);
  void on_answer(std::span<const std::uint8_t> payload, EventSink& out);
  void on_stop_button(std::uint8_t event, EventSink& out);
  void on_battery(int millivolts, EventSink& out);

  const Clock& clock_;
  std::string port_;
  double round_;
  std::array<std::pair<std::size_t, double>, 3> imu_axes_;  // body axis: which of the sensor, and its sign
  std::vector<Servo> servos_;
  int fd_ = -1;
  board::Reader reader_;

  std::optional<Asked> asked_;            // the reading that is not answered yet
  std::deque<Wanted> wanted_;             // still to be read in this round
  std::optional<SafeTargets> held_back_;  // moves that wait until the board has caught up
  int dropped_ = 0;                       // sets since the last one sent that never left
  bool moved_ = false;                    // this round has moves, so a late reading would delay the next ones
  Time round_ends_ = 0;
  Time wire_free_ = 0;  // when the servo wire has carried what was sent
  int unproven_ = 0;    // sets of targets sent although a reading was not answered
  Time imu_seen_ = -1e9;
  bool stop_down_ = false;                             // K1, by its last report
  Time stop_told_ = -1e9;                              // when that came
  std::array<std::pair<std::string, Time>, 2> shown_;  // and when
};

}  // namespace rospider::guard
