// Joins robot file, driver, rules and sockets, and waits: the only place where the guard does.
#pragma once

#include <filesystem>
#include <string>

namespace rospider::guard {

struct Options {
  std::filesystem::path robot, settings, run;
  std::string port;
};

// Runs until SIGTERM or SIGINT and the robot lies. Throws std::runtime_error when it cannot begin.
void run_guard(const Options& options);

}  // namespace rospider::guard
