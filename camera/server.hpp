// The sensor socket (section 11.6): one thread, no waiting for a slow reader.
#pragma once

#include <deque>
#include <list>
#include <memory>
#include <optional>
#include <set>
#include <string>
#include <string_view>
#include <vector>

#include "capture.hpp"
#include "render.hpp"
#include "request.hpp"

namespace rospider::camera {

class Server {
 public:
  // capture: null when the settings switch the camera off. kinds: those that the robot file names.
  Server(std::string path, std::string frame, std::vector<std::string> kinds, Capture* capture, Features& features);
  ~Server();
  Server(const Server&) = delete;
  Server& operator=(const Server&) = delete;

  void run(int end);  // until the descriptor `end` can be read

 private:
  struct Client {
    explicit Client(int descriptor) : socket(descriptor) {}
    ~Client();
    Client(const Client&) = delete;
    Client& operator=(const Client&) = delete;

    int socket;
    std::string in;                                // read and not yet used
    std::deque<std::shared_ptr<const Bytes>> out;  // to be sent
    std::size_t sent = 0;                          // of the first of them
    std::optional<Request> waiting;
    double until = 0;                 // the end of its waiting
    uint64_t least = 0;               // the newest set when it asked: what was computed from an older one is not new
    std::set<std::string> with_lens;  // kinds whose lens this reader has got
    bool closing = false;             // once everything is sent
    bool gone = false;
  };

  void accept_all();
  void receive(Client& client);
  void work(Client& client);  // everything that can be done without waiting
  void take_line(Client& client, std::string_view line);
  void try_answer(Client& client);
  void answer(Client& client, const Request& request, uint64_t number, const PictureSet& set,
              const Features::Result& computed);
  static void refuse(Client& client, std::string_view code, const std::string& text);
  static void send(Client& client);

  std::string path_, frame_;
  std::vector<std::string> kinds_;
  Capture* capture_;
  Features& features_;
  Renderer renderer_;
  int listener_;
  std::list<Client> clients_;
};

}  // namespace rospider::camera
