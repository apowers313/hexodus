// Lines from the sockets, read strictly (11.4). The rules are those of client/src/hexodus/wire/messages/guard.py; both
// readers are tested with contracts/examples.
#pragma once

#include <array>
#include <nlohmann/json.hpp>
#include <optional>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

#include "core/player.hpp"
#include "core/robot.hpp"
#include "core/types.hpp"

namespace hexodus::guard {

enum class Door : std::uint8_t { web, ros, service, watch, motion };
constexpr std::size_t kMaxLine = 4096;  // bytes, line end included

enum class Type : std::uint8_t {
  hello,
  take,
  release,
  keep,
  allow_assistant,
  end_permission,
  arm,
  wish,
  stand,
  lie_down,
  motors_off,
  clear_stop,
  stop,
  show,
  try_chime,
  chime,
  lie_down_after,
  lock,
  plan
};

// Where a walk ends by itself. The walking program watches that; the guard only passes it on.
struct Until {
  std::int64_t number = 0;
  std::string unit;
  double amount = 0;
  bool operator==(const Until&) const = default;
};

struct Command {
  Type type = Type::hello;
  std::optional<std::int64_t> id;
  std::optional<std::string> lease;
  RoundNumber seen = -1;
  bool from_other = false, state = true;
  std::optional<std::string> kind, name, code;
  std::optional<std::array<double, 3>> velocity;
  std::array<std::optional<double>, 3> pose;            // height, roll, pitch
  std::vector<std::pair<std::string, double>> targets;  // wish: joint and angle
  std::vector<std::pair<std::string, double>> leg;      // wish: the three joints of the one leg that moves alone
  std::optional<std::vector<std::string>> joints;       // motors_off
  double within = 0.1;
  std::optional<Until> until;
  std::optional<std::string> gait, touch;
  std::int64_t client = 0;
  std::string reason, text;
  std::optional<Party> by;
  std::optional<Plan> plan;
  Tune notes;          // try_chime, chime
  Chime chime{};       // chime
  double seconds = 0;  // lie_down_after
};

struct Parsed {
  std::optional<Command> command;
  std::string_view error;          // when there is no command
  std::string part;                // the field that is wrong, where one is to blame
  std::optional<std::int64_t> id;  // also when the rest is wrong
};

Parsed parse(Door door, std::string_view line);
bool is_name(std::string_view text);  // 1 to 40 printable characters

}  // namespace hexodus::guard
