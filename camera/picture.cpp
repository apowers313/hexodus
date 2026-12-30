#include "picture.hpp"

#include <turbojpeg.h>
#include <zlib.h>

#include <algorithm>
#include <bit>
#include <initializer_list>
#include <string>
#include <string_view>

namespace rospider::camera {

static_assert(std::endian::native == std::endian::little, "depth pictures are little endian");

namespace {

constexpr int kQuality = 80;

struct Turbo {
  explicit Turbo(tjhandle handle) : get(handle) {
    if (get == nullptr) throw std::runtime_error("The JPEG library cannot start");
  }
  ~Turbo() { (void)tjDestroy(get); }
  Turbo(const Turbo&) = delete;
  Turbo& operator=(const Turbo&) = delete;
  void check(int result, const char* what) const {
    if (result != 0) throw std::runtime_error(std::string(what) + ": " + tjGetErrorStr2(get));
  }
  tjhandle get;
};

// Cb and Cr in planes of their own, as the JPEG library wants them.
struct Planes {
  explicit Planes(const PictureSet& set) : cb(set.pixels() / 4), cr(set.pixels() / 4) {
    const uint8_t* pair = set.color.data() + set.pixels();
    for (std::size_t i = 0; i < cb.size(); ++i, pair += 2) {
      cb[i] = pair[0];
      cr[i] = pair[1];
    }
    pointers = {set.color.data(), cb.data(), cr.data()};
    strides = {set.width, set.width / 2, set.width / 2};
  }
  Bytes cb, cr;
  std::array<const unsigned char*, 3> pointers{};
  std::array<int, 3> strides{};
};

void append_number(Bytes& bytes, uint32_t value) {
  for (const unsigned shift : {24U, 16U, 8U, 0U}) bytes.push_back(static_cast<uint8_t>(value >> shift));
}

void append_chunk(Bytes& png, std::string_view name, const Bytes& content) {
  append_number(png, static_cast<uint32_t>(content.size()));
  const std::size_t start = png.size();
  png.insert(png.end(), name.begin(), name.end());
  png.insert(png.end(), content.begin(), content.end());
  append_number(png, static_cast<uint32_t>(crc32(0, png.data() + start, static_cast<uInt>(png.size() - start))));
}

}  // namespace

bool well_formed(const PictureSet& set) {
  return set.width >= 2 && set.height >= 2 && set.width <= kMaxSide && set.height <= kMaxSide && set.width % 2 == 0 &&
         set.height % 2 == 0 && set.color.size() == set.pixels() * 3 / 2 && set.depth.size() == set.pixels() * 2;
}

Bytes to_rgb(const PictureSet& set) {
  const Turbo turbo(tjInitDecompress());
  Planes planes(set);
  Bytes rgb(set.pixels() * 3);
  turbo.check(tjDecodeYUVPlanes(turbo.get, planes.pointers.data(), planes.strides.data(), TJSAMP_420, rgb.data(),
                                set.width, 0, set.height, TJPF_RGB, 0),
              "The color picture cannot be converted");
  return rgb;
}

Bytes to_jpeg(const PictureSet& set) {
  const Turbo turbo(tjInitCompress());
  Planes planes(set);
  Bytes jpeg(tjBufSize(set.width, set.height, TJSAMP_420));
  unsigned char* out = jpeg.data();
  unsigned long size = jpeg.size();  // NOLINT(google-runtime-int): the library's type
  turbo.check(tjCompressFromYUVPlanes(turbo.get, planes.pointers.data(), set.width, planes.strides.data(), set.height,
                                      TJSAMP_420, &out, &size, kQuality, TJFLAG_NOREALLOC),
              "The JPEG cannot be made");
  jpeg.resize(size);
  return jpeg;
}

Bytes depth_to_png(const PictureSet& set) {
  // Each row: a filter, then the difference to the row above, the high byte of each pixel first.
  constexpr uint8_t kUp = 2;
  const std::size_t row = static_cast<std::size_t>(set.width) * 2;
  Bytes filtered;
  filtered.reserve((row + 1) * static_cast<std::size_t>(set.height));
  for (std::size_t start = 0; start < set.depth.size(); start += row) {
    filtered.push_back(kUp);
    for (std::size_t i = 0; i < row; ++i) {
      const std::size_t at = start + (i ^ 1U);
      filtered.push_back(static_cast<uint8_t>(set.depth[at] - (start > 0 ? set.depth[at - row] : 0)));
    }
  }
  uLongf size = compressBound(static_cast<uLong>(filtered.size()));
  Bytes packed(size);
  if (compress2(packed.data(), &size, filtered.data(), static_cast<uLong>(filtered.size()), Z_BEST_SPEED) != Z_OK) {
    throw std::runtime_error("The depth picture cannot be compressed");
  }
  packed.resize(size);

  Bytes header;
  append_number(header, static_cast<uint32_t>(set.width));
  append_number(header, static_cast<uint32_t>(set.height));
  header.insert(header.end(), {16, 0, 0, 0, 0});  // 16 bits, gray, nothing special
  Bytes png{0x89, 'P', 'N', 'G', '\r', '\n', 0x1a, '\n'};
  append_chunk(png, "IHDR", header);
  append_chunk(png, "IDAT", packed);
  append_chunk(png, "IEND", {});
  return png;
}

void from_jpeg(const Bytes& jpeg, PictureSet& set) {
  const Turbo turbo(tjInitDecompress());
  const auto size = static_cast<unsigned long>(jpeg.size());  // NOLINT(google-runtime-int): the library's type
  int sampling = 0;
  int colors = 0;
  turbo.check(tjDecompressHeader3(turbo.get, jpeg.data(), size, &set.width, &set.height, &sampling, &colors),
              "This is not a JPEG");
  if (sampling != TJSAMP_420 || set.width % 2 != 0 || set.height % 2 != 0 || set.width > kMaxSide ||
      set.height > kMaxSide) {
    throw std::runtime_error("The JPEG must have 4:2:0 color and an even width and height");
  }
  Bytes cb(set.pixels() / 4);
  Bytes cr(set.pixels() / 4);
  set.color.resize(set.pixels() * 3 / 2);
  std::array<unsigned char*, 3> planes{set.color.data(), cb.data(), cr.data()};
  std::array<int, 3> strides{set.width, set.width / 2, set.width / 2};
  turbo.check(
      tjDecompressToYUVPlanes(turbo.get, jpeg.data(), size, planes.data(), set.width, strides.data(), set.height, 0),
      "The JPEG is damaged");
  uint8_t* pair = set.color.data() + set.pixels();
  for (std::size_t i = 0; i < cb.size(); ++i, pair += 2) {
    pair[0] = cb[i];
    pair[1] = cr[i];
  }
}

}  // namespace rospider::camera
