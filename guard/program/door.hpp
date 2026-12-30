// The five sockets and the log: bytes in and out, nothing about their meaning.
#pragma once

#include <poll.h>

#include <deque>
#include <filesystem>
#include <map>
#include <string>
#include <vector>

#include "core/core.hpp"

namespace rospider::guard {

class Doors final : public Outbox {
 public:
  // Opens the sockets in this folder. Throws std::runtime_error, also when another guard uses the folder.
  explicit Doors(const std::filesystem::path& folder);
  ~Doors() override;
  Doors(const Doors&) = delete;
  Doors& operator=(const Doors&) = delete;

  void watch(std::vector<pollfd>& list) const;  // adds what to wait for
  void serve(const std::vector<pollfd>& list, std::size_t first, Core& core, const Clock& clock);
  void sweep(Core& core, Time now);  // takes leave of connections that broke while something was sent

  void send(ClientNumber client, const std::string& line, Kind kind) override;
  void close(ClientNumber client) override;
  std::int64_t skipped() const override { return skipped_; }
  void log(const std::string& line) override;

 private:
  struct Listener {
    int file = -1;
    Door door = Door::web;
    std::filesystem::path path;
  };
  struct Connection {
    int file = -1;
    std::string in;
    std::deque<std::string> out;  // whole lines; of the first, `sent` bytes are gone
    std::size_t sent = 0;
    bool broken = false;
  };

  void open(const std::filesystem::path& folder, const char* name, Door door);
  void welcome(const Listener& listener, Core& core, Time now);
  static void flush(Connection& connection);
  void close_all();

  std::vector<Listener> listeners_;
  std::map<ClientNumber, Connection> connections_;
  std::vector<std::pair<ClientNumber, std::string>> batch_;
  ClientNumber last_ = 0;
  std::int64_t skipped_ = 0;
  std::int64_t log_lost_ = 0;
  int lock_ = -1;
};

}  // namespace rospider::guard
