#include "core/authority.hpp"

#include <algorithm>
#include <random>

#include "errors.hpp"

namespace rospider::guard {

std::optional<Time> Rounds::start_of(RoundNumber seen) const {
  if (seen > number_ || seen <= number_ - kKept || seen < 0) return std::nullopt;
  const Time start = starts_.at(static_cast<std::size_t>(seen) % starts_.size());
  return start > 0 ? std::optional(start) : std::nullopt;
}

std::string random_hex(int digits) {
  static std::random_device device;  // the kernel's generator
  std::string result;
  for (int i = 0; i < digits; ++i) result += "0123456789abcdef"[device() & 0xFU];
  return result;
}

const Holder& Authority::give(ClientNumber client, const Party& who, Time now) {
  return holder.emplace(Holder{client, who, random_hex(16), now, now, now, 0});
}

bool Authority::end(std::string_view reason, const std::optional<Party>& by, Time now) {
  if (!holder) return false;
  last_end = ControlEnd{now, holder->who, holder->client, std::string(reason), by};
  holder.reset();
  return true;
}

void Authority::rename(ClientNumber client, const std::string& name) {
  if (holder && holder->client == client) holder->who.name = name;
}

void Authority::wish(Time now, Time seen) {
  if (!holder) return;
  // Never back: a wish that was overtaken on its way does not shorten a newer one.
  holder->wish_until = std::max(holder->wish_until, std::min(now + kWishSeconds, seen + kFreshSeconds));
}

std::string_view Authority::over(Time now, bool moving) const {
  if (!holder) return {};
  if (moving) return now >= holder->wish_until ? reason::silent : std::string_view{};
  if (now - holder->heard > kKeepSeconds) return reason::silent;
  if (now - holder->commanded > kIdleSeconds) return reason::idle;
  return {};
}

}  // namespace rospider::guard
