// Packets of the ROSpider's control board: AA 55, function, length, payload, CRC-8. The facts are those of the public
// hardware specification, "Control board serial protocol". Only what this driver may send has a name here.
#pragma once

#include <cstddef>
#include <cstdint>
#include <span>
#include <vector>

namespace rospider::guard::board {

using Bytes = std::vector<std::uint8_t>;

enum Function : std::uint8_t {
  kSystem = 0x00,
  kBuzzer = 0x02,
  kServoBus = 0x05,
  kButtons = 0x06,
  kImu = 0x07,
  kGamepad = 0x08,
  kDisplay = 0x0A,
};
enum ServoCommand : std::uint8_t {
  kMove = 0x01,
  kReadPosition = 0x05,
  kReadVoltage = 0x07,
  kReadTemperature = 0x09,
  kRelease = 0x0B,  // the maker's library calls this one "enable torque"; by all other sources the servo lets go
  kReadHolding = 0x0D,
  kReadOffset = 0x22,
  kReadLimits = 0x32,
  kReadSwitchOff = 0x3A,
};

std::uint8_t crc8(std::span<const std::uint8_t> data);

// Whether a packet is on the short list of those that may be sent. Nothing that a servo stores is on it (record 0016).
bool allowed(std::uint8_t function, std::span<const std::uint8_t> payload);

// The packet as bytes; empty when it is not allowed.
Bytes packet(std::uint8_t function, std::span<const std::uint8_t> payload);

// Finds packets in a stream of bytes. After damage it looks for the next start from the byte after the last one, so a
// good packet is never lost to a damaged one before it.
class Reader {
 public:
  // Calls good(function, payload) for each packet and returns the number of wrong checksums.
  template <typename Good>
  int feed(std::span<const std::uint8_t> data, Good good) {
    waiting_.insert(waiting_.end(), data.begin(), data.end());
    int bad = 0;
    std::size_t at = 0;
    for (;;) {
      const Found found = look(at);
      if (found.length == 0) break;
      if (found.good) good(waiting_[found.start + 2], std::span(waiting_).subspan(found.start + 4, found.length - 5));
      if (!found.good) ++bad;
      at = found.good ? found.start + found.length : found.start + 1;
    }
    waiting_.erase(waiting_.begin(), waiting_.begin() + static_cast<std::ptrdiff_t>(skip(at)));
    return bad;
  }
  void clear() { waiting_.clear(); }

 private:
  struct Found {
    std::size_t start = 0, length = 0;  // length 0: no whole packet yet
    bool good = false;
  };
  Found look(std::size_t from) const;
  std::size_t skip(std::size_t from) const;  // the first byte that may still begin a packet

  Bytes waiting_;
};

}  // namespace rospider::guard::board
