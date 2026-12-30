// rospider-camera: hands out color, gray and depth pictures and what is computed from them (sections 7.4 and 11.6).
#include <sys/signalfd.h>
#include <unistd.h>

#include <algorithm>
#include <csignal>
#include <cstdio>
#include <filesystem>
#include <fstream>
#include <map>
#include <nlohmann/json.hpp>
#include <optional>
#include <stdexcept>
#include <string>
#include <vector>

#include "capture.hpp"
#include "render.hpp"
#include "server.hpp"
#include "watch.hpp"

namespace {

using namespace rospider::camera;

constexpr const char* kUsage =
    "Usage: rospider-camera --source aurora930|recorded|simulated --robot FILE --settings FILE --run FOLDER\n"
    "                       [--path FOLDER]   the recording; the socket of the simulator; for aurora930 where the\n"
    "                                         camera library lies (default: /opt/rospider/camera)\n";

struct WrongUse : std::runtime_error {
  using std::runtime_error::runtime_error;
};

std::map<std::string, std::string> read_options(int argc, char** argv) {
  std::map<std::string, std::string> options;
  for (int i = 1; i < argc; i += 2) {
    const std::string name = argv[i];
    if (i + 1 == argc ||
        (name != "--source" && name != "--robot" && name != "--settings" && name != "--run" && name != "--path")) {
      throw WrongUse(name + " is not known, or has no value");
    }
    options[name] = argv[i + 1];
  }
  for (const char* const name : {"--source", "--robot", "--settings", "--run"}) {
    if (!options.contains(name)) throw WrongUse(std::string(name) + " is missing");
  }
  return options;
}

MakeSource choose_source(const std::map<std::string, std::string>& options) {
  const std::string& name = options.at("--source");
  const auto path = options.find("--path");
  if (name == "aurora930") {
    return [folder = path != options.end() ? path->second : "/opt/rospider/camera"] { return open_aurora930(folder); };
  }
  if (name != "recorded" && name != "simulated") throw WrongUse("There is no source " + name);
  if (path == options.end()) throw WrongUse("--source " + name + " needs --path");
  if (name == "simulated") return [folder = path->second] { return open_simulated(folder); };
  return [folder = path->second] { return open_recorded(folder); };
}

nlohmann::json read_json(const std::string& path) {
  std::ifstream file(path);
  if (!file) throw std::runtime_error(path + " cannot be read");
  return nlohmann::json::parse(file);
}

// The sensor of the robot file that has color pictures; null when the robot has no camera.
nlohmann::json find_camera(const nlohmann::json& robot) {
  for (const auto& sensor : robot.at("sensor")) {
    const auto& kinds = sensor.at("kinds");
    if (std::find(kinds.begin(), kinds.end(), "color") != kinds.end()) return sensor;
  }
  return nullptr;
}

// SIGTERM and SIGINT become a descriptor. Called before any thread starts, so that all threads leave them alone.
int open_signals() {
  sigset_t signals{};
  sigemptyset(&signals);
  sigaddset(&signals, SIGTERM);
  sigaddset(&signals, SIGINT);
  (void)pthread_sigmask(SIG_BLOCK, &signals, nullptr);
  const int descriptor = ::signalfd(-1, &signals, SFD_CLOEXEC);
  if (descriptor < 0) throw std::runtime_error("No signal descriptor");
  return descriptor;
}

int run(int argc, char** argv) {
  const auto options = read_options(argc, argv);
  const auto make_source = choose_source(options);
  const auto camera = find_camera(read_json(options.at("--robot")));
  const bool on = read_json(options.at("--settings")).at("owner").at("camera").at("mode").get<std::string>() != "off";
  if (camera.is_null()) {
    (void)std::fputs("This robot has no camera\n", stderr);
    tell_systemd("READY=1");
    return 0;
  }
  const int end = open_signals();
  const std::string& folder = options.at("--run");
  std::filesystem::create_directories(folder);  // on the robot the host has made it, for this account
  const HangNotes notes(folder + "/camera-gpu-hung");
  const bool processor_only = notes.too_many();
  if (processor_only) {
    (void)std::fputs("The graphics processor hung twice within 10 minutes. This time the processor computes\n", stderr);
  }

  Watch watch([&notes](Watch::Call call) {
    if (call == Watch::kGpu) notes.add();
    (void)std::fprintf(stderr, "%s hangs. This program ends, so that it is started again\n",
                       call == Watch::kGpu ? "The graphics processor" : "The camera library");
    ::_exit(1);
  });
  Features features(watch, processor_only);
  std::optional<Capture> capture;
  if (on) capture.emplace(make_source, watch);
  Server server(folder + "/" + camera.at("socket").get<std::string>(), camera.at("frame").get<std::string>(),
                camera.at("kinds").get<std::vector<std::string>>(), on ? &*capture : nullptr, features);
  (void)std::fprintf(stderr, "rospider-camera %s: %s, %s\n", ROSPIDER_VERSION, options.at("--source").c_str(),
                     on ? "waiting for readers" : "switched off in the settings");
  tell_systemd("READY=1");
  server.run(end);
  tell_systemd("STOPPING=1");
  return 0;
}

}  // namespace

int main(int argc, char** argv) {
  try {
    return run(argc, argv);
  } catch (const WrongUse& error) {
    (void)std::fprintf(stderr, "rospider-camera: %s\n%s", error.what(), kUsage);
    return 2;
  } catch (const std::exception& error) {
    (void)std::fprintf(stderr, "rospider-camera: %s\n", error.what());
    return 1;
  }
}
