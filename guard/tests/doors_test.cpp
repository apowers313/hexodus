// The sockets with real clients: lines in pieces, limits, slow readers.
#include <doctest.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <unistd.h>

#include "program/door.hpp"
#include "world.hpp"

using namespace hexodus::guard;

namespace {

struct Socket {
  explicit Socket(const std::filesystem::path& path) : file(::socket(AF_UNIX, SOCK_STREAM | SOCK_NONBLOCK, 0)) {
    sockaddr_un address{};
    address.sun_family = AF_UNIX;
    path.native().copy(address.sun_path, sizeof address.sun_path - 1);
    REQUIRE(::connect(file, reinterpret_cast<const sockaddr*>(&address), sizeof address) == 0);
  }
  ~Socket() { ::close(file); }
  Socket(const Socket&) = delete;
  Socket& operator=(const Socket&) = delete;
  void say(const std::string& text) const {
    CHECK(::send(file, text.data(), text.size(), MSG_NOSIGNAL) == static_cast<ssize_t>(text.size()));
  }
  std::vector<json> hear() {
    char buffer[65536];  // NOLINT(cppcoreguidelines-pro-type-member-init): filled by recv
    ssize_t count = 0;
    while ((count = ::recv(file, buffer, sizeof buffer, 0)) > 0) rest.append(buffer, static_cast<std::size_t>(count));
    closed = count == 0;
    std::vector<json> lines;
    for (std::size_t end = 0; (end = rest.find('\n')) != std::string::npos; rest.erase(0, end + 1))
      lines.push_back(json::parse(rest.substr(0, end)));
    return lines;
  }
  int file;
  std::string rest;
  bool closed = false;
};

struct Place {
  Place() : folder(std::filesystem::path(HEXODUS_ROOT) / "tmp/guard/doors") {
    std::filesystem::remove_all(folder);
    std::filesystem::create_directories(folder);
    doors = std::make_unique<Doors>(folder);
    core = std::make_unique<Core>(robot, board, *doors, notes, Surroundings{std::string(36, 'a'), "0.1.0"});
  }
  ~Place() {
    core.reset();
    doors.reset();
    std::filesystem::remove_all(folder);
  }
  void turn(double seconds = 0.001) {
    clock.time += seconds;
    board.pass(seconds, *core);
    std::vector<pollfd> list;
    doors->watch(list);
    REQUIRE(::poll(list.data(), list.size(), 0) >= 0);
    doors->serve(list, 0, *core, clock);
    if (clock.time >= core->next()) core->step(clock.time);
    doors->sweep(*core, clock.time);
  }
  void turns(int count, double seconds = 0.001) {
    for (int i = 0; i < count; ++i) turn(seconds);
  }
  HandClock clock;
  Robot robot = make_robot(test_robot(), test_settings());
  TestBoard board{clock, robot};
  Notes notes{"", ""};
  std::filesystem::path folder;
  std::unique_ptr<Doors> doors;
  std::unique_ptr<Core> core;
};

}  // namespace

TEST_CASE("sockets: rights, one guard for a folder, lines in pieces") {
  Place place;
  for (const char* name : {"web.sock", "ros.sock", "watch.sock", "service.sock", "motion.sock"}) {
    struct stat status{};
    REQUIRE(::stat((place.folder / name).c_str(), &status) == 0);
    CHECK((status.st_mode & 0777U) == 0600);  // here there are none of the groups that may connect
  }
  CHECK_THROWS(Doors(place.folder));
  Socket client(place.folder / "watch.sock");
  place.turn();
  client.say(R"({"t":"hel)");
  place.turn();
  CHECK(client.hear().empty());
  client.say("lo\",\"v\":1}\n{\"t\":\"stop\",\"v\":1,\"id\":5}\n");
  place.turns(3);
  const auto lines = client.hear();
  REQUIRE(lines.size() >= 3);
  CHECK(lines[0].at("id") == 5);  // the stop goes first, whatever was written before it
  CHECK(lines[1].at("t") == "hello");
}

TEST_CASE("a client that sends a stop and leaves is obeyed") {
  Place place;
  Socket watcher(place.folder / "watch.sock");
  watcher.say("{\"t\":\"hello\",\"v\":1}\n");
  place.turns(1500);
  watcher.hear();
  {
    Socket client(place.folder / "watch.sock");
    client.say("{\"t\":\"stop\",\"v\":1}\n");
  }
  place.turns(3);
  bool stopped = false;
  for (const json& line : watcher.hear()) stopped = stopped || line.value("what", "") == "stopped";
  CHECK(stopped);
}

TEST_CASE("a stop that comes together with the hello is in the name of its sender") {
  Place place;
  Socket watcher(place.folder / "watch.sock");
  watcher.say("{\"t\":\"hello\",\"v\":1}\n");
  place.turns(1500);
  watcher.hear();
  Socket client(place.folder / "ros.sock");
  client.say("{\"t\":\"hello\",\"v\":1,\"kind\":\"program\",\"name\":\"one\"}\n{\"t\":\"stop\",\"v\":1,\"id\":5}\n");
  place.turns(3);
  const auto lines = client.hear();
  REQUIRE(lines.size() >= 2);
  CHECK(lines[0].at("id") == 5);
  CHECK(lines[1].at("t") == "hello");
  json by;
  for (const json& line : watcher.hear())
    if (line.value("what", "") == "stopped") by = line.at("by");
  CHECK(by == json{{"kind", "program"}, {"name", "one"}});
}

TEST_CASE("long lines: 4096 bytes pass, one more closes") {
  Place place;
  Socket client(place.folder / "watch.sock");
  std::string line = "{\"t\":\"hello\",\"v\":1}";
  line.append(4095 - line.size(), ' ');
  client.say(line + "\n");
  place.turns(2);
  CHECK(client.hear().at(0).at("t") == "hello");
  CHECK_FALSE(client.closed);
  SUBCASE("with an end") { client.say(line + " \n"); }
  SUBCASE("without") { client.say(line + "  "); }
  place.turns(2);
  const auto lines = client.hear();
  REQUIRE_FALSE(lines.empty());
  CHECK(lines.back().at("error") == "bad_message");
  CHECK(client.closed);
}

TEST_CASE("the 17th connection is told that it is one too many") {
  Place place;
  std::vector<std::unique_ptr<Socket>> clients;
  for (int i = 0; i < 17; ++i) {
    clients.push_back(std::make_unique<Socket>(place.folder / "web.sock"));
    place.turn();
  }
  CHECK(clients.back()->hear().at(0).at("error") == "busy");
  CHECK(clients.back()->closed);
  clients.front().reset();
  place.turn();
  clients.push_back(std::make_unique<Socket>(place.folder / "web.sock"));
  clients.back()->say("{\"t\":\"hello\",\"v\":1}\n");
  place.turns(2);
  CHECK(clients.back()->hear().at(0).at("t") == "hello");
}

TEST_CASE("programs leave four places on their socket to the bridge") {
  Place place;
  std::vector<std::unique_ptr<Socket>> programs;
  for (int i = 0; i < 13; ++i) {
    programs.push_back(std::make_unique<Socket>(place.folder / "ros.sock"));
    programs.back()->say("{\"t\":\"hello\",\"v\":1,\"kind\":\"program\",\"name\":\"one\"}\n");
    place.turns(2);
    CHECK(programs.back()->hear().at(0).at("t") == (i < 12 ? "hello" : "result"));
  }
  CHECK(programs.back()->closed);
  Socket bridge(place.folder / "ros.sock");
  bridge.say("{\"t\":\"hello\",\"v\":1}\n");
  place.turns(2);
  CHECK(bridge.hear().at(0).at("t") == "hello");
  programs.front().reset();
  place.turn();
  Socket next(place.folder / "ros.sock");
  next.say("{\"t\":\"hello\",\"v\":1,\"kind\":\"program\"}\n");
  place.turns(2);
  CHECK(next.hear().at(0).at("t") == "hello");
}

TEST_CASE("who does not read misses states, holds up nobody, and gets the newest afterward") {
  Place place;
  Socket slow(place.folder / "watch.sock");
  Socket fast(place.folder / "watch.sock");
  slow.say("{\"t\":\"hello\",\"v\":1}\n");
  fast.say("{\"t\":\"hello\",\"v\":1}\n");
  place.turn();
  RoundNumber states = 0;
  const RoundNumber begin = place.core->round();
  for (int i = 0; i < 400; ++i) {
    place.turns(1, 0.05);
    for (const json& line : fast.hear()) states += line.at("t") == "state" ? 1 : 0;
  }
  CHECK(states >= place.core->round() - begin - 1);
  CHECK(states > 300);
  CHECK(place.doors->skipped() > 100);
  std::size_t late = slow.hear().size();
  CHECK(late < 60);
  CHECK_FALSE(slow.closed);
  place.turns(3, 0.05);
  CHECK(slow.hear().back().at("round") == place.core->round());
  SUBCASE("a hundred events behind: disconnected") {
    for (int i = 0; i < 400; ++i) {
      fast.say("{\"t\":\"stop\",\"v\":1}\n");
      place.turns(1, 0.05);
      fast.hear();
    }
    slow.hear();
    CHECK(slow.closed);
    CHECK_FALSE(fast.closed);
  }
}
