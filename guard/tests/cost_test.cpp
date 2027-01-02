// What a round of the guard costs, on any computer: how often it asks for memory. Most of its work is reading and
// writing lines, and each name, list and number in them asks. Plain arithmetic does not show here. How long a round
// takes on the robot's computer is measured there, by tests/board/check.py.
#include <doctest.h>

#include "world.hpp"

using namespace hexodus;
using namespace hexodus::guard;

extern long asked_for_memory;  // memory.cpp

namespace {

struct Counted : Walking {
  void send(ClientNumber client, const std::string& text, Kind kind) override {
    const long before = asked_for_memory;
    World::send(client, text, kind);
    asked_for_memory = before;  // what the test does with a line costs the guard nothing
  }

  // Of one round in a walk, with a wish and a plan in each, and a page that gets every state.
  long round_costs() {
    constexpr int kRounds = 100;
    const ClientNumber walking = motion ? motion->number : 0;
    long all = 0;
    for (int i = 0; i < kRounds; ++i) {
      const json wish = {{"t", "wish"},         {"v", 1},          {"id", page.next_id++},
                         {"lease", page.lease}, {"seen", round()}, {"velocity", {0.1, 0.0, 0.0}}};
      json plan = make_plan(rounds_for_motion.back());
      plan["v"] = 1;
      const std::vector<std::pair<ClientNumber, std::string>> lines = {{page.number, wish.dump()},
                                                                       {walking, plan.dump()}};
      const std::size_t told = rounds_for_motion.size();
      const long before = asked_for_memory;
      core->lines(lines, clock.time);
      while (rounds_for_motion.size() == told) {
        clock.time += 0.005;
        board.pass(0.005, *core);
        if (clock.time >= core->next()) core->step(clock.time);
      }
      all += asked_for_memory - before;
    }
    return all / kRounds;
  }
};

}  // namespace

TEST_CASE("a round costs the same however long the robot walks, and not much more than today") {
  Counted world;
  world.walk(1);
  const long first = world.round_costs();
  for (int i = 0; i < 20; ++i) world.round_costs();
  const long last = world.round_costs();
  CHECK(world.status() == "moving");
  CHECK(world.page.state()["counters"]["plans_missed"] == 0);
  CAPTURE(first);
  CHECK(last <= first + first / 50);
  // Today 545. A fifth more is room for a few new fields. Who needs more looks first whether rounds still begin in time
  // on the robot's computer (tests/board/check.py, Q21), and then raises this.
  CHECK(last <= 650);
}
