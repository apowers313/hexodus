// What the robot says with its buzzer: which chime, when, and which of two (10.4).
#include <doctest.h>

#include <algorithm>

#include "world.hpp"

using namespace hexodus::guard;

namespace {

struct Folder {
  explicit Folder(const std::string& name)
      : path(std::filesystem::temp_directory_path() / ("rospider-chimes-" + name)) {
    std::filesystem::remove_all(path);
    std::filesystem::create_directories(path);
  }
  ~Folder() { std::filesystem::remove_all(path); }
  Folder(const Folder&) = delete;
  Folder& operator=(const Folder&) = delete;
  std::filesystem::path path;
};

std::vector<double> operator+(std::vector<double> first, const std::vector<double>& second) {
  first.insert(first.end(), second.begin(), second.end());
  return first;
}

void block(Walking& world) {
  world.board.servos[0].blocked = true;
  for (int i = 0; i < 100 && world.status() != "stopped"; ++i) world.walk(0.05);
  REQUIRE(world.page.state()["last_stop"]["reason"] == "joint_blocked");
}

json trial() { return {{"t", "try_chime"}, {"notes", {{0.0, 1000, 0.5}, {2.4, 2000, 0.5}}}}; }

}  // namespace

TEST_CASE("ready: once after a start of the computer, when guard, walking program and page are there") {
  const Folder folder("ready");
  World world(test_robot(), test_settings(), folder.path);
  world.start();
  world.run(5);
  CHECK(world.board.sounds.empty());
  world.start_motion();
  world.run(2);
  CHECK(world.board.sounds.empty());  // nobody could see it yet
  world.new_page();
  world.run(5);
  CHECK(world.board.pitches() == world.tones(Chime::ready));

  SUBCASE("another connection") {}
  SUBCASE("a restart of the guard") { world.start(); }
  world.run(1);
  if (!world.motion) world.start_motion();
  world.new_page();
  world.run(10);
  CHECK(world.board.pitches() == world.tones(Chime::ready));
}

TEST_CASE("ready waits for the end of a trial of the release") {
  World world;
  world.start();
  world.core->set_on_trial(true);
  world.start_motion();
  world.new_page();
  world.run(5);
  CHECK(world.board.sounds.empty());
  world.core->set_on_trial(false);
  world.run(5);
  CHECK(world.board.pitches() == world.tones(Chime::ready));
}

TEST_CASE("a robot that starts with a fault does not say ready") {
  json settings = test_settings();
  bool stopped = false;
  SUBCASE("a silent servo") {}
  SUBCASE("a mistake in the settings") { settings["refused"] = {{{"file", "x"}, {"reason", "y"}}}; }
  SUBCASE("a stop that somebody clears") { stopped = true; }
  World world(test_robot(), settings);
  if (!stopped && settings["refused"].empty()) world.board.servos[2].silent = true;
  world.start();
  world.start_motion();
  if (stopped) {
    world.run(0.05);
    world.board.press_stop();
  }
  TestClient page = world.new_page();
  world.run(10);
  CHECK(world.board.sounds.empty());
  if (stopped) {
    REQUIRE(page.state()["status"] == "stopped");
    page.tell({{"t", "clear_stop"}, {"seen", world.round()}});
    world.run(5);
    CHECK(page.state()["status"] != "stopped");
    CHECK(world.board.sounds.empty());
  }
}

TEST_CASE("something is wrong: once, for a stop by the robot itself, never for one by a person or a program") {
  Walking world;
  SUBCASE("a blocked joint") {
    block(world);
    world.run(5);
    CHECK(world.board.pitches() == world.tones(Chime::something_wrong));
  }
  SUBCASE("a silent servo") {
    world.board.servos[2].silent = true;
    REQUIRE(world.until([&] { return world.status() == "stopped"; }, 5));
    world.run(5);
    CHECK(world.board.pitches() == world.tones(Chime::something_wrong));
  }
  SUBCASE("the walking program is silent") {
    world.motion_makes = nullptr;
    for (int i = 0; i < 100 && world.status() != "stopped"; ++i) world.walk(0.05);
    REQUIRE(world.page.state()["last_stop"]["reason"] == "walking_silent");
    world.run(5);
    CHECK(world.board.pitches() == world.tones(Chime::something_wrong));
  }
  SUBCASE("a person") {
    world.walk(1);
    world.page.tell({{"t", "stop"}});
    world.run(5);
    CHECK(world.board.sounds.empty());
  }
  SUBCASE("a button of the robot") {
    world.walk(1);
    world.board.press_stop();
    world.run(5);
    CHECK(world.status() == "stopped");
    CHECK(world.board.sounds.empty());
  }
  SUBCASE("a program") {
    TestClient program = world.join(Door::ros);
    program.tell({{"t", "stop"}});
    world.run(5);
    CHECK(world.status() == "stopped");
    CHECK(world.board.sounds.empty());
  }
}

TEST_CASE("what is wrong is heard whole, also when a program at once moves the robot again") {
  json settings = test_settings();
  settings["chimes"]["something_wrong"] = {{0.0, 1000, 0.1}, {2.5, 1100, 0.1}};
  Walking world(test_robot(), settings);
  const auto makes = world.motion_makes;
  world.motion_makes = nullptr;
  for (int i = 0; i < 100 && world.status() != "stopped"; ++i) world.walk(0.05);
  world.motion_makes = makes;
  const auto id = world.page.next_id;
  world.page.ask({{"t", "clear_stop"}});
  REQUIRE(world.until([&] { return world.status() != "stopped"; }));  // it asks every servo first
  world.page.tell({{"t", "release"}, {"lease", world.page.result(id)["lease"]}});
  TestClient program = world.join(Door::ros);
  program.take();
  REQUIRE(program.ask({{"t", "lie_down"}})["ok"] == true);
  REQUIRE(world.until([&] { return world.status() == "lying_down"; }, 1));
  REQUIRE(world.board.pitches() == std::vector<double>{1000});
  world.run(5);
  CHECK(world.board.pitches() == std::vector<double>{1000, 1100});
}

TEST_CASE("tilted while it says that it goes to sleep: that ends, and what is wrong is heard whole") {
  Walking world;
  world.page.ask({{"t", "release"}});
  REQUIRE(world.until([&] { return !world.board.sounds.empty(); }, 20));
  REQUIRE(world.board.pitches()[0] == world.tones(Chime::sleep)[0]);
  world.board.sounds.clear();
  world.board.pull = {8, 0, 5};
  REQUIRE(world.until([&] { return world.status() == "stopped"; }, 3));
  world.run(5);
  const auto wrong = world.tones(Chime::something_wrong);
  const auto heard = world.board.pitches();
  REQUIRE(heard.size() >= wrong.size());
  CHECK(std::vector<double>(heard.end() - static_cast<std::ptrdiff_t>(wrong.size()), heard.end()) == wrong);
}

TEST_CASE("it has to lie down: heard again and again until it moves") {
  Walking world;
  world.page.tell({{"t", "stop"}});
  world.run(0.5);
  world.board.servos[1].temperature = 82;
  REQUIRE(world.until([&] { return world.page.state().contains("playing"); }, 20));
  CHECK(world.board.pitches() == world.tones(Chime::must_lie_down, 3));
  world.run(10);
  CHECK(world.board.pitches() == world.tones(Chime::must_lie_down, 3));
}

TEST_CASE("a stop ends what announces a movement") {
  Walking world;
  Chime chime = Chime::about_to_move;
  TestClient ros;
  SUBCASE("a program") {
    REQUIRE(world.page.ask({{"t", "lie_down"}})["ok"] == true);
    REQUIRE(world.until([&] { return world.status() == "watching"; }));
    ros = world.join(Door::ros);
    ros.take();
    ros.arm();
    REQUIRE(ros.ask({{"t", "stand"}})["ok"] == true);
  }
  SUBCASE("nobody in control") {
    chime = Chime::sleep;
    world.page.ask({{"t", "release"}});
    REQUIRE(world.until([&] { return !world.board.sounds.empty(); }, 20));
  }
  world.page.tell({{"t", "stop"}});
  world.run(5);
  REQUIRE_FALSE(world.board.sounds.empty());
  CHECK(world.board.sounds.size() < world.tones(chime).size());
}

TEST_CASE("battery low: when the warning begins, again after 5 minutes, and never into another chime") {
  World world;
  world.start();
  world.start_motion();
  TestClient page = world.new_page();
  world.run(3);
  world.board.sounds.clear();
  world.board.volts = 9.9;
  REQUIRE(world.until([&] { return !world.board.sounds.empty(); }));
  const Time begin = world.clock.time;
  CHECK(page.state()["warnings"].dump().find("battery_") != std::string::npos);
  const auto low = world.tones(Chime::battery_low);
  SUBCASE("a long time") {
    world.run(295);
    CHECK(world.board.pitches() == low);
    world.run(10);
    CHECK(world.board.pitches() == low + low);
    world.board.volts = 11.5;
    world.run(400);
    CHECK(world.board.pitches() == low + low);
  }
  SUBCASE("a warning that goes and comes") {
    world.board.volts = 11.5;
    world.run(30);
    world.board.volts = 9.9;
    world.run(30);
    REQUIRE(page.events("warning").size() >= 2);
    CHECK(world.board.pitches() == low);
  }
  SUBCASE("another chime lasts beyond the 5 minutes") {
    world.run(begin + 299 - world.clock.time);
    CHECK(world.join(Door::web).ask(trial())["ok"] == true);
    world.run(6);
    CHECK(world.board.pitches() == low + std::vector<double>{1000, 2000} + low);
  }
}

TEST_CASE("the owner's level of the battery warning is heard, and its next level not at once again") {
  json settings = test_settings();
  settings["owner"]["battery_warning"] = 50;
  World world(test_robot(), settings);
  world.board.volts = 10.5;
  world.start();
  world.start_motion();
  TestClient page = world.new_page();
  const auto warns = [&](const std::string& code) {
    return page.state()["warnings"].dump().find('"' + code + '"') != std::string::npos;
  };
  world.run(1);
  world.board.sounds.clear();
  REQUIRE(world.until([&] { return warns("battery_warning"); }, 1200));
  world.run(2);
  CHECK(world.board.pitches() == world.tones(Chime::battery_low));
  world.board.volts = 9.9;
  REQUIRE(world.until([&] { return warns("battery_low"); }));
  world.run(2);
  CHECK(world.board.pitches() == world.tones(Chime::battery_low));
}

TEST_CASE("battery low is not said between the chime of a movement and the movement") {
  json robot = test_robot();
  robot["power"]["pack"].erase("charge");  // only the voltage warns, judged over 10 s
  Walking world(robot);
  world.page.ask({{"t", "release"}});  // it lies down 12 s later; the battery is judged over 10 s
  world.run(0.6);
  world.board.volts = 9.9;
  REQUIRE(world.until([&] { return world.page.state().contains("playing"); }, 20));
  CHECK(world.board.pitches() == world.tones(Chime::sleep));
  REQUIRE(world.until([&] { return world.status() == "watching"; }, 20));
  world.run(2);
  CHECK(world.board.pitches() == world.tones(Chime::sleep) + world.tones(Chime::battery_low));
}

TEST_CASE("a chime keeps its time, one note after the other, and no round waits for it") {
  Walking world;
  Chime chime = Chime::sleep;
  SUBCASE("sleep") { world.page.ask({{"t", "release"}}); }
  SUBCASE("it has to lie down") {
    chime = Chime::must_lie_down;
    world.board.servos[1].temperature = 81;
  }
  SUBCASE("something is wrong") {
    chime = Chime::something_wrong;
    world.board.pull = {8, 0, 5};
  }
  REQUIRE(world.until([&] { return world.board.sounds.size() >= world.tones(chime).size(); }, 20));
  REQUIRE(world.board.pitches() == world.tones(chime));
  const auto& notes = world.board.sounds;
  const Tune& tune = world.robot.chimes.at(static_cast<std::size_t>(chime));
  for (std::size_t i = 1; i < notes.size(); ++i) {
    CHECK(notes[i].first - notes[i - 1].first >= notes[i - 1].second.seconds - 1e-9);  // the board plays one at a time
    CHECK(std::abs(notes[i].first - notes[0].first - tune[i].at) <= world.robot.round_seconds + 0.015);
  }
  world.run(1);
  CHECK(world.page.state()["counters"]["rounds_late"] == 0);
}

TEST_CASE("a chime that is turned off leaves its lead time") {
  json settings = test_settings();
  settings["chimes"]["must_lie_down"] = json::array();
  Walking world(test_robot(), settings);
  world.board.servos[1].temperature = 81;
  REQUIRE(world.until([&] { return world.status() == "lying_down"; }, 5));
  const Time begin = world.clock.time;
  REQUIRE(world.until([&] { return world.page.state().contains("playing"); }));
  CHECK(world.clock.time - begin == doctest::Approx(2).epsilon(0.05));
  CHECK(world.board.sounds.empty());
}

TEST_CASE("a chime that the buzzer cannot play is left out, and the guard runs and arms") {
  json settings = test_settings();
  auto& chime = settings["chimes"]["sleep"];
  SUBCASE("too low") { chime = {{0.0, 99, 0.1}}; }
  SUBCASE("too high") { chime = {{0.0, 5001, 0.1}}; }
  SUBCASE("too short") { chime = {{0.0, 1000, 0.02}}; }
  SUBCASE("a note that lasts too long") { chime = {{0.0, 1000, 1.0}}; }
  SUBCASE("too long altogether") { chime = {{0.0, 1000, 0.9}, {2.5, 1000, 0.6}}; }
  SUBCASE("two notes at once") { chime = {{0.0, 1000, 0.3}, {0.2, 1000, 0.3}}; }
  SUBCASE("before the begin") { chime = {{-0.1, 1000, 0.3}}; }
  SUBCASE("no list") { chime = "C7:0.2"; }
  SUBCASE("not there") { settings["chimes"].erase("sleep"); }
  SUBCASE("a list too long") {
    chime = json::array();
    for (int i = 0; i < 33; ++i) chime.push_back({i * 0.05, 1000, 0.03});
  }
  const Robot robot = make_robot(test_robot(), settings);
  CHECK(robot.chimes.at(static_cast<std::size_t>(Chime::sleep)).empty());
  CHECK_FALSE(robot.chimes.at(static_cast<std::size_t>(Chime::ready)).empty());
  CHECK_FALSE(robot.settings_refused);
  CHECK(robot.notes.size() == 1);
}

TEST_CASE("settings with a mistake keep the chimes") {
  json settings = test_settings();
  settings["owner"]["lie_down_after"] = 1;
  const Robot robot = make_robot(test_robot(), settings);
  CHECK(robot.settings_refused);
  CHECK(robot.chimes.at(0).size() == 4);
}

TEST_CASE("a chime on trial: for the web program only, and never against one of the robot") {
  Walking world;
  TestClient web = world.join(Door::web);
  SUBCASE("alone, and again before it has ended") {
    CHECK(web.ask(trial())["ok"] == true);
    world.run(0.3);
    CHECK(web.ask(trial())["ok"] == true);
    world.run(4);
    CHECK(world.board.pitches() == std::vector<double>{1000, 1000, 2000});
  }
  SUBCASE("others may not") {
    CHECK(world.page.ask(trial())["error"] == "not_allowed");
    CHECK(world.join(Door::web, "assistant", "Assistant").ask(trial())["error"] == "not_allowed");
    CHECK(world.join(Door::ros).ask(trial())["error"] == "not_allowed");
    world.run(1);
    CHECK(world.board.sounds.empty());
  }
  SUBCASE("a chime of the robot cuts it off") {
    CHECK(web.ask(trial())["ok"] == true);
    world.run(0.1);
    world.board.pull = {8, 0, 5};
    world.run(5);
    CHECK(world.board.pitches() == std::vector<double>{1000} + world.tones(Chime::something_wrong));
  }
  SUBCASE("and is not cut off, not even in its last note") {
    world.board.pull = {8, 0, 5};
    const auto all = world.tones(Chime::something_wrong);
    REQUIRE(world.until([&] { return world.board.sounds.size() == all.size(); }));
    CHECK(web.ask(trial())["error"] == "busy");
    world.run(0.3);
    CHECK(world.board.pitches() == all);
    CHECK(web.ask(trial())["ok"] == true);
  }
}

TEST_CASE("another chime counts at once: from the web program only, and one that plays is played to its end") {
  Walking world;
  TestClient web = world.join(Door::web);
  const auto set = [](json notes) {
    return json{{"t", "chime"}, {"name", "something_wrong"}, {"notes", std::move(notes)}};
  };
  const json other = {{0.0, 1000, 0.1}, {0.2, 2000, 0.1}};
  const std::vector<double> before = world.tones(Chime::something_wrong);
  SUBCASE("before it is heard") {
    CHECK(web.ask(set(other))["ok"] == true);
    block(world);
    world.run(3);
    CHECK(world.board.pitches() == std::vector<double>{1000, 2000});
  }
  SUBCASE("while the one before plays") {
    block(world);
    REQUIRE(world.until([&] { return !world.board.sounds.empty(); }));
    CHECK(web.ask(set(other))["ok"] == true);
    world.run(3);
    CHECK(world.board.pitches() == before);
  }
  SUBCASE("turned off") {
    CHECK(web.ask(set(json::array()))["ok"] == true);
    block(world);
    world.run(3);
    CHECK(world.board.sounds.empty());
  }
  SUBCASE("nobody else may") {
    CHECK(world.page.ask(set(other))["error"] == "not_allowed");
    CHECK(world.join(Door::web, "assistant", "Assistant").ask(set(other))["error"] == "not_allowed");
    CHECK(world.join(Door::ros).ask(set(other))["error"] == "not_allowed");
  }
}

TEST_CASE("without sounds none is tried") {
  json settings = test_settings();
  settings["owner"]["sounds"] = false;
  Walking world(test_robot(), settings);
  TestClient web = world.join(Door::web);
  CHECK(web.ask(trial())["error"] == "not_supported");
  CHECK(web.ask({{"t", "chime"}, {"name", "something_wrong"}, {"notes", {{0.0, 1000, 0.1}}}})["error"] ==
        "not_supported");
  block(world);
  world.run(3);
  CHECK(world.board.sounds.empty());
}
