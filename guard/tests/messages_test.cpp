#include "core/messages.hpp"

#include <doctest.h>

#include <fstream>
#include <map>
#include <nlohmann/json.hpp>

#include "errors.hpp"

using namespace rospider::guard;
using nlohmann::json;

TEST_CASE("every example of the contracts is read as the contracts say") {
  const std::map<std::string, Door> doors = {{"web.sock.in", Door::web},
                                             {"ros.sock.in", Door::ros},
                                             {"watch.sock.in", Door::watch},
                                             {"service.sock.in", Door::service},
                                             {"motion.sock.in", Door::motion}};
  std::map<std::string, int> tried;
  for (const auto& entry : std::filesystem::directory_iterator(std::string(ROSPIDER_ROOT) + "/contracts/examples")) {
    const json file = json::parse(std::ifstream(entry.path()));
    for (const std::string channel : file.at("channels")) {
      const auto door = doors.find(channel);
      if (door == doors.end()) continue;
      for (const json& example : file.at("examples")) {
        const std::string line =
            example.contains("text") ? example.at("text").get<std::string>() : example.at("message").dump();
        CAPTURE(channel);
        CAPTURE(example.at("name").get<std::string>());
        const Parsed parsed = parse(door->second, line);
        const bool too_long = line.size() >= kMaxLine;  // seen by the socket reader
        if (example.at("error").is_null()) {
          CHECK_MESSAGE(parsed.command.has_value(), parsed.part);
        } else if (!too_long) {
          CHECK_FALSE(parsed.command.has_value());
          CHECK(parsed.error == example.at("error").get<std::string>());
        }
        ++tried[channel];
      }
    }
  }
  CHECK(tried.size() == doors.size());
}

TEST_CASE("strict reading") {
  const auto bad = [](Door door, const char* line) {
    const Parsed parsed = parse(door, line);
    CHECK_FALSE(parsed.command.has_value());
    return std::pair(std::string(parsed.error), parsed.part);
  };
  using Answer = std::pair<std::string, std::string>;
  CHECK(bad(Door::web, "") == Answer("bad_message", ""));
  CHECK(bad(Door::web, "[]") == Answer("bad_message", ""));
  CHECK(bad(Door::web, R"({"t":"release","v":1,"lease":"7f3a91"} x)") == Answer("bad_message", ""));
  CHECK(bad(Door::web, R"({"t":"release","v":true,"lease":"7f3a91"})") == Answer("bad_message", "v"));
  CHECK(bad(Door::web, R"({"t":"release","v":1.0,"lease":"7f3a91"})") == Answer("bad_message", "v"));
  CHECK(bad(Door::web, R"({"t":"take","v":1,"seen":-1})") == Answer("bad_message", "seen"));
  CHECK(bad(Door::web, R"({"t":"take","v":1,"seen":18446744073709551615})") == Answer("bad_message", "seen"));
  CHECK(bad(Door::web, R"({"t":"take","v":1,"seen":1,"id":null})") == Answer("bad_message", "id"));
  CHECK(bad(Door::web, R"({"t":"wish","v":1,"lease":"7f3a91","seen":1,"velocity":[0,0,1e999]})").first ==
        "bad_message");
  CHECK(bad(Door::web, R"({"t":"wish","v":1,"lease":"7f3a91","seen":1,"within":0.6})") ==
        Answer("bad_message", "within"));
  CHECK(bad(Door::web, R"({"t":"plan","v":1})") == Answer("not_allowed", ""));
  CHECK(bad(Door::ros, R"({"t":"motors_off","v":1,"seen":1})") == Answer("not_allowed", ""));
  CHECK(bad(Door::ros, R"({"t":"dance","v":1})") == Answer("bad_message", ""));
  CHECK(bad(Door::web, "{\"t\":\"take\",\"v\":1,\"seen\":1,\"name\":\"a\\u202eb\"}") == Answer("bad_message", "name"));
  CHECK(bad(Door::web, "{\"t\":\"stop\",\"v\":1,\"reason\":\"\xff\"}") == Answer("bad_message", ""));
  CHECK(parse(Door::web, R"({"t":"take","v":1,"seen":"1","id":7})").id == 7);
  CHECK(is_name("caf\xc3\xa9"));
  CHECK_FALSE(is_name(""));
  CHECK_FALSE(is_name(std::string(41, 'a')));
  std::string wide;
  for (int i = 0; i < 40; ++i) wide += "\xc3\xa9";
  CHECK(is_name(wide));  // counted in characters
}

TEST_CASE("a stop is obeyed with what can be read of it") {
  for (const Door door : {Door::web, Door::ros, Door::watch}) {
    const Parsed parsed = parse(
        door,
        json{{"t", "stop"}, {"id", 7}, {"why", "newer"}, {"by", 3}, {"reason", "\xc3\xa9\n" + std::string(300, 'x')}}
            .dump());
    REQUIRE(parsed.command);
    const Command stop = parsed.command.value_or(Command{});
    CHECK(stop.id == 7);
    CHECK(stop.reason == "\xc3\xa9 " + std::string(198, 'x'));
    CHECK_FALSE(stop.by);
  }
  CHECK(parse(Door::watch, R"({"t":"stop","id":-1,"reason":null})").command);
  CHECK(parse(Door::motion, R"({"t":"stop"})").error == "not_allowed");
}
