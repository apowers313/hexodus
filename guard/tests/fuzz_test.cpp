// Random bytes into the readers, and random commands into the whole guard, under the sanitizers. The board fails the
// test when a target breaks a limit; afterward the guard must still obey a Stop.
#include <doctest.h>

#include <cstdlib>
#include <random>

#include "drivers/rospider_board/packets.hpp"
#include "world.hpp"

using namespace rospider::guard;

namespace {

int times(int ordinary) {                           // more for a long night: ROSPIDER_FUZZ=50
  const char* more = std::getenv("ROSPIDER_FUZZ");  // NOLINT(concurrency-mt-unsafe)
  return more == nullptr ? ordinary : ordinary * std::max(1, static_cast<int>(std::strtol(more, nullptr, 10)));
}

using Random = std::mt19937;  // the same numbers every time, so that a failure comes again
int pick(Random& random, int below) { return static_cast<int>(random() % static_cast<unsigned>(below)); }
std::size_t index(Random& random, std::size_t below) { return random() % below; }

// Whatever happened before: after a Stop the feet come down, and then no joint gets another place. Only heat may move
// the robot again, and it sounds for 2 s first.
void stop_halts(World& world, TestClient& client) {
  if (client.ask({{"t", "stop"}})["ok"] != true) return;  // it had sent too much and is disconnected
  world.run(1.2);
  std::vector<double> goals;
  goals.reserve(world.board.servos.size());
  for (const auto& servo : world.board.servos) goals.push_back(servo.goal);
  world.run(0.6);
  for (std::size_t j = 0; j < goals.size(); ++j) CHECK(world.board.servos[j].goal == goals[j]);
}

void damage(Random& random, std::string& text) {
  for (int i = pick(random, 4); i >= 0 && !text.empty(); --i) {
    const auto at = random() % text.size();
    switch (pick(random, 4)) {
      case 0:
        text[at] = static_cast<char>(random());
        break;
      case 1:
        text.erase(at, 1 + index(random, 8));
        break;
      case 2:
        text.insert(at, text.substr(at / 2, index(random, 30)));
        break;
      default:
        text.insert(at, 1, "{}[]\",:0-e."[pick(random, 11)]);
        break;
    }
  }
}

}  // namespace

TEST_CASE("fuzz: message reader") {
  Random random(1);  // NOLINT(bugprone-random-generator-seed)
  const std::vector<std::string> good = {
      R"({"t":"wish","v":1,"id":812,"lease":"7f3a91","seen":88213,"velocity":[0.10,0.0,0.0],"pose":{"height":0.09,"roll":0.0},"joints":{"hand":0.3},"within":0.1})",
      R"({"t":"plan","v":1,"for":3,"lease":"7f3a91","q1":[0.12],"q2":[0.13],"ending":[{"s":0.10,"q":[0.14]},{"s":0.35,"q":[0.10]}],"velocity_estimate":[0.09,0.0,0.0],"done":false})",
      R"({"t":"stop","v":1,"reason":"caf\u00e9 \ud83d\ude00","by":{"kind":"page","name":"x"}})",
      R"({"t":"motors_off","v":1,"seen":3,"joints":["hand"],"code":"0123abcd","on_stand":true})"};
  int read = 0;
  for (int i = 0; i < times(100'000); ++i) {
    std::string text = good[index(random, 4)];
    damage(random, text);
    for (const Door door : {Door::web, Door::motion}) {
      const Parsed parsed = parse(door, text);
      CHECK((parsed.command.has_value() || !parsed.error.empty()));
      read += parsed.command.has_value() ? 1 : 0;
    }
  }
  CHECK(read > 0);
}

TEST_CASE("fuzz: packet reader finds every whole packet whatever lies between") {
  Random random(2);  // NOLINT(bugprone-random-generator-seed)
  const std::vector<board::Bytes> bodies = {
      {0, 3, 4, 0xE0, 0x2E}, {6, 2, 1, 1}, {5, 5, 11, 5, 0, 0xF4, 1}, {5, 4, 12, 9, 0, 41}};
  for (int i = 0; i < times(20'000); ++i) {
    board::Reader reader;
    int found = 0;
    int sent = 0;
    board::Bytes stream;
    for (int k = pick(random, 5); k >= 0; --k) {
      for (int n = pick(random, 30); n > 0; --n) stream.push_back(static_cast<std::uint8_t>(random()));
      const auto& body = bodies[index(random, 4)];
      stream.insert(stream.end(), {0xAA, 0x55});
      stream.insert(stream.end(), body.begin(), body.end());
      stream.push_back(board::crc8(body));
      ++sent;
    }
    stream.insert(stream.end(), 40, 0);  // so that a false start before the end is seen to be one
    for (std::size_t at = 0; at < stream.size();) {
      const std::size_t length = std::min(1 + index(random, 20), stream.size() - at);
      reader.feed(std::span(stream).subspan(at, length), [&](std::uint8_t, std::span<const std::uint8_t>) { ++found; });
      at += length;
    }
    CHECK(found >= sent);
  }
}

TEST_CASE("fuzz: random commands, plans, faults and leaves; the limits hold and stop is obeyed") {
  for (int seed = 0; seed < times(4); ++seed) {
    CAPTURE(seed);
    Random random(static_cast<unsigned>(100 + seed));
    Walking world;
    std::vector<TestClient> clients = {world.page, world.new_page("Desktop"), world.join(Door::ros),
                                       world.join(Door::web, "assistant", "Assistant"), world.join(Door::web)};
    world.motion_makes = [&](const json& round) -> json {
      if (pick(random, 20) == 0) return nullptr;
      json plan = world.make_plan(round);
      if (!plan.is_null() && pick(random, 10) == 0) plan["q2"][index(random, 4)] = (pick(random, 400) - 200) / 100.0;
      return plan;
    };
    const std::vector<json> commands = {{{"t", "take"}},
                                        {{"t", "take"}, {"from_other", true}},
                                        {{"t", "release"}},
                                        {{"t", "keep"}},
                                        {{"t", "arm"}},
                                        {{"t", "stand"}},
                                        {{"t", "lie_down"}},
                                        {{"t", "wish"}},
                                        {{"t", "wish"}, {"velocity", {0.1, 0.0, 0.0}}},
                                        {{"t", "wish"}, {"velocity", {-0.1, 0.1, 0.3}}},
                                        {{"t", "wish"}, {"velocity", {0.1, 0.0, 0.0}}},
                                        {{"t", "wish"}, {"joints", {{"hand", -0.9}}}},
                                        {{"t", "wish"}, {"joints", {{"hand", 0.9}}}},
                                        {{"t", "clear_stop"}},
                                        {{"t", "clear_stop"}},
                                        {{"t", "clear_stop"}},
                                        {{"t", "stop"}},
                                        {{"t", "motors_off"}},
                                        {{"t", "allow_assistant"}, {"client", clients[3].number}},
                                        {{"t", "end_permission"}}};
    for (int i = 0; i < 1500; ++i) {
      auto& client = clients[index(random, clients.size())];
      for (const json& message : world.heard[client.number])
        if (message.contains("lease") && message.at("t") != "round") client.lease = message.at("lease");
      if (!client.closed()) world.heard[client.number].clear();
      json command = commands[index(random, commands.size())];
      if (command["t"] == "stop") {
        if (pick(random, 4) == 0 && !client.closed()) stop_halts(world, client);
        continue;
      }
      if (!client.closed()) client.ask(command);
      auto& servo = world.board.servos[index(random, 4)];
      switch (pick(random, 300)) {
        case 0:
          servo.silent = !servo.silent;
          break;
        case 1:
          servo.temperature = pick(random, 100);
          break;
        case 2:
          world.board.silent = true;
          world.run(0.4);
          world.board.silent = false;
          break;
        case 3:
          world.board.power = Supply::off;
          world.run(1.5);
          world.board.power = Supply::on;
          break;
        case 4:
          world.board.press(pick(random, 2) == 0 ? Button::stop : Button::clear);
          break;
        case 5:
          for (auto& each : world.board.servos) each.silent = false, each.temperature = 30;
          break;
        default:
          break;
      }
      world.run(0.005 * pick(random, 20));
    }
    for (const std::string& line : world.logged) CHECK_MESSAGE(line.find("last check") == std::string::npos, line);
    world.board.silent = false;
    TestClient page = world.new_page("Phone");
    world.run(1);
    stop_halts(world, page);
    CHECK(page.state()["last_stop"]["by"].is_object());
    CHECK((page.state()["status"] == "stopped" || !page.state().contains("playing")));
  }
}
