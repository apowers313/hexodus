// Who drives (10.1). No clock inside: the time is handed in.
#pragma once

#include <array>
#include <optional>
#include <string>
#include <string_view>

#include "core/types.hpp"

namespace rospider::guard {

using ClientNumber = std::int64_t;

constexpr double kFreshSeconds = 0.5;  // the oldest round a command may have seen
constexpr double kWishSeconds = 0.45;  // how long a wish counts after its arrival
constexpr double kKeepSeconds = 3;     // without any message, while the robot stands still
constexpr double kIdleSeconds = 300;   // without a command
constexpr double kPermissionSeconds = 600;

// When each of the last rounds began. Commands say which round they have seen, so no common clock is needed.
class Rounds {
 public:
  void begin(Time now) { starts_.at(static_cast<std::size_t>(++number_) % starts_.size()) = now; }
  void set_first(RoundNumber number) { number_ = number; }
  RoundNumber number() const { return number_; }
  Time started() const { return starts_.at(static_cast<std::size_t>(number_) % starts_.size()); }
  // When that round began; empty when it lies ahead or too far back.
  std::optional<Time> start_of(RoundNumber seen) const;

 private:
  static constexpr RoundNumber kKept = 256;  // more than 0.5 s of rounds at any rate
  std::array<Time, kKept> starts_{};
  RoundNumber number_ = 0;
  friend class RoundsTest;
};

struct Holder {
  ClientNumber client = 0;
  Party who;
  std::string lease;
  Time since = 0;
  Time heard = 0;       // the last message that counts as a sign of life
  Time commanded = 0;   // the last command other than `keep`
  Time wish_until = 0;  // the wish, or the `keep` that stands in for one, counts until then
};
struct ControlEnd {
  Time now = 0;
  Party who;
  ClientNumber client = 0;
  std::string reason;
  std::optional<Party> by;
};
struct Permission {
  ClientNumber client = 0;
  Time until = 0;
};

class Authority {
 public:
  const Holder& give(ClientNumber client, const Party& who, Time now);
  // Ends the lease, if there is one, and says whose it was.
  bool end(std::string_view reason, const std::optional<Party>& by, Time now);
  void rename(ClientNumber client, const std::string& name);

  bool is(ClientNumber client, const std::string& lease) const {
    return holder && holder->client == client && holder->lease == lease;
  }
  void sign_of_life(Time now) {
    if (holder) holder->heard = now;
  }
  void command(Time now) {
    if (holder) holder->heard = holder->commanded = now;
  }
  // The wish of a sender that has seen the round which began at `seen`.
  void wish(Time now, Time seen);
  void forget_wish() {  // `keep` stood in for one while the robot stood up
    if (holder) holder->wish_until = 0;
  }
  // Why the lease is over now, or nothing. `moving`: the robot moves, so only a wish that counts keeps it.
  std::string_view over(Time now, bool moving) const;

  std::optional<Holder> holder;
  std::optional<ControlEnd> last_end;
  std::optional<Permission> permission;  // of the assistant
};

std::string random_hex(int digits);

}  // namespace rospider::guard
