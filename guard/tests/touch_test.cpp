// A wish may name one joint of the leg that moves alone in `touch`: it goes slowly past its limits, until its own metal
// ends it (10.5). Here the walking program is made of a few lines; the real one is tried in tests/motion and
// tests/system.
#include <doctest.h>

#include <algorithm>
#include <cmath>
#include <map>
#include <numbers>

#include "errors.hpp"
#include "world.hpp"

using namespace hexodus;
using namespace hexodus::guard;

namespace {

constexpr double kDegree = std::numbers::pi / 180;
constexpr double kMetal = 1.25;  // where leg_c really ends. Drawn: 1.3, and as far to the other side

json file_with_ends() {
  json file = test_robot();
  file["leg"] = {{{"joints", {"leg_a", "leg_b", "leg_c"}},
                  {"hip_at", {0.0, 0.0, 0.0}},
                  {"lengths", {0.05, 0.08, 0.13}},
                  {"zero", {0.0, 0.0, 0.0}}}};
  file["joint"][0]["ends"] = {{"low", -1.3}};
  file["joint"][2]["ends"] = {{"low", -1.3}, {"high", 1.3}};
  return file;
}

json leg(double a, double b, double c) { return {{"leg_a", a}, {"leg_b", b}, {"leg_c", c}}; }

struct Touching : Walking {
  Touching() : Walking(file_with_ends()) {
    board.touch[2] = {-1.64, 1.64};
    board.servos[2].most = kMetal;
    board.readings_in_round = 24;
    motion_makes = [this](const json& round) { return lead(round); };
  }

  // As motion/legged.py: the joint at most 6 degrees ahead of its last reading, and back to that in every ending.
  json lead(const json& round) const {
    if (round["plans"] != true) return nullptr;
    const json& wish = round["wish"];
    Angles now(4);
    for (std::size_t j = 0; j < 4; ++j) now[j] = round["commanded"][j];
    const double read = round["measured"][2];
    const auto next = [&](const Angles& from) {
      Angles to = from;
      for (const JointIndex j : robot.legs[0].joints) {
        const double goal = wish.contains("leg")       ? wish["leg"][robot.joints[j].name].get<double>()
                            : round.contains("end_by") ? from[j]
                                                       : std::clamp(from[j], -1.0, 1.0);
        to[j] += std::clamp(goal - from[j], -0.1, std::max(std::min(0.1, 1.0 - from[j]), 0.0084));
      }
      if (to[2] > from[2]) to[2] = std::max(from[2], std::min(to[2], read + 6 * kDegree));
      return to;
    };
    const Angles first = next(now);
    const Angles second = next(first);
    Angles rest = second;
    rest[2] = std::min({first[2], second[2], std::max(read, 1.0)});
    return {{"t", "plan"},
            {"for", round["round"].get<std::int64_t>() + 1},
            {"lease", round["lease"]},
            {"q1", first},
            {"q2", second},
            {"velocity_estimate", {0.0, 0.0, 0.0}},
            {"done", false},
            {"ending", {{{"s", 0.1}, {"q", rest}}, {{"s", 0.2}, {"q", rest}}}}};
  }

  json touch(double c) { return {{"t", "wish"}, {"leg", leg(0, 0, c)}, {"touch", "leg_c"}}; }
  void touch_for(double seconds, double c = 1.6) {
    for (const Time end = clock.time + seconds; clock.time < end; run(0.05)) {
      const json answer = page.ask(touch(c));
      REQUIRE_MESSAGE(answer["ok"] == true, answer.dump());
    }
  }
  void press() {  // until the target is as far past the metal as it may be
    touch_for(3);
    REQUIRE(board.servos[2].angle == doctest::Approx(kMetal));
    REQUIRE(board.servos[2].goal == doctest::Approx(kMetal + 6 * kDegree).epsilon(0.002));
    REQUIRE(status() == "moving");
  }
  void rests_where_it_is() {
    CHECK(std::abs(board.servos[2].goal - board.servos[2].angle) < kDegree);
    const double held = board.servos[2].goal;
    run(1);
    CHECK(board.servos[2].goal == held);
  }
};

}  // namespace

TEST_CASE("each rule for a joint that may pass its limits") {
  Robot tiny = make_robot(file_with_ends(), test_settings());
  Player player(tiny);
  Angles now = {0, 0, 1.1, 0};
  player.set_target(2, now[2]);
  player.let_touch(Touch{2, {-1.64, 1.64}});
  std::optional<double> read = 1.09;
  std::string_view check;
  const auto plan_to = [&](double first, double second, double rest) {
    Plan plan{101, "abc", now, now, {{0.1, now}, {0.4, now}}, {}, false, false};
    plan.first[2] = first;
    plan.second[2] = second;
    for (WayPoint& point : plan.ending) point.angles[2] = rest;
    return plan;
  };
  Plan plan = plan_to(1.108, 1.116, 1.1);
  SUBCASE("slowly outward is good") {}
  SUBCASE("not when no wish names it") { player.let_touch({}), check = plan_check::limits; }
  SUBCASE("then it may come back") { player.let_touch({}), plan = plan_to(1.05, 0.9, 0.8); }
  SUBCASE("faster than 10 degrees a second") { plan = plan_to(1.108, 1.118, 1.1), check = plan_check::speed; }
  SUBCASE("inward it may be as fast as ever") { plan = plan_to(0.95, 0.8, 0.5); }
  SUBCASE("farther than its end and a tooth") {
    now[2] = 1.64, player.set_target(2, 1.64), read = 1.64;
    plan = plan_to(1.645, 1.65, 1.64), check = plan_check::limits;
  }
  SUBCASE("more than 8 degrees ahead of its reading") { read = 0.97, check = plan_check::too_far_ahead; }
  SUBCASE("nor may it stay there") { read = 0.9, plan = plan_to(1.1, 1.1, 1.0), check = plan_check::too_far_ahead; }
  SUBCASE("but it may come back from there") { read = 0.9, plan = plan_to(1.09, 1.08, 1.0); }
  SUBCASE("without a reading") { read.reset(), check = plan_check::too_far_ahead; }
  SUBCASE("an ending that goes farther out") { plan = plan_to(1.1, 1.1, 1.11), check = plan_check::too_far_ahead; }
  SUBCASE("another joint keeps its limits") {
    plan.second[1] = 0.19, plan.first[1] = 0.0;
    plan.ending = {{0.4, {0, 1.01, 1.1, 0}}, {0.8, {0, 1.01, 1.1, 0}}};
    check = plan_check::limits;
  }
  SUBCASE("a pair keeps its limit") {
    player.set_target(2, 0), player.let_touch({}), player.let_touch(Touch{0, {-1.64, 1.64}});
    player.set_target(0, 1.0), player.set_target(1, -0.6), read = 1.0;
    plan = {101,   "abc", {1.0, -0.6, 0, 0}, {1.005, -0.6, 0, 0}, {{0.1, {1, -0.6, 0, 0}}, {0.4, {1, -0.6, 0, 0}}}, {},
            false, false};
    check = plan_check::pair_limit;
  }
  const auto fault = player.accept(plan, 100, std::nullopt, read);
  CHECK((fault ? fault->check : "") == check);
}

// The plan was checked before; this is what holds when that check is wrong.
TEST_CASE("the last check before the wire cuts a target past a limit, unless a wish names just this joint") {
  const Robot robot = make_robot(file_with_ends(), test_settings());
  REQUIRE(robot.joints[2].touch);
  const auto sent = [&](double from, double to, const std::optional<Touch>& touch) {
    Health health(robot);
    Limiter limiter(robot);
    JointSet changed;
    JointSet one;
    one.set(2);
    limiter.resume(2, from);
    const SafeTargets safe = limiter.check({1, {0, 0, to, 0}, one}, health, 1, changed, touch);
    REQUIRE(safe.targets().size() == 1);
    CHECK(changed[2] == (safe.targets()[0].angle != to));  // it says so, and the robot stops
    return safe.targets()[0].angle;
  };
  CHECK(sent(0.99, 1.02, {}) == 1.0);
  CHECK(sent(-0.99, -1.02, {}) == -1.0);
  CHECK(sent(0.99, 1.02, Touch{0, {-1.64, 1.64}}) == 1.0);  // another joint is named
  CHECK(sent(0.99, 1.02, Touch{2, {-1.64, 1.64}}) == 1.02);
  CHECK(sent(1.63, 1.66, Touch{2, {-1.64, 1.64}}) == 1.64);
}

TEST_CASE("what a wish may name in `touch`, and how far") {
  Touching world;
  const auto ask = [&](const json& angles, const std::string& joint) {
    return world.page.ask({{"t", "wish"}, {"leg", angles}, {"touch", joint}});
  };
  CHECK(world.page.ask({{"t", "wish"}, {"leg", leg(0, 0, 1.1)}})["error"] == "outside_limits");
  json answer = ask(leg(0, 0, 1.7), "leg_c");
  CHECK(answer["error"] == "outside_limits");
  CHECK(answer["part"] == "leg_c");
  CHECK(answer["allowed"] == json{-1.64, 1.64});
  CHECK(ask(leg(1.1, 0, 0), "leg_a")["allowed"] == json{-1.64, 1.0});  // it has an end on one side only
  for (const char* joint : {"leg_b", "hand", "nothing"}) {             // no end, no leg, no joint
    answer = ask(leg(0, 0, 0), joint);
    CHECK(answer["error"] == "not_supported");
    CHECK(answer["part"] == "touch");
  }
  CHECK(world.page.ask({{"t", "wish"}, {"touch", "leg_c"}})["error"] == "not_supported");
  CHECK(ask(leg(0, 1.1, 1.1), "leg_c")["part"] == "leg_b");
  answer = ask(leg(-1.0, 0.8, 0), "leg_a");
  CHECK(answer["ok"] == true);
  CHECK(world.page.ask({{"t", "wish"}})["ok"] == true);
}

TEST_CASE("the servo's own scale is as far as a touch goes, and one that does not tell it is not touched") {
  Touching world;
  world.board.servos[2].high = 1.4;
  world.board.power = Supply::off;
  world.run(3);
  world.board.power = Supply::on;
  world.run(3);
  world.page.lease.clear();
  world.stand_up(world.page);
  CHECK(world.page.ask(world.touch(1.5))["allowed"] == json{-1.64, 1.4});
  world.board.servos[2].tells_limits = false;
  world.board.power = Supply::off;
  world.run(3);
  world.board.power = Supply::on;
  world.run(3);
  world.page.take();
  world.page.ask({{"t", "arm"}});
  REQUIRE(world.until([&] {  // it waits for them once
    world.page.tell({{"t", "keep"}});
    return world.status() == "ready";
  }));
  world.stand_up(world.page);
  CHECK(world.page.ask(world.touch(0.5))["error"] == "not_supported");
}

TEST_CASE("it goes to its metal slowly, presses no more than 6 degrees, and comes back with the next wish") {
  Touching world;
  world.press();
  CHECK(world.page.state()["wish"]["touch"] == "leg_c");
  CHECK(world.rounds_for_motion.back()["wish"]["touch"] == "leg_c");
  double before = 0;
  Time at = 0;
  for (const TestBoard::Move& move : world.board.moves) {
    if (move.joint != 2) continue;
    if (move.angle > 1.02) CHECK(move.angle - before <= 10 * kDegree * (move.time - at) + 1e-3);
    before = move.angle;
    at = move.time;
  }
  // The first is outside still: no other joint may pass its limits meanwhile.
  CHECK(world.page.ask({{"t", "wish"}, {"leg", leg(-1.1, 0, 0)}, {"touch", "leg_a"}})["error"] == "busy");
  world.wish_for(world.page, 1, {{"leg", leg(0, 0, 0)}});
  CHECK(world.status() == "moving");
  CHECK(world.board.servos[2].goal == doctest::Approx(0));
  CHECK(world.page.state()["counters"]["plans_missed"] == 0);
  CHECK(world.page.state()["counters"]["plans_refused"] == 0);
}

TEST_CASE("whatever ends a touch takes the pressure off, and the robot is not stuck there") {
  for (const std::string way : {"stop", "silence", "gone", "heat", "motion", "button"}) {
    CAPTURE(way);
    Touching world;
    world.press();
    const double out = world.board.servos[2].goal;
    if (way == "stop") world.page.tell({{"t", "stop"}});
    if (way == "button") world.board.press_stop();
    if (way == "gone") world.core->disconnected(world.page.number, world.clock.time);
    if (way == "motion") world.motion_makes = nullptr;
    if (way == "heat") world.board.servos[0].temperature = 82;
    TestClient eye = world.new_page("Phone");
    world.run(0.05);
    if (way == "heat" || way == "motion") {
      for (int i = 0; i < 200 && eye.state()["status"] == "moving"; ++i) {
        world.page.tell(world.touch(1.6));
        world.run(0.05);
      }
    }
    if (way == "heat") {  // at rest first; then it lies down
      CHECK(world.until([&] { return eye.state()["status"] == "lying_down"; }));
      CHECK(std::abs(world.board.servos[2].goal - world.board.servos[2].angle) < kDegree);
      CHECK(world.until([&] { return eye.state()["force"] == "limp"; }));
      CHECK(eye.state()["posture"] == "lying");
      continue;
    }
    world.run(way == "silence" ? 1.2 : 0.7);
    for (const TestBoard::Move& move : world.board.moves) CHECK(move.angle <= out + 1e-9);
    const bool stopped = way == "stop" || way == "button" || way == "motion";
    CHECK(eye.state()["status"] == (stopped ? "stopped" : "watching"));
    if (way == "motion") CHECK(eye.state()["last_stop"]["reason"] == "walking_silent");
    world.rests_where_it_is();
    CHECK(world.board.servos[2].goal > 1.2);
    if (stopped) {
      const std::int64_t id = eye.next_id;
      eye.ask({{"t", "clear_stop"}});
      REQUIRE(world.until([&] { return !eye.result(id).is_null(); }));
      eye.lease = eye.result(id)["lease"];
    }
    if (way == "silence") eye.take(true);  // a page that was silent for a moment is still in control
    world.motion_makes = [&world](const json& round) { return world.lead(round); };
    world.stand_up(eye);
    CHECK(world.board.servos[2].goal <= 1.0);
  }
}

TEST_CASE("who goes on pressing is stopped as at any other joint that is held") {
  Touching world;
  world.press();
  for (int i = 0; i < 200 && world.status() != "stopped"; ++i) {
    world.page.tell(world.touch(1.6));
    world.run(0.05);
  }
  CHECK(world.page.state()["last_stop"]["reason"] == "joint_blocked");
  CHECK(world.page.state()["last_stop"]["part"] == "leg_c");
  world.run(0.7);
  world.rests_where_it_is();
}

// A leg servo may give all its force 3 to 4 degrees past its metal already, so less than at other joints is enough.
TEST_CASE("nor may a joint that is touched be held a few degrees past its metal") {
  for (const double past : {3.5, 4.9}) {
    CAPTURE(past);
    Touching world;
    for (int i = 0; i < 400 && world.status() != "stopped"; ++i) {
      world.page.tell(world.touch(kMetal + past * kDegree));
      world.run(0.05);
    }
    REQUIRE(world.status() == "stopped");
    CHECK(world.page.state()["last_stop"]["reason"] == "joint_blocked");
    CHECK(world.page.state()["last_stop"]["part"] == "leg_c");
    world.run(0.7);
    world.rests_where_it_is();
  }
}

TEST_CASE("three touches of an end, one after the other, are no press") {
  Touching world;
  for (int i = 0; i < 3; ++i) {
    double longest = 0;  // the check turns back after about 0.4 s
    for (Time since = world.clock.time; longest < 0.45; world.run(0.05)) {
      world.page.tell(world.touch(1.6));
      if (world.board.servos[2].goal - world.board.servos[2].angle < 3 * kDegree) since = world.clock.time;
      longest = world.clock.time - since;
    }
    for (int j = 0; j < 10; ++j, world.run(0.05)) world.page.tell(world.touch(kMetal - 2 * kDegree));
    CHECK(world.status() == "moving");
  }
}

// Not before: a guard that finds a joint elsewhere than it was sent finishes nothing by itself (9.6).
TEST_CASE("after a restart of the guard during a touch, turning the motors on takes the pressure off") {
  Touching world;
  world.press();
  world.start();
  world.page = world.new_page();
  world.run(3);
  CHECK(world.page.state()["last_stop"]["reason"] == "restarted");
  const std::int64_t id = world.page.next_id;
  world.page.ask({{"t", "clear_stop"}});
  REQUIRE(world.until([&] { return !world.page.result(id).is_null(); }));
  world.page.lease = world.page.result(id)["lease"];
  world.page.arm();
  world.run(0.5);
  world.rests_where_it_is();
}
