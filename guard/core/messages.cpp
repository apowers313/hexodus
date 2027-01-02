#include "core/messages.hpp"

#include <algorithm>
#include <cmath>
#include <exception>
#include <initializer_list>
#include <nlohmann/json.hpp>
#include <set>

#include "errors.hpp"

namespace hexodus::guard {

using nlohmann::json;

namespace {

constexpr std::size_t kLongestReason = 200;           // characters
constexpr std::int64_t kBig = 9'007'199'254'740'991;  // 2^53 - 1

struct Wrong final : std::exception {  // thrown inside this file only
  explicit Wrong(std::string field) : part(std::move(field)) {}
  std::string part;
};

constexpr auto kTypes = std::to_array<std::pair<std::string_view, Type>>({
    {"hello", Type::hello},
    {"take", Type::take},
    {"release", Type::release},
    {"keep", Type::keep},
    {"allow_assistant", Type::allow_assistant},
    {"end_permission", Type::end_permission},
    {"arm", Type::arm},
    {"wish", Type::wish},
    {"stand", Type::stand},
    {"lie_down", Type::lie_down},
    {"motors_off", Type::motors_off},
    {"clear_stop", Type::clear_stop},
    {"stop", Type::stop},
    {"show", Type::show},
    {"try_chime", Type::try_chime},
    {"chime", Type::chime},
    {"lie_down_after", Type::lie_down_after},
    {"lock", Type::lock},
    {"plan", Type::plan},
});
constexpr std::array<std::string_view, 3> kElsewhere = {"ask", "not_now", "visible"};  // of the web program's own

bool allowed(Door door, Type type) {
  switch (door) {
    case Door::web:
      return type != Type::lock && type != Type::plan;
    case Door::ros:
      switch (type) {
        case Type::hello:
        case Type::take:
        case Type::release:
        case Type::keep:
        case Type::arm:
        case Type::wish:
        case Type::stand:
        case Type::lie_down:
        case Type::stop:
          return true;
        default:
          return false;
      }
    case Door::watch:
      return type == Type::hello || type == Type::stop;
    case Door::service:
      return type == Type::hello || type == Type::lock;
    case Door::motion:
      return type == Type::hello || type == Type::plan;
  }
  return false;
}

// The number of characters of a printable text; -1 when it holds something that is not. The JSON reader has already
// refused text that is no UTF-8.
int printable(std::string_view text) {
  int count = 0;
  for (std::size_t i = 0; i < text.size(); ++count) {
    const auto byte = static_cast<unsigned char>(text[i]);
    const std::size_t length = byte < 0x80 ? 1U : byte < 0xE0 ? 2U : byte < 0xF0 ? 3U : 4U;
    if (i + length > text.size()) return -1;
    std::uint32_t code = length == 1 ? byte : byte & (0xFFU >> (length + 1));
    for (std::size_t k = 1; k < length; ++k) code = code << 6U | (static_cast<unsigned char>(text[i + k]) & 0x3FU);
    if (code < 0x20 || (code >= 0x7F && code <= 0x9F) || (code >= 0x2028 && code <= 0x202E) ||
        (code >= 0x2066 && code <= 0x2069))
      return -1;
    i += length;
  }
  return count;
}

bool is_hex(std::string_view text, std::size_t low, std::size_t high) {
  return text.size() >= low && text.size() <= high &&
         std::ranges::all_of(text, [](char c) { return (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f'); });
}

bool is_joint_name(std::string_view text) {
  return !text.empty() && text.size() <= 40 && text[0] >= 'a' && text[0] <= 'z' &&
         std::ranges::all_of(text, [](char c) { return (c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '_'; });
}

double real(const json& value, const std::string& part) {
  if (!value.is_number()) throw Wrong(part);
  const double number = value.get<double>();
  if (!std::isfinite(number)) throw Wrong(part);
  return number;
}

std::array<double, 3> three(const json& value, const std::string& part) {
  if (!value.is_array() || value.size() != 3) throw Wrong(part);
  return {real(value[0], part), real(value[1], part), real(value[2], part)};
}

// The fields of one object. Every field that is read is counted, so that done() finds unknown ones.
class Fields {
 public:
  explicit Fields(const json& object) : object_(object) {
    if (!object.is_object()) throw Wrong("");
  }

  const json* find(const char* name) {
    const auto found = object_.find(name);
    if (found == object_.end()) return nullptr;
    seen_.insert(name);
    return &*found;
  }
  const json& need(const char* name) {
    const json* value = find(name);
    if (value == nullptr) throw Wrong(name);
    return *value;
  }

  std::int64_t whole(const char* name, std::int64_t low, std::int64_t high) {
    return whole(need(name), name, low, high);
  }
  static std::int64_t whole(const json& value, const char* name, std::int64_t low, std::int64_t high) {
    if (!value.is_number_integer()) throw Wrong(name);
    if (value.is_number_unsigned() && value.get<std::uint64_t>() > static_cast<std::uint64_t>(high)) throw Wrong(name);
    const auto number = value.get<std::int64_t>();
    if (number < low || number > high) throw Wrong(name);
    return number;
  }
  bool yes(const char* name, bool otherwise) {
    const json* value = find(name);
    if (value == nullptr) return otherwise;
    if (!value->is_boolean()) throw Wrong(name);
    return value->get<bool>();
  }
  const std::string& text(const char* name) {
    const json& value = need(name);
    if (!value.is_string()) throw Wrong(name);
    return value.get_ref<const std::string&>();
  }
  template <typename Check>
  std::string text(const char* name, Check check) {
    const std::string& value = text(name);
    if (!check(value)) throw Wrong(name);
    return value;
  }
  template <typename Check>
  std::optional<std::string> maybe(const char* name, Check check) {
    if (!object_.contains(name)) return std::nullopt;
    return text(name, check);
  }

  void done() const {
    for (const auto& [name, value] : object_.items())
      if (!seen_.contains(name)) throw Wrong(is_joint_name(name) ? name : "");
  }

 private:
  const json& object_;
  std::set<std::string, std::less<>> seen_;
};

bool is_lease(std::string_view text) { return is_hex(text, 6, 32); }

Angles angles(const json& value, const char* name) {
  if (!value.is_array() || value.empty() || value.size() > kMaxJoints) throw Wrong(name);
  Angles result;
  result.reserve(value.size());
  for (const json& entry : value) result.push_back(real(entry, name));
  return result;
}

Plan plan(Fields& fields, const std::string& lease) {
  Plan plan;
  plan.round = fields.whole("for", 0, kBig);
  plan.lease = lease;
  plan.first = angles(fields.need("q1"), "q1");
  plan.second = angles(fields.need("q2"), "q2");
  const json& ending = fields.need("ending");
  if (!ending.is_array() || ending.size() < 2 || ending.size() > 5) throw Wrong("ending");
  for (const json& entry : ending) {
    Fields point(entry);
    const double seconds = real(point.need("s"), "ending");
    if (!(seconds > 0 && seconds <= 5)) throw Wrong("ending");
    plan.ending.push_back({seconds, angles(point.need("q"), "ending")});
    point.done();
  }
  plan.velocity = three(fields.need("velocity_estimate"), "velocity_estimate");
  if (!fields.need("done").is_boolean()) throw Wrong("done");
  plan.done = fields.yes("done", false);
  plan.gripped = fields.yes("gripped", false);
  if (const json* walked = fields.find("walked")) {
    Fields parts(*walked);
    Walked& to = plan.walked.emplace();
    to.number = parts.whole("number", 0, kBig);
    to.gone = real(parts.need("gone"), "walked");
    if (to.gone < 0 || !parts.need("reached").is_boolean() || !parts.need("done").is_boolean()) throw Wrong("walked");
    to.reached = parts.yes("reached", false);
    to.done = parts.yes("done", false);
    if (const json* by = parts.find("by")) {
      to.by_lidar = *by == "lidar";
      if (!to.by_lidar && *by != "steps") throw Wrong("walked");
    }
    parts.done();
  }
  if (const json* walking = fields.find("walking")) {
    Fields parts(*walking);
    plan.walking = three(parts.need("velocity"), "walking");
    parts.done();
  }
  return plan;
}

void read_wish(Fields& fields, Command& command) {
  if (const json* velocity = fields.find("velocity")) command.velocity = three(*velocity, "velocity");
  if (const json* pose = fields.find("pose")) {
    Fields parts(*pose);
    const char* const names[] = {"height", "roll", "pitch"};
    for (std::size_t i = 0; i < 3; ++i)
      if (const json* value = parts.find(names[i])) command.pose.at(i) = real(*value, names[i]);
    parts.done();
  }
  const auto read_angles = [&](const char* part, std::vector<std::pair<std::string, double>>& into) {
    const json* joints = fields.find(part);
    if (joints == nullptr) return;
    if (!joints->is_object() || joints->size() > kMaxJoints) throw Wrong(part);
    for (const auto& [name, value] : joints->items()) {
      if (!is_joint_name(name)) throw Wrong(part);
      into.emplace_back(name, real(value, name));
    }
  };
  read_angles("joints", command.targets);
  read_angles("leg", command.leg);
  if (!command.leg.empty() && command.leg.size() != 3) throw Wrong("leg");
  if (const json* within = fields.find("within")) command.within = real(*within, "within");
  if (!(command.within >= 0.033 && command.within <= 0.5)) throw Wrong("within");
  if (fields.find("gait") != nullptr) command.gait = fields.text("gait", is_joint_name);
  if (fields.find("touch") != nullptr) command.touch = fields.text("touch", is_joint_name);
  if (const json* until = fields.find("until")) {
    Fields parts(*until);
    Until& to = command.until.emplace();
    to.number = parts.whole("number", 0, kBig);
    to.unit = parts.text("unit", [](std::string_view t) { return t == "meters" || t == "radians" || t == "steps"; });
    to.amount = real(parts.need("amount"), "until");
    if (to.amount <= 0) throw Wrong("until");
    parts.done();
  }
}

void read_joints(Fields& fields, Command& command) {
  const json* joints = fields.find("joints");
  if (joints == nullptr) return;
  if (!joints->is_array() || joints->empty() || joints->size() > kMaxJoints) throw Wrong("joints");
  command.joints.emplace();
  for (const json& name : *joints) {
    if (!name.is_string() || !is_joint_name(name.get_ref<const std::string&>())) throw Wrong("joints");
    command.joints->push_back(name.get<std::string>());
  }
}

void read_by(Fields& fields, Command& command) {
  const json* by = fields.find("by");
  if (by == nullptr) return;
  Fields party(*by);
  const std::string kind = party.text("kind", [](std::string_view text) {
    return text == "page" || text == "program" || text == "ros" || text == "assistant" || text == "button" ||
           text == "guard";
  });
  command.by = Party{kind, party.text("name", is_name)};
}

std::optional<std::int64_t> number_of(const json& message) {
  try {
    if (const auto id = message.find("id"); id != message.end()) return Fields::whole(*id, "id", 0, kBig);
    return std::nullopt;
  } catch (const Wrong&) {
    return std::nullopt;  // whoever reads the command says so
  }
}

// A Stop is obeyed whatever else is wrong in its message. What cannot be read is left out, and a reason is made to fit.
Command read_stop(Door door, const json& message) {
  Command command;
  command.type = Type::stop;
  command.id = number_of(message);
  if (const auto reason = message.find("reason"); reason != message.end() && reason->is_string()) {
    const auto& text = reason->get_ref<const std::string&>();
    for (std::size_t at = 0, count = 0; at < text.size() && count < kLongestReason; ++count) {
      std::size_t end = at + 1;
      while (end < text.size() && (static_cast<unsigned char>(text[end]) & 0xC0U) == 0x80U) ++end;
      const std::string letter = text.substr(at, end - at);
      command.reason += printable(letter) == 1 ? letter : " ";
      at = end;
    }
  }
  if (door == Door::web) {
    try {
      Fields fields(message);
      read_by(fields, command);
    } catch (const Wrong&) {
      command.by.reset();
    }
  }
  return command;
}

Command read(Door door, Type type, Fields& fields) {
  Command command;
  command.type = type;
  fields.whole("v", 1, 1);
  if (type != Type::plan) {
    if (const json* id = fields.find("id")) command.id = Fields::whole(*id, "id", 0, kBig);
  }
  switch (type) {
    case Type::hello:
      if (door == Door::web) {
        command.kind = fields.maybe(
            "kind", [](std::string_view text) { return text == "page" || text == "program" || text == "assistant"; });
      } else if (door == Door::ros) {
        command.kind = fields.maybe("kind", [](std::string_view text) { return text == "ros" || text == "program"; });
      }
      command.name = fields.maybe("name", is_name);
      command.state = fields.yes("state", true);
      break;
    case Type::take:
      command.seen = fields.whole("seen", 0, kBig);
      command.from_other = fields.yes("from_other", false);
      command.name = fields.maybe("name", is_name);
      break;
    case Type::release:
      command.lease = fields.text("lease", is_lease);
      break;
    case Type::arm:
    case Type::keep:
    case Type::stand:
      command.lease = fields.text("lease", is_lease);
      command.seen = fields.whole("seen", 0, kBig);
      break;
    case Type::wish:
      command.lease = fields.text("lease", is_lease);
      command.seen = fields.whole("seen", 0, kBig);
      read_wish(fields, command);
      break;
    case Type::lie_down:
      command.seen = fields.whole("seen", 0, kBig);
      command.lease = fields.maybe("lease", is_lease);
      break;
    case Type::motors_off:
      command.seen = fields.whole("seen", 0, kBig);
      read_joints(fields, command);
      command.code = fields.maybe("code", [](std::string_view text) { return is_hex(text, 8, 8); });
      break;
    case Type::clear_stop:
      command.seen = fields.whole("seen", 0, kBig);
      break;
    case Type::allow_assistant:
      command.seen = fields.whole("seen", 0, kBig);
      command.client = fields.whole("client", 1, kBig);
      break;
    case Type::show:
      command.text = fields.text("text", [](std::string_view text) {
        return text.size() <= 18 && std::ranges::all_of(text, [](char c) { return c >= ' ' && c <= '~'; });
      });
      break;
    case Type::chime: {
      const std::string name =
          fields.text("name", [](std::string_view text) { return std::ranges::find(kChimes, text) != kChimes.end(); });
      command.chime = static_cast<Chime>(std::ranges::find(kChimes, name) - kChimes.begin());
      [[fallthrough]];
    }
    case Type::try_chime:
      try {
        command.notes = read_tune(fields.need("notes"));
      } catch (const std::runtime_error&) {
        throw Wrong("notes");
      } catch (const json::exception&) {
        throw Wrong("notes");
      }
      if (command.notes.empty() && command.type == Type::try_chime) throw Wrong("notes");
      break;
    case Type::lie_down_after:
      command.seconds = real(fields.need("seconds"), "seconds");
      if (!may_stand_alone(command.seconds)) throw Wrong("seconds");
      break;
    case Type::plan:
      command.lease = fields.text("lease", is_lease);
      command.plan = plan(fields, *command.lease);
      break;
    case Type::end_permission:
    case Type::lock:
    case Type::stop:  // read_stop
      break;
  }
  fields.done();
  return command;
}

}  // namespace

bool is_name(std::string_view text) {
  const int length = printable(text);
  return length >= 1 && length <= 40;
}

Parsed parse(Door door, std::string_view line) {
  Parsed result;
  result.error = error::bad_message;
  const json message = json::parse(line, nullptr, false);
  if (!message.is_object()) return result;
  result.id = number_of(message);
  try {
    Fields fields(message);
    const std::string& name = fields.text("t");
    const auto type = std::ranges::find(kTypes, name, &std::pair<std::string_view, Type>::first);
    if (type == kTypes.end() || !allowed(door, type->second)) {
      if (type != kTypes.end() || std::ranges::find(kElsewhere, name) != kElsewhere.end())
        result.error = error::not_allowed;
      return result;
    }
    result.command = type->second == Type::stop ? read_stop(door, message) : read(door, type->second, fields);
  } catch (const Wrong& wrong) {
    result.part = wrong.part;
  }
  return result;
}

}  // namespace hexodus::guard
