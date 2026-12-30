#include "capture.hpp"

#include <chrono>
#include <cstdio>
#include <utility>

#include "errors.hpp"

namespace rospider::camera {
namespace {

constexpr double kSlice = 0.2;     // seconds of waiting for a set, before looking whether anybody still asks
constexpr double kSilence = 5;     // seconds without a set: the camera has gone, though its library does not say so
constexpr double kOpenLimit = 30;  // seconds for opening or closing the source
constexpr double kNextLimit = 10;  // seconds for a call that should take kSlice
constexpr auto kTryAgain = std::chrono::seconds(1);

}  // namespace

Capture::Capture(MakeSource make, Watch& watch, double rest_after)
    : make_(std::move(make)), watch_(watch), rest_after_(rest_after) {
  thread_ = std::thread([this] { run(); });
}

Capture::~Capture() {
  {
    const std::lock_guard lock(mutex_);
    end_ = true;
  }
  wake_.notify_all();
  thread_.join();
}

void Capture::ask() {
  {
    const std::lock_guard lock(mutex_);
    asked_ = now();
  }
  wake_.notify_all();
}

Capture::Newest Capture::newest() const {
  const std::lock_guard lock(mutex_);
  return newest_;
}

bool Capture::resting() const {
  const std::lock_guard lock(mutex_);
  return resting_;
}

bool Capture::wanted() const { return !end_ && now() - asked_ < rest_after_; }

void Capture::publish(Newest newest) {
  {
    const std::lock_guard lock(mutex_);
    newest.number = newest_.number + (newest.set ? 1 : 0);
    newest_ = std::move(newest);
  }
  event_.set();
}

void Capture::run() {
  std::string said;  // the same trouble is written to the log once
  std::unique_lock lock(mutex_);
  while (!end_) {
    if (!wanted()) {
      resting_ = true;
      newest_.error = {};  // the next reader waits for a new attempt
      newest_.set.reset();
      wake_.wait(lock, [this] { return end_ || wanted(); });
      continue;
    }
    resting_ = false;
    lock.unlock();
    const auto trouble = [&](std::string_view code, const char* text) {
      if (said != text) (void)std::fprintf(stderr, "No pictures: %s\n", text);
      said = text;
      publish({0, nullptr, code, said});
    };
    try {
      play();
      said.clear();
    } catch (const SourceError& error) {
      trouble(error.code, error.what());
    } catch (const std::exception& error) {
      trouble(error::internal, error.what());
    }
    lock.lock();
    if (!newest_.error.empty()) wake_.wait_for(lock, kTryAgain, [this] { return end_; });
  }
}

void Capture::play() {
  const auto limited = [this](double seconds) { return Watch::Limit(watch_, Watch::kSource, seconds); };
  std::unique_ptr<Source> source;
  const auto close = [&] {
    const auto limit = limited(kOpenLimit);
    source.reset();
  };
  try {
    {
      const auto limit = limited(kOpenLimit);
      source = make_();
    }
    (void)std::fputs("The camera is started\n", stderr);
    double last = now();
    while (true) {
      {
        const std::lock_guard lock(mutex_);
        if (!wanted()) break;
      }
      Set set;
      const double asked = now();
      {
        const auto limit = limited(kNextLimit);
        set = source->next(kSlice);
      }
      if (set) {
        last = now();
        publish({0, std::move(set), {}, {}});
      } else if (now() - last > kSilence) {
        throw SourceError(error::sensor_missing, "The camera has stopped sending pictures");
      } else {
        // A source that answers "nothing yet" early must not keep a processor core busy.
        std::this_thread::sleep_for(std::chrono::duration<double>(asked + kSlice - now()));
      }
    }
  } catch (...) {
    close();
    throw;
  }
  close();
  (void)std::fputs("The camera is stopped until somebody asks for pictures\n", stderr);
}

}  // namespace rospider::camera
