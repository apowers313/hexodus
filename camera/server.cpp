#include "server.hpp"

#include <poll.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <unistd.h>

#include <algorithm>
#include <array>
#include <cerrno>
#include <system_error>
#include <utility>

#include "errors.hpp"
#include "lens_json.hpp"

namespace hexodus::camera {
namespace {

using Json = nlohmann::ordered_json;

constexpr std::size_t kMaxClients = 16;
constexpr std::size_t kLongestLine = 4096;  // its end included
constexpr std::string_view kFeatures = "features";
constexpr double kMaxAge = 1;  // seconds: an older set is not handed out

std::shared_ptr<const Bytes> as_line(const Json& message) {
  const std::string text = message.dump() + "\n";
  return std::make_shared<const Bytes>(text.begin(), text.end());
}

bool has(short events, int flag) { return (static_cast<unsigned>(events) & static_cast<unsigned>(flag)) != 0; }

int listen_at(const std::string& path) {
  sockaddr_un address{};
  address.sun_family = AF_UNIX;
  if (path.size() >= sizeof(address.sun_path)) throw std::runtime_error("The path is too long: " + path);
  path.copy(address.sun_path, path.size());
  const int listener = ::socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0);
  if (listener < 0) throw std::runtime_error("No socket: " + std::generic_category().message(errno));
  ::unlink(path.c_str());  // left over from a program that was killed
  const mode_t old = ::umask(0117);
  const bool bound = ::bind(listener, reinterpret_cast<const sockaddr*>(&address), sizeof(address)) == 0;
  ::umask(old);
  if (!bound || ::listen(listener, 16) != 0) {
    const std::string reason = std::generic_category().message(errno);
    ::close(listener);
    throw std::runtime_error("Cannot listen at " + path + ": " + reason);
  }
  return listener;
}

}  // namespace

Server::Client::~Client() { ::close(socket); }

Server::Server(std::string path, std::string frame, std::vector<std::string> kinds, Capture* capture,
               Features& features)
    : path_(std::move(path)),
      frame_(std::move(frame)),
      kinds_(std::move(kinds)),
      capture_(capture),
      features_(features),
      listener_(listen_at(path_)) {}

Server::~Server() {
  ::close(listener_);
  ::unlink(path_.c_str());
}

void Server::run(int end) {
  while (true) {
    std::vector<pollfd> waiting{{end, POLLIN, 0}, {listener_, POLLIN, 0}};
    waiting.push_back({capture_ != nullptr ? capture_->event().descriptor() : -1, POLLIN, 0});
    waiting.push_back({features_.event().descriptor(), POLLIN, 0});
    double until = now() + 1;  // at least once a second for systemd
    for (const auto& client : clients_) {
      // A reader that has not taken its last answer, or waits for one, is not listened to.
      const bool busy = !client.out.empty() || client.waiting;
      waiting.push_back({client.socket, static_cast<short>(!client.out.empty() ? POLLOUT : busy ? 0 : POLLIN), 0});
      if (client.waiting) until = std::min(until, client.until);
    }
    const auto milliseconds = static_cast<int>(std::max(0.0, until - now()) * 1000) + 1;
    if (::poll(waiting.data(), waiting.size(), milliseconds) < 0 && errno != EINTR) {
      throw std::runtime_error("poll: " + std::generic_category().message(errno));
    }
    tell_systemd("WATCHDOG=1");
    if (waiting[0].revents != 0) return;
    if (waiting[2].revents != 0) capture_->event().clear();
    if (waiting[3].revents != 0) features_.event().clear();
    auto state = waiting.begin() + 4;
    for (auto& client : clients_) {
      const auto happened = (state++)->revents;
      if (has(happened, POLLERR) || has(happened, POLLNVAL) || (has(happened, POLLHUP) && !has(happened, POLLIN))) {
        client.gone = true;
        continue;
      }
      if (has(happened, POLLIN)) receive(client);
      work(client);
    }
    if (waiting[1].revents != 0) accept_all();
    clients_.remove_if([](const Client& client) { return client.gone || (client.closing && client.out.empty()); });
  }
}

void Server::accept_all() {
  while (true) {
    const int socket = ::accept4(listener_, nullptr, nullptr, SOCK_CLOEXEC | SOCK_NONBLOCK);
    if (socket < 0) return;
    const bool full = clients_.size() >= kMaxClients;
    Client& client = clients_.emplace_back(socket);
    if (full) {
      refuse(client, error::busy, "");
      client.closing = true;
      send(client);
    }
  }
}

void Server::receive(Client& client) {
  std::array<char, kLongestLine> piece{};
  const ssize_t count = ::recv(client.socket, piece.data(), piece.size(), 0);
  if (count > 0) {
    client.in.append(piece.data(), static_cast<std::size_t>(count));
  } else if (count == 0 || (errno != EAGAIN && errno != EINTR)) {
    client.gone = true;
  }
}

void Server::work(Client& client) {
  while (!client.gone) {
    send(client);
    if (!client.out.empty() || client.closing || client.gone) return;
    if (client.waiting) {
      try_answer(client);
      if (client.waiting) return;
      continue;
    }
    const auto end = client.in.find('\n');
    if (std::min(end, client.in.size()) >= kLongestLine) {
      refuse(client, error::bad_message, "the line is too long");
      client.closing = true;
      continue;
    }
    if (end == std::string::npos) return;
    const std::string line = client.in.substr(0, end);
    client.in.erase(0, end + 1);
    take_line(client, line);
  }
}

void Server::take_line(Client& client, std::string_view line) {
  try {
    Request request = parse_request(line);
    if (capture_ == nullptr) throw Refusal(error::switched_off, "");
    for (const auto& [kind, form] : request.want) {
      if (std::find(kinds_.begin(), kinds_.end(), kind) == kinds_.end() || !offers(kind, form)) {
        std::string what = "This program does not offer ";
        throw Refusal(error::not_supported, what.append(kind).append(" as ").append(form).append(" here."));
      }
    }
    capture_->ask();
    // A number from before a restart of this program counts as left out.
    client.least = capture_->newest().number;
    if (request.after && *request.after > client.least) request.after.reset();
    client.until = now() + request.wait_ms / 1000.0;
    client.waiting = std::move(request);
  } catch (const Refusal& refusal) {
    refuse(client, refusal.code, refusal.what());
  }
}

void Server::try_answer(Client& client) {
  if (!client.waiting) return;
  const Request& request = *client.waiting;
  const auto newest = capture_->newest();
  const double moment = now();
  const bool late = moment >= client.until;
  const auto fits = [&](uint64_t number, const Set& set) {
    return set && moment - set->taken <= kMaxAge && (!request.after || number > *request.after) &&
           (!request.taken_after || set->taken > *request.taken_after);
  };
  uint64_t number = newest.number;
  Set set = newest.set;
  Features::Result computed;
  if (std::any_of(request.want.begin(), request.want.end(), [](const auto& want) { return want.first == kFeatures; })) {
    // All parts belong to the exposure that was computed. At the end of the waiting an older one is better than none.
    computed = features_.latest();
    if (computed.number < client.least || !fits(computed.number, computed.set)) {
      if (fits(newest.number, newest.set)) features_.compute(newest.number, newest.set);
      if (!late) computed.set.reset();
    }
    number = computed.number;
    set = computed.set;
  }
  if (!newest.error.empty()) {
    refuse(client, newest.error, newest.text);
  } else if (fits(number, set)) {
    try {
      answer(client, request, number, *set, computed);
    } catch (const std::exception& error) {
      (void)std::fprintf(stderr, "%s\n", error.what());
      refuse(client, error::internal, error.what());
    }
  } else if (late) {
    refuse(client, error::no_data, "");
  } else {
    return;
  }
  client.waiting.reset();
}

void Server::answer(Client& client, const Request& request, uint64_t number, const PictureSet& set,
                    const Features::Result& computed) {
  std::vector<Part> made;
  for (const auto& [kind, form] : request.want) {
    if (kind != kFeatures) {
      made.push_back(renderer_.part(number, set, kind, form));
    } else if (computed.error.empty()) {
      made.push_back(computed.part);
    } else {
      return refuse(client, error::internal, computed.error);
    }
  }
  // Only now, with nothing left that can fail, does the reader get the lens.
  Json parts = Json::array();
  for (auto& [about, bytes] : made) {
    if (about.contains("width") && client.with_lens.insert(about.at("kind").get<std::string>()).second) {
      Lens lens = set.lens;
      if (about.at("kind") == "depth") lens.distortion = {};
      about["lens"] = lens_to_json(lens);
    }
    parts.push_back(std::move(about));
  }
  Json head{{"number", number}, {"now", now()}, {"taken", set.taken}, {"frame", frame_}, {"parts", std::move(parts)}};
  if (set.facts) {
    head["library"] = {{"rgb_exposure", set.facts->rgb_exposure}, {"capture_timestamp", set.facts->capture_timestamp}};
  }
  client.out.push_back(as_line(head));
  for (auto& part : made) {
    if (!part.bytes->empty()) client.out.push_back(std::move(part.bytes));
  }
}

void Server::refuse(Client& client, std::string_view code, const std::string& text) {
  Json message{{"now", now()}, {"error", code}};
  if (!text.empty()) message["message"] = text;
  const auto line = message.dump(-1, ' ', true, Json::error_handler_t::replace) + "\n";
  client.out.push_back(std::make_shared<const Bytes>(line.begin(), line.end()));
}

void Server::send(Client& client) {
  while (!client.out.empty()) {
    const Bytes& bytes = *client.out.front();
    const ssize_t count = ::send(client.socket, bytes.data() + client.sent, bytes.size() - client.sent, MSG_NOSIGNAL);
    if (count < 0) {
      if (errno != EAGAIN && errno != EINTR) client.gone = true;
      return;
    }
    client.sent += static_cast<std::size_t>(count);
    if (client.sent == bytes.size()) {
      client.out.pop_front();
      client.sent = 0;
    }
  }
}

}  // namespace hexodus::camera
