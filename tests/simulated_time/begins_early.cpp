// Preloaded beside the clock: a library that asks for the time as soon as it is loaded, before the program begins.
#include <time.h>

#include <cstdio>

__attribute__((constructor)) static void begin() {
  timespec found{};
  ::clock_gettime(CLOCK_MONOTONIC, &found);
  std::printf("%.9f\n", static_cast<double>(found.tv_sec) + static_cast<double>(found.tv_nsec) * 1e-9);
}
