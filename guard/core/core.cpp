#include "core/core.hpp"

#include <algorithm>
#include <cmath>
#include <limits>
#include <nlohmann/json.hpp>
#include <tuple>
#include <utility>

#include "core/way_down.hpp"
#include "errors.hpp"

namespace hexodus::guard {

using nlohmann::json;

namespace {

// Seconds; the numbers of 10.1 to 10.4.
constexpr double kBoardSilent = 0.25;
constexpr double kReopenAfter = 1;
constexpr double kPortEvery = 2;
constexpr double kFirstLook = 3;  // the longest wait for joints that do not answer, at the start and before arming
constexpr double kAtRest = 0.01;  // radians between two readings of a limp joint that rests
constexpr double kArrives = 0.2;  // after its last new target; a joint at full speed is about 0.1 s behind
constexpr double kLevelFor = 2;
constexpr double kSoundPerson = 5;  // the same after a person's stop
constexpr double kSpareAfter = 1;   // at rest, after which a servo should have arrived
constexpr double kInside = 1;       // s at least in which joints beyond their limits come inside
constexpr double kSame = 1e-4;      // radians: rounding on the way to the walking program and back
constexpr double kAssistantMoves = 10;
constexpr double kHelloWithin = 5;
constexpr double kNotesCount = 5;  // how old a walk may be that a restarted guard finishes
constexpr double kNoTemperatureLie = 30;
constexpr double kFlatFor = 300;
constexpr int kWarnAgain = 5;  // percent the charge must rise before a warning ends: under load it sinks and comes back
constexpr double kLowAgain = 300;
constexpr double kBetweenTunes = 0.4;
constexpr double kLetGoEvery = 0.3;
constexpr double kLetGoFor = 3;
constexpr double kHoldAgain = 1;  // longer than the time between two readings of a joint at rest
constexpr double kSupplyTold = 2.5;
constexpr double kSupplyOn = 0.2;  // motion data so much newer than any servo's answer: the supply is on
constexpr double kTiltCounts = 5;  // s without tilt data after which the last value refuses nothing any more
constexpr int kSilentReadings = 3;
constexpr double kMotionGone = 0.025;   // s; the board sends motion data every 0.01 s while it has the servo supply
constexpr double kMotionLate = 0.015;   // s; of 192,798 samples on a robot none came more than 0.0145 s after the last
constexpr double kAnswerWithin = 0.02;  // s; the driver gives up a question before that
constexpr int kMessagesPerRound = 20;
constexpr double kMissedRounds = 60;      // for so many at most a client's messages count after a pause
constexpr std::size_t kConnections = 16;  // for each socket
// Radians, 3 degrees. So far behind its target a servo may give all its force already (10.5).
constexpr double kPresses = 0.0524;

Party guard_itself() { return {"guard", "guard"}; }

int rank(const Party& by, std::string_view why) {  // who may replace whose stop
  if (by.kind == "button" || by.kind == "page" || (by.kind == "guard" && why == reason::restarted)) return 2;
  return 1;
}

bool by_heat(std::string_view why) {
  return why == reason::hot || why == reason::battery || why == reason::no_temperature;
}

}  // namespace

Core::Core(const Robot& robot, BoardDriver& driver, Outbox& out, Notes& notes, Surroundings around)
    : robot_(robot),
      driver_(driver),
      out_(out),
      notes_(notes),
      around_(std::move(around)),
      health_(robot),
      player_(robot),
      limiter_(robot),
      found_(notes.read(robot.joints.size())),
      limp_unasked_(robot.joints.size()),
      spared_(robot.joints.size()) {
  rounds_.set_first(found_.round);
  if (found_.stop) {  // at once, so that a stop in the first moments is weighed against it
    stopped_ = true;
    last_stop_ = found_.stop;
    will_ = found_.will;
  }
  ready_due_ = !found_.any;
  wish_.joints = player_.targets();
  for (const std::string& note : robot.notes) out_.log(note);
}

// ---------------------------------------------------------------- connections

bool Core::connected(ClientNumber number, Door door, Time now) {
  const auto count = std::ranges::count_if(clients_, [door](const auto& entry) { return entry.second.door == door; });
  if (static_cast<std::size_t>(count) >= (door == Door::motion ? 1 : kConnections)) return false;
  Client client;
  client.number = number;
  client.door = door;
  client.since = now;
  client.speaks = door != Door::web;
  switch (door) {
    case Door::ros:
      client.who = {"ros", "ros"};
      break;
    case Door::web:
      client.who = {"program", "web"};
      break;
    default:
      client.who = {"program", "program"};
      break;
  }
  clients_.emplace(number, client);
  return true;
}

void Core::disconnected(ClientNumber number, Time now) {
  const auto found = clients_.find(number);
  if (found == clients_.end()) return;
  clients_.erase(found);
  if (waiting_ && (waiting_->client == number || waiting_->assistant == number)) {
    if (waiting_->client == number) waiting_->id.reset();
    cancel_waiting({error::no_lease, {}, {}, {}}, now);
  }
  if (authority_.permission && authority_.permission->client == number) end_permission(reason::closed, now);
  if (authority_.holder && authority_.holder->client == number) lose_control(reason::closed, std::nullopt, now);
  if (lock_ == number) lock_.reset();
  if (line_owner_ == number) {
    line_owner_.reset();
    second_line_.clear();
  }
}

void Core::drop(ClientNumber number, Time now) {
  disconnected(number, now);
  out_.close(number);
}

void Core::line_too_long(ClientNumber number, Time now) {
  refused(number, std::nullopt, {error::bad_message, {}, {}, {}}, now);
  drop(number, now);
}

void Core::lines(std::span<const std::pair<ClientNumber, std::string>> lines, Time now) {
  std::vector<std::pair<ClientNumber, Parsed>> read;
  read.reserve(lines.size());
  for (const auto& [number, line] : lines) {
    const Client* client = find(number);
    if (client == nullptr) continue;
    read.emplace_back(number, line.size() < kMaxLine ? parse(client->door, line) : Parsed{});
    const auto& command = read.back().second.command;
    // A stop goes before all else, but in the name that its sender gave just before it.
    if (command && command->type == Type::hello && !client->greeted) introduce(*find(number), *command);
    if (command && command->type == Type::stop) stop(*find(number), *command, now);
  }
  // What came while this program was late was sent in more than one round.
  const int allowed = kMessagesPerRound * rounds_passed(now);
  for (const auto& [number, parsed] : read) {
    Client* client = find(number);
    if (client == nullptr) continue;
    if (++client->messages > allowed) {
      out_.log("a client of kind " + client->who.kind + " sent more than 20 messages in one round");
      drop(number, now);
      continue;
    }
    if (!parsed.command) {
      if (client->door == Door::motion) plan_fault_ = PlanFault{plan_check::malformed, {}};
      refused(number, parsed.id, {parsed.error.empty() ? error::bad_message : parsed.error, parsed.part, {}, {}}, now);
    } else if (parsed.command->type != Type::stop) {
      command(*client, *parsed.command, now);
    }
  }
}

Core::Client* Core::find(ClientNumber number) {
  const auto found = clients_.find(number);
  return found == clients_.end() ? nullptr : &found->second;
}

Core::Client* Core::motion_client() {
  for (auto& [number, client] : clients_)
    if (client.door == Door::motion && client.greeted) return &client;
  return nullptr;
}

// ---------------------------------------------------------------- what the driver tells

void Core::heard(Time now) {
  board_last_ = now;
  reopened_ = false;
  if (board_heard_) return;
  board_heard_ = true;
  board_since_ = now;
  out_.log("the control board answers");
  if (!started_) return;
  // Nothing goes on by itself: what the robot did meanwhile is not known. What was measured before counts no more.
  health_.board_returned(now);
  level_since_ = now;
  if (!stopped_) latch(guard_itself(), std::string(reason::board_silent), std::nullopt, now);
  status_ = Status::stopped;
}

void Core::reading(const Reading& reading) {
  health_.add(reading);
  if (!reading.value) {
    ++count_.readings_failed;
    if (!reading.lost) {
      mute_.set(reading.joint);
      if (health_.joint(reading.joint).should_hold) fell_silent_.set(reading.joint);
    }
    if (mute_.count() > 1 && reading.taken - health_.tilt.taken() > kMotionGone && !power_doubted_)
      doubt_power(reading.taken);
    if (asked_first_ == reading.joint) answered_first(reading);
    return;
  }
  mute_.reset();
  if (asked_first_ == reading.joint && reading.what == What::holding) answered_first(reading);
  // What a servo did not answer meanwhile says nothing about it, and whether it still holds must be asked anew.
  if (std::exchange(power_doubted_, false)) {
    health_.ask_again();
    look_until_ = reading.taken + kFirstLook;
  }
  const JointHealth& joint = health_.joint(reading.joint);
  if (reading.what == What::holding) {
    int& limp = limp_unasked_[reading.joint];
    limp = joint.should_hold && joint.holding == false ? limp + 1 : 0;
    // It has let go, so that need not be said again after a lost answer: arming may have read already where it is.
    if (!joint.should_hold && joint.holding == false) released_.reset(reading.joint);
    // One that nobody told to hold, as after a silence of the board: the robot no longer stands on it.
    if (!joint.should_hold && joint.holding == false && robot_.carrying[reading.joint]) stood_up_ = false;
  }
  if (reading.what == What::offset || reading.what == What::limits) {  // limits come first, or are told when they come
    for (JointIndex j = 0; j < robot_.joints.size(); ++j)
      if (!health_.joint(j).offset && health_.joint(j).failures < kSilentReadings) return;
    event(event::offsets, stored_in_servos(), reading.taken);
  }
}

json Core::stored_in_servos() const {
  json offsets = json::array();
  json limits = json::array();
  for (JointIndex j = 0; j < robot_.joints.size(); ++j) {
    const auto& [offset, stored] = std::tie(health_.joint(j).offset, health_.joint(j).stored_limits);
    offsets.push_back(offset ? json(*offset) : json());
    limits.push_back(stored ? json::array({stored->low, stored->high}) : json());
  }
  return {{"offsets", offsets}, {"stored_limits", limits}};
}

void Core::imu(const ImuSample& sample) {
  if (sample.taken - motion_last_ > kMotionLate) motion_missed_ = true;
  motion_last_ = sample.taken;
  health_.add(sample);
  mute_.reset();
  for (auto* list : {&imu_state_, &imu_motion_})
    if (list->size() < 64) list->push_back(sample);
}

void Core::battery(double volts, Time taken) {
  const auto& speed = wish_.velocity;
  const bool walks = armed_ && status_ == Status::moving && std::ranges::any_of(speed, [](double v) { return v != 0; });
  const Power& power = robot_.power;
  health_.battery.add(volts, taken,
                      walks                               ? power.drop_walking
                      : health_.force() == Force::holding ? power.drop_holding
                                                          : 0);
}

void Core::supply(Supply supply) {
  const Supply before = health_.supply();
  if (supply == before) return;
  const Time now = board_last_;
  health_.set_supply(supply, now);
  tilted_ = false;
  if (supply == Supply::not_known || (supply == Supply::on && before == Supply::not_known)) return;
  out_.log(supply == Supply::on ? "the servo supply is on" : "the servo supply is off");
  power_lost(now);
}

// The board measures the supply once a second, and a shorter loss of power it does not tell at all.
void Core::doubt_power(Time now) {
  if (health_.supply() == Supply::off) return;
  power_doubted_ = true;
  look_until_ = now + kSupplyTold;
  out_.log("servos and motion sensor fell silent together: as if their power was gone");
  power_lost(now);
}

// Servos that lost their power for some milliseconds are limp, and the next target would throw them back. Afterward
// nothing shows that: not their positions, and not whether they hold, because that target made them hold again. But
// motion data was missing meanwhile, or a servo was silent. After either one of them must first say that it still
// holds.
std::optional<JointIndex> Core::doubtful(Time now) const {
  const bool missed = health_.tilt.fresh(now) && (motion_missed_ || now - motion_last_ > kMotionLate);
  std::optional<JointIndex> silent;
  for (JointIndex j = 0; j < robot_.joints.size(); ++j) {
    const JointHealth& joint = health_.joint(j);
    if (!joint.should_hold) continue;
    // The first of all: its last target was the first on the wire, so it came while the power was still off.
    if (missed && joint.failures == 0) return j;
    if (!silent && fell_silent_[j] && !asked_[j] && joint.failures < kSilentReadings) silent = j;
  }
  return silent;
}

// True: the round waits, for some milliseconds, until that servo has answered. When nothing comes to three questions it
// goes on: a stop is part of it, and so are the rules for a silent board and for silent servos. The next round asks
// again.
bool Core::ask_first(Time now) {
  if (!started_ || now - std::max(board_last_, port_since_) > kBoardSilent || now - next_round_ > kBoardSilent) {
    asked_first_.reset();
    return false;
  }
  if (asked_first_ && now < asked_at_ + kAnswerWithin) return true;
  if (asked_first_) ++unanswered_;
  asked_first_.reset();
  if (unanswered_ >= kSilentReadings) return false;
  asked_first_ = doubtful(now);
  if (!asked_first_) return false;
  asked_at_ = now;
  driver_.begin_round({}, {{*asked_first_, What::holding}});
  return true;
}

void Core::answered_first(const Reading& reading) {
  const JointIndex j = reading.joint;
  asked_first_.reset();
  if (reading.lost) {  // it is asked again
    ++unanswered_;
    return;
  }
  asked_.set(j);
  const bool missed = motion_missed_ || reading.taken - motion_last_ > kMotionLate;
  const bool holds = reading.value && health_.joint(j).holding != false;
  if (holds) fell_silent_.reset(j);
  // A sound servo leaves a question open now and then, and without power the board would have no motion data. So while
  // that flows, one silent servo decides nothing: the next is asked. Two in a row may have lost their power all the
  // same.
  if (missed && !reading.value && reading.taken - motion_last_ <= kMotionLate && asked_.count() == 1) return;
  if (missed && !holds && !power_doubted_) {
    doubt_power(reading.taken);
  } else if (missed) {
    motion_missed_ = false;
    motion_last_ = reading.taken;
  } else if (reading.value && !holds) {
    limp_unasked_[j] = 2;  // it let go, and perhaps others on the same cable: each is asked now
    fell_silent_ |= told_to_hold();
    fell_silent_.reset(j);
  }
}

// Without power every servo let go. When it returns they are limp and wait for a target.
void Core::power_lost(Time now) {
  forget(all());
  if (!started_ || status_ == Status::not_known) return;
  cancel_waiting({error::supply_off, {}, {}, {}}, now);
  lose_control(reason::supply_off, std::nullopt, now);
  hold_everything();
  status_ = stopped_ ? Status::stopped : Status::watching;
}

void Core::stop_button(Time now) { latch({"button", "K1"}, std::string(reason::robot_button), std::nullopt, now); }

void Core::fault(Fault fault) {
  if (fault == Fault::bad_checksum) ++count_.bad_checksums;
}

void Core::port_gone(Time now) {
  port_open_ = false;
  port_next_ = now + kPortEvery;
  out_.log("the port of the control board has gone");
}

void Core::look_after_port(Time now) {
  const bool silent = port_open_ && now - std::max(board_last_, port_since_) > kReopenAfter;
  if (silent && !reopened_) {
    out_.log("the control board is silent; its port is opened again, once");
    reopened_ = true;
    port_open_ = false;
    port_next_ = now;
    driver_.close();
  }
  if (port_open_ || now < port_next_) return;
  std::string why;
  port_open_ = driver_.open(why);
  port_since_ = now;
  if (!port_open_) {
    port_next_ = now + kPortEvery;
    if (why != port_trouble_) out_.log(why);
  }
  port_trouble_ = why;
}

// ---------------------------------------------------------------- rounds

Time Core::next() const {
  if (asked_first_) return asked_at_ + kAnswerWithin;
  if (round_at_once_) return 0;
  Time due = next_round_;
  if (tell_motion_at_) due = std::min(due, *tell_motion_at_);
  if (status_ == Status::moving && authority_.holder) due = std::min(due, authority_.holder->wish_until);
  return due;
}

void Core::step(Time now) {
  look_after_port(now);
  // A wish that ends does so at its own time and not at the next round: the ending begins within the half second.
  const bool silent = status_ == Status::moving && authority_.holder && now >= authority_.holder->wish_until;
  if ((round_at_once_ || silent || now >= next_round_) && !ask_first(now)) begin_round(now, round_at_once_ || silent);
  if (tell_motion_at_ && now >= *tell_motion_at_) tell_motion(now);
}

int Core::rounds_passed(Time now) const {
  const double passed = std::round((now - rounds_.started()) / robot_.round_seconds);
  return static_cast<int>(std::clamp(passed, 1.0, kMissedRounds));
}

void Core::begin_round(Time now, bool at_once) {
  const double length = robot_.round_seconds;
  if (next_round_ > 0) {
    if (now - next_round_ > length) ++count_.rounds_late;
    count_.longest_round_us =
        std::max(count_.longest_round_us, static_cast<std::int64_t>((now - rounds_.started()) * 1e6));
  }
  next_round_ = !at_once && now - next_round_ < length ? next_round_ + length : now + length;
  round_at_once_ = false;
  in_round_ = true;
  asked_.reset();
  unanswered_ = 0;
  // Of a late round more may still wait in the socket: what it leaves over counts for this one.
  const int passed = rounds_passed(now);
  for (auto& [number, client] : clients_)
    client.messages = std::clamp(client.messages - kMessagesPerRound * passed, -kMessagesPerRound * (passed - 1), 0);
  rounds_.begin(now);

  expire(now);
  judge(now);
  pass_on_assistant(now);
  check_waiting(now);
  let_touch();
  const Angles before = player_.targets();
  JointSet joints = advance(now) & known_;
  joints |= spare(now);
  Angles wanted = player_.targets();
  for (JointIndex j = 0; j < wanted.size(); ++j) wanted[j] = told(j);

  JointSet changed;
  const SafeTargets safe =
      limiter_.check({rounds_.number(), wanted, joints}, health_, rounds_.number(), changed, player_.touch());
  JointSet moving;
  for (const SafeTargets::Target& target : safe.targets()) {
    health_.told_to_hold(target.joint, now);
    released_.reset(target.joint);
    if (changed[target.joint]) player_.set_target(target.joint, target.angle);
    moving[target.joint] = std::abs(player_.targets()[target.joint] - before[target.joint]) > 1e-6;
  }
  if (changed.any()) {
    JointIndex first = 0;
    while (!changed[first]) ++first;
    out_.log("the last check had to change a target of " + robot_.joints[first].name + ", " +
             std::string(text(status_)) + ", from " + std::to_string(before[first]) + " to " +
             std::to_string(wanted[first]) + "; the robot stops");
    latch(guard_itself(), std::string(reason::own_fault), first, now);
  }
  health_.targets(player_.targets());
  if (status_ == Status::moving || status_ == Status::lying_down) pushed_.reset();

  std::optional<Time> since;
  if (waiting_) since = waiting_->reads_from;
  const ReadOrder order = health_.order(now, since, to_pin_ | read_on_their_way(now), moving);
  if ((at_once || status_ == Status::settling) && !safe.targets().empty()) {
    driver_.brake(safe);
    driver_.begin_round({}, order);
  } else {
    driver_.begin_round(safe, order);
  }
  repeat_let_go(now);

  const bool walks = (status_ == Status::moving && playing_ == Playing::nothing) || status_ == Status::settling;
  notes_.round(rounds_.number(), now, walks && !restart_ending_ ? player_.ending() : std::nullopt);
  warn(now);
  tell_condition(now);
  play_on(now);
  tell_clients(now);
  tell_motion_at_ = at_once ? now : now + length / 2;
  show(now);
  in_round_ = false;
}

void Core::expire(Time now) {
  std::vector<ClientNumber> silent;
  for (const auto& [number, client] : clients_)
    if (!client.greeted && now - client.since > kHelloWithin) silent.push_back(number);
  for (const ClientNumber number : silent) drop(number, now);
  if (authority_.permission && now >= authority_.permission->until) end_permission(reason::permission_ended, now);
  const auto over = authority_.over(now, status_ == Status::moving);
  if (over.empty()) return;
  if (status_ == Status::moving && authority_.holder && authority_.holder->who.kind == "page" &&
      authority_.over(now, false).empty()) {
    // A Wi-Fi holds a message up now and then. The robot comes to rest as always, and only the next press moves it
    // again; but the person is still there, and need not take control anew.
    armed_ = false;
    settle(over, std::nullopt, now);
    return;
  }
  lose_control(over, std::nullopt, now);
}

// ---------------------------------------------------------------- the rules of 10.4

void Core::judge(Time now) {
  if (!started_) {
    if (board_heard_) finish_start(now);
    // Told to end so early: servos may hold, so it looks first, unless the board says nothing.
    const bool answers = port_open_ && now - std::max(board_last_, port_since_) <= kBoardSilent;
    if (ending_program_ && !started_ && !answers) ended_ = true;
    return;
  }
  if (board_heard_ && now - board_last_ > kBoardSilent) board_silent(now);
  if (status_ == Status::not_known) {
    if (ending_program_) ended_ = true;
    return;
  }
  judge_heat();
  judge_battery(now);
  judge_tilt(now);
  judge_joints(now);
  judge_lying(now);
  judge_nobody(now);
}

void Core::board_silent(Time now) {
  out_.log("the control board is silent");
  board_heard_ = false;
  cancel_waiting({error::board_not_known, {}, {}, {}}, now);
  end_permission(reason::board_silent, now);
  lose_control(reason::board_silent, std::nullopt, now);
  hold_everything();
  health_.ask_again();
  letting_go_.reset();
  // The last targets may not have arrived: no joint is judged by them, and the next movement begins where the
  // joints are found. The robot stands as it stood, if its servos say afterward that they hold (posture()).
  const bool stood_up = stood_up_;
  forget(all());
  stood_up_ = stood_up;
  status_ = Status::not_known;
}

void Core::hold_everything() {
  player_.hold();
  playing_ = Playing::nothing;
  armed_ = false;
  played_ending_ = false;
  lie_when_settled_ = false;
  last_plan_lease_.clear();
  then_.reset();
  end_by_.reset();
  restart_ending_.reset();
  sound_until_ = 0;
}

void Core::finish_start(Time now) {
  bool all_answered = true;
  bool looked = true;
  for (JointIndex j = 0; j < robot_.joints.size(); ++j) {
    const JointHealth& joint = health_.joint(j);
    const bool known = joint.position && joint.holding;
    all_answered = all_answered && known;
    looked = looked && (known || joint.failures >= kSilentReadings);
  }
  if (health_.supply() == Supply::not_known) looked = false;
  if (!looked && health_.supply() != Supply::off && now - board_since_ < kFirstLook) return;
  started_ = true;
  status_ = stopped_ ? Status::stopped : Status::watching;
  if (!found_.any) {
    if (all_answered && health_.holds() && posture() != Posture::lying && !person_stopped())
      latch(guard_itself(), std::string(reason::restarted), std::nullopt, now);
    return;
  }
  const bool in_time = found_.ending && now - found_.walked < kNotesCount && now >= found_.walked;
  if (!in_time || person_stopped() || !holds()) return;
  const Angles& from = found_.ending->from;
  // The driver keeps the last targets back while a question is open, so a joint may be one step behind them.
  for (JointIndex j = 0; j < robot_.joints.size(); ++j)
    if (!stands_at(j, from[j], health_.joint(j).holding == true, robot_.joints[j].speed * robot_.round_seconds)) return;
  for (JointIndex j = 0; j < robot_.joints.size(); ++j)
    if (health_.joint(j).holding == true) limiter_.resume(j, from[j]);
  // The feet may be in the air: finish the step (9.6). The notes go first, so it is played at most once.
  notes_.round(rounds_.number(), now, std::nullopt);
  out_.log("the guard was restarted while the robot walked; it finishes the step");
  restart_ending_ = found_.ending;
  settle_reason_ = reason::robot_restarted;
  settle_by_.reset();
  status_ = Status::settling;
  play(Chime::about_to_move, now);
  sound_until_ = now + kSoundShort;
}

void Core::judge_heat() {
  for (JointIndex j = 0; j < robot_.joints.size(); ++j) {
    const JointHealth& joint = health_.joint(j);
    if (!joint.judged_temperature || !joint.temperature) continue;
    const double limit = health_.lie_down_at(j);
    if (*joint.judged_temperature >= limit) locked_hot_.set(j);
    if (*joint.temperature <= limit - 15) locked_hot_.reset(j);
  }
}

void Core::judge_battery(Time now) {
  if (!robot_.power.battery) return;
  const auto volts = health_.battery.judged(now);
  if (volts) {
    if (*volts < robot_.power.refuse_walk) low_battery_ = true;
    if (*volts >= robot_.power.refuse_walk + 0.1) low_battery_ = false;
    if (*volts < robot_.power.lie_down) locked_battery_ = true;
    if (*volts >= robot_.power.unlock) locked_battery_ = false;
  }
  if (const auto charge = health_.battery.charge(now)) {
    if (*charge < robot_.battery_warning) warn_battery_ = true;
    if (*charge >= robot_.battery_warning + kWarnAgain) warn_battery_ = false;
  }
  const bool flat =
      volts && *volts < robot_.power.power_off && health_.force() == Force::limp && health_.supply() != Supply::off;
  if (!flat) {
    flat_since_.reset();
    flat_ = false;
  } else if (!flat_since_) {
    flat_since_ = now;
  } else if (!flat_ && now - *flat_since_ >= kFlatFor) {
    flat_ = true;
    play(Chime::must_lie_down, now);
  }
}

void Core::judge_tilt(Time now) {
  if (!health_.tilt.fresh(now)) {
    level_since_ = now;
    return;
  }
  if (health_.tilt.angle() <= robot_.max_tilt) {
    if (now - level_since_ >= kLevelFor) tilted_ = false;
    return;
  }
  tilted_ = true;
  level_since_ = now;
  // On its way down for heat, battery or the end of the program it goes on: nobody would watch it afterward.
  const bool lies = status_ == Status::lying_down;
  const bool halts = lies && !must_come_down() && lying_reason_ != reason::shutting_down;
  if (lies ? halts : !stopped_ && holds()) latch(guard_itself(), std::string(reason::tilted), std::nullopt, now);
}

bool Core::counts_as_tilted(Time now) const { return tilted_ && now - health_.tilt.taken() <= kTiltCounts; }

// A lie-down that no other fault may stop.
bool Core::must_come_down() const { return by_heat(lying_reason_) || phase_ == LyingPhase::release; }

void Core::judge_joints(Time now) {
  // A fault stops the robot, and also a lie-down that began while a stop was latched.
  const bool lies = status_ == Status::lying_down;
  const bool protecting = lies && must_come_down();
  // All servos silent at once: probably their supply was switched off, which the board tells within two seconds.
  // Not while motion data goes on: the board has none without that supply.
  const double silence = now - health_.last_answer();
  const bool perhaps_no_supply = (power_doubted_ || silence > 1.5 * robot_.round_seconds) && silence < kSupplyTold &&
                                 health_.tilt.taken() - health_.last_answer() < kSupplyOn;
  const bool still = status_ == Status::watching || status_ == Status::stopped || status_ == Status::ready;
  for (JointIndex j = 0; j < robot_.joints.size(); ++j) {
    const JointHealth& joint = health_.joint(j);
    const auto here = health_.holds_at(j);
    const bool off = here && std::abs(*here - player_.targets()[j]) > robot_.joints[j].blocked_at;
    // Somebody else gave the servos targets, as the ROSpider's board does while K2 is held: ours are sent again until
    // the joints stay. To a servo that only something presses this says nothing new, and it is judged as ever.
    if (still && off && known_[j] && joint.should_hold && joint.holding != false && !unheard_[j] &&
        now - joint.taken < 1.5 * robot_.round_seconds) {
      if (now >= hold_again_until_) out_.log(robot_.joints[j].name + " was moved at rest; every target is sent again");
      hold_again_until_ = now + kHoldAgain;
    }
    if (joint.failures == 0) known_silent_.reset(j);
    if (joint.failures > 0) {
      unheard_.set(j);
    } else if (unheard_[j]) {  // it answers again, but what it was told meanwhile did not arrive
      unheard_.reset(j);
      if (released_[j] && !joint.should_hold) {
        JointSet one;
        one.set(j);
        driver_.let_go(one, LimpPermit{});
        letting_go_.set(j);
        let_go_again_ = now + kLetGoEvery;
        let_go_tries_ = 0;
        continue;
      }
      const bool rests = status_ == Status::settling || status_ == Status::watching || status_ == Status::stopped;
      // One that only gives way a little under the weight keeps its target, or the robot would sink with each lost
      // answer.
      if (rests && joint.should_hold && (!joint.position || off) && now >= hold_again_until_) {
        to_pin_.set(j);  // no movement of its own: the next one begins where it is found
      } else {
        JointSet one;
        one.set(j);
        driver_.forget(one);  // sent again
      }
    }
    if (joint.failures >= kSilentReadings && !perhaps_no_supply && joint.answered && health_.supply() != Supply::off &&
        health_.force() != Force::limp) {
      // One that was silent before the lie-down began does not stop it: the others bring the robot down.
      if (!protecting && (!stopped_ || (lies && !known_silent_[j])))
        latch(guard_itself(), std::string(reason::joint_silent), j, now);
      known_silent_.set(j);
    }
    // Past its limits a joint is led to find its metal and no longer: pressing there ends sooner.
    const bool touches = player_.touch() && player_.touch()->joint == j && player_.beyond(j);
    if (health_.blocked(j, now,
                        touches ? std::min(kPresses, robot_.joints[j].blocked_at) : robot_.joints[j].blocked_at)) {
      health_.clear_errors(j);
      if (protecting) continue;
      to_pin_.set(j);
      out_.log(robot_.joints[j].name + " does not follow its target");
      // At rest it gives way to a hand: the servo is spared, and the next movement begins where the joint is.
      const bool gives_way = status_ == Status::watching || status_ == Status::ready;
      if (gives_way) pushed_.set(j);
      if (!gives_way && (!stopped_ || lies)) latch(guard_itself(), std::string(reason::joint_blocked), j, now);
    }
    if (limp_unasked_[j] >= 2) {  // it let go by itself, from heat or its supply
      limp_unasked_[j] = 0;
      JointSet one;
      one.set(j);
      forget(one);
      out_.log(robot_.joints[j].name + " let go by itself");
      if ((!stopped_ || lies) && !protecting) latch(guard_itself(), std::string(reason::joint_blocked), j, now);
    }
  }
}

std::string_view Core::must_lie(Time now, bool& limb_only) const {
  bool hot = false;
  bool unknown = false;
  limb_only = true;
  for (JointIndex j = 0; j < robot_.joints.size(); ++j) {
    const JointHealth& joint = health_.joint(j);
    if (joint.judged_temperature && *joint.judged_temperature >= health_.lie_down_at(j)) {
      hot = true;
      if (robot_.carrying[j]) limb_only = false;
    }
    if (robot_.joints[j].lie_down && joint.answered && health_.supply() == Supply::on &&
        health_.temperature_age(j, now) > kNoTemperatureLie)
      unknown = true;
  }
  if (hot) return reason::hot;
  limb_only = false;
  if (const auto volts = health_.battery.judged(now); robot_.power.battery && volts && *volts < robot_.power.lie_down)
    return reason::battery;
  return unknown ? reason::no_temperature : std::string_view{};
}

void Core::judge_lying(Time now) {
  // After a doubt about their power it waits until the servos have said whether they hold: limp ones stay limp.
  if (now < look_until_ && (power_doubted_ || health_.force() == Force::not_known)) return;
  if (!holds()) {
    if (ending_program_ && status_ != Status::lying_down) ended_ = true;
    return;
  }
  // What still holds was told a moment ago to let go: there is nothing to lie down.
  JointSet hold;
  for (JointIndex j = 0; j < robot_.joints.size(); ++j) hold[j] = health_.joint(j).holding != false;
  if (status_ != Status::lying_down && letting_go_.any() && (hold & ~letting_go_).none()) return;
  bool limb_only = false;
  const auto why = must_lie(now, limb_only);
  const bool asked = waiting_ && waiting_->what == Waiting::For::lie_down;  // it comes down for that
  if (!why.empty() && !will_.no_lying && !asked) {
    if (status_ == Status::moving) lose_control(why, std::nullopt, now);
    if (status_ == Status::ready || status_ == Status::watching || status_ == Status::stopped) {
      begin_lying(why, person_stopped() ? kSoundPerson : kSoundAlone, limb_only, now);
      return;
    }
  }
  if (!ending_program_ || (status_ != Status::watching && status_ != Status::stopped)) return;
  if (lay_before_end_) {  // somebody stopped it: the servos hold, and the program ends
    ended_ = true;
    return;
  }
  lay_before_end_ = true;
  begin_lying(reason::shutting_down, person_stopped() ? kSoundPerson : kSoundAlone, false, now);
}

void Core::judge_nobody(Time now) {
  // On an edge the robot would fall by lying down, so the time begins when it is level.
  const bool alone = !authority_.holder && !waiting_ && holds() && !person_stopped() && !ending_program_ && !tilted_ &&
                     (status_ == Status::watching || status_ == Status::stopped);
  if (!alone) {
    nobody_since_.reset();
    if (nobody_sounded_ && chime_ == Chime::sleep) silence();
    nobody_sounded_ = false;
    return;
  }
  const Time since = nobody_since_.value_or(now);
  nobody_since_ = since;
  if (!nobody_sounded_ && now - since >= lie_down_after_) {
    nobody_sounded_ = true;
    play(Chime::sleep, now, kSoundAlone);
  }
  if (now - since >= lie_down_after_ + kSoundAlone) begin_lying(reason::nobody, 0, false, now);
}

// ---------------------------------------------------------------- stop, lease, permission

bool Core::person_stopped() const {
  const StopRecord* stop = latched();
  return stop != nullptr && (rank(stop->by, stop->reason) >= 2 || will_.off.any());
}

void Core::latch(const Party& by, std::string why, std::optional<JointIndex> part, Time now) {
  // Every stop halts whatever moves. The rank decides only whose stop it is that must be cleared.
  const StopRecord* before = latched();
  const int weight = rank(by, why);
  const bool counts = before == nullptr || weight >= rank(before->by, before->reason);
  const bool halts = status_ == Status::lying_down && phase_ != LyingPhase::release;  // later the servos have let go
  // A stop begins a round of its own, so whoever has seen that round has seen the stop. Repeating it does not.
  if (!in_round_ && !stopped_) round_at_once_ = true;
  const StopRecord stop{rounds_.number() + (in_round_ ? 0 : 1), now, by, std::move(why), part};
  if (counts) {
    last_stop_ = stop;
    stopped_ = true;
    off_code_.reset();
  }
  if (halts && by_heat(lying_reason_) && weight >= 2) will_.no_lying = true;
  note_stop();
  // What was announced does not come. A stop by the robot itself says that something is wrong.
  if (chime_ == Chime::must_lie_down || chime_ == Chime::about_to_move || chime_ == Chime::sleep) silence();
  if (by.kind == "guard" && (before == nullptr || halts)) play(Chime::something_wrong, now);
  json more = {{"round", stop.round}, {"by", {{"kind", by.kind}, {"name", by.name}}}, {"reason", stop.reason}};
  if (part) more["part"] = robot_.joints[*part].name;
  if (counts || halts) event(event::stopped, more, now);
  cancel_waiting({error::stopped, {}, {}, {}}, now);
  end_permission(reason::stopped, now);
  lose_control(reason::stopped, by, now);
  lie_when_settled_ = false;
  switch (status_) {
    case Status::ready:
    case Status::watching:
      status_ = Status::stopped;
      break;
    case Status::lying_down:
      if (!halts) break;
      hold_everything();
      status_ = Status::stopped;
      break;
    default:
      break;
  }
}

void Core::clear_stop(Client& client, Time now) {
  stopped_ = false;
  will_.no_lying = false;
  tilted_ = false;  // when the sensor is silent, whoever clears the stop has seen that the robot stands level
  off_code_.reset();
  note_stop();
  status_ = Status::watching;
  event(event::stop_cleared, {{"by", {{"kind", client.who.kind}, {"name", client.who.name}}}}, now);
  give_control(client, now);
}

const Holder& Core::give_control(Client& client, Time now) {
  client.lost_reason.clear();
  client.lost_by.reset();
  assistant_done_ = false;
  event(event::control_taken,
        {{"client", client.number}, {"by", {{"kind", client.who.kind}, {"name", client.who.name}}}}, now);
  return authority_.give(client.number, client.who, now);
}

void Core::lose_control(std::string_view why, const std::optional<Party>& by, Time now) {
  if (authority_.holder) {
    const ClientNumber number = authority_.holder->client;
    authority_.end(why, by, now);
    if (Client* client = find(number)) {
      client->lost_reason = why;
      client->lost_by = by;
    }
    json more = {{"client", number}, {"reason", why}};
    if (by) more["by"] = {{"kind", by->kind}, {"name", by->name}};
    event(event::control_ended, more, now);
    if (waiting_ && waiting_->client == number && waiting_->what != Waiting::For::allow)
      cancel_waiting({error::no_lease, {}, {}, {}}, now);
  }
  assistant_waits_.reset();
  assistant_wish_.reset();
  assistant_moves_.reset();
  armed_ = false;
  if (status_ == Status::moving) settle(why, by, now);
  if (status_ == Status::ready) {
    status_ = Status::watching;
    hold_everything();
  }
}

void Core::end_permission(std::string_view why, Time now) {
  if (!authority_.permission) return;
  const ClientNumber number = authority_.permission->client;
  authority_.permission.reset();
  event(event::permission_ended, {{"client", number}, {"reason", why}}, now);
  if (authority_.holder && authority_.holder->client == number && why != reason::stopped)
    lose_control(why == reason::closed || why == reason::lay_down ? why : reason::permission_ended, std::nullopt, now);
}

void Core::settle(std::string_view why, const std::optional<Party>& by, Time now) {
  settle_reason_ = why;
  settle_by_ = by;
  if (playing_ != Playing::nothing) {  // a stored list halts where it is
    settled(now);
    return;
  }
  player_.begin_ending();
  status_ = Status::settling;
  end_by_.reset();
  if (!in_round_) round_at_once_ = true;
}

void Core::settled(Time now) {
  if (played_ending_) {
    json more = {{"reason", settle_reason_}};
    if (settle_by_) more["by"] = {{"kind", settle_by_->kind}, {"name", settle_by_->name}};
    event(event::ending_played, more, now);
  }
  const bool lie = lie_when_settled_;
  hold_everything();
  status_ = stopped_ ? Status::stopped : Status::watching;
  if (lie && !stopped_) begin_lying("", notice(), false, now);
}

// ---------------------------------------------------------------- commands that wait

void Core::start_waiting(Waiting waiting, Time now) {
  if (waiting.settles && status_ != Status::settling) {
    waiting.settles = false;
    if (waiting.what == Waiting::For::allow) waiting.reads_from = now;
  }
  waiting_ = waiting;
  if (!waiting.settles && !waiting.reads_from) finish_waiting(now);
}

void Core::check_waiting(Time now) {
  if (!waiting_) return;
  if (waiting_->settles) {
    if (status_ == Status::settling) return;
    waiting_->settles = false;
    if (waiting_->what == Waiting::For::allow) waiting_->reads_from = now;
  }
  if (waiting_->reads_from) {
    std::optional<JointIndex> missing;
    for (JointIndex j = 0; j < robot_.joints.size(); ++j) {
      const JointHealth& joint = health_.joint(j);
      if (joint.taken > *waiting_->reads_from) continue;
      if (waiting_->what == Waiting::For::lie_down && does_without(j)) continue;
      if (!missing || joint.failures >= kSilentReadings) missing = j;
      if (joint.failures >= kSilentReadings) break;
    }
    if (missing) {
      const JointHealth& joint = health_.joint(*missing);
      if (joint.failures < kSilentReadings && now - *waiting_->reads_from < kFirstLook) return;
      cancel_waiting({joint.answered ? error::joint_silent : error::part_missing, robot_.joints[*missing].name, {}, {}},
                     now);
      return;
    }
    // What a servo has stored says where the joint will be once it holds. One that does not tell it is no reason to
    // refuse; it is waited for once.
    if (waiting_->what != Waiting::For::clear_stop && waiting_->seen.empty() && !health_.limits_read() &&
        now - *waiting_->reads_from < kFirstLook)
      return;
    if (const auto moving = waiting_->what == Waiting::For::clear_stop ? std::nullopt : still_moving(*waiting_, now)) {
      if (now - waiting_->first_seen < kFirstLook) {
        waiting_->reads_from = now;  // once more
      } else {
        cancel_waiting({error::joint_moving, robot_.joints[*moving].name, {}, {}}, now);
      }
      return;
    }
  }
  finish_waiting(now);
}

// A limp joint may fall for a while, as the limb does after a lie-down. Told to hold where it was read, it would be
// pulled back with full force. So it must be read twice at the same place.
std::optional<JointIndex> Core::still_moving(Waiting& waiting, Time now) const {
  Angles before = std::move(waiting.seen);
  waiting.seen.clear();
  std::optional<JointIndex> moving;
  for (JointIndex j = 0; j < robot_.joints.size(); ++j) {
    const JointHealth& joint = health_.joint(j);
    waiting.seen.push_back(joint.position.value_or(0));
    if (!joint.should_hold && (before.empty() || std::abs(before[j] - waiting.seen[j]) > kAtRest)) moving = j;
  }
  if (before.empty()) waiting.first_seen = now;
  return moving;
}

void Core::cancel_waiting(const Refusal& why, Time now) {
  if (!waiting_) return;
  const Waiting waiting = *waiting_;
  waiting_.reset();
  refused(waiting.client, waiting.id, why, now);
}

void Core::finish_waiting(Time now) {
  if (!waiting_) return;
  const Waiting waiting = *waiting_;
  waiting_.reset();
  Client* client = find(waiting.client);
  Refusal why;
  json more = json::object();
  switch (waiting.what) {
    case Waiting::For::take:
      more["lease"] = give_control(*client, now).lease;
      break;
    case Waiting::For::arm:
      why = refuse(Action::arm);
      if (why || !adopt_targets(why, false, now)) break;
      if (authority_.holder) arm(*authority_.holder, now);
      break;
    case Waiting::For::lie_down:
      why = refuse(Action::lie_down);
      if (why || !adopt_targets(why, true, now)) break;
      begin_lying("", notice(), false, now);
      break;
    case Waiting::For::clear_stop:
      why = refuse(Action::clear_stop);
      if (why) break;
      clear_stop(*client, now);
      if (authority_.holder) more["lease"] = authority_.holder->lease;
      break;
    case Waiting::For::allow: {
      why = refuse(Action::arm);
      if (why || !adopt_targets(why, false, now)) break;
      Client& assistant = *find(waiting.assistant);
      const Holder& holder = give_control(assistant, now);
      arm(holder, now);
      authority_.permission = Permission{assistant.number, now + kPermissionSeconds};
      const json by = {{"kind", client->who.kind}, {"name", client->who.name}};
      event(event::permission_given, {{"client", assistant.number}, {"until", now + kPermissionSeconds}, {"by", by}},
            now);
      event(event::control_given, {{"client", assistant.number}, {"lease", holder.lease}, {"by", by}}, now);
      break;
    }
  }
  if (why) {
    refused(waiting.client, waiting.id, why, now);
  } else {
    answer(waiting.client, waiting.id, more, now);
  }
}

// A robot that some servos hold up comes down on those that answer, as when it lies down by itself.
bool Core::does_without(JointIndex joint) const {
  return health_.joint(joint).failures >= kSilentReadings && health_.force() != Force::limp;
}

// A servo that holds gives way under its load, on a floor by 0.07 rad. Were it told to stay there, it would give way
// from there again, and the robot would sink with every arming. Only beyond `blocked_at` something else moved it.
bool Core::stands_at(JointIndex joint, double target, bool holds, double behind) const {
  const Joint& j = robot_.joints[joint];
  const auto& position = health_.joint(joint).position;
  return position &&
         std::abs(*position - target) <= (holds ? std::max(j.keep_within, j.blocked_at) : j.keep_within) + behind;
}

bool Core::adopt_targets(Refusal& why, bool to_lie_down, Time now) {
  Angles angles = player_.targets();
  for (JointIndex j = 0; j < robot_.joints.size(); ++j) {
    const Joint& joint = robot_.joints[j];
    const auto measured = health_.holds_at(j);
    if (!measured) {
      if (to_lie_down && does_without(j)) continue;
      why = {error::joint_silent, joint.name, {}, {}};
      return false;
    }
    const bool holds = health_.joint(j).should_hold && health_.joint(j).holding != false && !to_pin_[j];
    if (!known_[j] || !stands_at(j, angles[j], holds)) angles[j] = *measured;
    if (to_lie_down) continue;  // from where it is: the way down leads inside
    const double inside = std::clamp(angles[j], joint.low, joint.high);
    // Bumped far out of its range is no reason to refuse: held where it is, standing up or lying down brings it inside.
    if (std::abs(angles[j] - inside) <= joint.keep_within) angles[j] = inside;
  }
  player_.hold();
  known_ = all();
  for (JointIndex j = 0; j < robot_.joints.size(); ++j) {
    player_.set_target(j, angles[j]);
    known_[j] = health_.joint(j).position.has_value();
  }
  will_.off.reset();
  tilted_ = false;
  note_stop();
  letting_go_.reset();
  to_pin_.reset();
  pinned_.reset();
  pushed_.reset();
  for (JointIndex j = 0; j < robot_.joints.size(); ++j) {
    if (!known_[j]) continue;
    if (health_.joint(j).holding != true) wake(j);
    health_.told_to_hold(j, now);
    health_.clear_errors(j);  // they belong to the targets before
  }
  return true;
}

// A joint that is held beyond its limits, or one of two too near each other. The next movement brings it inside first
// (10.3, rule 9). A gripper is none: it comes inside with the next wish. Nor is a joint that a wish sent there.
std::optional<JointIndex> Core::outside() const {
  const Angles& at = player_.targets();
  for (JointIndex j = 0; j < robot_.joints.size(); ++j)
    if (!robot_.grippers[j] && known_[j] && !(player_.touch() && player_.touch()->joint == j) &&
        (at[j] < robot_.joints[j].low - kSame || at[j] > robot_.joints[j].high + kSame))
      return j;
  for (const PairLimit& pair : robot_.pairs)
    if (known_[pair.first] && known_[pair.second] &&
        pair.a * at[pair.first] + pair.b * at[pair.second] > pair.max + 2 * kSame)
      return pair.first;
  return std::nullopt;
}

double Core::told(JointIndex joint) const {
  const Joint& j = robot_.joints[joint];
  const double target = player_.targets()[joint];
  return std::clamp(target + spared_[joint].by, std::min(target, j.low), std::max(target, j.high));
}

// A servo that stands a count or two short of its target pushes for ever and gets hot. At rest an arm joint is told to
// stay where it stands. Only the servo learns that: for everybody else the target remains what was asked for, and the
// distance is measured from there. So the arm cannot creep, however often this happens: a joint is never told to be
// farther than `keep_within` from what was asked for. If its load draws it down farther, it gets its target back, and
// keeps it until another one is asked for.
JointSet Core::spare(Time now) {
  JointSet send;
  for (JointIndex j = 0; j < robot_.joints.size(); ++j) {
    if (!robot_.spared[j]) continue;
    Spared& spared = spared_[j];
    const JointHealth& joint = health_.joint(j);
    const double target = player_.targets()[j];
    if (!known_[j] || !joint.should_hold || joint.holding != true || !joint.position) {
      spared = {target, now};
      continue;
    }
    if (std::abs(target - spared.asked) > kSame) {  // on its way: `by` stays, so that the step is as planned
      spared.asked = target;
      spared.since = now;
      spared.tried = false;
      continue;
    }
    if (!spared.tried) spared.by = 0;  // what is left from the target before
    send.set(j);                       // the driver sends only what is new
    if (now - spared.since < kSpareAfter || joint.taken <= spared.since || joint.taken == spared.seen_at) continue;
    const double off = *joint.position - target;
    const bool rests = spared.seen_at > spared.since && std::abs(*joint.position - spared.seen) < kSame;
    spared.seen = *joint.position;
    spared.seen_at = joint.taken;
    if (spared.tried) {
      if (std::abs(off) > robot_.joints[j].keep_within) spared.by = 0;
    } else if (rests && std::abs(off) > kRounding && std::abs(off) <= robot_.joints[j].keep_within) {
      spared.by = off;
      spared.tried = true;
    }
  }
  return send;
}

// The servo may be limp: its next target must reach it, even if it is the one it had.
void Core::wake(JointIndex joint) {
  JointSet one;
  one.set(joint);
  health_.told_to_let_go(one);
  limiter_.forget(one);
  driver_.forget(one);
}

// These servos let go by themselves: their targets count no more.
void Core::forget(const JointSet& joints) {
  health_.told_to_let_go(joints);
  limiter_.forget(joints);
  driver_.forget(joints);
  known_ &= ~joints;
  to_pin_ &= ~joints;
  pinned_ &= ~joints;
  pushed_ &= ~joints;
  fell_silent_ &= ~joints;
  if ((joints & robot_.carrying).any()) stood_up_ = false;
}

void Core::arm(const Holder& holder, Time now) {
  armed_ = true;
  status_ = Status::ready;
  last_plan_lease_ = holder.lease;
  gave_up_plans_ = false;
  used_ = Player::Used::none;
  plan_fault_.reset();
  wish_ = WishInForce{};
  wish_.joints = player_.targets();
  wish_told_.reset();
  authority_.command(now);
  event(event::armed, {{"client", holder.client}}, now);
}

void Core::pass_on_assistant(Time now) {
  if (assistant_waits_ && now >= *assistant_waits_) {
    assistant_waits_.reset();
    if (status_ == Status::ready && authority_.holder && now < authority_.holder->wish_until && assistant_wish_) {
      const auto [wish, command] = *assistant_wish_;
      if (!begin_tidy(command)) {
        wish_ = wish;
        wish_told_.reset();
        status_ = Status::moving;
        misses_ = 0;
        assistant_moves_ = now;
      }
    }
    assistant_wish_.reset();
  }
  if (assistant_moves_ && now - *assistant_moves_ >= kAssistantMoves && !assistant_done_) {
    assistant_done_ = true;
    wish_.velocity = {};
    wish_.leg.clear();
    wish_.touch.reset();
    wish_.joints = player_.targets();
    wish_told_.reset();
  }
}

// ---------------------------------------------------------------- the state machine

JointSet Core::all() const {
  JointSet set;
  for (JointIndex j = 0; j < robot_.joints.size(); ++j) set.set(j);
  return set;
}

JointSet Core::told_to_hold() const {
  JointSet set;
  for (JointIndex j = 0; j < robot_.joints.size(); ++j) set[j] = health_.joint(j).should_hold;
  return set;
}

JointSet Core::advance(Time now) {
  switch (status_) {
    case Status::moving:
      return advance_moving(now);
    case Status::ready:
      if (now < hold_again_until_) driver_.forget(told_to_hold());
      pin_pushed(now);
      return advance_ready();
    case Status::settling:
      return advance_settling(now);
    case Status::lying_down:
      return advance_lying(now);
    case Status::watching:
    case Status::stopped:
      pin_pushed(now);
      if (now >= hold_again_until_) return pinned_;
      driver_.forget(known_ & told_to_hold());
      return known_ & told_to_hold();
    case Status::not_known:
      break;
  }
  return {};
}

// What was found far from its target stays where it is from now on, or at its limit.
void Core::pin_pushed(Time now) {
  for (JointIndex j = 0; j < robot_.joints.size(); ++j) {
    const JointHealth& joint = health_.joint(j);
    const auto measured = health_.holds_at(j);
    if (!to_pin_[j] || !measured) continue;
    // Something may push it: only a reading of the last round tells where it is, or the last one of a silent servo.
    if (now - joint.taken > 1.5 * robot_.round_seconds && joint.failures < kSilentReadings) continue;
    const double target = player_.targets()[j];
    player_.set_target(
        j, std::clamp(*measured, std::min(target, robot_.joints[j].low), std::max(target, robot_.joints[j].high)));
    health_.clear_errors(j);  // they belong to the target before
    pinned_.set(j);
    known_.set(j);
    to_pin_.reset(j);
    if (status_ != Status::ready) continue;
    player_.hold();  // a plan made before would lead it back
    wish_.joints[j] = player_.targets()[j];
    wish_told_.reset();
  }
}

JointSet Core::advance_moving(Time now) {
  if (then_) {
    if (player_.finished())
      end_tidy(now);
    else
      player_.next(rounds_.number());
    return all();
  }
  if (playing_ == Playing::stand) {
    if (now < sound_until_) return all();
    if (sound_until_ >= 0) {
      sound_until_ = -1;
      if (folds_ == Playing::nothing)
        player_.play(player_.list(robot_.stand));
      else
        fold();
    }
    if (!player_.finished()) {
      player_.next(rounds_.number());
      return all();
    }
    if (std::exchange(folds_, Playing::nothing) != Playing::nothing && rises_) {
      player_.play(player_.list(robot_.stand));
      return all();
    }
    const bool rose_now = !stood_up_;
    stood_up_ = true;
    if (rose_now && lift_limb()) return all();
    hold_still();
    authority_.forget_wish();
    event(event::stood_up, json::object(), now);
    return all();
  }
  const bool fresh = player_.waiting().has_value();
  const bool rests = player_.waiting_plan_rests();
  used_ = player_.next(rounds_.number());
  misses_ = fresh ? (used_ == Player::Used::first ? 0 : 1) : misses_ + 1;
  if (misses_ > 0) ++count_.plans_missed;
  if (misses_ == 2) ++count_.held_up;  // the ending begins: a walk brakes, and a plan in time sets it going again
  const auto& plan = player_.plan();
  if (plan && (used_ == Player::Used::first || used_ == Player::Used::second)) {
    const double turned = moved_[2] + plan->velocity[2] * robot_.round_seconds / 2;
    const double x = plan->velocity[0] * robot_.round_seconds;
    const double y = plan->velocity[1] * robot_.round_seconds;
    moved_[0] += x * std::cos(turned) - y * std::sin(turned);
    moved_[1] += x * std::sin(turned) + y * std::cos(turned);
    moved_[2] += plan->velocity[2] * robot_.round_seconds;
  }
  if (used_ == Player::Used::ending) played_ending_ = true;
  if (misses_ >= 3) {
    gave_up_plans_ = true;
    const bool own = plan_fault_ && plan_fault_->check == plan_check::own_body;
    latch(guard_itself(), std::string(own ? reason::own_body : reason::walking_silent), std::nullopt, now);
    return all();
  }
  // `done` is believed only when nothing changes any more, and when the plan answers the present wish.
  if (used_ == Player::Used::first && rests && plan && plan->done && wish_told_ && plan->round > *wish_told_) {
    status_ = Status::ready;
    played_ending_ = false;
    assistant_moves_.reset();
  }
  return all();
}

// What must come back to its place before a movement. `body`: legs will move. `walk`: they walk, and no joint of the
// arm has a target of its own.
std::vector<Step> Core::tidy(bool body, bool walk) {
  const Angles& at = player_.targets();
  if (at == tidied_) return {};
  std::vector<Step> way;
  bool limb = false;
  for (JointIndex j = 0; j < robot_.joints.size(); ++j)
    limb = limb || (robot_.joints[j].direct && !robot_.grippers[j] && known_[j] &&
                    (at[j] < robot_.joints[j].low - kSame || at[j] > robot_.joints[j].high + kSame));
  if (walk && !limb && limb_away())  // in the way of the legs
    limb = std::ranges::any_of(player_.body().near(at, kRoomToWalk),
                               [&](std::size_t part) { return player_.body().swings(part); });
  if (limb) way = limb_home();
  if (body && posture() == Posture::standing && !stands_flat(robot_, at)) {
    const std::vector<Step> feet = feet_home(robot_, at, ~known_);
    way.insert(way.end(), feet.begin(), feet.end());
  }
  if (way.empty() && outside()) way.push_back({kInside, {}});
  return way;
}

// After a stored motion: at rest where it is, ready for the next wish.
void Core::hold_still() {
  player_.hold();
  playing_ = Playing::nothing;
  sound_until_ = 0;
  status_ = Status::ready;
  wish_.joints = player_.targets();
  wish_told_.reset();
}

// Whether the limb is farther from where it rests than it sinks when it is limp.
bool Core::limb_away() const {
  for (const Step& step : robot_.rest_limb)
    for (const auto& [j, angle] : step.joints)
      if (std::abs(angle - player_.targets()[j]) > robot_.posture_within) return true;
  return false;
}

// The way to where the limb rests. From far away it rises first: it may lie on the floor, or on the robot.
std::vector<Step> Core::limb_home() const {
  std::vector<Step> way;
  if (limb_away()) way = robot_.raise_limb;
  way.insert(way.end(), robot_.rest_limb.begin(), robot_.rest_limb.end());
  return way;
}

// Before standing up: the same lists, just as slow, as when it lies down.
void Core::fold() {
  std::vector<Step> way;
  if (!rises_)
    way = tidy(true, false);
  else if (folds_ == Playing::rest_limb || limb_away())
    way = limb_home();
  if (folds_ == Playing::lie_down) {
    const std::vector<Step> down = way_down(robot_, player_.targets(), ~known_);
    way.insert(way.end(), down.begin(), down.end());
  }
  player_.play(player_.list(way));
}

// While its servos were off the limb may have sunk, in front of the lidar for example. False: it rests, there is none,
// or a servo of it is off.
bool Core::lift_limb() {
  bool sank = false;
  for (const Step& step : robot_.rest_limb)
    for (const auto& [j, angle] : step.joints) {
      if (!known_[j]) return false;
      sank = sank || std::abs(angle - player_.targets()[j]) > robot_.joints[j].keep_within;
    }
  if (sank) player_.play(player_.list(robot_.rest_limb));
  return sank;
}

JointSet Core::advance_ready() {
  used_ = Player::Used::none;
  if (!player_.waiting()) return all();
  if (player_.waiting_plan_rests()) {
    used_ = player_.next(rounds_.number());
    return all();
  }
  // A plan that moves needs a wish that counts. Without one nothing moves.
  const Time now = rounds_.started();
  if (authority_.holder && now < authority_.holder->wish_until && !assistant_waits_) {
    status_ = Status::moving;
    misses_ = 0;
    if (authority_.holder->who.kind == "assistant") assistant_moves_ = now;
    return advance_moving(now);
  }
  player_.drop_next();
  return all();
}

JointSet Core::advance_settling(Time now) {
  if (restart_ending_) {
    if (now < sound_until_) return {};
    known_ = all();
    player_.play(*restart_ending_);
    restart_ending_.reset();
  }
  if (!end_by_) end_by_ = rounds_.number() + std::max<RoundNumber>(player_.left(), 1) - 1;
  if (player_.finished()) {
    settled(now);
    return known_;
  }
  used_ = player_.next(rounds_.number());
  if (used_ == Player::Used::ending || used_ == Player::Used::list) {
    playing_ = Playing::ending;
    played_ending_ = true;
  } else {
    playing_ = Playing::nothing;
  }
  return all();
}

void Core::begin_lying(std::string_view why, double seconds, bool limb_only, Time now) {
  lying_reason_ = why;
  json more = {{"reason", why.empty() ? std::string(reason::asked) : std::string(why)}};
  if (why.empty() && lying_by_) more["by"] = {{"kind", lying_by_->kind}, {"name", lying_by_->name}};
  if (!why.empty()) {
    end_permission(why, now);
    lose_control(why, std::nullopt, now);
  }
  cancel_waiting({error::busy, {}, {}, {}}, now);
  if (why.empty() && std::exchange(will_.no_lying, false)) note_stop();  // somebody asked for it
  hold_everything();
  // A joint that was silent or held back catches up now. What it missed before is not a fault of this movement.
  for (JointIndex j = 0; j < robot_.joints.size(); ++j) health_.clear_errors(j);
  nobody_since_.reset();
  nobody_sounded_ = false;  // so that its end does not silence the melody of this
  off_code_.reset();
  status_ = Status::lying_down;
  phase_ = LyingPhase::sound;
  lying_since_ = now;
  phase_until_ = now + seconds;
  rest_limb_first_ = limb_only;
  const Chime chime = why.empty() ? Chime::about_to_move : by_heat(why) ? Chime::must_lie_down : Chime::sleep;
  if (seconds > 0) play(chime, now, seconds);
  event(event::lying_down, more, now);
}

bool Core::far_from_target(JointIndex joint) const {
  const auto& position = health_.joint(joint).position;
  return position && std::abs(*position - player_.targets()[joint]) > robot_.joints[joint].blocked_at;
}

// Before a lie-down: joints that seem far from their targets, but were read while they were still on their way. By now
// they have gone on, and a target where they were would throw them back. So they are read once more, at rest.
JointSet Core::read_on_their_way(Time now) const {
  JointSet joints;
  if (status_ != Status::lying_down || phase_ != LyingPhase::sound || now - lying_since_ > kFirstLook) return joints;
  for (JointIndex j = 0; j < robot_.joints.size(); ++j) {
    const JointHealth& joint = health_.joint(j);
    joints[j] = known_[j] && joint.should_hold && joint.holding != false && joint.failures < kSilentReadings &&
                far_from_target(j) && joint.taken < lying_since_ + kArrives;
  }
  return joints;
}

// Which stored list comes next. A robot that lies already only rests its limb: the list would first raise the body.
void Core::play_lying() {
  const bool lies = posture() == Posture::lying;
  if (playing_ == Playing::nothing) {
    // Servos of which no target is known, that do not hold, or that are far from their target, start from where they
    // are: the way down is worked out from where the feet stand.
    for (JointIndex j = 0; j < robot_.joints.size(); ++j) {
      const JointHealth& joint = health_.joint(j);
      const auto here = health_.holds_at(j);
      if (!here) continue;
      if (known_[j] && joint.should_hold && joint.holding != false && !far_from_target(j)) continue;
      if (will_.off[j]) continue;  // a person turned it off, perhaps to free something: the others bring the robot down
      if (joint.holding != true) wake(j);
      player_.set_target(j, *here);
      health_.clear_errors(j);  // they belong to the target before
      known_.set(j);
    }
    // The list of lying down moves the whole limb at once. One that lies on the floor could push into it.
    if (posture() == Posture::other && limb_away()) rest_limb_first_ = true;
    if (lies || rest_limb_first_) {
      playing_ = Playing::rest_limb;
      player_.play(player_.list(posture() == Posture::standing ? robot_.rest_limb : limb_home()));
      if (lies) rest_limb_first_ = false;
      return;
    }
  }
  playing_ = Playing::lie_down;
  rest_limb_first_ = false;
  stood_up_ = false;
  JointSet weak = ~known_;
  for (JointIndex j = 0; j < robot_.joints.size(); ++j)
    if (health_.joint(j).failures >= kSilentReadings) weak.set(j);
  player_.play(player_.list(way_down(robot_, player_.targets(), weak)));
}

JointSet Core::advance_lying(Time now) {
  if (phase_ == LyingPhase::sound) {
    // Who holds goes on holding; who is limp waits until it has a target where it is.
    if (now < phase_until_ || read_on_their_way(now).any()) return told_to_hold();
    phase_ = LyingPhase::motion;
    play_lying();
    return all();  // first every joint takes hold where it is
  }
  if (phase_ == LyingPhase::motion) {
    if (player_.finished() && playing_ == Playing::rest_limb && rest_limb_first_) play_lying();
    if (!player_.finished()) {
      player_.next(rounds_.number());
      return all();
    }
    phase_ = LyingPhase::release;
    phase_until_ = now + kLetGoFor;
    let_go(all(), now);
    return {};
  }
  const bool limp = health_.supply() == Supply::off || (letting_go_.none() && health_.force() == Force::limp);
  if (!limp && now < phase_until_) return {};
  if (!limp) out_.log("not every servo says that it has let go");
  json more = {{"reason", lying_reason_.empty() ? std::string(reason::asked) : lying_reason_}};
  end_permission(reason::lay_down, now);
  lose_control(reason::lay_down, std::nullopt, now);
  hold_everything();
  stood_up_ = false;
  status_ = stopped_ ? Status::stopped : Status::watching;
  event(event::lay_down, more, now);
  return {};
}

void Core::let_go(const JointSet& joints, Time now) {
  driver_.let_go(joints, LimpPermit{});
  health_.told_to_let_go(joints);
  limiter_.forget(joints);
  letting_go_ = joints;
  released_ |= joints;
  let_go_again_ = now + kLetGoEvery;
  let_go_tries_ = 0;
  to_pin_ &= ~joints;
  pinned_ &= ~joints;
  if ((joints & robot_.carrying).any()) stood_up_ = false;
}

void Core::repeat_let_go(Time now) {
  if (letting_go_.none()) return;
  for (JointIndex j = 0; j < robot_.joints.size(); ++j)
    if (letting_go_[j] && (health_.joint(j).holding == false || health_.joint(j).failures >= kSilentReadings))
      letting_go_.reset(j);
  if (letting_go_.none() || now < let_go_again_) return;
  if (++let_go_tries_ > 10) {
    letting_go_.reset();
    return;
  }
  driver_.let_go(letting_go_, LimpPermit{});
  health_.told_to_let_go(letting_go_);
  let_go_again_ = now + kLetGoEvery;
}

void Core::end(Time now) {
  if (ending_program_) return;
  ending_program_ = true;
  out_.log("the guard is told to end");
  if (!started_) return;  // judge() decides, when it is known whether servos hold
  if (status_ == Status::not_known || !holds()) {
    ended_ = true;
    return;
  }
  cancel_waiting({error::busy, {}, {}, {}}, now);
  end_permission(reason::shutting_down, now);
  if (status_ == Status::lying_down) {
    lay_before_end_ = true;
  } else {
    lose_control(reason::shutting_down, std::nullopt, now);
  }
}

// ---------------------------------------------------------------- chimes

void Core::play(Chime chime, Time now, double lead) {
  const Tune& tune = chime == Chime::trial ? trial_ : chimes_.at(static_cast<std::size_t>(chime));
  if (tune.empty() || (now < tune_until_ && chime_ < chime)) return;
  chime_ = chime;
  tune_ = tune;
  note_ = 0;
  note_until_ = 0;
  const double length = tune.back().at + tune.back().sound.seconds;
  tune_every_ = length + kBetweenTunes;
  tune_times_ = std::max(1, static_cast<int>(std::floor((lead + kBetweenTunes) / tune_every_)));
  tune_began_ = now;
  tune_until_ = now + tune_times_ * tune_every_ - kBetweenTunes;
  if (!in_round_) play_on(now);
}

void Core::play_on(Time now) {
  // In the round that is nearest, but never into the note before.
  if (tune_.empty() || now < note_until_ - 1e-6 || now - tune_began_ < tune_[note_].at - robot_.round_seconds / 2)
    return;
  driver_.sound(tune_[note_].sound);
  note_until_ = now + tune_[note_].sound.seconds;
  if (++note_ < tune_.size()) return;
  note_ = 0;
  tune_began_ += tune_every_;
  if (--tune_times_ <= 0) tune_ = {};
}

// The two chimes that belong to no movement wait until no other one plays.
void Core::tell_condition(Time now) {
  if (stopped_) ready_due_ = false;  // it started with a fault, or somebody wanted it still
  // Nor between the chime of a movement and the movement.
  if (now < tune_until_ || nobody_sounded_ || status_ == Status::lying_down) return;
  // The owner's level, or the one at which it refuses to walk: the same chime, and the same 5 minutes.
  const bool low = warnings_.contains({warning::battery_warning, std::nullopt}) ||
                   warnings_.contains({warning::battery_low, std::nullopt});
  if (low && now - low_told_.value_or(-kLowAgain) >= kLowAgain) {
    low_told_ = now;
    play(Chime::battery_low, now);
    return;
  }
  // The web program connects when it serves the page.
  const bool served = std::ranges::any_of(
      clients_, [](const auto& entry) { return entry.second.door == Door::web && entry.second.greeted; });
  if (!ready_due_ || !started_ || !served || (robot_.walks && motion_client() == nullptr) || refuse(Action::arm))
    return;
  ready_due_ = false;
  play(Chime::ready, now);
}

// ---------------------------------------------------------------- posture

bool Core::in_posture(const std::vector<Step>& list) const {
  bool any = false;
  std::map<JointIndex, double> last;
  for (const Step& step : list)
    for (const auto& [joint, angle] : step.joints)
      if (robot_.carrying[joint]) last[joint] = angle;
  for (const auto& [joint, angle] : last) {
    if (health_.joint(joint).failures >= kSilentReadings) continue;  // where it is now it does not say
    const auto& position = health_.joint(joint).position;
    if (!position || std::abs(*position - angle) > robot_.posture_within) return false;
    any = true;
  }
  return any;
}

Posture Core::posture() const {
  if (stood_up_) {  // after a silence of the board not before every one of these servos said that it still holds
    for (JointIndex j = 0; j < robot_.joints.size(); ++j)
      if (robot_.carrying[j] && (!health_.joint(j).holding || health_.joint(j).taken_as_limp()))
        return Posture::not_known;
    return Posture::standing;
  }
  // The last reading of a silent servo may be from before the robot lay down. While most of them answer, those tell
  // whether it lies.
  std::size_t silent = 0;
  for (JointIndex j = 0; j < robot_.joints.size(); ++j) {
    if (!robot_.carrying[j]) continue;
    if (health_.joint(j).failures >= kSilentReadings)
      ++silent;
    else if (!health_.joint(j).position)
      return Posture::not_known;
  }
  if (2 * silent >= robot_.carrying.count() && silent > 0) return Posture::not_known;
  if (in_posture(robot_.lie_down)) return Posture::lying;
  if (in_posture(robot_.stand)) return silent > 0 ? Posture::not_known : Posture::standing;
  return Posture::other;
}

bool Core::wants_plans() const {
  if (!robot_.walks || gave_up_plans_ || last_plan_lease_.empty() || outside()) return false;
  // In the last round of an ending no plan could be at rest in time: it would be for the round after.
  if (status_ == Status::settling) return !restart_ending_ && (!end_by_ || rounds_.number() < *end_by_);
  return armed_ && (status_ == Status::ready || (status_ == Status::moving && playing_ == Playing::nothing));
}

}  // namespace hexodus::guard
