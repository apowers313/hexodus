#include "core/notes.hpp"

#include <fcntl.h>
#include <unistd.h>

#include <cmath>
#include <fstream>
#include <nlohmann/json.hpp>

#include "errors.hpp"

namespace hexodus::guard {

using nlohmann::json;

namespace {

constexpr auto kRoundFile = "guard-round.json";
constexpr auto kStopFile = "guard-stop.json";

json read_line(const std::filesystem::path& path) {
  std::ifstream stream(path);
  std::string line;
  std::getline(stream, line);  // what follows may be left from a longer note before
  return json::parse(line, nullptr, false);
}

void write_all(int file, const std::string& text) {
  // One call: a guard that is ended leaves either the old note or the new one.
  [[maybe_unused]] const ssize_t written = ::pwrite(file, text.data(), text.size(), 0);
}

}  // namespace

Notes::Notes(std::filesystem::path folder, std::string boot) : folder_(std::move(folder)), boot_(std::move(boot)) {}

Notes::~Notes() {
  if (file_ >= 0) ::close(file_);
}

Notes::Found Notes::read(std::size_t joints) const {
  Found found;
  if (folder_.empty()) return found;
  try {
    const json note = read_line(folder_ / kRoundFile);
    if (note.is_object() && note.at("boot") == boot_) {
      found.any = true;
      found.round = note.at("round").get<RoundNumber>();
      if (note.contains("ending")) {
        Path path{note.at("from").get<Angles>(), {}, 0};
        bool good = path.from.size() == joints;
        for (const json& point : note.at("ending")) {
          path.points.push_back({point.at(0).get<double>(), point.at(1).get<Angles>()});
          const double before = path.points.size() > 1 ? path.points[path.points.size() - 2].at : 0;
          good = good && path.points.back().angles.size() == joints && path.points.back().at > before &&
                 path.points.back().at < 1000;
        }
        if (good) {
          found.walked = note.at("now").get<double>();
          found.ending = path;
        }
      }
    }
  } catch (const json::exception&) {
    found = {};  // damaged: as if there were none
  }
  try {
    const auto path = folder_ / kStopFile;
    std::error_code ignored;
    const json note = std::filesystem::exists(path, ignored) ? read_line(path) : json{{"boot", ""}};
    if (note.at("boot") == boot_) {
      StopRecord stop{note.at("round").get<RoundNumber>(),
                      note.at("now").get<double>(),
                      {note.at("by").at("kind").get<std::string>(), note.at("by").at("name").get<std::string>()},
                      std::string(reason::renamed(note.at("reason").get<std::string>())),
                      {}};
      if (note.contains("part") && note.at("part").get<std::size_t>() < joints)
        stop.part = note.at("part").get<std::size_t>();
      found.will.no_lying = note.at("no_lying").get<bool>();
      for (const json& joint : note.at("off"))
        if (joint.get<std::size_t>() < joints) found.will.off.set(joint.get<std::size_t>());
      found.any = true;
      found.stop = stop;
    }
  } catch (const json::exception&) {
    // A stop was noted but cannot be read. It counts as a person's: the careful reading.
    found.any = true;
    found.stop = StopRecord{0, 0, {"guard", "guard"}, "restarted", {}};
  }
  return found;
}

bool Notes::stop(const StopRecord* latched, const PersonsWill& will) {
  if (folder_.empty()) return true;
  const auto path = folder_ / kStopFile;
  std::error_code error;
  if (latched == nullptr) {
    std::filesystem::remove(path, error);
    return !error;
  }
  json note = {{"boot", boot_},
               {"round", latched->round},
               {"now", latched->now},
               {"by", {{"kind", latched->by.kind}, {"name", latched->by.name}}},
               {"reason", latched->reason},
               {"no_lying", will.no_lying},
               {"off", json::array()}};
  for (JointIndex j = 0; j < will.off.size(); ++j)
    if (will.off[j]) note["off"].push_back(j);
  if (latched->part) note["part"] = *latched->part;
  auto fresh = path;
  fresh += ".new";
  std::ofstream stream(fresh, std::ios::trunc);
  stream << note.dump() << "\n";
  stream.close();
  const bool whole = !stream.fail();
  std::filesystem::rename(fresh, path, error);  // half a note, too: it counts as a stop
  return whole && !error;
}

void Notes::round(RoundNumber round, Time now, const std::optional<Path>& ending) {
  if (folder_.empty()) return;
  if (file_ < 0) file_ = ::open((folder_ / kRoundFile).c_str(), O_WRONLY | O_CREAT | O_CLOEXEC, 0600);
  if (file_ < 0) return;
  json note = {{"boot", boot_}, {"round", round}, {"now", now}};
  if (ending) {
    const auto rounded = [](const Angles& angles) {
      json list = json::array();
      for (const double angle : angles) list.push_back(std::round(angle * 1e5) / 1e5);
      return list;
    };
    note["from"] = rounded(ending->from);
    for (const Path::Point& point : ending->points) note["ending"].push_back({point.at, rounded(point.angles)});
  }
  write_all(file_, note.dump() + "\n");
}

}  // namespace hexodus::guard
