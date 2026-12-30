// The lens as it stands in answers, recordings and the simulator's lines.
#pragma once

#include <cmath>
#include <nlohmann/json.hpp>
#include <stdexcept>

#include "picture.hpp"

namespace rospider::camera {

inline Lens lens_from_json(const nlohmann::json& json) {
  const auto number = [](const nlohmann::json& value) {
    const auto got = value.get<double>();
    if (!std::isfinite(got)) throw std::runtime_error("the lens holds a number that is not finite");
    return got;
  };
  Lens lens{number(json.at("fx")), number(json.at("fy")), number(json.at("cx")), number(json.at("cy")), {}};
  const auto& distortion = json.at("distortion");
  if (distortion.size() > lens.distortion.size()) throw std::runtime_error("the lens has more than 5 distortions");
  for (std::size_t i = 0; i < distortion.size(); ++i) lens.distortion.at(i) = number(distortion.at(i));
  return lens;
}

inline nlohmann::ordered_json lens_to_json(const Lens& lens) {
  return {{"fx", lens.fx}, {"fy", lens.fy}, {"cx", lens.cx}, {"cy", lens.cy}, {"distortion", lens.distortion}};
}

}  // namespace rospider::camera
