// Counts how often the test program asks for memory, for cost_test.cpp. In a file of its own: where the compiler sees
// both these and a caller, it takes them for a mistake. new[] and the other forms of delete come here too.
#include <cstdlib>
#include <new>

extern long asked_for_memory;
long asked_for_memory = 0;

void* operator new(std::size_t size) {
  ++asked_for_memory;
  if (void* memory = std::malloc(size == 0 ? 1 : size)) return memory;
  throw std::bad_alloc();
}
void* operator new(std::size_t size, const std::nothrow_t& /*said*/) noexcept {  // std::stable_sort uses it
  ++asked_for_memory;
  return std::malloc(size == 0 ? 1 : size);
}
void operator delete(void* memory) noexcept { std::free(memory); }
void operator delete(void* memory, std::size_t /*size*/) noexcept { std::free(memory); }
