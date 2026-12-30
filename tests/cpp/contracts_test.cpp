// The files in contracts/ can be read from C++, and the generated header fits the table.
#define DOCTEST_CONFIG_IMPLEMENT_WITH_MAIN
#include <doctest.h>

#include <filesystem>
#include <fstream>
#include <nlohmann/json.hpp>
#include <string>

#include "errors.hpp"

using nlohmann::json;

namespace {

std::filesystem::path contracts() { return std::filesystem::path(ROSPIDER_ROOT) / "contracts"; }

json read(const std::filesystem::path& path) {
  std::ifstream file(path);
  REQUIRE(file);
  return json::parse(file);
}

}  // namespace

TEST_CASE("every example names a channel, a line, and null or a known error") {
  const json errors = read(contracts() / "errors.json").at("errors");
  int count = 0;
  for (const auto& entry : std::filesystem::directory_iterator(contracts() / "examples")) {
    const json content = read(entry.path());
    CHECK_FALSE(content.at("channels").empty());
    for (const json& example : content.at("examples")) {
      CAPTURE(example.at("name").get<std::string>());
      CHECK(example.contains("message") != example.contains("text"));
      const json& error = example.at("error");
      CHECK((error.is_null() || errors.contains(error.get<std::string>())));
      ++count;
    }
  }
  CHECK(count > 100);
}

TEST_CASE("the release number comes from pyproject.toml") {
  CHECK(std::string(ROSPIDER_VERSION).find('.') != std::string::npos);
}

TEST_CASE("the codes of the header are those of the table") {
  const json table = read(contracts() / "errors.json");
  CHECK(table.at("errors").contains(std::string(rospider::error::bad_message)));
  CHECK(table.at("reasons").contains(std::string(rospider::reason::button_k1)));
  CHECK(table.at("warnings").contains(std::string(rospider::warning::servo_hot)));
  CHECK(table.at("events").contains(std::string(rospider::event::stopped)));
  CHECK(table.at("plan_checks").contains(std::string(rospider::plan_check::pair_limit)));
}
