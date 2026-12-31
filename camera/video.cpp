// rospider-video: turns JPEG pictures into VP8 video, one for one. The recorder starts it for each video and puts what
// it gives into a WebM file (src/rospider_os/recorder/webm.py), so a mistake in here costs a video and nothing else.
//
// On standard input: "k" for a picture that can be shown alone, or "-"; milliseconds; bytes of the JPEG; the JPEG.
//
// On standard output: bytes of the VP8 frame; the frame. 0 bytes for a picture that could not be used.
//
// Numbers have 32 bits, little endian. It ends when standard input ends.
#include <sys/resource.h>
#include <vpx/vp8cx.h>
#include <vpx/vpx_encoder.h>

#include <array>
#include <cstdio>
#include <cstring>
#include <optional>
#include <string>

#include "picture.hpp"

namespace {

using namespace rospider::camera;

constexpr uint32_t kLargest = 8U << 20U;      // bytes of one JPEG, as in messages/sensors.py
constexpr unsigned kBitsPerPixelSecond = 4;   // 1 Mbit/s at 640 x 400
constexpr int kSpeed = -12;                   // of VP8 in real time: 0 is slow and fine, -16 fast and coarse
constexpr unsigned kUsualMilliseconds = 100;  // between two pictures; only a hint for the bit rate

void check(vpx_codec_err_t result, const char* what) {
  if (result != VPX_CODEC_OK) throw std::runtime_error(std::string(what) + ": " + vpx_codec_err_to_string(result));
}

// JPEG uses all 256 steps of brightness and color. Players take VP8 for the smaller range of television.
struct Ranges {
  Ranges() {
    for (unsigned i = 0; i < 256; ++i) {
      brightness.at(i) = static_cast<uint8_t>((i * 219 + 127) / 255 + 16);
      color.at(i) = static_cast<uint8_t>((i * 224 + 127) / 255 + 16);
    }
  }
  std::array<uint8_t, 256> brightness{};
  std::array<uint8_t, 256> color{};
};

class Encoder {
 public:
  Encoder(int width, int height) : width_(width), height_(height) {
    vpx_codec_enc_cfg_t config{};  // NOLINT(bugprone-invalid-enum-default-initialization): filled by the next line
    check(vpx_codec_enc_config_default(vpx_codec_vp8_cx(), &config, 0), "The video library cannot start");
    config.g_w = static_cast<unsigned>(width);
    config.g_h = static_cast<unsigned>(height);
    config.g_timebase = {1, 1000};
    config.g_threads = 1;  // never more than one core
    config.g_lag_in_frames = 0;
    config.g_error_resilient = 0;
    config.rc_end_usage = VPX_CBR;
    config.rc_target_bitrate = config.g_w * config.g_h * kBitsPerPixelSecond / 1000;
    config.rc_min_quantizer = 4;
    config.rc_max_quantizer = 48;
    config.kf_mode = VPX_KF_DISABLED;  // the recorder says when
    check(vpx_codec_enc_init(&codec_, vpx_codec_vp8_cx(), &config, 0), "The video library cannot start");
    check(vpx_codec_control(&codec_, VP8E_SET_CPUUSED, kSpeed), "The video library cannot start");
  }
  ~Encoder() { (void)vpx_codec_destroy(&codec_); }
  Encoder(const Encoder&) = delete;
  Encoder& operator=(const Encoder&) = delete;

  [[nodiscard]] bool fits(const PictureSet& set) const { return set.width == width_ && set.height == height_; }

  Bytes encode(PictureSet& set, uint32_t milliseconds, bool alone) {
    static const Ranges ranges;
    for (std::size_t i = 0; i < set.color.size(); ++i) {
      auto& value = set.color[i];
      value = i < set.pixels() ? ranges.brightness.at(value) : ranges.color.at(value);
    }
    vpx_image_t image{};
    if (vpx_img_wrap(&image, VPX_IMG_FMT_NV12, static_cast<unsigned>(width_), static_cast<unsigned>(height_), 1,
                     set.color.data()) == nullptr) {
      throw std::runtime_error("The picture does not fit the video");
    }
    check(vpx_codec_encode(&codec_, &image, milliseconds, kUsualMilliseconds, alone ? VPX_EFLAG_FORCE_KF : 0,
                           VPX_DL_REALTIME),
          "The picture cannot be put into the video");
    Bytes frame;
    vpx_codec_iter_t at = nullptr;
    while (const vpx_codec_cx_pkt_t* packet = vpx_codec_get_cx_data(&codec_, &at)) {
      if (packet->kind != VPX_CODEC_CX_FRAME_PKT) continue;
      const auto* data = static_cast<const uint8_t*>(packet->data.frame.buf);
      frame.insert(frame.end(), data, data + packet->data.frame.sz);
    }
    return frame;
  }

 private:
  int width_, height_;
  vpx_codec_ctx_t codec_{};
};

bool read(void* to, std::size_t count) { return std::fread(to, 1, count, stdin) == count; }

bool write(const Bytes& frame) {
  const auto size = static_cast<uint32_t>(frame.size());
  return std::fwrite(&size, sizeof size, 1, stdout) == 1 &&
         std::fwrite(frame.data(), 1, frame.size(), stdout) == frame.size() && std::fflush(stdout) == 0;
}

void run() {
  std::optional<Encoder> encoder;
  char kind = 0;
  std::array<uint32_t, 2> numbers{};  // milliseconds, bytes
  while (read(&kind, 1) && read(numbers.data(), sizeof numbers)) {
    if (numbers[1] > kLargest) throw std::runtime_error("The picture is too large");
    Bytes jpeg(numbers[1]);
    if (!read(jpeg.data(), jpeg.size())) return;
    PictureSet set;
    Bytes frame;
    try {
      from_jpeg(jpeg, set);
      if (!encoder) encoder.emplace(set.width, set.height);
      if (encoder->fits(set)) frame = encoder->encode(set, numbers[0], kind == 'k');
    } catch (const std::runtime_error& error) {
      (void)std::fprintf(stderr, "%s\n", error.what());
      frame.clear();
    }
    if (!write(frame)) return;
  }
}

}  // namespace

int main() {
  // Everything else on the robot comes first.
  if (setpriority(PRIO_PROCESS, 0, 19) != 0) std::perror("rospider-video: priority");
  try {
    run();
  } catch (const std::exception& error) {
    (void)std::fprintf(stderr, "rospider-video: %s\n", error.what());
    return 1;
  }
  return 0;
}
