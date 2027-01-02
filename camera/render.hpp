// Makes the parts of an answer from a set of pictures, each at most once for each set.
#pragma once

#include <condition_variable>
#include <map>
#include <memory>
#include <mutex>
#include <nlohmann/json.hpp>
#include <string>
#include <thread>
#include <utility>

#include "event.hpp"
#include "hexodus_compute.h"
#include "picture.hpp"
#include "watch.hpp"

namespace hexodus::camera {

struct Part {
  nlohmann::ordered_json about;  // the entry in `parts`, without the lens
  std::shared_ptr<const Bytes> bytes;
};

// True for the kinds and forms that this program knows.
bool offers(const std::string& kind, const std::string& form);

// The forms of the pictures themselves, made at once.
class Renderer {
 public:
  // Throws std::runtime_error when a library fails.
  const Part& part(uint64_t number, const PictureSet& set, const std::string& kind, const std::string& form);

 private:
  // For the two sets used last: the newest, and the one whose features have just been computed.
  std::map<uint64_t, std::map<std::pair<std::string, std::string>, Part>> made_;
};

// Computes the features in a thread of its own: the first contact with a graphics processor may take seconds, and the
// readers of pictures must not wait for it.
class Features {
 public:
  struct Result {
    uint64_t number = 0;  // of the set
    Set set;              // null before the first result
    Part part;
    std::string error;  // why there is no part, or empty
  };

  Features(Watch& watch, bool processor_only);
  ~Features();
  Features(const Features&) = delete;
  Features& operator=(const Features&) = delete;

  void compute(uint64_t number, const Set& set);  // does nothing while another set is being computed
  [[nodiscard]] Result latest() const;
  [[nodiscard]] const Event& event() const { return event_; }  // set after a result

 private:
  void run();
  Part make(const PictureSet& set);

  Watch& watch_;
  bool processor_only_;
  hexodus_compute_context* compute_ = nullptr;  // of the thread, opened with the first set
  Event event_;
  mutable std::mutex mutex_;
  std::condition_variable wake_;
  Result latest_;
  uint64_t next_number_ = 0;
  Set next_;  // being computed; null: nothing to do
  bool end_ = false;
  std::thread thread_;
};

}  // namespace hexodus::camera
