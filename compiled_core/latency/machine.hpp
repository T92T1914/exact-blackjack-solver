// Three costs behind a warm lookup, each timed without the core's tables: one
// load from each level of the memory hierarchy, one lock and unlock of a free
// mutex, and the search along the kept entries, which starts by hashing the key.
// Copying the kept answer out is part of a lookup too, and is not timed here.
//
// Loads. A chase follows pointers through a buffer, one pointer to a 64 byte
// line, in a random order that visits every line once before it repeats. Each
// address comes from the load before it, so no two loads overlap and the
// processor cannot guess the next line. The time over the number of loads is
// therefore the load to use latency inside a dependent chain. It is not the
// latency of an isolated instruction. The buffer grows from 4 KiB to 512 MiB,
// and plateaus.hpp reads the levels off the curve. On Linux the buffer declines
// 2 MiB pages, and on Windows a program gets them only when it asks, so a large
// buffer also pays for address translation. That cost is part of the latency
// reported.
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
// entry are also timed one to a sample, which gives their tail.
//
// In a lookup nothing holds the next step back, so the processor can start the
// hash while the lock is still finishing. The sum of these costs is therefore
// expected to be above what the steps cost together.
#pragma once

#include <cstddef>
#include <cstdint>
#include <memory>
#include <string>
#include <vector>

#include "plateaus.hpp"
#include "reference.hpp"

namespace bjlatency {

// How much a machine plan measures.
struct Effort {
  int sizes_per_octave;
  int passes;           // over the whole curve
  std::uint64_t loads;  // timed at each size in each pass, a multiple of 16
  std::size_t batches;
  std::uint64_t steps;  // in one batch
  std::size_t samples;  // timed one at a time
  // Each cell of the level plan stops at `placed` lookups, or once
  // `placed_seconds` have passed and it holds `placed_least`.
  std::size_t placed;
  double placed_seconds;
  std::size_t placed_least;
};

constexpr Effort kFull{4, 9, 1u << 20, 1001, 1000, 1000000, 100000, 20.0, 4000};
constexpr Effort kQuick{2, 3, 1u << 17, 101, 1000, 20000, 200, 0.5, 50};

constexpr std::uint64_t kSmallestChase = 4096;
constexpr std::uint64_t kLargestChase = 512ull << 20;

// --- loads --------------------------------------------------------------------------

struct ChaseSize {
  std::uint64_t bytes;
  std::vector<std::uint64_t> ticks;  // one for each pass
};

struct ChaseLevel {
  Level level;  // latency in nanoseconds
  // One load to a sample, from a buffer of the size in the middle of the flat
  // stretch, or of the largest size for the last level.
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

// What was asked of the system for the pages of every buffer so far.
const char* page_policy();

// --- a forced level -----------------------------------------------------------------

class Buffer;

// Pushes what was just read down to one level of the memory hierarchy, by reading
// a buffer of its own after it. A chase through a buffer of some size finds each
// line where it was left after that many bytes of other lines were read. So a walk
// as long as the chase that found a level leaves whatever was read before it in
// that level. The walk goes in address order, which is quicker than a chase, and
// time_probe shows where it really leaves things.
//
// A lookup reads the lock, each kept entry up to the one it finds, and the kept
// answer. A walk past the first level pushes all of these out, and a longer walk
// takes more along that a predicted time has to count:
//   * the stack below the caller, where the lookup writes. Only the caller's own key
//     is read again before the clock starts.
//   * from the third level on, the code of the lookup, the mutex and the clock. A
//     walk that fits in the second level leaves code where it was.
//   * the address translations of the pages a lookup reads, so after a long walk a
//     load can wait for a translation from memory before it waits for its data.
class EvictionBuffer {
 public:
  explicit EvictionBuffer(std::uint64_t bytes);
  ~EvictionBuffer();
  EvictionBuffer(EvictionBuffer&&) noexcept;

  // Reads every line once. On x86-64 it then runs 256 fences, which gives the last
  // lines the processor fetched ahead time to arrive.
  void walk() const;

  std::uint64_t bytes() const { return bytes_; }

 private:
  std::uint64_t bytes_;
  std::unique_ptr<Buffer> buffer_;
};

// The loads in one probe. The clock of a Ryzen 7 7800X3D advances 10 ns at a time,
// too coarse to tell one load from the first level from one from the second.
constexpr std::uint64_t kProbeLoads = 64;

// Chases once through kProbeLoads lines spread over eight pages the walk never
// reads, walks, then times the same chase, `effort.batches` times over. The time
// for one load says which level the walk leaves a line in. Every sample draws its
// lines and their order again, so the processor cannot learn the pattern.
std::vector<std::uint64_t> time_probe(const EvictionBuffer& eviction, const Effort& effort,
                                      std::uint64_t seed);

// True when a probe at `latency` found its lines in level `index`: within a factor
// of 1.5 of what the chase found there. Lines spread evenly over two levels fall
// outside that, and a smaller share in the wrong one can pass. The first level has no
// lower limit, since nothing is faster. The last has no upper one, since a load from
// memory may also wait for its address translation.
bool fits_level(const std::vector<ChaseLevel>& levels, std::size_t index, double latency);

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
// over the searches that end at the last entry. The branch that ends such a search
// comes after the same count every time, and a processor may learn a short count
// and miss a long one, which would raise this slope.
double ns_per_kept(const std::vector<Step>& steps, double ticks_per_second);

// The same cost from the searches that end at a random entry: what 64 kept
// problems cost above 16, over the 24 further entries read on average. The end of
// each of these is hard to predict at both counts.
double ns_per_kept_random(const std::vector<Step>& steps, double ticks_per_second);

// --- checks that report no time -------------------------------------------------------

// Walks chases of several sizes and throws std::runtime_error unless each visits
// as many different lines as it should and ends where it began. Runs the walk and
// the probe of the level plan. Then searches for every key among 1 to 64 entries and
// throws unless each is found where it was put.
// Returns how many lines and searches it checked.
std::size_t check_machine_plans(const std::vector<const Request*>& keys, std::uint64_t seed);

}  // namespace bjlatency
