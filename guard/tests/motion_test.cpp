// Plans (10.5, 11.4): checks, use, and what the walking program hears.
#include <doctest.h>

#include "core/way_down.hpp"
#include "errors.hpp"
#include "world.hpp"

using namespace hexodus;
using namespace hexodus::guard;

namespace {

Robot robot() { return make_robot(test_robot(), test_settings()); }

Plan plan_at(const Angles& where, RoundNumber round) {
  return {round, "abc", where, where, {{0.1, where}, {0.4, where}}, {}, false, false};
}

}  // namespace

TEST_CASE("each check of a plan names itself and the joint") {
  const Robot tiny = robot();
  Player player(tiny);
  const Angles zero(4, 0.0);
  Plan plan = plan_at(zero, 101);
  std::string_view check;
  std::optional<JointIndex> joint;
  std::optional<RoundNumber> end_by;
  SUBCASE("good") {}
  SUBCASE("a round late is good") { plan.round = 100; }
  SUBCASE("too late") { plan.round = 99, check = plan_check::wrong_round; }
  SUBCASE("too early") { plan.round = 102, check = plan_check::wrong_round; }
  SUBCASE("length") { plan.ending[1].angles.pop_back(), check = plan_check::wrong_length; }
  SUBCASE("limit in the ending") {
    plan.ending = {{0.4, {0, 0, 1.1, 0}}, {0.8, {0, 0, 1.1, 0}}};
    check = plan_check::limits;
    joint = 2;
  }
  SUBCASE("rounding at a limit is good") { plan.ending = {{0.4, {0, 0, 1.0001, 0}}, {0.8, {0, 0, 1.0, 0}}}; }
  SUBCASE("pair") {
    plan.ending = {{0.4, {0.9, -0.9, 0, 0}}, {0.8, {0.9, -0.9, 0, 0}}};
    check = plan_check::pair_limit;
    joint = 0;
  }
  SUBCASE("speed to the first target") { plan.first[1] = 0.202, check = plan_check::speed, joint = 1; }
  SUBCASE("largest step") { plan.first[1] = 0.2009, plan.second[1] = 0.2, plan.ending[0].angles[1] = 0.2; }
  SUBCASE("speed to the second") { plan.second[3] = -0.21, check = plan_check::speed, joint = 3; }
  SUBCASE("speed in the ending") { plan.ending[0].angles[0] = 0.5, check = plan_check::speed, joint = 0; }
  SUBCASE("times that do not grow") { plan.ending[1].seconds = 0.1, check = plan_check::not_at_rest; }
  SUBCASE("too long") { plan.ending[1].seconds = 0.85, check = plan_check::too_long; }
  SUBCASE("later than the end that was fixed") {
    plan.ending[1].angles[0] = 0.1;
    end_by = 109;  // 101 + 1 + 0.4 s = 110
    check = plan_check::too_long;
  }
  SUBCASE("just at the end that was fixed") { plan.ending[1].angles[0] = 0.1, end_by = 110; }
  SUBCASE("at rest already, however long its times are") { end_by = 101; }
  const auto fault = player.accept(plan, 100, end_by);
  CHECK(fault.has_value() == !check.empty());
  if (fault) {
    CHECK(fault->check == check);
    CHECK(fault->joint == joint);
    CHECK_FALSE(player.waiting().has_value());
  }
}

TEST_CASE("a late plan that the robot cannot follow any more is dropped, not refused") {
  const Robot tiny = robot();
  Player player(tiny);
  const Angles zero(4, 0.0);
  Plan plan = plan_at(zero, 100);  // the robot waited; to the second target it is now two steps
  plan.first[1] = 0.15, plan.second[1] = 0.3;
  plan.ending[0].angles[1] = plan.ending[1].angles[1] = 0.3;
  std::optional<RoundNumber> end_by;
  std::string_view check;
  SUBCASE("too far") {}
  SUBCASE("in time it is good") { plan.round = 101; }
  SUBCASE("near enough, but an end was fixed meanwhile") {
    plan.first[1] = 0.1, plan.second[1] = 0.2;
    end_by = 102;
  }
  SUBCASE("its own steps are too large: no lateness excuses that") {
    plan.first[1] = 0, plan.second[1] = 0.3, check = plan_check::speed;
  }
  SUBCASE("too large in the ending") {
    plan.ending[1].angles[1] = -1, plan.ending[1].seconds = 0.2, check = plan_check::speed;
  }
  const auto fault = player.accept(plan, 100, end_by);
  CHECK(fault.has_value() == !check.empty());
  if (fault) CHECK(fault->check == check);
  CHECK(player.waiting().has_value() == (plan.round == 101));
}

TEST_CASE("a plan is played first, second, ending, to its end and no further") {
  const Robot tiny = robot();
  Player player(tiny);
  Plan plan = plan_at(Angles(4, 0.0), 1);
  plan.first[0] = 0.1;
  plan.second[0] = 0.2;
  plan.ending = {{0.1, {0.3, 0, 0, 0}}, {0.2, {0.0, 0, 0, 0}}};
  CHECK_FALSE(player.accept(plan, 0, std::nullopt).has_value());
  std::vector<double> seen;
  for (RoundNumber round = 1; round <= 8; ++round) {
    player.next(round);
    seen.push_back(player.targets()[0]);
  }
  const std::vector<double> expected = {0.1, 0.2, 0.25, 0.3, 0.15, 0.0, 0.0, 0.0};
  for (std::size_t i = 0; i < seen.size(); ++i) CHECK(seen[i] == doctest::Approx(expected[i]));
  CHECK(player.finished());
}

TEST_CASE("an ending that begins from the first target is stretched where a joint would be too fast") {
  const Robot tiny = robot();
  Player player(tiny);
  Plan plan = plan_at(Angles(4, 0.0), 1);
  plan.second[0] = 0.2;
  plan.ending = {{0.05, {0.4, 0, 0, 0}}, {0.15, {0.4, 0, 0, 0}}};
  REQUIRE_FALSE(player.accept(plan, 0, std::nullopt).has_value());
  player.next(1);
  player.begin_ending();
  double before = 0;
  for (RoundNumber round = 2; !player.finished(); ++round) {
    player.next(round);
    CHECK(std::abs(player.targets()[0] - before) <= 0.2 + 1e-9);
    before = player.targets()[0];
  }
  CHECK(before == doctest::Approx(0.4));
}

TEST_CASE("a stored list is slowed where a joint is too fast, and starts from where the robot is") {
  const Robot tiny = robot();
  Player player(tiny);
  player.set_target(0, -1.0);
  player.play(player.list({{0.1, {{0, 1.0}}}, {0.1, {{1, 0.1}}}}));
  int rounds = 0;
  double before = -1;
  while (!player.finished()) {
    CHECK(player.next(++rounds) == Player::Used::list);
    CHECK(std::abs(player.targets()[0] - before) <= 0.2 + 1e-9);
    before = player.targets()[0];
  }
  CHECK(rounds == 12);
  CHECK(player.targets()[1] == doctest::Approx(0.1));
}

TEST_CASE("a stored list moves the limb at half its speed: people stand near, and a camera hangs on it") {
  const Robot tiny = robot();
  Player player(tiny);
  player.set_target(3, -1.0);
  player.play(player.list({{0.1, {{3, 1.0}}}}));
  int rounds = 0;
  while (!player.finished()) player.next(++rounds);
  CHECK(rounds == 20);  // 2 rad at 2 of its 4 rad/s
}

TEST_CASE("a refused plan is an event, counts as missing, and motion hears why") {
  Walking world;
  world.walk(1);
  world.motion_makes = [&, n = 0](const json& round) mutable -> json {
    json plan = world.make_plan(round);
    if (++n == 5 && !plan.is_null()) plan["q1"][1] = 0.9;
    return plan;
  };
  world.wish_for(world.page, 1, {{"velocity", {0.1, 0.0, 0.0}}});
  CHECK(world.status() == "moving");
  const auto events = world.page.events("plan_refused");
  REQUIRE(events.size() == 1);
  CHECK(events[0].at("check") == "speed");
  CHECK(events[0].at("part") == "leg_b");
  bool told = false;
  for (const json& round : world.rounds_for_motion)
    if (round.at("last_plan").at("used") == "refused") told = round.at("last_plan").at("joint") == "leg_b";
  CHECK(told);
  CHECK(world.page.state()["counters"]["plans_refused"] == 1);
}

TEST_CASE("a plan that was on its way when a Stop came is not refused") {
  for (int part = 0; part < 20; ++part) {  // of a step
    Walking world;
    world.walk(1 + 0.05 * part);
    json late;
    world.motion_makes = [&](const json& round) -> json {
      if (!late.is_null()) return world.make_plan(round);
      late = world.make_plan(round);
      return nullptr;
    };
    REQUIRE(world.until([&] { return !late.is_null(); }, 0.2));
    world.page.tell({{"t", "stop"}});
    if (late["for"] != world.round()) world.core->step(world.clock.time);  // the ending begins at once
    REQUIRE(late["for"] == world.round());
    if (world.motion) world.motion->tell(late);
    REQUIRE(world.until([&] { return world.status() == "stopped"; }, 2));
    CHECK(world.page.events("plan_refused").empty());
  }
}

TEST_CASE("a gait that says done while its targets change is not believed") {
  Walking world;
  world.walk(1);
  world.motion_makes = [&](const json& round) {
    json plan = world.make_plan(round);
    if (!plan.is_null()) plan["done"] = true;
    return plan;
  };
  world.wish_for(world.page, 2, {{"velocity", {0.1, 0.0, 0.0}}});
  CHECK(world.status() == "moving");
}

TEST_CASE("a plan that moves without a wish is not played") {
  Walking world;
  world.run(1);
  const auto moves = world.board.moves.size();
  world.motion_makes = [&](const json& round) {
    json plan = world.make_plan(round);
    if (!plan.is_null())
      for (auto* angles : {&plan["q1"], &plan["q2"], &plan["ending"][0]["q"], &plan["ending"][1]["q"]})
        (*angles)[0] = 0.05;
    return plan;
  };
  world.run(1);
  CHECK(world.status() == "ready");
  CHECK(world.board.moves.size() == moves);
}

TEST_CASE("plans are wanted from arming until the robot has settled, not while a list plays") {
  Walking world;
  bool while_standing_up = false;
  for (const json& round : world.rounds_for_motion)
    if (round.at("plans") == true && std::abs(round.at("commanded")[1].get<double>() - 0.7) > 0.01 &&
        std::abs(round.at("commanded")[1].get<double>()) > 0.01)
      while_standing_up = true;
  CHECK_FALSE(while_standing_up);
  world.run(0.1);
  CHECK(world.rounds_for_motion.back().at("plans") == true);
  world.walk(1);
  const std::string lease = world.page.lease;
  world.page.tell({{"t", "stop"}});
  const json settling = world.rounds_for_motion.back();
  CHECK(settling.at("plans") == true);
  CHECK(settling.at("lease") == lease);
  CHECK(settling.at("end_by").get<RoundNumber>() > settling.at("round").get<RoundNumber>());
  world.run(1);
  CHECK(world.rounds_for_motion.back().at("plans") == false);
  CHECK_FALSE(world.rounds_for_motion.back().contains("lease"));
}

TEST_CASE("while settling a plan may improve the ending but not lengthen it") {
  Walking world;
  world.walk(1);
  world.motion_makes = [&](const json& round) {
    json plan = world.make_plan(round);
    if (!plan.is_null() && round.contains("end_by")) {
      plan["ending"][0]["s"] = 0.3;
      plan["ending"][1]["s"] = 0.8;
      plan["ending"][1]["q"][0] = plan["ending"][1]["q"][0].get<double>() + 0.01;
    }
    return plan;
  };
  world.page.tell({{"t", "stop"}});
  const auto end_by = world.rounds_for_motion.back().at("end_by").get<RoundNumber>();
  REQUIRE(world.until([&] { return world.status() == "stopped"; }, 2));
  CHECK(world.round() <= end_by + 1);
  CHECK(world.page.events("plan_refused").back().at("check") == "too_long");
  for (const json& round : world.rounds_for_motion)  // no plan is asked for that could not be at rest in time
    if (round.at("plans") == true && round.contains("end_by"))
      CHECK(round.at("end_by").get<RoundNumber>() > round.at("round").get<RoundNumber>());
}

TEST_CASE("a pause of the computer: goes on where it was, does not jump") {
  Walking world;
  world.walk(1);
  const double before = world.board.servos[0].goal;
  world.clock.time += 0.4;  // nothing ran
  world.run(0.05);
  CHECK(std::abs(world.board.servos[0].goal - before) <= 0.2 + 1e-9);
  CHECK(world.page.state()["counters"]["rounds_late"] == 1);
}

TEST_CASE("the gripper's word is passed on") {
  Walking world;
  world.motion_makes = [&](const json& round) {
    json plan = world.make_plan(round);
    if (!plan.is_null()) plan["gripped"] = true;
    return plan;
  };
  world.wish_for(world.page, 0.5, json::object());
  CHECK(world.page.state()["gripped"] == true);
}

TEST_CASE("where a walk ends is passed on to motion, and how far it is to everybody") {
  Walking world;
  world.motion_makes = [&](const json& round) {
    json plan = world.make_plan(round);
    if (!plan.is_null() && round["wish"].contains("until"))
      plan["walked"] = {{"number", round["wish"]["until"]["number"]},
                        {"gone", 0.25},
                        {"reached", true},
                        {"done", true},
                        {"by", "lidar"}};
    return plan;
  };
  const json until = {{"number", 7}, {"unit", "meters"}, {"amount", 0.5}};
  world.wish_for(world.page, 0.5, {{"velocity", {0.1, 0.0, 0.0}}, {"until", until}});
  CHECK(world.rounds_for_motion.back()["wish"]["until"] == until);
  CHECK(world.page.state()["wish"]["until"] == until);
  CHECK(world.page.state()["walked"] ==
        json{{"number", 7}, {"gone", 0.25}, {"reached", true}, {"done", true}, {"by", "lidar"}});

  SUBCASE("a wish without an end is a walk without one") {
    world.walk(0.2);
    CHECK_FALSE(world.rounds_for_motion.back()["wish"].contains("until"));
    CHECK_FALSE(world.page.state()["wish"].contains("until"));
  }
  SUBCASE("the next walk of the same number does not begin with the result of this one") {
    world.motion_makes = [&](const json& round) { return world.make_plan(round); };
    world.walk(0.2);
    world.wish_for(world.page, 0.2, {{"velocity", {0.1, 0.0, 0.0}}, {"until", until}});
    CHECK_FALSE(world.page.state().contains("walked"));
  }
  SUBCASE("while it settles for somebody else there is no walk left") {
    world.page.tell({{"t", "release"}});
    world.run(0.1);
    CHECK_FALSE(world.rounds_for_motion.back()["wish"].contains("until"));
  }
}

TEST_CASE("the speed that the gait walks up to is passed on while the robot walks") {
  Walking world;
  world.motion_makes = [&](const json& round) {
    json plan = world.make_plan(round);
    if (!plan.is_null() && round["wish"]["velocity"][0] > 0) plan["walking"] = {{"velocity", {0.06, 0.0, 0.0}}};
    return plan;
  };
  world.wish_for(world.page, 0.5, {{"velocity", {0.1, 0.0, 0.0}}});
  CHECK(world.page.state()["wish"]["velocity"][0] == 0.1);
  CHECK(world.page.state()["walking"] == json{{"velocity", {0.06, 0.0, 0.0}}});
  world.wish_for(world.page, 0.5, {{"velocity", {0.0, 0.0, 0.0}}});
  CHECK_FALSE(world.page.state().contains("walking"));
}

json with_a_gait() {
  json file = test_robot();
  file["gait"].push_back({{"name", "wave"}, {"max_speed", {{"x", 0.04}, {"y", 0.02}, {"turn", 0.1}}}});
  return file;
}

TEST_CASE("a gait by name is passed on to motion, and a faster walk is slowed down to it") {
  Walking world(with_a_gait());
  const json fast = {0.2, 0.0, 0.0};
  const json answer = world.page.ask({{"t", "wish"}, {"velocity", fast}, {"gait", "wave"}});
  CHECK(answer["velocity"][0].get<double>() == doctest::Approx(0.04));
  world.wish_for(world.page, 0.2, {{"velocity", fast}, {"gait", "wave"}});
  CHECK(world.rounds_for_motion.back()["wish"]["gait"] == "wave");
  CHECK(world.page.state()["wish"]["gait"] == "wave");
  world.wish_for(world.page, 0.2, {{"velocity", fast}});
  CHECK_FALSE(world.rounds_for_motion.back()["wish"].contains("gait"));
  CHECK(world.page.state()["wish"]["velocity"] == fast);

  const json refused = world.page.ask({{"t", "wish"}, {"velocity", fast}, {"gait", "gallop"}});
  CHECK(refused["error"] == "not_supported");
  CHECK(refused["part"] == "gait");
}

TEST_CASE("an own walking program has no gaits by name") {
  json settings = test_settings();
  CHECK(make_robot(with_a_gait(), settings).gaits.size() == 1);
  settings["owner"]["motion"] = {{"program", "my-gait"}};
  CHECK(make_robot(with_a_gait(), settings).gaits.empty());
}

TEST_CASE("a line on motion.sock that is no plan gets a result, and the plan counts as malformed") {
  Walking world;
  world.run(0.02);
  const ClientNumber motion = world.motion.value_or(TestClient{}).number;
  world.line(motion, R"({"t":"plan","v":1})");
  CHECK(world.heard[motion].back().at("error") == "bad_message");
}

TEST_CASE("lying down: feet that a walk left elsewhere step home one at a time, before the body sinks") {
  json file;
  const std::string root = HEXODUS_ROOT;
  const Robot spider = load_robot(root + "/robots/rospider/robot.json", root + "/does-not-exist.json", file);
  const auto number = [&](const std::string& joint) { return spider.find(joint).value_or(kMaxJoints); };
  Angles home(spider.joints.size(), 0.0);
  for (const auto& [joint, angle] : spider.lie_down.front().joints) home[joint] = angle;
  const auto after = [](Angles angles, const Step& step) {
    for (const auto& [joint, angle] : step.joints) angles[joint] = angle;
    return angles;
  };
  Angles from = home;
  JointSet weak;
  std::vector<std::string> steps;  // in this order
  SUBCASE("all at home: the stored list alone") {}
  SUBCASE("near enough") { from[number("lf_hip")] += 0.05; }
  SUBCASE("the farthest first") {
    from[number("lf_hip")] += 0.2;
    from[number("rm_hip")] -= 0.3;
    from[number("rr_lower")] += 0.15;  // outward and up: the body leans, and is brought level
    steps = {"rm", "lf", "rr"};
  }
  SUBCASE("a leg with a motor that is off neither steps nor carries") {
    weak.set(number("lf_upper"));
    for (const char* leg : {"lf", "rf", "lr", "rr"}) from[number(std::string(leg) + "_hip")] += 0.2;
    from[number("lr_hip")] += 0.05;
    // Were the right front foot lifted too, nothing would carry the front: the robot would tip.
    steps = {"lr", "rr"};
  }
  const std::vector<Step> way = way_down(spider, from, weak);
  const std::size_t left = weak.any() ? 1 : 0;  // the stored first pose, for the feet that could not step
  REQUIRE(way.size() == spider.lie_down.size() + 3 * steps.size() + left);
  CHECK(way.front().seconds == spider.lie_down.front().seconds);
  Angles before = after(from, way.front());
  CHECK(before[number("limb_elbow")] == doctest::Approx(-1.833));
  double seconds = 0;
  for (std::size_t i = 0; i < 3 * steps.size(); ++i) {
    const Angles now = after(before, way[1 + i]);
    for (JointIndex j = 0; j < now.size(); ++j) {
      CAPTURE(spider.joints[j].name);
      CHECK(now[j] >= spider.joints[j].low);
      CHECK(now[j] <= spider.joints[j].high);
      if (!spider.joints[j].name.starts_with(steps[i / 3] + "_")) CHECK(now[j] == before[j]);
    }
    before = now;
    seconds += way[1 + i].seconds;
  }
  CHECK(seconds == doctest::Approx(0.4 * static_cast<double>(steps.size())));
  if (weak.none())
    for (JointIndex j = 0; j < home.size(); ++j) CHECK(std::abs(before[j] - home[j]) < 0.06);
}

TEST_CASE("lying down from halfway up: the body never rises, and the arm still folds before it sinks") {
  json file;
  const std::string root = HEXODUS_ROOT;
  const Robot spider = load_robot(root + "/robots/rospider/robot.json", root + "/does-not-exist.json", file);
  Player player(spider);
  for (const Step& step : spider.stand)
    for (const auto& [joint, angle] : step.joints) player.set_target(joint, angle);
  const Angles up = player.targets();
  const auto height = [&](const Angles& angles) {  // of the body over its lowest foot
    double most = 0;
    for (const Leg& leg : spider.legs) most = std::max(most, -foot(leg, angles)[2]);
    return most;
  };
  const JointIndex elbow = spider.find("limb_elbow").value_or(kMaxJoints);
  Path rise = player.list({spider.stand.begin(), spider.stand.begin() + 2});
  player.play(rise);
  while (!player.finished()) player.next(0);
  rise = player.list({spider.stand.begin() + 2, spider.stand.end()});  // the feet are on the floor
  for (RoundNumber at = 0; at <= 2 * rise.length() + 1; ++at) {
    CAPTURE(at);
    Angles from = rise.at(at / 2);
    from[elbow] = -1.0;
    if (at % 2 == 1) from[spider.legs[2].joints[1]] += 0.1;  // and one foot in the air
    for (JointIndex j = 0; j < from.size(); ++j) player.set_target(j, from[j]);
    const Path way = player.list(way_down(spider, from, {}));
    double before = height(from);
    bool sinks = false;
    for (RoundNumber i = 0; i <= way.length(); ++i) {
      const Angles now = way.at(i);
      CHECK(height(now) < before + 0.0005);
      sinks = sinks || height(now) < height(from) - 0.002;
      if (sinks) CHECK(now[elbow] == doctest::Approx(-1.833));
      before = std::min(before, height(now));
    }
    for (const auto& [joint, angle] : spider.lie_down.back().joints) CHECK(way.at(way.length())[joint] == angle);
  }
  CHECK(height(up) > 0.09);
}
