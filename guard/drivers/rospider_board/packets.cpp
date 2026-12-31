#include "drivers/rospider_board/packets.hpp"

#include <algorithm>

namespace rospider::guard::board {

namespace {

// The lengths a function can have from the board. A damaged length would else hold back all that follows it.
bool plausible(std::uint8_t function, std::uint8_t length) {
  switch (function) {
    case kSystem:
      return length == 3;
    case kServoBus:
      return length >= 4 && length <= 7;
    case kButtons:
      return length == 2;
    case kImu:
      return length == 24;
    case kGamepad:
      return length == 7;
    default:
      return false;
  }
}

}  // namespace

std::uint8_t crc8(std::span<const std::uint8_t> data) {
  unsigned crc = 0;
  for (const std::uint8_t byte : data) {
    crc ^= byte;
    for (int bit = 0; bit < 8; ++bit) crc = (crc >> 1U) ^ ((crc & 1U) != 0 ? 0x8CU : 0U);
  }
  return static_cast<std::uint8_t>(crc);
}

bool allowed(std::uint8_t function, std::span<const std::uint8_t> payload) {
  switch (function) {
    case kBuzzer:
      // A pause of 0 or a count of 0 would sound without end.
      return payload.size() == 8 && payload[4] + payload[5] != 0 && payload[6] + payload[7] != 0;
    case kDisplay:
      return payload.size() >= 2 && payload.size() <= 2 + 23 && (payload[0] == 1 || payload[0] == 2) &&
             payload[1] == payload.size() - 2;
    case kServoBus:
      if (payload.empty()) return false;
      switch (payload[0]) {
        case kMove: {
          if (payload.size() < 7 || payload.size() != 4U + 3U * payload[3]) return false;
          const int milliseconds = payload[1] + 256 * payload[2];
          if (milliseconds < 1 || milliseconds > 100) return false;  // safe to hold when the computer dies (rule 4)
          for (std::size_t i = 4; i < payload.size(); i += 3)
            if (payload[i] == 0 || payload[i] > 253 || payload[i + 1] + 256 * payload[i + 2] > 1000) return false;
          return true;
        }
        case kRelease:
        case kReadPosition:
        case kReadVoltage:
        case kReadTemperature:
        case kReadHolding:
        case kReadOffset:
        case kReadLimits:
        case kReadSwitchOff:
          return payload.size() == 2 && payload[1] >= 1 && payload[1] <= 253;  // never all servos at once
        default:
          return false;
      }
    default:
      return false;
  }
}

Bytes packet(std::uint8_t function, std::span<const std::uint8_t> payload) {
  if (!allowed(function, payload)) return {};
  Bytes result = {0xAA, 0x55, function, static_cast<std::uint8_t>(payload.size())};
  result.insert(result.end(), payload.begin(), payload.end());
  result.push_back(crc8(std::span(result).subspan(2)));
  return result;
}

std::size_t Reader::skip(std::size_t from) const {
  for (; from < waiting_.size(); ++from) {
    if (waiting_[from] != 0xAA) continue;
    const std::size_t here = waiting_.size() - from;
    if (here >= 2 && waiting_[from + 1] != 0x55) continue;
    if (here >= 4 && !plausible(waiting_[from + 2], waiting_[from + 3])) continue;
    break;
  }
  return from;
}

Reader::Found Reader::look(std::size_t from) const {
  const std::size_t start = skip(from);
  if (waiting_.size() - start < 4) return {};
  const std::size_t length = 5U + waiting_[start + 3];
  if (waiting_.size() - start < length) return {};
  const auto body = std::span(waiting_).subspan(start + 2, length - 3);
  return {start, length, crc8(body) == waiting_[start + length - 1]};
}

}  // namespace rospider::guard::board
