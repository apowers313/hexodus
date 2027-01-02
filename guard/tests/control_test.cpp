// Who drives (10.1), and what a wish may hold (10.5, first row).
#include <doctest.h>

#include "world.hpp"

using namespace hexodus::guard;

TEST_CASE("one lease; others are told who has it; released, it is free") {
  World world;
  world.start();
  TestClient page = world.new_page();
  TestClient ros = world.join(Door::ros);
  world.run(2);
  page.take();
  CHECK(page.take() == page.lease);  // again: the same
  json refused = ros.ask({{"t", "take"}});
  CHECK(refused["error"] == "held_by_other");
  CHECK(refused["holder"]["kind"] == "page");
  CHECK(refused["holder"]["name"] == "Laptop");
  CHECK(refused["holder"]["client"] == page.number);
  CHECK(ros.ask({{"t", "take"}, {"from_other", true}})["error"] == "not_allowed");
  CHECK(ros.ask({{"t", "arm"}, {"lease", page.lease}})["error"] == "no_lease");
  CHECK(page.ask({{"t", "release"}})["ok"] == true);
  CHECK(page.ask({{"t", "arm"}})["error"] == "no_lease");
  CHECK(page.ask({{"t", "arm"}})["reason"] == "released");
  ros.take();
}

TEST_CASE("a page takes over: the robot settles first, the old lease is dead") {
  Walking world;
  TestClient other = world.new_page("Desktop");
  world.walk(1);
  const auto id = other.next_id;
  CHECK(other.ask({{"t", "take"}, {"from_other", true}}).is_null());
  world.run(0.05);
  CHECK(world.status() == "settling");
  CHECK(other.result(id).is_null());
  TestClient third = world.new_page("Phone");
  CHECK(third.ask({{"t", "take"}, {"from_other", true}})["error"] == "busy");
  json late = world.page.ask({{"t", "wish"}, {"velocity", {0.1, 0.0, 0.0}}});
  CHECK(late["error"] == "no_lease");
  CHECK(late["reason"] == "taken_over");
  CHECK(late["by"]["name"] == "Desktop");
  REQUIRE(world.until([&] { return !other.result(id).is_null(); }, 2));
  CHECK(other.result(id)["ok"] == true);
  CHECK(world.status() == "watching");
  CHECK(world.page.state()["holder"]["name"] == "Desktop");
}

TEST_CASE("a waiting take is over when its client leaves or somebody stops") {
  Walking world;
  TestClient other = world.new_page("Desktop");
  world.walk(1);
  const auto id = other.next_id;
  other.ask({{"t", "take"}, {"from_other", true}});
  SUBCASE("leaves") {
    world.core->disconnected(other.number, world.clock.time);
    world.run(1);
    CHECK_FALSE(world.page.state().contains("holder"));
  }
  SUBCASE("stop") {
    world.page.tell({{"t", "stop"}});
    CHECK(other.result(id)["error"] == "stopped");
  }
  world.run(1);
}

TEST_CASE("freshness: an old round, a round of the future and a wish stuck in the network do nothing") {
  Walking world;
  const RoundNumber now = world.round();
  CHECK(world.page.ask({{"t", "wish"}, {"seen", now - 11}})["error"] == "too_old");
  CHECK(world.page.ask({{"t", "wish"}, {"seen", now + 1}})["error"] == "too_old");
  CHECK(world.page.ask({{"t", "keep"}, {"seen", now - 60}})["error"] == "too_old");
  CHECK(world.page.ask({{"t", "wish"}, {"seen", now - 8}, {"velocity", {0.1, 0.0, 0.0}}})["ok"] == true);
  // Seen 0.4 s ago: valid for 0.1 s, not 0.45 s.
  const Time begin = world.clock.time;
  REQUIRE(world.until([&] { return world.status() == "settling"; }, 1));
  CHECK(world.clock.time - begin < 0.16);
}

TEST_CASE("the lease at rest: kept by keep, lost after 3 s of silence and after 5 minutes without a command") {
  Walking world;
  SUBCASE("silent") {
    world.run(2.9);
    CHECK(world.page.state().contains("holder"));
    world.run(0.3);
    CHECK_FALSE(world.page.state().contains("holder"));
    CHECK(world.page.state()["last_end"]["reason"] == "silent");
    CHECK(world.status() == "watching");
  }
  SUBCASE("idle") {
    const Time begin = world.clock.time;
    while (world.page.state().contains("holder") && world.clock.time < begin + 400) {
      world.page.tell({{"t", "keep"}});
      world.run(1, 0.01);
    }
    CHECK(world.clock.time - begin == doctest::Approx(300).epsilon(0.02));
    CHECK(world.page.state()["last_end"]["reason"] == "idle");
  }
}

TEST_CASE("a page that is not heard while it walks: the robot rests as early as ever, and control stays for 3 s") {
  Walking world;
  world.walk(1);
  const Time begin = world.clock.time;
  REQUIRE(world.until([&] { return world.status() == "settling"; }, 1));
  CHECK(world.clock.time - begin < 0.5);
  REQUIRE(world.until([&] { return world.status() == "watching"; }, 2));
  CHECK(world.page.state()["holder"]["client"] == world.page.number);
  SUBCASE("a wish from before moves nothing, a new press goes on") {
    CHECK(world.page.ask({{"t", "wish"}, {"seen", world.round() - 20}, {"velocity", {0.1, 0.0, 0.0}}})["error"] ==
          "too_old");
    CHECK(world.page.ask({{"t", "wish"}, {"velocity", {0.1, 0.0, 0.0}}})["error"] == "not_armed");
    world.page.arm();
    world.walk(0.5);
    CHECK(world.status() == "moving");
  }
  SUBCASE("it does not come back") {
    REQUIRE(world.until([&] { return !world.page.state().contains("holder"); }, 3));
    CHECK(world.clock.time - begin == doctest::Approx(3).epsilon(0.05));
    CHECK(world.page.state()["last_end"]["reason"] == "silent");
    CHECK(world.status() == "watching");
  }
}

TEST_CASE("a program that falls silent while the robot walks has lost control at once") {
  Walking world;
  CHECK(world.page.ask({{"t", "release"}})["ok"] == true);
  TestClient ros = world.join(Door::ros);
  world.run(0.1);
  ros.take();
  ros.arm();
  world.wish_for(ros, 1, {{"velocity", {0.1, 0.0, 0.0}}});
  REQUIRE(world.until([&] { return world.status() == "settling"; }, 1));
  CHECK_FALSE(world.page.state().contains("holder"));
}

TEST_CASE("keep does not renew a wish") {
  Walking world;
  world.walk(1);
  const Time begin = world.clock.time;
  while (world.status() == "moving" && world.clock.time < begin + 2) {
    world.page.tell({{"t", "keep"}});
    world.run(0.05);
  }
  CHECK(world.clock.time - begin < 0.55);
}

TEST_CASE("a connection that closes ends its lease at once") {
  Walking world;
  TestClient watcher = world.join(Door::watch);
  world.walk(1);
  world.core->disconnected(world.page.number, world.clock.time);
  world.run(0.06);
  CHECK(watcher.state()["status"] == "settling");
  CHECK(watcher.state()["last_end"]["reason"] == "closed");
}

TEST_CASE("speeds are reduced in their direction, other parts are refused with their range") {
  Walking world;
  json answer = world.page.ask({{"t", "wish"}, {"velocity", {0.4, 0.0, 0.0}}});
  CHECK(answer["ok"] == true);
  CHECK(answer["velocity"] == json{0.2, 0.0, 0.0});
  answer = world.page.ask({{"t", "wish"}, {"velocity", {0.3, 0.2, 0.0}}});  // both at once: each slower than alone
  CHECK(answer["velocity"][0].get<double>() == doctest::Approx(0.12));
  CHECK(answer["velocity"][1].get<double>() == doctest::Approx(0.08));
  answer = world.page.ask({{"t", "wish"}, {"pose", {{"height", 0.3}}}});
  CHECK(answer["error"] == "outside_limits");
  CHECK(answer["part"] == "height");
  CHECK(answer["allowed"] == json{0.05, 0.12});
  answer = world.page.ask({{"t", "wish"}, {"joints", {{"hand", 1.1}}}});
  CHECK(answer["error"] == "outside_limits");
  CHECK(answer["part"] == "hand");
  CHECK(answer["allowed"] == json{-1.0, 1.0});
  CHECK(world.page.ask({{"t", "wish"}, {"joints", {{"leg_a", 0.0}}}})["error"] == "not_supported");
  CHECK(world.page.ask({{"t", "wish"}, {"joints", {{"wing", 0.0}}}})["part"] == "wing");
  // A pose is kept until another one is wished; arming forgets it.
  CHECK(world.page.ask({{"t", "wish"}, {"pose", {{"height", 0.08}}}})["ok"] == true);
  CHECK(world.page.ask({{"t", "wish"}, {"pose", {{"roll", 0.1}}}})["ok"] == true);
  world.run(0.1);
  CHECK(world.page.state()["wish"]["pose"] == json{{"height", 0.08}, {"roll", 0.1}});
}

TEST_CASE("one leg can be moved alone, inside its limits, for as long as every wish names it") {
  json file = test_robot();
  file["leg"] = {{{"joints", {"leg_a", "leg_b", "leg_c"}},
                  {"hip_at", {0.0, 0.0, 0.0}},
                  {"lengths", {0.05, 0.08, 0.13}},
                  {"zero", {0.0, 0.0, 0.0}}}};
  Walking world(file);
  const json leg = {{"leg_a", 0.1}, {"leg_b", 0.4}, {"leg_c", -0.2}};
  CHECK(world.page.ask({{"t", "wish"}, {"leg", leg}})["ok"] == true);
  world.run(0.1);
  CHECK(world.page.state()["wish"]["leg"] == leg);
  CHECK(world.rounds_for_motion.back()["wish"]["leg"] == leg);
  CHECK(world.page.ask({{"t", "wish"}, {"pose", {{"height", 0.08}}}})["ok"] == true);  // named no more: it goes down
  world.run(0.1);
  CHECK_FALSE(world.page.state()["wish"].contains("leg"));
  CHECK_FALSE(world.rounds_for_motion.back()["wish"].contains("leg"));

  json answer = world.page.ask({{"t", "wish"}, {"leg", {{"leg_a", 0.0}, {"leg_b", 1.1}, {"leg_c", 0.0}}}});
  CHECK(answer["error"] == "outside_limits");
  CHECK(answer["part"] == "leg_b");
  CHECK(answer["allowed"] == json{-1.0, 1.0});
  answer = world.page.ask({{"t", "wish"}, {"leg", {{"leg_a", 0.9}, {"leg_b", -0.9}, {"leg_c", 0.0}}}});  // the pair
  CHECK(answer["error"] == "outside_limits");
  CHECK(answer["part"] == "leg_a");
  CHECK(world.page.ask({{"t", "wish"}, {"leg", {{"leg_a", 0.0}, {"leg_b", 0.0}, {"hand", 0.0}}}})["error"] ==
        "not_supported");  // not the joints of one leg
  answer = world.page.ask({{"t", "wish"}, {"velocity", {0.1, 0.0, 0.0}}, {"leg", leg}});
  CHECK(answer["error"] == "not_supported");  // walking needs all legs
}

TEST_CASE("a leg is moved alone only while the robot stands") {
  json file = test_robot();
  file["leg"] = {{{"joints", {"leg_a", "leg_b", "leg_c"}},
                  {"hip_at", {0.0, 0.0, 0.0}},
                  {"lengths", {0.05, 0.08, 0.13}},
                  {"zero", {0.0, 0.0, 0.0}}}};
  World world(file);
  world.lay();
  world.start();
  world.start_motion();
  TestClient page = world.new_page();
  world.run(2);
  page.take();
  page.arm();
  CHECK(page.ask({{"t", "wish"}, {"leg", {{"leg_a", 0.0}, {"leg_b", 0.0}, {"leg_c", 0.0}}}})["error"] ==
        "wrong_posture");
}

TEST_CASE("pairs of joints that may be moved directly keep their limit, seen from the joint that is named") {
  json file = test_robot();
  for (auto& joint : file["joint"])
    if (joint["name"] == "leg_c") joint["direct"] = true;
  file["pair_limit"] = {{{"joints", {"leg_c", "hand"}}, {"factors", {1.0, 1.0}}, {"max", 0.5}}};
  Walking world(file);
  json answer = world.page.ask({{"t", "wish"}, {"joints", {{"hand", 0.6}}}});
  CHECK(answer["error"] == "outside_limits");
  CHECK(answer["part"] == "hand");
  CHECK(answer["allowed"][1].get<double>() == doctest::Approx(0.5));
  CHECK(world.page.ask({{"t", "wish"}, {"joints", {{"hand", 0.6}, {"leg_c", -0.2}}}})["ok"] == true);
}

TEST_CASE("the shared connection of the web program speaks for nobody") {
  World world;
  world.start();
  TestClient web = world.join(Door::web);
  world.run(2);
  CHECK(web.ask({{"t", "take"}})["error"] == "not_allowed");
  CHECK(web.ask({{"t", "clear_stop"}})["error"] == "not_allowed");
  CHECK(web.ask({{"t", "show"}, {"text", "robot.local"}})["ok"] == true);
  world.run(0.2);
  CHECK(world.board.lines == std::array<std::string, 2>{"Watching", "robot.local"});
  CHECK(web.ask({{"t", "stop"}, {"by", {{"kind", "page"}, {"name", "Phone"}}}, {"reason", "page_stop"}})["ok"] == true);
  world.run(0.1);
  CHECK(web.state()["last_stop"]["by"]["name"] == "Phone");
  CHECK(web.ask({{"t", "stop"}, {"by", {{"kind", "page"}, {"name", "Old tab"}}}, {"reason", "stop_button"}})["ok"] ==
        true);
  world.run(0.1);
  CHECK(web.state()["last_stop"]["reason"] == "page_stop");  // the word of today for that of an older program
  CHECK(world.board.lines[0] == "Stopped");
  TestClient page = world.new_page();
  CHECK(page.ask({{"t", "show"}, {"text", "mine"}})["error"] == "not_allowed");
  world.core->disconnected(web.number, world.clock.time);
  world.run(0.1);
  CHECK(world.board.lines[1].empty());
}

TEST_CASE("nobody can make a stop of button K1 through a socket") {
  World world;
  world.start();
  TestClient web = world.join(Door::web);
  TestClient page = world.new_page();
  world.run(2);
  web.ask({{"t", "stop"}, {"by", {{"kind", "button"}, {"name", "K1"}}}});
  world.run(0.1);
  CHECK(page.state()["last_stop"]["by"]["kind"] == "program");
  CHECK_FALSE(page.state()["cannot"].contains("clear_stop"));
}

TEST_CASE("the assistant: allowed by a page, heard before it moves, 10 s at most, no arming") {
  Walking world;
  TestClient assistant = world.join(Door::web, "assistant", "Assistant");
  CHECK(assistant.ask({{"t", "take"}})["error"] == "not_allowed");
  CHECK(world.page.ask({{"t", "allow_assistant"}, {"client", world.page.number}})["error"] == "not_allowed");
  world.walk(1);  // it settles first
  const auto id = world.page.next_id;
  world.page.ask({{"t", "allow_assistant"}, {"client", assistant.number}});
  REQUIRE(world.until([&] { return !world.page.result(id).is_null(); }, 5));
  CHECK_MESSAGE(world.page.result(id)["ok"] == true, world.page.result(id).dump());
  const auto given = assistant.events("control_given");
  REQUIRE(given.size() == 1);
  CHECK(world.page.events("control_given").empty());
  assistant.lease = given[0].at("lease");
  world.run(0.06);
  CHECK(world.page.state()["holder"]["kind"] == "assistant");
  CHECK(world.page.state()["permission"]["client"] == assistant.number);
  CHECK(world.page.state()["status"] == "ready");

  const Time begin = world.clock.time;
  const json walk = {{"velocity", {0.1, 0.0, 0.0}}};
  world.wish_for(assistant, 0.9, walk);
  CHECK(world.board.pitches() == world.tones(Chime::about_to_move));
  CHECK(world.status() == "ready");
  world.wish_for(assistant, 0.3, walk);
  CHECK(world.status() == "moving");
  world.wish_for(assistant, 9.5, walk);
  CHECK(world.status() == "moving");
  while (world.status() == "moving" && world.clock.time < begin + 20) world.wish_for(assistant, 0.05, walk);
  CHECK(world.status() == "ready");
  CHECK(world.clock.time - begin < 12.5);
  world.wish_for(assistant, 3, walk);
  CHECK(world.status() == "ready");
  world.wish_for(assistant, 0.1, json::object());
  world.wish_for(assistant, 1.3, walk);
  CHECK(world.status() == "moving");

  SUBCASE("a page takes over") {
    world.page.tell({{"t", "take"}, {"from_other", true}});
    world.run(1);
    CHECK(world.page.state()["holder"]["kind"] == "page");
    CHECK_FALSE(world.page.state().contains("permission"));
  }
  SUBCASE("permission is taken back") {
    TestClient web = world.join(Door::web);
    CHECK(web.ask({{"t", "end_permission"}})["ok"] == true);
    world.run(1);
    CHECK(world.page.state()["last_end"]["reason"] == "permission_ended");
    CHECK(assistant.ask({{"t", "take"}})["error"] == "not_allowed");
  }
  SUBCASE("it lay down, which ends control and permission for that reason and no other") {
    world.wish_for(assistant, 3, json::object());
    assistant.tell({{"t", "lie_down"}, {"lease", assistant.lease}});
    REQUIRE(world.until([&] { return world.page.state()["force"] == "limp"; }, 20));
    world.run(0.1);
    CHECK(world.page.state()["last_end"]["reason"] == "lay_down");
    CHECK(world.page.state()["last_end"]["who"]["kind"] == "assistant");
    CHECK_FALSE(world.page.state().contains("permission"));
  }
  SUBCASE("a stop ends it") {
    world.page.tell({{"t", "stop"}});
    world.run(1);
    CHECK_FALSE(world.page.state().contains("permission"));
  }
  SUBCASE("released, it may take control again, but not arm") {
    CHECK(assistant.ask({{"t", "release"}})["ok"] == true);
    world.run(1);
    assistant.take();
    CHECK(assistant.ask({{"t", "arm"}})["error"] == "not_allowed");
  }
  SUBCASE("10 minutes") {
    for (int i = 0; i < 620; ++i) {
      assistant.tell({{"t", "wish"}});
      world.run(1, 0.01);
    }
    CHECK_FALSE(world.page.state().contains("permission"));
    CHECK_FALSE(world.page.state().contains("holder"));
  }
}

TEST_CASE("the update service locks arming only when the robot is limp, until it leaves") {
  Walking world;
  TestClient service = world.join(Door::service);
  CHECK(service.ask({{"t", "lock"}})["error"] == "motors_on");
  CHECK(world.page.state()["cannot"]["lock"] == "motors_on");
  world.page.ask({{"t", "lie_down"}});
  REQUIRE(world.until([&] { return world.page.state()["force"] == "limp" && world.status() == "watching"; }));
  CHECK(service.ask({{"t", "lock"}})["ok"] == true);
  world.page.lease.clear();
  world.page.take();
  CHECK(world.page.ask({{"t", "arm"}})["error"] == "busy");
  world.core->disconnected(service.number, world.clock.time);
  world.page.arm();
  for (const json& message : world.heard[service.number]) CHECK(message.at("t") != "event");
}

TEST_CASE("a program on the socket of the bridge may do what the bridge may, and nothing else") {
  const auto told = [](const std::string& kind) {
    World world;
    world.start();
    world.start_motion();
    TestClient client = world.join(Door::ros, kind, "one");
    world.run(2);
    for (const json& command : std::vector<json>{{{"t", "arm"}},
                                                 {{"t", "take"}, {"from_other", true}},
                                                 {{"t", "motors_off"}},
                                                 {{"t", "clear_stop"}},
                                                 {{"t", "allow_assistant"}, {"client", 1}},
                                                 {{"t", "end_permission"}},
                                                 {{"t", "ask"}, {"reason", "x"}},
                                                 {{"t", "show"}, {"text", "x"}},
                                                 {{"t", "lock"}},
                                                 {{"t", "lie_down"}},
                                                 {{"t", "hello"}, {"kind", kind}}})
      client.ask(command);
    world.stand_up(client);
    world.wish_for(client, 0.5, {{"velocity", {0.05, 0, 0}}});
    world.run(1);
    client.ask({{"t", "lie_down"}});
    world.run(3);
    client.ask({{"t", "release"}});
    client.ask({{"t", "stop"}, {"reason", "x"}});
    client.ask({{"t", "take"}});
    world.run(1);
    json all = json::array();
    for (json message : world.heard[client.number]) {
      if (message.contains("lease")) message["lease"] = "";  // drawn by lot
      std::string text = message.dump();
      for (std::size_t at = 0; (at = text.find(R"("kind":")" + kind + '"', at)) != std::string::npos;)
        text.erase(at, kind.size() + 9);
      all.push_back(text);
    }
    return std::pair{all, client.state()["last_stop"]["by"]["kind"].get<std::string>()};
  };
  const auto [ros, bridge] = told("ros");
  const auto [program, other] = told("program");
  CHECK(bridge == "ros");
  CHECK(other == "program");
  CHECK(ros.size() > 100);
  CHECK(ros == program);
}

TEST_CASE("connections: hello first and once, within 5 s; 16 of a kind; 20 messages a round; stop is never buried") {
  World world;
  world.start();
  TestClient page = world.new_page();
  world.run(2);
  SUBCASE("hello twice") { CHECK(page.ask({{"t", "hello"}})["error"] == "bad_message"); }
  SUBCASE("no hello") {
    REQUIRE(world.core->connected(900, Door::ros, world.clock.time));
    world.line(900, R"({"t":"take","v":1,"id":1,"seen":1})");
    CHECK(world.heard[900].back()["error"] == "bad_message");
    world.run(5.1);
    CHECK(world.closed == std::vector<ClientNumber>{900});
  }
  SUBCASE("too many connections") {
    for (ClientNumber number = 900; number < 916; ++number)
      CHECK(world.core->connected(number, Door::ros, world.clock.time));
    CHECK_FALSE(world.core->connected(999, Door::ros, world.clock.time));
    CHECK(world.core->connected(1000, Door::motion, world.clock.time));
    CHECK_FALSE(world.core->connected(1001, Door::motion, world.clock.time));
  }
  SUBCASE("a flood, with a stop at its end") {
    page.take();
    std::vector<std::pair<ClientNumber, std::string>> flood(
        30, {page.number, R"({"t":"release","v":1,"id":1,"lease":"abcdef"})"});
    flood.emplace_back(page.number, R"({"t":"stop","v":1})");
    const auto first = world.heard[page.number].size();
    world.core->lines(flood, world.clock.time);
    CHECK(world.heard[page.number][first]["what"] == "stopped");
    CHECK(page.closed());
    TestClient other = world.new_page();
    world.run(0.1);
    CHECK(other.state()["status"] == "stopped");
  }
  SUBCASE("what came while the guard was late counts for the rounds that it missed") {
    const auto send = [&](int count) {
      const std::vector<std::pair<ClientNumber, std::string>> lines(
          count, {page.number, R"({"t":"release","v":1,"lease":"abcdef"})"});
      world.core->lines(lines, world.clock.time);
    };
    const double length = world.robot.round_seconds;
    world.clock.time += 9.5 * length;
    send(100);  // read before the round begins, and after it
    world.core->step(world.clock.time);
    send(60);
    CHECK_FALSE(page.closed());
    world.run(3 * length);
    send(21);  // what is left over does not count for ever
    CHECK(page.closed());
  }
  SUBCASE("a line that is too long") {
    world.core->line_too_long(page.number, world.clock.time);
    CHECK(world.heard[page.number].back()["error"] == "bad_message");
    CHECK(page.closed());
  }
}

TEST_CASE("without state only the round comes") {
  World world;
  world.start();
  TestClient page = world.join(Door::web, "page", "Laptop", false);
  world.run(1);
  int rounds = 0;
  for (const json& message : world.heard[page.number]) {
    CHECK(message.at("t") != "state");
    if (message.at("t") == "round") ++rounds;
  }
  CHECK(rounds == doctest::Approx(20).epsilon(0.1));
}
