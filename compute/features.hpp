// The arithmetic of hexodus_compute_features, shared by both backends. Only whole numbers, so that both give the same
// bytes.
//
// Corners: FAST (Rosten and Drummond, 2006), a circle of 16 pixels of which 9 in a row are brighter or darker than the
// center. Direction and descriptor: as in ORB (Rublee and others, 2011), the center of brightness of a disc, and
// comparisons of brightness between pairs of small squares, turned with the corner. The pairs are drawn here by a
// fixed rule; no table of others is used.
#pragma once

#include <array>
#include <cstddef>
#include <cstdint>

#include "hexodus_compute.h"

#ifdef __CUDACC__
#define HEXODUS_COMPUTE_BOTH __host__ __device__
#else
#define HEXODUS_COMPUTE_BOTH
#endif

namespace hexodus_compute {

constexpr int kRadius = 15;                      // of the disc described
constexpr int kMargin = 16;                      // a corner nearer to the edge cannot be described
constexpr int kBits = 160;                       // of a descriptor
constexpr int kTurns = 32;                       // directions told apart
constexpr int kMaxSide = 16384;                  // pixels
constexpr float kTurnStep = 0.196349540849362F;  // 2 pi / kTurns

// For each direction and bit two places: x1, y1, x2, y2, relative to the corner.
using Pattern = std::array<int8_t, static_cast<std::size_t>(kTurns) * kBits * 4>;

// 16384 * cos(k * 2 pi / 32)
HEXODUS_COMPUTE_BOTH inline int cosine(int k) {
  constexpr int quarter[9] = {16384, 16069, 15137, 13623, 11585, 9102, 6270, 3196, 0};
  k %= kTurns;
  if (k > 16) k = kTurns - k;
  return k <= 8 ? quarter[k] : -quarter[16 - k];
}
HEXODUS_COMPUTE_BOTH inline int sine(int k) { return cosine(k + 24); }

// Places are dense near the corner and at most 13 pixels away: sums of three even draws, drawn again when outside.
inline Pattern make_pattern() {
  uint32_t state = 1;
  const auto draw = [&state] {
    int sum = 0;
    for (int i = 0; i < 3; ++i) {
      state = state * 1664525U + 1013904223U;
      sum += static_cast<int>((state >> 16U) % 13U) - 6;
    }
    return sum;
  };
  const auto turned = [](int along, int across) {  // divided by 16384 and rounded
    const int value = along + across;
    return static_cast<int8_t>(value >= 0 ? (value + 8192) / 16384 : -((8192 - value) / 16384));
  };
  Pattern pattern{};
  for (int bit = 0; bit < kBits;) {
    const int x1 = draw();
    const int y1 = draw();
    const int x2 = draw();
    const int y2 = draw();
    const bool same = x1 == x2 && y1 == y2;
    if (same || x1 * x1 + y1 * y1 > 169 || x2 * x2 + y2 * y2 > 169) continue;
    for (int k = 0; k < kTurns; ++k) {
      int8_t* const place = pattern.data() + (static_cast<std::ptrdiff_t>(k) * kBits + bit) * 4;
      place[0] = turned(x1 * cosine(k), -y1 * sine(k));
      place[1] = turned(x1 * sine(k), y1 * cosine(k));
      place[2] = turned(x2 * cosine(k), -y2 * sine(k));
      place[3] = turned(x2 * sine(k), y2 * cosine(k));
    }
    ++bit;
  }
  return pattern;
}

// The largest contrast at which the pixel is still a corner; 0 when that is below `threshold` (1 to 255).
HEXODUS_COMPUTE_BOTH inline uint8_t corner_score(const uint8_t* pixel, std::ptrdiff_t stride, int threshold) {
  constexpr int dx[16] = {0, 1, 2, 3, 3, 3, 2, 1, 0, -1, -2, -3, -3, -3, -2, -1};
  constexpr int dy[16] = {-3, -3, -2, -1, 0, 1, 2, 3, 3, 3, 2, 1, 0, -1, -2, -3};
  const int center = *pixel;
  const auto difference = [&](int i) { return pixel[dy[i] * stride + dx[i]] - center; };
  const auto flat = [threshold](int value) { return value < threshold && -value < threshold; };
  // Nine in a row hold one of each two opposite pixels.
  if (flat(difference(0)) && flat(difference(8))) return 0;
  if (flat(difference(4)) && flat(difference(12))) return 0;
  int around[16];
  for (int i = 0; i < 16; ++i) around[i] = difference(i);
  int best = 0;
  for (int start = 0; start < 16; ++start) {
    int brighter = 255;
    int darker = 255;
    for (int i = start; i < start + 9; ++i) {
      const int value = around[i % 16];
      if (value < brighter) brighter = value;
      if (-value < darker) darker = -value;
    }
    if (brighter > best) best = brighter;
    if (darker > best) best = darker;
  }
  return static_cast<uint8_t>(best >= threshold ? best : 0);
}

// Whether a score is the highest of the nine around it. Of equal neighbors the first in reading order counts.
HEXODUS_COMPUTE_BOTH inline bool is_peak(const uint8_t* score, int width) {
  const int own = *score;
  if (own == 0) return false;
  const uint8_t* const above = score - width;
  const uint8_t* const below = score + width;
  return above[-1] < own && above[0] < own && above[1] < own && score[-1] < own && score[1] <= own &&
         below[-1] <= own && below[0] <= own && below[1] <= own;
}

// Sorting these upward puts the best corner first, and equal ones in reading order.
HEXODUS_COMPUTE_BOTH inline uint64_t corner_key(int score, int x, int y, int width) {
  return static_cast<uint64_t>(255 - score) << 32U | static_cast<uint32_t>(y * width + x);
}

HEXODUS_COMPUTE_BOTH inline int square_sum(const uint8_t* pixel, std::ptrdiff_t stride) {  // 5 by 5
  int sum = 0;
  for (int y = -2; y <= 2; ++y) {
    for (int x = -2; x <= 2; ++x) sum += pixel[y * stride + x];
  }
  return sum;
}

HEXODUS_COMPUTE_BOTH inline hexodus_compute_feature describe(const hexodus_compute_gray8& picture, uint64_t key,
                                                             const int8_t* pattern) {
  const int place = static_cast<int>(key & 0xffffffffU);
  const int column = place % picture.width;
  const int row = place / picture.width;
  const std::ptrdiff_t stride = picture.stride;
  const uint8_t* const pixel = picture.data + row * stride + column;

  int across = 0;
  int down = 0;
  for (int y = -kRadius; y <= kRadius; ++y) {
    for (int x = -kRadius; x <= kRadius; ++x) {
      if (x * x + y * y > kRadius * kRadius) continue;
      const int value = pixel[y * stride + x];
      across += x * value;
      down += y * value;
    }
  }
  int turn = 0;
  int64_t farthest = -1;
  for (int k = 0; k < kTurns; ++k) {
    const int64_t along = static_cast<int64_t>(across) * cosine(k) + static_cast<int64_t>(down) * sine(k);
    if (along > farthest) {
      farthest = along;
      turn = k;
    }
  }

  hexodus_compute_feature feature{};
  feature.x = static_cast<float>(column);
  feature.y = static_cast<float>(row);
  feature.score = static_cast<float>(255 - static_cast<int>(key >> 32U));
  feature.angle = static_cast<float>(turn) * kTurnStep;
  feature.size = static_cast<float>(2 * kRadius + 1);
  const int8_t* at = pattern + static_cast<std::ptrdiff_t>(turn) * kBits * 4;
  for (int bit = 0; bit < kBits; ++bit, at += 4) {
    const int first = square_sum(pixel + at[1] * stride + at[0], stride);
    const int second = square_sum(pixel + at[3] * stride + at[2], stride);
    if (first < second) feature.descriptor[bit / 8] |= static_cast<uint8_t>(1U << (bit % 8U));
  }
  return feature;
}

}  // namespace hexodus_compute
