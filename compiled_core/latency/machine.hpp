// The machine's own costs behind a warm lookup, measured with none of the
// core's tables: one load from each level of the memory hierarchy, one lock and
// unlock of a free mutex, and the search along the kept entries.
//
// Loads. A chase follows pointers through a buffer, one pointer to a 64 byte
// line, in a random order that visits every line once before it repeats. Each
// address comes from the load before it, so no two loads overlap and the
// processor cannot guess the next line. The time over the number of loads is
// therefore the load to use latency inside a dependent chain. It is not the
// latency of an isolated instruction. The buffer grows from 4 KiB to 512 MiB,
// and plateaus.hpp reads the levels off the curve. The pages are 4 KiB, so a
// large buffer also pays for address translation, and that cost is part of the
// latency reported.
//
// Every pass allocates the buffer again and draws a new order for every size,
// and passes run one after another over all sizes, so other work on the machine
// disturbs one pass of many sizes and not every pass of one size. The latency at
// a size is the median over the passes.
//
// Steps. A batch repeats one step many times between two clock reads, with a
// fence after each so they do not overlap. That resolves a step far below the
// clock's own. An empty batch, the fence alone, is saved beside the others and
// never subtracted from them. The lock and the searches that end at a random
// entry are also timed one to a sample, like every call in the harness, which
// gives their tail.
#pragma once

#include <cstddef>
#include <cstdint>
#include <string>
#include <vector>

#include "plateaus.hpp"
#include "reference.hpp"

namespace bjlatency {

// How much a machine plan measures. A quick run shows that the plan works. It
// is not a record.
struct Effort {
  int sizes_per_octave;
  int passes;           // over the whole curve
  std::uint64_t loads;  // timed at each size in each pass, a multiple of 16
  std::size_t batches;
  std::uint64_t steps;  // in one batch
  std::size_t samples;  // timed one at a time
};

constexpr Effort kFull{4, 9, 1u << 20, 1000, 1000, 1000000};
constexpr Effort kQuick{2, 3, 1u << 17, 101, 1000, 20000};

constexpr std::uint64_t kSmallestChase = 4096;
constexpr std::uint64_t kLargestChase = 512ull << 20;

// --- loads --------------------------------------------------------------------------

struct ChaseSize {
  std::uint64_t bytes;
  std::vector<std::uint64_t> ticks;  // one for each pass
};

struct ChaseLevel {
  Level level;  // latency in nanoseconds
  // One load to a sample, from a buffer of the size in the middle of the plateau.
  std::uint64_t single_bytes;
  std::vector<std::uint64_t> singles;
};

// The sizes a plan chases through, from kSmallestChase to kLargestChase.
std::vector<std::uint64_t> chase_sizes(int per_octave);

// The curve, one entry to a size.
std::vector<ChaseSize> chase_curve(const Effort& effort, std::uint64_t seed);

// Nanoseconds for one load at each size.
std::vector<CurvePoint> curve_of(const std::vector<ChaseSize>& sizes, std::uint64_t loads,
                                 double ticks_per_second);

// Times single loads at each level found.
std::vector<ChaseLevel> chase_levels(const std::vector<CurvePoint>& curve,
                                     const std::vector<Level>& levels, const Effort& effort,
                                     std::uint64_t seed);

// What the buffer's pages are, for the results file.
const char* page_policy();

// --- steps --------------------------------------------------------------------------

// Bytes from one kept entry of the dealer cache to the next.
extern const std::size_t kSearchEntryBytes;

struct Step {
  std::string name;          // empty, lock, search
  std::size_t kept = 0;      // entries searched
  std::string position;      // search only: "last" or "random"
  std::uint64_t steps = 0;   // in one batch
  std::vector<std::uint64_t> batches;  // ticks of each
  std::vector<std::uint64_t> singles;  // ticks of steps timed one at a time, may be empty
};

// The empty batch, then the lock.
std::vector<Step> mutex_steps(const Effort& effort);

// The empty batch, then searches that end at the last of 1 to 64 entries, then
// searches that end at a random one of 1, 16 and 64, as the occupancy plan's do.
// `keys` holds at least 64 dealer requests.
std::vector<Step> scan_steps(const std::vector<const Request*>& keys, const Effort& effort,
                             std::uint64_t seed);

// Nanoseconds for one step, from the median batch.
double ns_per_step(const Step& step, double ticks_per_second);

// Nanoseconds each further kept problem adds to a search: the least squares slope
// over the searches that end at the last entry.
double ns_per_kept(const std::vector<Step>& steps, double ticks_per_second);

// --- checks with no timing ------------------------------------------------------------

// Walks chases of several sizes and throws std::runtime_error unless each visits
// every line of its buffer once and ends where it began. Then searches for every
// key among 1 to 64 entries and throws unless each is found where it was put.
// Returns how many lines and searches it checked.
std::size_t check_machine_plans(const std::vector<const Request*>& keys, std::uint64_t seed);

}  // namespace bjlatency
