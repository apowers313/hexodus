// The command line of the guard.
#include <exception>
#include <iostream>
#include <map>
#include <string>
#include <vector>

#include "program/program.hpp"

namespace {
constexpr auto kUsage =
    "rospider-guard --robot FILE --settings FILE --run FOLDER --port DEVICE\n"
    "  --robot     robot.json: the robot, made from robot.toml\n"
    "  --settings  settings.json: the checked settings and calibration\n"
    "  --run       folder for the sockets and for what a restarted guard must know. Beside it the host makes on-trial\n"
    "  --port      serial port of the control board. It may be missing at the start\n";
}

int main(int argc, char** argv) try {
  const std::vector<std::string> words(argv + 1, argv + argc);
  if (words == std::vector<std::string>{"--help"}) {
    std::cout << kUsage;
    return 0;
  }
  if (words == std::vector<std::string>{"--version"}) {
    std::cout << ROSPIDER_VERSION << "\n";
    return 0;
  }
  std::map<std::string, std::string> given;
  bool good = words.size() == 8;
  for (std::size_t i = 0; good && i < words.size(); i += 2) good = given.emplace(words[i], words[i + 1]).second;
  for (const char* name : {"--robot", "--settings", "--run", "--port"}) good = good && given.contains(name);
  if (!good) {
    std::cerr << kUsage;
    return 2;
  }
  rospider::guard::run_guard({given["--robot"], given["--settings"], given["--run"], given["--port"]});
  return 0;
} catch (const std::exception& problem) {
  std::cerr << "rospider-guard: " << problem.what() << "\n";
  return 1;
}
