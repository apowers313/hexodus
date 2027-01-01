#include "world.hpp"

#include <doctest.h>

#include <cmath>
#include <cstdlib>
#include <fstream>

namespace hexodus::guard {

json test_robot() {
  json file = json::parse(R"({
    "format": 1, "name": "tiny", "driver": "rospider_board", "rounds_per_second": 20, "motion": {},
    "device": {"board": {"imu_axes": ["x", "y", "z"]}},
    "joint": [],
    "pair_limit": [{"joints": ["leg_a", "leg_b"], "factors": [1.0, -1.0], "max": 1.6}],
    "body": {"max_ending": 0.8, "step_cycle": 2.0, "max_tilt": 0.61, "posture_within": 0.2,
             "max_speed": {"x": 0.2, "y": 0.1, "turn": 0.5},
             "pose": {"height": [0.05, 0.12], "roll": [-0.2, 0.2], "pitch": [-0.2, 0.2]}},
    "pose_list": {
      "stand": [{"seconds": 0.5, "joints": {"leg_a": 0.7, "leg_b": 0.7, "leg_c": 0.7}},
                {"seconds": 0.5, "joints": {"leg_a": 0.0, "leg_b": 0.0, "leg_c": 0.0}}],
      "lie_down": [{"seconds": 1.0, "joints": {"leg_a": 0.7, "leg_b": 0.7, "leg_c": 0.7, "hand": 0.1}}],
      "rest_limb": [{"seconds": 0.5, "joints": {"hand": 0.1}}]},
    "power": {"pack": {"battery": true, "refuse_walk": 10.0, "lie_down": 9.6, "unlock": 11.1, "power_off": 9.3,
                       "charge": [[9.6, 0], [11.0, 10], [11.5, 50], [12.6, 100]], "drop": {"holding": 0.1, "walking": 0.4}},
              "bench": {"battery": false}}})");
  for (const char* name : {"leg_a", "leg_b", "leg_c", "hand"}) {
    const bool hand = std::string(name) == "hand";
    file["joint"].push_back(
        {{"name", name},
         {"kind", "position"},
         {"wire", {{"servo", file["joint"].size() + 11}, {"zero_count", 500}, {"direction", hand ? -1 : 1}}},
         {"limits", {-1.0, 1.0}},
         {"speed", 4.0},
         {"direct", hand},
         {"keep_within", 0.02},
         {"blocked_at", 0.087},
         {"zero_within", 0.02},
         {"temperature", {{"warn", hand ? 55 : 70}, {"lie_down", hand ? 65 : 80}}}});
  }
  return file;
}

json test_settings() {
  json settings = {{"owner", {{"robot", "tiny"}, {"power", "pack"}, {"lie_down_after", 10}}},
                   {"speed", {{"x", 0.2}, {"y", 0.1}, {"turn", 0.5}}},
                   {"refused", json::array()}};
  // The owner's six: when each note begins, hertz, seconds.
  settings["chimes"] = {
      {"ready", {{0.0, 1047, 0.09}, {0.11, 1319, 0.09}, {0.22, 1568, 0.09}, {0.33, 2093, 0.27}}},
      {"sleep", {{0.0, 2637, 0.12}, {0.14, 2349, 0.12}, {0.28, 2093, 0.15}, {0.45, 1568, 0.21}, {0.71, 1047, 0.42}}},
      {"about_to_move", {{0.0, 1568, 0.09}, {0.11, 1568, 0.09}, {0.22, 2093, 0.18}}},
      {"battery_low", {{0.0, 1245, 0.15}, {0.17, 1047, 0.24}, {0.67, 1245, 0.15}, {0.84, 1047, 0.24}}},
      {"must_lie_down", {{0.0, 2093, 0.21}, {0.23, 1568, 0.21}, {0.46, 1245, 0.21}, {0.69, 1047, 0.42}}},
      {"something_wrong",
       {{0.0, 1397, 0.09},
        {0.11, 1976, 0.09},
        {0.22, 1397, 0.09},
        {0.33, 1976, 0.09},
        {0.44, 1397, 0.09},
        {0.55, 1976, 0.18}}}};
  for (const char* name : {"leg_a", "leg_b", "leg_c", "hand"})
    settings["joint"][name] = {{"limits", {-1.0, 1.0}}, {"zero", 0.0}, {"offset", 3}};
  return settings;
}

std::vector<double> World::tones(Chime chime, int times) const {
  std::vector<double> all;
  for (int i = 0; i < times; ++i)
    for (const Note& note : robot.chimes.at(static_cast<std::size_t>(chime))) all.push_back(note.sound.pitch);
  return all;
}

TestBoard::TestBoard(const HandClock& clock, const Robot& robot)
    : servos(robot.joints.size()), clock_(clock), robot_(robot) {}

bool TestBoard::open(std::string& why_not) {
  ++opens;
  if (no_port) why_not = "no port";
  opened = !no_port;
  forget(~JointSet{});
  return opened;
}

bool TestBoard::on_data(EventSink& /*out*/) { return opened; }

void TestBoard::send(const SafeTargets& targets) {
  for (const SafeTargets::Target& target : targets.targets()) {
    Servo& servo = servos[target.joint];
    // Inside the limits, or on the way back from where the joint was found.
    const double begin = servo.holding ? servo.goal : servo.angle;
    const Joint& joint = robot_.joints[target.joint];
    const Range range = touch.contains(target.joint) ? touch.at(target.joint) : Range{joint.low, joint.high};
    REQUIRE(target.angle >= std::min(range.low, begin) - 1e-9);
    REQUIRE(target.angle <= std::max(range.high, begin) + 1e-9);
    if (!opened) continue;
    if (servo.sent != target.angle) servo.repeats = 2;  // as the real driver, which knows nothing of limp servos
    servo.sent = target.angle;
    if (servo.repeats == 0) continue;
    --servo.repeats;
    if (silent || servo.silent) continue;  // it neither answers nor obeys
    moves.push_back({clock_.now(), target.joint, target.angle, !servo.holding, !servo.read});
    if (power != Supply::on) continue;
    servo.goal = std::clamp(target.angle, servo.low, servo.high);
    servo.holding = true;
  }
}

void TestBoard::begin_round(const SafeTargets& targets, const ReadOrder& wanted) {
  send(targets);
  if (targets.targets().empty() && wanted.size() == 1) ++asked_before_round;
  answers_.clear();
  for (const Wanted& what : wanted) {
    if (static_cast<int>(answers_.size()) >= readings_in_round) break;
    answers_.push_back(what);
  }
}

std::optional<double> TestBoard::read(const Wanted& what) const {
  const Servo& servo = servos[what.joint];
  if (servo.silent || power == Supply::off || (servo.no_temperature && what.what == What::temperature))
    return std::nullopt;
  switch (what.what) {
    case What::position:
      return servo.angle + robot_.joints[what.joint].zero;
    case What::temperature:
      return servo.temperature;
    case What::voltage:
      return servo.voltage;
    case What::holding:
      return servo.holding ? 1 : 0;
    case What::offset:
      return servo.offset;
    case What::switch_off:
      return servo.switch_off;
    case What::limits:
      if (!servo.tells_limits) return std::nullopt;
      return servo.low + robot_.joints[what.joint].zero;
  }
  return std::nullopt;
}

void TestBoard::brake(const SafeTargets& targets) {
  ++brakes;
  send(targets);
}

void TestBoard::let_go(const JointSet& joints, const LimpPermit& /*permit*/) {
  releases.emplace_back(clock_.now(), joints);
  forget(joints);
  for (JointIndex j = 0; j < servos.size(); ++j)
    if (joints[j]) servos[j].read = false;
  if (silent) return;
  for (JointIndex j = 0; j < servos.size(); ++j)
    if (joints[j] && !servos[j].silent) servos[j].holding = false;  // a silent one does not obey either
}

void TestBoard::forget(const JointSet& joints) {
  for (JointIndex j = 0; j < servos.size(); ++j)
    if (joints[j]) servos[j].sent.reset();
}

void TestBoard::pass(double seconds, EventSink& out) {
  const Time now = clock_.now();
  for (JointIndex j = 0; j < servos.size(); ++j) {
    Servo& servo = servos[j];
    if (power == Supply::off) servo.holding = false;
    if (!servo.holding || servo.blocked) continue;
    const double step = 6.0 * seconds;
    servo.angle += std::clamp(servo.goal - servo.sag - servo.angle, -step, step);
    servo.angle = std::clamp(servo.angle, servo.least, servo.most);
  }
  if (silent || !opened) {
    answers_.clear();
    return;
  }
  if (std::exchange(stop_pressed_, false)) out.stop_button(now);
  if (now >= next_battery_) {
    next_battery_ = now + 1;
    out.heard(now);
    out.supply(power);
    if (power == Supply::on) out.battery(volts, now);
  }
  if (now >= next_imu_) {
    next_imu_ = now + 0.01;
    out.heard(now);
    if (!no_imu && power == Supply::on) out.imu({now, {0, 0, 0}, pull});
  }
  if (!answers_.empty()) {
    const Wanted what = answers_.front();
    answers_.pop_front();
    out.heard(now);
    if (what.what == What::position && !answers_lost && read(what)) servos[what.joint].read = true;
    out.reading({what.joint, what.what, answers_lost ? std::nullopt : read(what), now, answers_lost,
                 what.what == What::limits ? servos[what.joint].high + robot_.joints[what.joint].zero : 0});
  }
}

// ---------------------------------------------------------------- clients

json TestClient::ask(json command) {
  const std::int64_t id = next_id++;
  command["id"] = id;
  tell(std::move(command));
  return result(id);
}

void TestClient::tell(json command) {
  const std::string type = command.at("t");
  command["v"] = 1;
  const bool dated = type == "take" || type == "keep" || type == "arm" || type == "wish" || type == "stand" ||
                     type == "lie_down" || type == "motors_off" || type == "clear_stop" || type == "allow_assistant";
  if (dated && !command.contains("seen")) command["seen"] = world->round();
  const bool leased = type == "release" || type == "keep" || type == "arm" || type == "wish" || type == "stand" ||
                      (type == "lie_down" && !lease.empty());
  if (leased && !command.contains("lease")) command["lease"] = lease.empty() ? "ffffff" : lease;
  world->line(number, command.dump());
}

json TestClient::result(std::int64_t id) const {
  for (const json& message : world->heard[number])
    if (message["t"] == "result" && message.value("id", std::int64_t{-1}) == id) return message;
  return nullptr;
}

json TestClient::state() const {
  const auto& list = world->heard[number];
  for (auto entry = list.rbegin(); entry != list.rend(); ++entry)
    if ((*entry)["t"] == "state") return *entry;
  FAIL("no state yet");
  return nullptr;
}

std::vector<json> TestClient::events(const std::string& what) const {
  std::vector<json> found;
  for (const json& message : world->heard[number])
    if (message["t"] == "event" && (what.empty() || message["what"] == what)) found.push_back(message);
  return found;
}

bool TestClient::closed() const { return std::ranges::find(world->closed, number) != world->closed.end(); }

std::string TestClient::take(bool from_other) {
  json command = {{"t", "take"}};
  if (from_other) command["from_other"] = true;
  const std::int64_t id = next_id;
  ask(command);
  REQUIRE(world->until([&] { return !result(id).is_null(); }));
  const json answer = result(id);
  REQUIRE_MESSAGE(answer["ok"] == true, answer.dump());
  lease = answer["lease"];
  return lease;
}

void TestClient::arm() {
  const std::int64_t id = next_id;
  ask({{"t", "arm"}});
  REQUIRE(world->until([&] { return !result(id).is_null(); }));
  REQUIRE_MESSAGE(result(id)["ok"] == true, result(id).dump());
}

// ---------------------------------------------------------------- the world

World::World(const json& robot_file, const json& settings, std::filesystem::path where)
    : robot(make_robot(robot_file, settings)), board(clock, robot), folder(std::move(where)) {
  lay();
}

World::~World() {  // NOLINT(bugprone-exception-escape): a failure here should end the test
  // The Python models read every line later (tests/guard).
  const char* path = std::getenv("HEXODUS_GUARD_LINES");  // NOLINT(concurrency-mt-unsafe)
  if (path == nullptr) return;
  std::ofstream stream(path, std::ios::app);
  for (const auto& [number, list] : heard)
    for (const json& message : list) {
      const Door door = doors[number];
      constexpr std::array names = {"web", "ros", "service", "watch", "motion"};
      const std::string channel = std::string(names.at(static_cast<std::size_t>(door))) + ".sock.out";
      stream << json{{"channel", channel}, {"message", message}}.dump() << "\n";
    }
}

void World::lay() {
  for (JointIndex j = 0; j < board.servos.size(); ++j) {
    board.servos[j].angle = robot.joints[j].name == "hand" ? 0.1 : 0.7;
    board.servos[j].holding = false;
  }
}

void World::start() {
  core.reset();
  for (const auto& [number, door] : doors) closed.push_back(number);
  motion.reset();
  board.opened = false;
  notes = std::make_unique<Notes>(folder, boot);
  core = std::make_unique<Core>(robot, board, *this, *notes, Surroundings{boot, "0.1.0"});
}

void World::run(double seconds, double step) {
  const Time end = clock.time + seconds;
  while (clock.time < end - 1e-9) {
    clock.time += step;
    board.pass(step, *core);
    while (!unanswered_.empty() && motion) {
      const json round = unanswered_.front();
      unanswered_.pop_front();
      if (!motion_makes) continue;
      if (json plan = motion_makes(round); !plan.is_null()) motion->tell(std::move(plan));
    }
    for (int i = 0; i < 3 && clock.time >= core->next(); ++i) core->step(clock.time);
  }
}

bool World::until(const std::function<bool()>& condition, double seconds) {
  for (const Time end = clock.time + seconds; clock.time < end; run(0.005))
    if (condition()) return true;
  return condition();
}

TestClient World::join(Door door, const std::string& kind, const std::string& name, bool state) {
  TestClient client;
  client.world = this;
  client.number = ++last_;
  client.door = door;
  doors[client.number] = door;
  REQUIRE(core->connected(client.number, door, clock.time));
  json hello = {{"t", "hello"}};
  if (!kind.empty()) hello["kind"] = kind;
  if (!name.empty()) hello["name"] = name;
  if (!state) hello["state"] = false;
  client.tell(hello);
  REQUIRE(!heard[client.number].empty());
  REQUIRE(heard[client.number].front()["t"] == "hello");
  return client;
}

void World::line(ClientNumber client, const std::string& text) {
  const std::pair<ClientNumber, std::string> one{client, text};
  core->lines({&one, 1}, clock.time);
  for (int i = 0; i < 3 && clock.time >= core->next(); ++i) core->step(clock.time);
}

void World::send(ClientNumber client, const std::string& text, Kind /*kind*/) {
  json message = json::parse(text);
  if (motion && client == motion->number && message["t"] == "round") {
    unanswered_.push_back(message);
    rounds_for_motion.push_back(message);
  }
  heard[client].push_back(std::move(message));
}

void World::stand_up(TestClient& client) {
  if (client.lease.empty()) client.take();
  client.arm();
  REQUIRE(client.ask({{"t", "stand"}})["ok"] == true);
  for (int i = 0; i < 200 && (i < 2 || client.state()["status"] != "ready"); ++i) {
    client.tell({{"t", "keep"}});
    run(0.05);
  }
  REQUIRE(client.state()["status"] == "ready");
  REQUIRE(client.state()["posture"] == "standing");
}

void World::wish_for(TestClient& client, double seconds, json wish) {
  wish["t"] = "wish";
  for (const Time end = clock.time + seconds; clock.time < end; run(0.05)) client.tell(wish);
}

void World::start_motion() {
  motion = join(Door::motion);
  if (!motion_makes) motion_makes = [this](const json& round) { return make_plan(round); };
}

// Steps in place: leg_a swings while there is a speed, and comes back to 0 when there is none. The hand goes where the
// wish says. Every ending brings leg_a back to 0 within 0.4 s.
json World::make_plan(const json& round) {
  if (round["plans"] != true) return nullptr;
  const auto& names = robot.joints;
  const std::size_t count = names.size();
  Angles now(count);
  for (std::size_t j = 0; j < count; ++j)  // null: that servo let go
    now[j] = round[round["commanded"][j].is_null() ? "measured" : "commanded"][j];
  const auto& velocity = round["wish"]["velocity"];
  const bool walks = velocity[0] != 0.0 || velocity[1] != 0.0 || velocity[2] != 0.0;
  const auto next = [&](const Angles& from, double phase) {
    Angles to = from;
    const double goal = walks ? 0.2 * std::sin(phase) : 0;
    to[0] = from[0] + std::clamp(goal - from[0], -0.06, 0.06);
    if (!walks && std::abs(from[1]) + std::abs(from[2]) > 0.5) to[0] = from[0];  // it lies: nothing moves but the hand
    for (std::size_t j = 0; j < count; ++j)
      if (names[j].direct)
        to[j] = from[j] + std::clamp(round["wish"]["joints"][names[j].name].get<double>() - from[j], -0.1, 0.1);
    return to;
  };
  phase_ += 0.3;
  const Angles first = next(now, phase_);
  const Angles second = next(first, phase_ + 0.3);
  Angles rest = second;
  if (std::abs(second[1]) < 0.5) rest[0] = 0;
  const bool done = !walks && first == now && second == now && rest == now;
  json plan = {{"t", "plan"},
               {"for", round["round"].get<std::int64_t>() + 1},
               {"lease", round["lease"]},
               {"q1", first},
               {"q2", second},
               {"velocity_estimate", velocity},
               {"done", done}};
  double brake = 0.1;
  double end = 0.4;
  if (round.contains("end_by")) {  // as long as there is, and at rest when it is over
    const double left =
        static_cast<double>(round["end_by"].get<std::int64_t>() - round["round"].get<std::int64_t>() - 2) *
        robot.round_seconds;
    end = std::min(end, left);
    if (end < 0.1) return nullptr;
    brake = end / 2;
  }
  plan["ending"] = {{{"s", brake}, {"q", second}}, {{"s", end}, {"q", rest}}};
  return plan;
}

}  // namespace hexodus::guard
