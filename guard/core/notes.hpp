// What a restarted guard must know (9.6, 10.3): kept in memory in /run/rospider/guard, gone after a restart of the
// computer.
#pragma once

#include <filesystem>
#include <optional>
#include <string>

#include "core/player.hpp"
#include "core/types.hpp"

namespace rospider::guard {

struct StopRecord {
  RoundNumber round = 0;
  Time now = 0;
  Party by;
  std::string reason;
  std::optional<JointIndex> part;
};
struct PersonsWill {
  bool no_lying = false;  // a person stopped a lie-down for heat: no other begins by itself (10.3, rule 4)
  JointSet off;           // motors that a person turned off, until somebody makes them hold again
};

class Notes {
 public:
  struct Found {
    bool any = false;                // a guard ran since the computer started
    std::optional<StopRecord> stop;  // latched
    PersonsWill will;                // kept beside a latched stop
    Time walked = -1;                // when the last ending was noted
    std::optional<Path> ending;      // how the feet come down from there
    RoundNumber round = 0;           // the last round, so that numbers never go back
  };

  // An empty folder keeps nothing, for tests of single parts.
  Notes(std::filesystem::path folder, std::string boot);
  ~Notes();
  Notes(const Notes&) = delete;
  Notes& operator=(const Notes&) = delete;

  Found read(std::size_t joints) const;
  // Null: cleared. False: it could not be kept.
  bool stop(const StopRecord* latched, const PersonsWill& will = {});
  void round(RoundNumber round, Time now, const std::optional<Path>& ending);  // once a round

 private:
  std::filesystem::path folder_;
  std::string boot_;
  int file_ = -1;
};

}  // namespace rospider::guard
