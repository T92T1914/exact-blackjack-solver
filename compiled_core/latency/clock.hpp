// The clock bj_latency reads around each call.
//
// On x86-64 it reads the time stamp counter with a load fence on each side, so
// the read cannot start before earlier instructions finish or let later ones
// start early. On AMD processors the fence holds later instructions back only
// where LFENCE is dispatch serializing, which the harness does not check. Where
// the counter advances one tick at a time it resolves far finer than the steady
// clock's 100 ns on Windows, where QueryPerformanceCounter usually runs at
// 10 MHz. Some processors advance it in steps of many ticks, so the
// harness measures the smallest advance it sees between two reads and saves it
// with the results. Ticks are converted to seconds with a rate measured against
// the steady clock.
// The conversion holds only where the counter is invariant, running at one rate
// whatever the core's frequency or sleep state, which invariant_counter()
// reports from CPUID. The timing plans refuse a counter that is not. On other
// processors the clock is std::chrono::steady_clock and one tick is one of its
// periods.
//
// The fences and the read cost time of their own. Every sample includes one
// pair of reads, and the harness measures that cost by timing nothing, so it is
// stated beside the samples and never subtracted from them.
#pragma once

#include <chrono>
#include <cstdint>

#if defined(__x86_64__) || defined(_M_X64)
#define BJ_LATENCY_TSC 1
#if defined(_MSC_VER)
#include <intrin.h>
#else
#include <cpuid.h>
#include <x86intrin.h>
#endif
#endif

namespace bjlatency {

#if defined(BJ_LATENCY_TSC)

inline const char* clock_name() { return "time stamp counter, lfence on each side"; }

inline std::uint64_t now() {
  _mm_lfence();
  const std::uint64_t ticks = __rdtsc();
  _mm_lfence();
  return ticks;
}

// CPUID leaf 0x80000007, EDX bit 8: the counter runs at one constant rate.
inline bool invariant_counter() {
#if defined(_MSC_VER)
  int regs[4] = {0, 0, 0, 0};
  __cpuid(regs, static_cast<int>(0x80000000u));
  if (static_cast<unsigned>(regs[0]) < 0x80000007u) {
    return false;
  }
  __cpuid(regs, static_cast<int>(0x80000007u));
  return (static_cast<unsigned>(regs[3]) >> 8) & 1u;
#else
  unsigned a = 0, b = 0, c = 0, d = 0;
  if (__get_cpuid_max(0x80000000u, nullptr) < 0x80000007u) {
    return false;
  }
  __get_cpuid(0x80000007u, &a, &b, &c, &d);
  return (d >> 8) & 1u;
#endif
}

#else

inline const char* clock_name() { return "std::chrono::steady_clock"; }

inline std::uint64_t now() {
  return static_cast<std::uint64_t>(std::chrono::steady_clock::now().time_since_epoch().count());
}

inline bool invariant_counter() { return std::chrono::steady_clock::is_steady; }

#endif

// Ticks per second. For the counter, the median of `rounds` measurements, each
// the ticks counted while the steady clock advances by `window`.
double ticks_per_second(int rounds = 5,
                        std::chrono::milliseconds window = std::chrono::milliseconds(200));

// The smallest advance of the clock seen between two reads, over `rounds`
// tries. It is the clock's step where the step is larger than the cost of a
// read, and an upper bound on the step otherwise.
std::uint64_t smallest_advance(int rounds = 100000);

}  // namespace bjlatency
