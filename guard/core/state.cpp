// What clients are told (11.4): results, events, the state, and `round` for the walking program.
#include <algorithm>
#include <cmath>
#include <nlohmann/json.hpp>

#include "core/core.hpp"
#include "errors.hpp"

namespace hexodus::guard {

using nlohmann::json;

namespace {

constexpr double kFirstWords = 3;  // s after opening the port in which the board should have spoken

double rounded(double value, double steps) { return std::round(value * steps) / steps; }
double r3(double value) { return rounded(value, 1e3); }
double r4(double value) { return rounded(value, 1e4); }

template <typename List>
json numbers(const List& list) {
  json result = json::array();
  for (const double value : list) result.push_back(r4(value));
  return result;
}
json party(const Party& who) { return {{"kind", who.kind}, {"name", who.name}}; }
json holder_of(const Holder& holder) {
  json result = party(holder.who);
  result["client"] = holder.client;
  result["since"] = r3(holder.since);
  return result;
}
json as_json(const Until& until) { return {{"number", until.number}, {"unit", until.unit}, {"amount", until.amount}}; }
json samples(const std::vector<ImuSample>& list) {
  json result = json::array();
  for (const ImuSample& sample : list)
    result.push_back({r4(sample.taken), r4(sample.turn[0]), r4(sample.turn[1]), r4(sample.turn[2]),
                      r4(sample.acceleration[0]), r4(sample.acceleration[1]), r4(sample.acceleration[2])});
  return result;
}

}  // namespace

std::string_view text(Status status) {
  constexpr std::array names = {"watching", "ready", "moving", "settling", "stopped", "lying_down", "not_known"};
  return names.at(static_cast<std::size_t>(status));
}
std::string_view text(Posture posture) {
  constexpr std::array names = {"standing", "lying", "other", "not_known"};
  return names.at(static_cast<std::size_t>(posture));
}
std::string_view text(Force force) {
  constexpr std::array names = {"holding", "limp", "mixed", "not_known"};
  return names.at(static_cast<std::size_t>(force));
}
std::string_view text(Supply supply) {
  constexpr std::array names = {"on", "off", "not_known"};
  return names.at(static_cast<std::size_t>(supply));
}
std::string_view text(Action action) {
  constexpr std::array names = {"arm",      "walk",       "pose",       "joints", "stand",
                                "lie_down", "motors_off", "clear_stop", "lock"};
  return names.at(static_cast<std::size_t>(action));
}

void Core::answer(ClientNumber number, const std::optional<std::int64_t>& id, json more, Time now) {
  if (!id) return;
  more["t"] = "result";
  more["now"] = r4(now);
  more["id"] = *id;
  more["ok"] = true;
  out_.send(number, more.dump(), Outbox::Kind::event);
}

void Core::refused(ClientNumber number, const std::optional<std::int64_t>& id, const Refusal& why, Time now) {
  json message = {{"t", "result"}, {"now", r4(now)}, {"ok", false}, {"error", why.code}};
  if (id) message["id"] = *id;
  if (!why.part.empty()) message["part"] = why.part;
  if (why.allowed) message["allowed"] = {r4(why.allowed->low), r4(why.allowed->high)};
  if (why.holder) message["holder"] = holder_of(*why.holder);
  if (why.code == error::stopped && last_stop_) {
    message["reason"] = last_stop_->reason;
    message["by"] = party(last_stop_->by);
  }
  if (const Client* client = find(number);
      client != nullptr && why.code == error::no_lease && !client->lost_reason.empty()) {
    message["reason"] = client->lost_reason;
    if (client->lost_by) message["by"] = party(*client->lost_by);
  }
  out_.send(number, message.dump(), Outbox::Kind::event);
}

void Core::event(std::string_view what, json more, Time now) {
  more["t"] = "event";
  more["now"] = r4(now);
  more["round"] = rounds_.number();
  more["what"] = what;
  const std::string line = more.dump();
  for (const auto& [number, client] : clients_) {
    if (!client.greeted || client.door == Door::service || client.door == Door::motion) continue;
    if (what == event::control_given && more.at("client") != number) continue;  // it carries the lease
    out_.send(number, line, Outbox::Kind::event);
  }
}

json Core::leg_wished() const {
  json leg = json::object();
  for (const auto& [joint, angle] : wish_.leg) leg[robot_.joints[joint].name] = r4(angle);
  return leg;
}

json Core::state(Time now) {
  const std::size_t count = robot_.joints.size();
  json state = {{"t", "state"},
                {"now", r4(now)},
                {"round", rounds_.number()},
                {"status", text(status_)},
                {"force", text(health_.supply() == Supply::off ? Force::limp : health_.force())},
                {"posture", text(posture())},
                {"supply", text(health_.supply())},
                {"imu", samples(imu_state_)},
                {"moved", numbers(moved_)},
                {"gripped", gripped_ && health_.force() != Force::limp}};
  if (walked_)
    state["walked"] = {{"number", walked_->number},
                       {"gone", r4(walked_->gone)},
                       {"reached", walked_->reached},
                       {"done", walked_->done},
                       {"by", walked_->by_lidar ? "lidar" : "steps"}};
  if (walking_ && status_ == Status::moving && playing_ == Playing::nothing)
    state["walking"] = {{"velocity", numbers(*walking_)}};
  if (health_.tilt.fresh(now)) state["tilt"] = numbers(health_.tilt.roll_pitch());
  switch (playing_ == Playing::stand && folds_ != Playing::nothing ? folds_ : playing_) {
    case Playing::stand:
      state["playing"] = "stand";
      break;
    case Playing::lie_down:
      state["playing"] = "lie_down";
      break;
    case Playing::rest_limb:
      state["playing"] = "rest_limb";
      break;
    case Playing::ending:
      state["playing"] = "ending";
      break;
    case Playing::nothing:
      break;
  }
  if (authority_.holder) state["holder"] = holder_of(*authority_.holder);
  if (const auto& end = authority_.last_end) {
    state["last_end"] = {{"now", r3(end->now)}, {"who", party(end->who)}, {"reason", end->reason}};
    if (end->by) state["last_end"]["by"] = party(*end->by);
  }
  if (const auto& given = authority_.permission)
    state["permission"] = {{"client", given->client}, {"until", r3(given->until)}};
  if (last_stop_) {
    state["last_stop"] = {{"round", last_stop_->round},
                          {"now", r3(last_stop_->now)},
                          {"by", party(last_stop_->by)},
                          {"reason", last_stop_->reason}};
    if (last_stop_->part) state["last_stop"]["part"] = robot_.joints[*last_stop_->part].name;
  }
  state["warnings"] = json::array();
  for (const auto& [key, value] : warnings_) {
    json warning = {{"code", key.first}};
    if (key.second) warning["part"] = robot_.joints[*key.second].name;
    if (value) warning["value"] = r3(*value);
    state["warnings"].push_back(warning);
  }
  state["cannot"] = json::object();
  for (const Action action : kActions)
    if (const auto why = refuse(action)) state["cannot"][std::string(text(action))] = why.code;
  if (nobody_since_)
    state["lie_down_in"] = r3(std::max(0.0, *nobody_since_ + lie_down_after_ + kSoundAlone - now));
  else if (status_ == Status::lying_down && phase_ == LyingPhase::sound)
    state["lie_down_in"] = r3(std::max(0.0, phase_until_ - now));

  state["battery"] = json::object();
  if (const auto volts = health_.battery.voltage()) {
    state["battery"]["voltage"] = r3(*volts);
    state["battery"]["taken"] = r3(health_.battery.taken());
    if (const auto judged = health_.battery.judged(now)) state["battery"]["judged"] = r3(*judged);
    // 0 is where the robot lay down for it and will not stand up, and nothing else.
    if (const auto charge = health_.battery.charge(now); charge)
      state["battery"]["charge"] = locked_battery_ ? 0 : *charge;
  }
  if (armed_) {
    json pose = json::object();
    constexpr std::array names = {"height", "roll", "pitch"};
    for (std::size_t i = 0; i < 3; ++i)
      if (const auto& part = wish_.pose.at(i)) pose[names.at(i)] = r4(*part);
    json joints = json::object();
    for (JointIndex j = 0; j < count; ++j)
      if (robot_.joints[j].direct) joints[robot_.joints[j].name] = r4(wish_.joints[j]);
    state["wish"] = {
        {"velocity", numbers(wish_.velocity)}, {"pose", pose}, {"joints", joints}, {"within", r4(wish_.within)}};
    if (wish_.until) state["wish"]["until"] = as_json(*wish_.until);
    if (wish_.gait) state["wish"]["gait"] = *wish_.gait;
    if (const json leg = leg_wished(); !leg.empty()) state["wish"]["leg"] = leg;
    if (wish_.touch) state["wish"]["touch"] = robot_.joints[*wish_.touch].name;
  }

  constexpr std::array arrays = {"commanded", "measured", "taken", "temperature", "voltage", "health_taken", "holding"};
  std::array<json, 7> columns;
  columns.fill(json::array());
  for (JointIndex j = 0; j < count; ++j) {
    const JointHealth& joint = health_.joint(j);
    const auto maybe = [](bool known, double value) { return known ? json(r4(value)) : json(); };
    columns[0].push_back(maybe(known_[j], player_.targets()[j]));
    columns[1].push_back(maybe(joint.position.has_value(), joint.position.value_or(0)));
    columns[2].push_back(maybe(joint.position.has_value(), joint.taken));
    columns[3].push_back(maybe(joint.temperature.has_value(), joint.temperature.value_or(0)));
    columns[4].push_back(maybe(joint.voltage.has_value(), joint.voltage.value_or(0)));
    columns[5].push_back(maybe(joint.temperature.has_value(), joint.temperature_taken));
    columns[6].push_back(joint.holding ? json(*joint.holding) : json());
  }
  for (std::size_t i = 0; i < arrays.size(); ++i) state[arrays.at(i)] = std::move(columns.at(i));

  state["lost"] = json::array();
  for (JointIndex j = 0; j < count; ++j) state["lost"].push_back(health_.joint(j).lost_answers);

  if (gamepad_ && now - gamepad_->taken < 1)
    state["gamepad"] = {
        {"taken", r3(gamepad_->taken)}, {"axes", numbers(gamepad_->axes)}, {"buttons", gamepad_->buttons}};
  state["counters"] = {{"rounds_late", count_.rounds_late},     {"longest_round_us", count_.longest_round_us},
                       {"plans_missed", count_.plans_missed},   {"held_up", count_.held_up},
                       {"plans_refused", count_.plans_refused}, {"readings_failed", count_.readings_failed},
                       {"bad_checksums", count_.bad_checksums}, {"messages_skipped", out_.skipped()}};
  return state;
}

void Core::tell_clients(Time now) {
  std::string full;
  const std::string brief = json{{"t", "round"}, {"now", r4(now)}, {"round", rounds_.number()}}.dump();
  for (const auto& [number, client] : clients_) {
    if (!client.greeted || client.door == Door::service || client.door == Door::motion) continue;
    if (client.wants_state && full.empty()) full = state(now).dump();
    out_.send(number, client.wants_state ? full : brief, Outbox::Kind::state);
  }
  imu_state_.clear();
}

void Core::tell_motion(Time now) {
  tell_motion_at_.reset();
  const Client* motion = motion_client();
  if (motion != nullptr) {
    const std::size_t count = robot_.joints.size();
    const bool plans = wants_plans();
    json message = {
        {"t", "round"}, {"now", r4(now)}, {"round", rounds_.number()}, {"plans", plans}, {"imu", samples(imu_motion_)}};
    json commanded = json::array();
    json measured = json::array();
    json taken = json::array();
    for (JointIndex j = 0; j < count; ++j) {
      const JointHealth& joint = health_.joint(j);
      commanded.push_back(known_[j] ? json(r4(player_.targets()[j])) : json());
      measured.push_back(joint.position ? json(r4(*joint.position)) : json());
      taken.push_back(joint.position ? json(r4(joint.taken)) : json());
    }
    message["commanded"] = std::move(commanded);
    message["measured"] = std::move(measured);
    message["taken"] = std::move(taken);
    if (plans) {
      message["lease"] = last_plan_lease_;
      const bool settling = status_ == Status::settling;
      // While the robot settles nobody wishes anything: no speed, and the joints where the ending leaves them.
      const auto ending = settling ? player_.ending() : std::nullopt;
      const Angles& joints = ending ? ending->points.back().angles : settling ? player_.targets() : wish_.joints;
      json named = json::object();
      for (JointIndex j = 0; j < count; ++j)
        if (robot_.joints[j].direct) named[robot_.joints[j].name] = r4(joints[j]);
      json pose = json::object();
      constexpr std::array names = {"height", "roll", "pitch"};
      for (std::size_t i = 0; i < 3; ++i)
        if (const auto& part = wish_.pose.at(i); part && !settling) pose[names.at(i)] = r4(*part);
      message["wish"] = {{"velocity", numbers(settling ? std::array<double, 3>{} : wish_.velocity)},
                         {"pose", pose},
                         {"joints", named},
                         {"within", r4(wish_.within)}};
      if (wish_.until && !settling) message["wish"]["until"] = as_json(*wish_.until);
      if (wish_.gait && !settling) message["wish"]["gait"] = *wish_.gait;
      if (const json leg = leg_wished(); !settling && !leg.empty()) message["wish"]["leg"] = leg;
      if (wish_.touch && !settling) message["wish"]["touch"] = robot_.joints[*wish_.touch].name;
      if (settling && end_by_) message["end_by"] = *end_by_;
      if (!settling && !wish_told_) wish_told_ = rounds_.number();
    }
    json last = json::object();
    constexpr std::array used = {"none", "first", "second", "ending", "none"};
    last["used"] = plan_fault_ ? "refused" : used.at(static_cast<std::size_t>(used_));
    if (plan_fault_) {
      last["error"] = plan_fault_->check;
      if (plan_fault_->joint) last["joint"] = robot_.joints[*plan_fault_->joint].name;
    }
    message["last_plan"] = last;
    out_.send(motion->number, message.dump(), Outbox::Kind::state);
  }
  plan_fault_.reset();
  imu_motion_.clear();
}

void Core::warn(Time now) {
  decltype(warnings_) next;
  const auto add = [&](std::string_view code, std::optional<JointIndex> joint = {}, std::optional<double> value = {}) {
    next.emplace(std::pair{code, joint}, value);
  };
  if (robot_.settings_refused) add(warning::settings_refused);
  if (robot_.settings_disagree) add(warning::limits_disagree);
  if (on_trial_) add(warning::on_trial);
  if (started_ && !board_heard_) add(warning::board_silent);
  if (!started_ && !board_heard_ && now - port_since_ > kFirstWords) add(warning::board_silent);
  if (robot_.walks && motion_client() == nullptr) add(warning::motion_missing);
  if (board_heard_ && started_) {
    if (health_.supply() == Supply::off) add(warning::supply_off);
    if (health_.supply() == Supply::on && !health_.tilt.fresh(now) && now - board_since_ > 1) add(warning::no_tilt);
    if (counts_as_tilted(now)) add(warning::tilted);
    const auto volts = health_.battery.judged(now);
    if (locked_battery_)
      add(warning::battery_empty, {}, volts);
    else if (low_battery_)
      add(warning::battery_low, {}, volts);
    else if (const auto charge = health_.battery.charge(now); warn_battery_ && charge)
      add(warning::battery_warning, {}, *charge);
    if (flat_) add(warning::battery_flat, {}, volts);
  }
  for (JointIndex j = 0; j < robot_.joints.size(); ++j) {
    const JointHealth& joint = health_.joint(j);
    if (health_.offset_differs(j)) add(warning::servo_exchanged, j);
    if (!board_heard_ || !started_ || health_.supply() == Supply::off) continue;
    if (!joint.answered || joint.failures >= 3) {
      add(warning::part_missing, j);
      continue;
    }
    if (locked_hot_[j])
      add(warning::servo_hot, j, joint.temperature);
    else if (joint.warm)
      add(warning::servo_warm, j, joint.temperature);
    if (robot_.joints[j].warn && health_.temperature_age(j, now) > 5) add(warning::no_temperature, j);
    // One limp servo among holding ones: somebody turned it off, or it let go from heat.
    if (joint.holding == false && health_.force() == Force::mixed && letting_go_.none()) add(warning::motor_off, j);
    if (pushed_[j]) add(warning::joint_pushed, j);
  }
  const auto tell = [&](std::string_view what, const auto& entry) {
    json more = {{"warning", entry.first.first}};
    if (entry.first.second) more["part"] = robot_.joints[*entry.first.second].name;
    if (entry.second) more["value"] = r3(*entry.second);
    event(what, more, now);
  };
  for (const auto& entry : warnings_)
    if (!next.contains(entry.first)) tell(event::warning_ended, entry);
  for (const auto& entry : next)
    if (!warnings_.contains(entry.first)) tell(event::warning, entry);
  warnings_ = std::move(next);
}

std::string_view Core::line_of_status() const {
  if (status_ == Status::not_known) return "Board silent";
  if (health_.supply() == Supply::off) return "Servo supply off";
  switch (status_) {
    case Status::watching:
      return nobody_sounded_ ? "Lies down soon" : "Watching";
    case Status::ready:
      return "Ready";
    case Status::moving:
      return "Moving";
    case Status::settling:
      return "Coming to rest";
    case Status::stopped:
      return "Stopped";
    case Status::lying_down:
      return "Lying down";
    case Status::not_known:
      break;
  }
  return "";
}

void Core::show(Time /*now*/) {
  if (board_heard_) driver_.show(line_of_status(), second_line_);
}

}  // namespace hexodus::guard
