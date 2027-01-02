// Commands: who may, when, and with what (10.1, 11.4). Every refusal of an action comes from refuse(), which also fills
// `cannot` in the state, so a client is told beforehand what it would be told afterward.
#include <algorithm>
#include <cmath>
#include <limits>
#include <nlohmann/json.hpp>

#include "core/core.hpp"
#include "errors.hpp"

namespace hexodus::guard {

using nlohmann::json;

namespace {

constexpr double kCode = 60;           // s in which "turn off the motors" must be confirmed
constexpr double kAssistantSound = 1;  // before its first movement from rest
constexpr double kNoTemperature = 5;   // s without one: no walking
constexpr double kSame = 1e-4;         // rounding of a number in a message
constexpr int kFirstPlan = 3;          // rounds more that the walking program has to begin anew
constexpr int kPrograms = 12;          // on the socket they share with the ROS bridge, which has 16 places
constexpr int kStandLooks = 3;         // rounds between two looks at the way up, which takes some 120

bool moves(const Command& wish) {
  const auto& v = wish.velocity;
  return (v && ((*v)[0] != 0 || (*v)[1] != 0 || (*v)[2] != 0));
}
bool has_pose(const Command& wish) {
  return std::ranges::any_of(wish.pose, [](const auto& part) { return part.has_value(); });
}
// A leg that moves alone is under the same rules as a pose: only a robot that stands can do either.
bool moves_body(const Command& wish) { return has_pose(wish) || !wish.leg.empty(); }
bool is_empty(const Command& wish) { return !moves(wish) && !moves_body(wish) && wish.targets.empty(); }

std::optional<Action> action_of(const Command& command) {
  switch (command.type) {
    case Type::arm:
    case Type::allow_assistant:
      return Action::arm;
    case Type::wish:
      return moves(command) ? Action::walk : moves_body(command) ? Action::pose : Action::joints;
    case Type::stand:
      return Action::stand;
    case Type::lie_down:
      return Action::lie_down;
    case Type::motors_off:
      return Action::motors_off;
    case Type::clear_stop:
      return Action::clear_stop;
    case Type::take:
      return Action::arm;  // the same state rules: known, and no stop
    default:
      return std::nullopt;
  }
}

}  // namespace

Core::Refusal Core::refuse_by_state(Action action) const {
  if (status_ == Status::not_known) return {error::board_not_known, {}, {}, {}};
  switch (action) {
    case Action::clear_stop:
    case Action::motors_off:
      if (!stopped_) return {error::not_stopped, {}, {}, {}};
      return {};
    case Action::lie_down:
    case Action::lock:
      return {};
    default:
      if (stopped_) return {error::stopped, {}, {}, {}};
      return {};
  }
}

Core::Refusal Core::refuse_holding(bool to_lie_down) const {
  if (robot_.settings_refused || robot_.settings_disagree) return {error::settings_refused, {}, {}, {}};
  if (on_trial_) return {error::on_trial, {}, {}, {}};
  if (counts_as_tilted(rounds_.started())) return {error::tilted, {}, {}, {}};
  if (health_.supply() == Supply::off) return {error::supply_off, {}, {}, {}};
  for (JointIndex j = 0; j < robot_.joints.size(); ++j)
    if (!health_.joint(j).answered && !(to_lie_down && does_without(j)))
      return {error::part_missing, robot_.joints[j].name, {}, {}};
  if (health_.supply() == Supply::not_known) return {error::part_missing, {}, {}, {}};
  return {};
}

Core::Refusal Core::refuse_by_rules(Action action) const {
  const Time now = rounds_.started();
  if (action == Action::lock) {
    if (lock_ || waiting_ || status_ == Status::lying_down) return {error::busy, {}, {}, {}};
    if (health_.supply() != Supply::off && health_.force() != Force::limp) return {error::motors_on, {}, {}, {}};
    return {};
  }
  if (status_ == Status::settling || status_ == Status::lying_down || (playing_ != Playing::nothing && !then_) ||
      waiting_)
    return {error::busy, {}, {}, {}};
  if (action == Action::arm && lock_) return {error::busy, {}, {}, {}};

  const Posture posture = this->posture();
  switch (action) {
    case Action::arm:
      if (auto why = refuse_holding(false)) return why;
      break;
    case Action::lie_down:
      if (counts_as_tilted(now)) return {error::tilted, {}, {}, {}};
      if (health_.supply() == Supply::off) return {error::supply_off, {}, {}, {}};
      if (robot_.lie_down.empty()) return {error::not_supported, {}, {}, {}};
      if (health_.force() == Force::limp && posture == Posture::lying) return {};
      if (health_.force() != Force::holding) return lock_ ? Refusal{error::busy, {}, {}, {}} : refuse_holding(true);
      return {};  // neither heat nor an empty battery is a reason to stay up
    case Action::clear_stop:
      if (counts_as_tilted(now)) return {error::tilted, {}, {}, {}};
      return {};
    case Action::motors_off:
      if (counts_as_tilted(now)) return {error::tilted, {}, {}, {}};
      if (health_.supply() == Supply::off) return {error::supply_off, {}, {}, {}};
      return {};
    default:
      if (health_.supply() == Supply::off) return {error::supply_off, {}, {}, {}};
      break;
  }

  const bool body = action == Action::walk || action == Action::pose;
  if (body && !robot_.walks) return {error::not_supported, {}, {}, {}};
  if (action == Action::joints && std::ranges::none_of(robot_.joints, &Joint::direct))
    return {error::not_supported, {}, {}, {}};
  if (action == Action::stand && robot_.stand.empty()) return {error::not_supported, {}, {}, {}};

  // Who walks already may go on when only new walking is refused.
  const bool new_walk =
      action == Action::walk &&
      !(status_ == Status::moving && (wish_.velocity[0] != 0 || wish_.velocity[1] != 0 || wish_.velocity[2] != 0));
  if (new_walk) {
    if (!health_.tilt.fresh(now)) return {error::part_missing, {}, {}, {}};
    for (JointIndex j = 0; j < robot_.joints.size(); ++j)
      if (robot_.joints[j].warn && health_.temperature_age(j, now) > kNoTemperature)
        return {error::part_missing, robot_.joints[j].name, {}, {}};
  }
  const bool by_motion = body || action == Action::joints;
  if (by_motion && std::ranges::none_of(clients_, [](const auto& entry) {
        return entry.second.door == Door::motion && entry.second.greeted;
      }))
    return {error::motion_missing, {}, {}, {}};
  if (body && posture != Posture::standing) return {error::wrong_posture, {}, {}, {}};
  if (action == Action::stand && posture == Posture::not_known) return {error::wrong_posture, {}, {}, {}};
  for (JointIndex j = 0; j < robot_.joints.size(); ++j)
    if (locked_hot_[j] || (new_walk && health_.joint(j).warm))
      return {error::locked_hot, robot_.joints[j].name, {}, {}};
  if (locked_battery_ || (new_walk && low_battery_)) return {error::locked_battery, {}, {}, {}};
  return {};
}

// What a kind of client may do at all.
Core::Refusal Core::check_kind(const Client& client, const Command& command) const {
  const bool page = client.who.kind == "page";
  const bool assistant = client.who.kind == "assistant";
  Refusal no = {error::not_allowed, {}, {}, {}};
  const auto field = [](const char* name) { return Refusal{error::not_allowed, name, {}, {}}; };
  if (client.door == Door::web && !client.speaks)
    return command.type == Type::show || command.type == Type::try_chime || command.type == Type::chime ||
                   command.type == Type::lie_down_after || command.type == Type::end_permission
               ? Refusal{}
               : no;
  switch (command.type) {
    case Type::show:
    case Type::try_chime:
    case Type::chime:
    case Type::lie_down_after:
      return no;
    case Type::take:
      if (command.from_other && !page) return field("from_other");
      if (command.name && (page || assistant)) return field("name");
      if (assistant && !(authority_.permission && authority_.permission->client == client.number)) return no;
      return {};
    case Type::arm:
      return assistant ? no : Refusal{};
    case Type::motors_off:
    case Type::clear_stop:
    case Type::end_permission:
      return page ? Refusal{} : no;
    case Type::allow_assistant: {
      if (!page) return no;
      const auto other = clients_.find(command.client);
      return other != clients_.end() && other->second.who.kind == "assistant" ? Refusal{} : field("client");
    }
    default:
      return {};
  }
}

Core::Refusal Core::check_sender(const Client& client, const Command& command, Time now) const {
  if (auto why = check_kind(client, command)) return why;
  if (status_ == Status::not_known && command.type != Type::release && command.type != Type::end_permission &&
      command.type != Type::show)
    return {error::board_not_known, {}, {}, {}};
  if (const auto action = action_of(command))
    if (auto why = refuse_by_state(*action)) return why;
  if (command.lease) {
    if (!authority_.is(client.number, *command.lease)) return {error::no_lease, {}, {}, {}};
  } else if (command.type == Type::lie_down) {
    if (client.who.kind != "page") return {error::no_lease, {}, {}, {}};
    if (authority_.holder && authority_.holder->client != client.number)
      return {error::held_by_other, {}, {}, authority_.holder};
  }
  if (command.seen >= 0) {
    const auto start = rounds_.start_of(command.seen);
    if (!start || now - *start > kFreshSeconds) return {error::too_old, {}, {}, {}};
  }
  return {};
}

void Core::done(const Client& client, const Command& command, Time now) {
  answer(client.number, command.id, json::object(), now);
}

void Core::command(Client& client, const Command& command, Time now) {
  if ((command.type == Type::hello) == client.greeted) {  // the first message is hello, and only the first
    refused(client.number, command.id, {error::bad_message, {}, {}, {}}, now);
    return;
  }
  if (command.type == Type::hello) {
    hello(client, command, now);
    return;
  }
  if (command.plan) {
    plan(client, *command.plan, now);
    return;
  }
  if (const auto why = command.type == Type::lock ? Refusal{} : check_sender(client, command, now)) {
    refused(client.number, command.id, why, now);
    return;
  }
  if (command.lease) {
    if (command.type == Type::keep)
      authority_.sign_of_life(now);
    else
      authority_.command(now);
  }
  switch (command.type) {
    case Type::take:
      take(client, command, now);
      return;
    case Type::release:
      lose_control(reason::released, std::nullopt, now);
      done(client, command, now);
      return;
    case Type::keep:
      // It stands in for the wish while the robot stands up, and never else.
      if (playing_ == Playing::stand) authority_.wish(now, rounds_.start_of(command.seen).value_or(0));
      done(client, command, now);
      return;
    case Type::arm: {
      if (armed_) {
        done(client, command, now);
        return;
      }
      if (const auto why = refuse(Action::arm)) {
        refused(client.number, command.id, why, now);
        return;
      }
      start_waiting({Waiting::For::arm, client.number, command.id, 0, false, now}, now);
      return;
    }
    case Type::wish:
      wish(client, command, now);
      return;
    case Type::stand:
      stand(client, command, now);
      return;
    case Type::lie_down:
      lie_down(client, command, now);
      return;
    case Type::motors_off:
      motors_off(client, command, now);
      return;
    case Type::clear_stop: {
      // Its sender must have seen the stop that it clears.
      const StopRecord* stop = latched();
      const auto why = stop != nullptr && stop->round > command.seen ? Refusal{error::newer_stop, {}, {}, {}}
                                                                     : refuse(Action::clear_stop);
      if (why) {
        refused(client.number, command.id, why, now);
        return;
      }
      Waiting waiting{Waiting::For::clear_stop, client.number, command.id, 0, false, {}};
      if (health_.supply() != Supply::off) waiting.reads_from = now;  // every servo answers, or it stays stopped
      start_waiting(waiting, now);
      return;
    }
    case Type::allow_assistant:
      allow_assistant(client, command, now);
      return;
    case Type::end_permission:
      end_permission(reason::permission_ended, now);
      done(client, command, now);
      return;
    case Type::show:
      second_line_ = command.text;
      line_owner_ = client.number;
      done(client, command, now);
      return;
    case Type::try_chime:
      try_chime(client, command, now);
      return;
    case Type::chime:
      if (!robot_.sounds) {
        refused(client.number, command.id, {error::not_supported, {}, {}, {}}, now);
        return;
      }
      chimes_.at(static_cast<std::size_t>(command.chime)) = command.notes;  // one that plays now has a copy
      done(client, command, now);
      return;
    case Type::lie_down_after:
      lie_down_after_ = command.seconds;
      // Not without its melody, also when the new time is over already, or when the old one was.
      if (nobody_since_) nobody_since_ = std::max(*nobody_since_, now - lie_down_after_);
      if (nobody_sounded_ && chime_ == Chime::sleep) silence();
      nobody_sounded_ = false;
      done(client, command, now);
      return;
    case Type::lock:
      if (const auto why = refuse(Action::lock)) {
        refused(client.number, command.id, why, now);
        return;
      }
      lock_ = client.number;
      done(client, command, now);
      return;
    default:
      return;
  }
}

void Core::introduce(Client& client, const Command& hello) {
  if (hello.kind) {
    client.speaks = true;
    client.who = {*hello.kind, *hello.kind};
  }
  if (hello.name) client.who.name = *hello.name;
}

void Core::hello(Client& client, const Command& command, Time now) {
  if (client.door == Door::ros && command.kind == "program") {
    const auto programs = std::ranges::count_if(clients_, [](const auto& entry) {
      return entry.second.door == Door::ros && entry.second.greeted && entry.second.who.kind == "program";
    });
    if (programs >= kPrograms) {
      refused(client.number, command.id, {error::busy, {}, {}, {}}, now);
      drop(client.number, now);  // and with it `client`
      return;
    }
  }
  client.greeted = true;
  client.wants_state = command.state;
  introduce(client, command);
  json joints = json::array();
  for (JointIndex j = 0; j < robot_.joints.size(); ++j) {
    joints.push_back(robot_.joints[j].name);
  }
  json message = {{"t", "hello"},
                  {"v", 1},
                  {"now", now},
                  {"boot", around_.boot},
                  {"round", rounds_.number()},
                  {"round_seconds", robot_.round_seconds},
                  {"release", around_.release},
                  {"robot", robot_.name},
                  {"client", client.number},
                  {"joints", joints}};
  message.update(stored_in_servos());
  out_.send(client.number, message.dump(), Outbox::Kind::event);
  if (client.door == Door::motion) wish_told_.reset();
}

void Core::take(Client& client, const Command& command, Time now) {
  if (command.name) {
    client.who.name = *command.name;
    authority_.rename(client.number, *command.name);
  }
  if (authority_.holder && authority_.holder->client == client.number) {
    answer(client.number, command.id, {{"lease", authority_.holder->lease}}, now);
    return;
  }
  Refusal why;
  if (waiting_ || status_ == Status::lying_down) {
    why.code = error::busy;
  } else if (authority_.holder && !command.from_other) {
    why.code = error::held_by_other;
    why.holder = authority_.holder;
  }
  if (why) {
    refused(client.number, command.id, why, now);
    return;
  }
  lose_control(reason::taken_over, client.who, now);
  end_permission(reason::taken_over, now);
  // The robot settles before control passes, whoever had it.
  start_waiting({Waiting::For::take, client.number, command.id, 0, true, {}}, now);
}

Core::Refusal Core::check_wish(const Command& command, WishInForce& wish, bool tidies) {
  std::array<double, 3> velocity = command.velocity.value_or(std::array<double, 3>{});
  std::array<double, 3> most = robot_.max_speed;
  if (command.gait) {
    const auto gait = std::ranges::find(robot_.gaits, *command.gait, &Gait::name);
    if (gait == robot_.gaits.end()) return {error::not_supported, "gait", {}, {}};
    for (std::size_t i = 0; i < 3; ++i) most.at(i) = std::min(most.at(i), gait->max_speed.at(i));
  }
  wish.gait = command.gait;
  // Each speed takes its part of what the legs can do: with all three at once, each is slower than alone (11.4).
  double asked = 0;
  for (std::size_t i = 0; i < 3; ++i)
    if (velocity.at(i) != 0) asked = std::hypot(asked, velocity.at(i) / most.at(i));
  for (double& part : velocity) part /= std::max(asked, 1.0);  // slower, in the same direction
  wish.velocity = velocity;

  constexpr std::array names = {"height", "roll", "pitch"};
  for (std::size_t i = 0; i < 3; ++i) {
    const auto& part = command.pose.at(i);
    if (!part) continue;
    const Range range = robot_.pose.at(i);
    if (*part < range.low - kSame || *part > range.high + kSame) return {error::outside_limits, names.at(i), range, {}};
    wish.pose.at(i) = std::clamp(*part, range.low, range.high);
  }

  JointSet named;
  for (const auto& [name, angle] : command.targets) {
    const auto index = robot_.find(name);
    if (!index || !robot_.joints[*index].direct) return {error::not_supported, name, {}, {}};
    const Joint& joint = robot_.joints[*index];
    // A gripper that is too far open may be told anything up to where it is.
    const Range range = robot_.grippers[*index] ? player_.allowed(*index) : Range{joint.low, joint.high};
    if (angle < range.low - kSame || angle > range.high + kSame)
      return {error::outside_limits, name, Range{joint.low, joint.high}, {}};
    wish.joints[*index] = std::clamp(angle, range.low, range.high);
    named.set(*index);
  }

  wish.leg.clear();  // it moves only as long as every wish names it
  wish.touch.reset();
  std::optional<Touch> touch;
  if (command.touch) {
    if (std::ranges::count(command.leg, *command.touch, &std::pair<std::string, double>::first) == 1)
      if (const auto index = robot_.find(*command.touch)) touch = touch_of(*index);
    if (!touch) return {error::not_supported, "touch", {}, {}};
    if (const auto& last = player_.touch(); last && last->joint != touch->joint && player_.beyond(last->joint))
      return {error::busy, robot_.joints[last->joint].name, {}, {}};  // first that one comes back
    wish.touch = touch->joint;
  }
  Angles at = wish.joints;
  if (!command.leg.empty()) {
    if (moves(command)) return {error::not_supported, "leg", {}, {}};  // walking needs all of them
    for (JointIndex j = 0; j < robot_.joints.size(); ++j)
      if (!robot_.joints[j].direct) at[j] = player_.targets()[j];  // what the other legs do now
    for (const auto& [name, angle] : command.leg) {
      const JointIndex index = robot_.find(name).value_or(kMaxJoints);
      const auto has = [](const Leg& leg, JointIndex joint) { return std::ranges::count(leg.joints, joint) > 0; };
      const auto leg = std::ranges::find_if(robot_.legs, [&](const Leg& one) { return has(one, index); });
      if (leg == robot_.legs.end() || (!wish.leg.empty() && !has(*leg, wish.leg.front().first)))
        return {error::not_supported, name, {}, {}};
      const Joint& joint = robot_.joints[index];
      const Range range = touch && touch->joint == index ? touch->range : Range{joint.low, joint.high};
      if (angle < range.low - kSame || angle > range.high + kSame) return {error::outside_limits, name, range, {}};
      at[index] = std::clamp(angle, range.low, range.high);
      wish.leg.emplace_back(index, at[index]);
      named.set(index);
    }
  }
  if (tidies) return {};
  for (const PairLimit& pair : robot_.pairs) {
    if (!named[pair.first] && !named[pair.second]) continue;
    const bool first = named[pair.first];
    const JointIndex joint = first ? pair.first : pair.second;
    const double factor_here = first ? pair.a : pair.b;
    const double rest = first ? pair.b * at[pair.second] : pair.a * at[pair.first];
    if (factor_here * at[joint] + rest <= pair.max + kSame) continue;
    Range range{robot_.joints[joint].low, robot_.joints[joint].high};
    if (factor_here > 0) range.high = std::max(range.low, std::min(range.high, (pair.max - rest) / factor_here));
    if (factor_here < 0) range.low = std::min(range.high, std::max(range.low, (pair.max - rest) / factor_here));
    return {error::outside_limits, robot_.joints[joint].name, range, {}};
  }
  if (auto why = check_arm(command, wish, at)) return why;
  wish.within = command.within;
  wish.until = command.until;
  return {};
}

// Up to where the servo can be sent: beyond the limits stored in it, it would stay behind for ever. They are its whole
// scale in a leg of the ROSpider. Without knowing them nothing is led past a limit.
std::optional<Touch> Core::touch_of(JointIndex joint) const {
  const Joint& j = robot_.joints[joint];
  const auto& stored = health_.joint(joint).stored_limits;
  if (!j.touch || !stored) return std::nullopt;
  return Touch{
      joint,
      {std::min(j.low, std::max(j.touch->low, stored->low)), std::max(j.high, std::min(j.touch->high, stored->high))}};
}

void Core::let_touch() {
  const bool counts = wish_.touch && armed_ && (status_ == Status::moving || status_ == Status::ready);
  player_.let_touch(counts ? touch_of(*wish_.touch) : std::nullopt);
}

// Whether the arm meets the robot itself (10.5). `legs`: where the legs go.
Core::Refusal Core::check_arm(const Command& command, const WishInForce& wish, const Angles& legs) {
  const auto hits = [&](std::size_t part) { return Refusal{error::own_body, robot_.parts[part], {}, {}}; };
  const Angles& from = player_.targets();
  Angles to = command.leg.empty() ? from : legs;
  for (JointIndex j = 0; j < robot_.joints.size(); ++j)
    if (robot_.joints[j].direct) to[j] = wish.joints[j];
  const bool walks = std::ranges::any_of(wish_.velocity, [](double v) { return v != 0; });
  // One that rests where it belongs is no reason to refuse, wherever a leg is: each plan is still looked at.
  const bool rests = command.targets.empty() && !robot_.rest_limb.empty() && !limb_away();
  if (moves(command) && !walks && !rests)
    for (const std::size_t part : player_.body().near(to, kRoomToWalk))
      if (player_.body().swings(part)) return hits(part);
  if (wish.joints == wish_.joints && wish.leg == wish_.leg) return {};
  // Straight in the angles, as the walking program leads the arm. The gripper has a time of its own: it may be there
  // before the arm sets out, or begin when the arm has arrived.
  Angles arm_first = to;
  Angles gripper_first = from;
  for (JointIndex j = 0; j < robot_.joints.size(); ++j)
    if (robot_.grippers[j]) std::swap(arm_first[j], gripper_first[j]);
  for (const Angles& half_way : {arm_first, gripper_first}) {
    if (half_way == from) continue;
    if (const auto part = player_.body().hit({from, half_way, to}, kRoomForOrder, moves(command) ? kRoomToWalk : 0))
      return hits(*part);
  }
  return {};
}

Core::Refusal Core::refuse_wish(const Command& command) const {
  if (moves(command))
    if (const auto why = refuse(Action::walk)) return why;
  if (moves_body(command))
    if (const auto why = refuse(Action::pose)) return why;
  if (command.targets.empty()) return {};
  for (const auto& [name, angle] : command.targets)
    if (!robot_.find(name)) return {error::not_supported, name, {}, {}};
  return refuse(Action::joints);
}

// Nothing that lies elsewhere, moved by a hand or by its weight, is a reason to refuse a movement: it comes back first.
bool Core::begin_tidy(const Command& command) {
  const std::vector<Step> way = tidy(moves(command) || moves_body(command), moves(command) && command.targets.empty());
  if (way.empty()) return false;
  player_.play(player_.list(way));
  playing_ = Playing::rest_limb;
  status_ = Status::moving;
  then_ = command;
  return true;
}

// Everything is in its place, and the robot at rest. Now what was wished for meanwhile.
void Core::end_tidy(Time now) {
  tidied_ = player_.targets();
  hold_still();
  const std::optional<Command> command = std::exchange(then_, std::nullopt);
  WishInForce wish = wish_;
  if (!command || !authority_.holder || refuse_wish(*command) ||
      check_wish(*command, wish, false)) {  // whoever repeats it is told why
    authority_.forget_wish();
    return;
  }
  wish_ = std::move(wish);
  status_ = Status::moving;
  misses_ = -kFirstPlan;
  if (authority_.holder->who.kind == "assistant") assistant_moves_ = now;
}

void Core::wish(Client& client, const Command& command, Time now) {
  const auto refuse_it = [&](const Refusal& why) { refused(client.number, command.id, why, now); };
  const bool empty = is_empty(command);
  if (status_ == Status::lying_down || status_ == Status::settling) return refuse_it({error::busy, {}, {}, {}});
  if (then_ && !empty) {  // it comes after that
    WishInForce wish = wish_;
    if (const auto why = check_wish(command, wish, true)) return refuse_it(why);
    then_ = command;
    authority_.wish(now, rounds_.start_of(command.seen).value_or(0));
    const auto& v = wish.velocity;
    answer(client.number, command.id, {{"velocity", {v[0], v[1], v[2]}}}, now);
    return;
  }
  if (playing_ != Playing::nothing) {
    if (!empty) return refuse_it({error::busy, {}, {}, {}});
    // It ends where it is; control stays.
    hold_still();
    then_.reset();
    authority_.forget_wish();
    answer(client.number, command.id, {{"velocity", {0.0, 0.0, 0.0}}}, now);
    return;
  }
  if (!armed_) return refuse_it({error::not_armed, {}, {}, {}});
  WishInForce wish = wish_;
  if (const auto why = refuse_wish(command)) return refuse_it(why);
  const bool tidies = status_ == Status::ready && !empty &&
                      !tidy(moves(command) || moves_body(command), moves(command) && command.targets.empty()).empty();
  if (const auto why = check_wish(command, wish, tidies)) return refuse_it(why);
  if (command.until && command.until != wish_.until) walked_.reset();  // of an earlier walk, perhaps of another client

  authority_.wish(now, rounds_.start_of(command.seen).value_or(0));
  const auto accept = [&] {
    const auto& v = wish.velocity;
    answer(client.number, command.id, {{"velocity", {v[0], v[1], v[2]}}}, now);
  };
  if (client.who.kind == "assistant") {
    if (empty) {
      assistant_done_ = false;
      assistant_waits_.reset();
      assistant_wish_.reset();
    } else if (assistant_done_) {  // it has moved long enough; what it still wishes counts as nothing
      wish.velocity = {};
      return accept();
    } else if (status_ == Status::ready) {  // from rest: people hear it first
      if (!assistant_waits_) {
        assistant_waits_ = now + kAssistantSound;
        play(Chime::about_to_move, now);
      }
      assistant_wish_ = {wish, command};
      return accept();
    }
  }
  accept();
  if (tidies) {
    begin_tidy(command);
    return;
  }
  if (status_ == Status::ready && !empty) {
    status_ = Status::moving;
    walking_.reset();
    misses_ = 0;
  }
  if (wish == wish_) return;
  wish_ = std::move(wish);
  wish_told_.reset();
}

void Core::stand(Client& client, const Command& command, Time now) {
  Refusal why;
  if (status_ != Status::lying_down && playing_ == Playing::nothing && !armed_)
    why.code = error::not_armed;
  else
    why = refuse(Action::stand);
  if (why) {
    refused(client.number, command.id, why, now);
    return;
  }
  const Posture from = posture();
  if (from == Posture::standing && tidy(true, false).empty()) {
    stood_up_ = true;
    done(client, command, now);
    return;
  }
  // From anywhere but the place where standing up begins, it first folds as when it lies down, without letting go. Nor
  // has that a check of the arm: it must stay possible (10.3, rule 8).
  folds_ = Playing::nothing;
  rises_ = from != Posture::standing;
  if (from == Posture::other) {
    folds_ = Playing::lie_down;
  } else if (!rises_ || (outside() && !robot_.rest_limb.empty()) || limb_away()) {
    folds_ = Playing::rest_limb;
  } else if (player_.body().near(player_.targets(), kRoomForPlan).empty()) {
    // An arm that sank onto the robot while it was limp is not checked: standing up ends with lifting it (rule 12).
    std::vector<Step> way = robot_.stand;
    way.insert(way.end(), robot_.rest_limb.begin(), robot_.rest_limb.end());
    if (const auto part = player_.body().hit(player_.list(way), kRoomForPlan, kStandLooks)) {
      if (robot_.rest_limb.empty()) {
        refused(client.number, command.id, {error::own_body, robot_.parts[*part], {}, {}}, now);
        return;
      }
      folds_ = Playing::rest_limb;
    }
  }
  player_.hold();
  then_.reset();
  playing_ = Playing::stand;
  status_ = Status::moving;
  misses_ = 0;
  authority_.wish(now, rounds_.start_of(command.seen).value_or(0));
  sound_until_ = 0;
  if (client.who.kind != "page") {
    play(Chime::about_to_move, now);
    sound_until_ = now + kSoundShort;
  }
  event(event::standing_up, {{"by", {{"kind", client.who.kind}, {"name", client.who.name}}}}, now);
  done(client, command, now);
}

void Core::lie_down(Client& client, const Command& command, Time now) {
  if (const auto why = refuse(Action::lie_down)) {
    refused(client.number, command.id, why, now);
    return;
  }
  lying_by_ = client.who;
  const Force force = health_.force();
  if (force == Force::limp && posture() == Posture::lying) {
    done(client, command, now);
    return;
  }
  if (status_ == Status::moving) {
    lie_when_settled_ = true;  // first: a stored motion is at rest at once
    settle(reason::asked, client.who, now);
    armed_ = false;
    done(client, command, now);
    return;
  }
  if (force != Force::holding || !(all() & ~known_).none()) {  // as in arming: read all, hold where they are
    start_waiting({Waiting::For::lie_down, client.number, command.id, 0, false, now}, now);
    return;
  }
  begin_lying("", notice(), false, now);
  done(client, command, now);
}

void Core::motors_off(Client& client, const Command& command, Time now) {
  if (const auto why = refuse(Action::motors_off)) {
    refused(client.number, command.id, why, now);
    return;
  }
  JointSet joints;
  if (!command.joints) joints = all();
  for (const std::string& name : command.joints.value_or(std::vector<std::string>{})) {
    const auto index = robot_.find(name);
    if (!index) {
      refused(client.number, command.id, {error::not_supported, name, {}, {}}, now);
      return;
    }
    joints.set(*index);
  }
  json names = json::array();
  for (JointIndex j = 0; j < robot_.joints.size(); ++j)
    if (joints[j]) names.push_back(robot_.joints[j].name);
  const Posture posture = this->posture();
  const RoundNumber stop = last_stop_ ? last_stop_->round : 0;
  if (!command.code) {
    const OffCode& off = off_code_.emplace(OffCode{random_hex(8), joints, now, stop, posture});
    const bool drops = (joints & robot_.carrying).any() && posture != Posture::lying;
    answer(client.number, command.id, {{"code", off.code}, {"joints", names}, {"drops", drops}}, now);
    return;
  }
  // What was confirmed must still be true.
  if (!off_code_ || off_code_->code != *command.code || off_code_->joints != joints || now - off_code_->now > kCode ||
      off_code_->stop != stop || off_code_->posture != posture) {
    refused(client.number, command.id, {error::too_old, "code", {}, {}}, now);
    return;
  }
  off_code_.reset();
  let_go(joints, now);
  known_ &= ~joints;
  will_.off |= joints;
  note_stop();
  json more = {{"by", {{"kind", client.who.kind}, {"name", client.who.name}}}};
  if (joints.count() == 1) more["part"] = names[0];
  event(event::motors_off, more, now);
  answer(client.number, command.id, {{"joints", names}}, now);
}

void Core::try_chime(Client& client, const Command& command, Time now) {
  Refusal why;
  if (!robot_.sounds) why.code = error::not_supported;
  if (now < tune_until_ && chime_ != Chime::trial) why.code = error::busy;
  if (why) {
    refused(client.number, command.id, why, now);
    return;
  }
  trial_ = command.notes;
  play(Chime::trial, now);
  done(client, command, now);
}

void Core::allow_assistant(Client& client, const Command& command, Time now) {
  Refusal why;
  if (waiting_ || status_ == Status::lying_down || lock_ || playing_ == Playing::stand)
    why.code = error::busy;
  else
    why = refuse_holding(false);
  if (!why && locked_hot_.any()) {
    JointIndex hot = 0;
    while (!locked_hot_[hot]) ++hot;
    why = {error::locked_hot, robot_.joints[hot].name, {}, {}};
  }
  if (!why && locked_battery_) why.code = error::locked_battery;
  if (why) {
    refused(client.number, command.id, why, now);
    return;
  }
  lose_control(reason::taken_over, client.who, now);
  end_permission(reason::taken_over, now);
  start_waiting({Waiting::For::allow, client.number, command.id, command.client, true, {}}, now);
}

void Core::stop(Client& client, const Command& command, Time now) {
  Party by = client.who;
  if (!client.speaks && command.by) {
    by = *command.by;
    if (by.kind == "button" || by.kind == "guard") by.kind = "program";  // those two are not behind any socket
  }
  latch(by, std::string(command.reason.empty() ? reason::asked : reason::renamed(command.reason)), std::nullopt, now);
  done(client, command, now);
}

void Core::plan(Client& /*client*/, Plan plan, Time now) {
  // An answer that crossed the end of the movement, or its beginning to end, whose latest end is not fixed yet.
  if (!wants_plans() || (status_ == Status::settling && !end_by_)) return;
  const bool gripped = plan.gripped;
  const auto walked = plan.walked;
  const auto walking = plan.walking;
  let_touch();
  const auto& touch = player_.touch();
  const auto read = touch ? health_.joint(touch->joint).position : std::nullopt;
  std::optional<PlanFault> fault;
  if (plan.lease != last_plan_lease_)
    fault = PlanFault{plan_check::wrong_lease, {}};
  else
    fault =
        player_.accept(std::move(plan), rounds_.number(), status_ == Status::settling ? end_by_ : std::nullopt, read);
  plan_fault_ = fault;
  if (!fault) {
    gripped_ = gripped;
    if (walked) walked_ = walked;
    walking_ = walking;
    return;
  }
  ++count_.plans_refused;
  json more = {{"check", fault->check}};
  if (fault->joint) more["part"] = robot_.joints[*fault->joint].name;
  if (!fault->part.empty()) more["part"] = fault->part;
  event(event::plan_refused, more, now);
}

}  // namespace hexodus::guard
