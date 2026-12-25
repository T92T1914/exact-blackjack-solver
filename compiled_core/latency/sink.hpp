// What every timed region of bj_latency shares: the barriers that keep the
// compiler from moving or dropping the work, a fence between steps that would
// otherwise overlap, and the seeded generator behind every random order.
#pragma once

#include <atomic>
#include <cstdint>

#include "clock.hpp"

namespace bjlatency {

// A compiler barrier: no load or store moves across it. It emits no instruction.
inline void barrier() {
#if defined(__GNUC__) || defined(__clang__)
  asm volatile("" ::: "memory");
#else
  std::atomic_signal_fence(std::memory_order_seq_cst);
#endif
}

inline void* volatile g_escape = nullptr;

// The result's address leaves through a volatile store before the second
// clock read, so the result has to exist in memory by then.
template <typename T>
inline void escape(T* value) {
#if defined(__GNUC__) || defined(__clang__)
  asm volatile("" : : "r"(value) : "memory");
#else
  g_escape = value;
  std::atomic_signal_fence(std::memory_order_seq_cst);
#endif
}

// Holds the next step back until the last one has finished, so a batch of steps
// costs what the steps cost one after another. It has the reservation clock.hpp
// gives for AMD processors. Off x86-64 it only stops the compiler, and steps in
// a batch may overlap.
inline void fence() {
#if defined(BJ_LATENCY_TSC)
  _mm_lfence();
#else
  barrier();
#endif
}

inline const char* fence_name() {
#if defined(BJ_LATENCY_TSC)
  return "lfence";
#else
  return "none";
#endif
}

// SplitMix64, written out so a seed gives the same order on every platform.
struct SplitMix {
  std::uint64_t state;
  std::uint64_t next() {
    std::uint64_t z = (state += 0x9e3779b97f4a7c15ULL);
    z = (z ^ (z >> 30)) * 0xbf58476d1ce4e5b9ULL;
    z = (z ^ (z >> 27)) * 0x94d049bb133111ebULL;
    return z ^ (z >> 31);
  }
};

}  // namespace bjlatency
