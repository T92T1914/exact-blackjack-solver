#include "machine.hpp"

#include <algorithm>
#include <cmath>
#include <limits>
#include <mutex>
#include <new>
#include <numeric>
#include <stdexcept>
#include <utility>

#if defined(__linux__)
#include <sys/mman.h>
#endif

#include "kept.hpp"
#include "sink.hpp"
#include "steps.hpp"

namespace bjlatency {

namespace {

constexpr std::size_t kLineBytes = 64;
constexpr std::size_t kPageBytes = 4096;
// The probe draws its lines from eight pages.
constexpr std::size_t kProbeLines = 8 * kPageBytes / kLineBytes;

struct alignas(kLineBytes) Line {
  Line* next;
};
static_assert(sizeof(Line) == kLineBytes, "a chase visits one pointer to a cache line");

// Every caller takes an odd number of values.
std::uint64_t median(std::vector<std::uint64_t> values) {
  std::sort(values.begin(), values.end());
  return values[values.size() / 2];
}

}  // namespace

// False once the system has refused to keep a buffer off large pages.
static bool g_large_pages_declined = true;

// Page aligned memory for a chase, a walk or a probe.
class Buffer {
 public:
  explicit Buffer(std::uint64_t bytes)
      : bytes_(static_cast<std::size_t>(bytes)),
        memory_(::operator new(bytes_, std::align_val_t{kPageBytes})) {
#if defined(__linux__)
    // Some kernels back a large allocation with 2 MiB pages by themselves. A
    // kernel built without them answers with an error, which is recorded.
    if (madvise(memory_, bytes_, MADV_NOHUGEPAGE) != 0) {
      g_large_pages_declined = false;
    }
#endif
  }
  ~Buffer() { ::operator delete(memory_, std::align_val_t{kPageBytes}); }
  Buffer(const Buffer&) = delete;
  Buffer& operator=(const Buffer&) = delete;

  Line* line(std::size_t index) const { return static_cast<Line*>(memory_) + index; }

 private:
  std::size_t bytes_;
  void* memory_;
};

namespace {

// Draws `count` of the buffer's first `among` lines, links them into one cycle in a
// random order and returns its first line. The links are written in the order the
// chase follows them, so the line it starts from is the one touched longest ago.
Line* link_chase(const Buffer& buffer, std::size_t among, std::size_t count, SplitMix& draw) {
  std::vector<std::uint32_t> order(among);
  std::iota(order.begin(), order.end(), std::uint32_t{0});
  for (std::size_t i = among - 1; i > 0; --i) {
    std::swap(order[i], order[draw.next() % (i + 1)]);
  }
  for (std::size_t i = 0; i < count; ++i) {
    ::new (static_cast<void*>(buffer.line(order[i])))
        Line{buffer.line(order[i + 1 == count ? 0 : i + 1])};
  }
  return buffer.line(order[0]);
}

// The same with every one of the first `count` lines in the cycle.
Line* link_chase(const Buffer& buffer, std::size_t count, SplitMix& draw) {
  return link_chase(buffer, count, count, draw);
}

// Follows `loads` pointers, a multiple of 16.
Line* chase(Line* at, std::uint64_t loads) {
  for (std::uint64_t i = 0; i < loads; i += 16) {
    at = at->next->next->next->next;
    at = at->next->next->next->next;
    at = at->next->next->next->next;
    at = at->next->next->next->next;
  }
  return at;
}

// Entries for the occupancy keys, and the same keys in memory of their own, since
// a caller's key is not the kept one.
struct Kept {
  std::vector<SearchEntry> entries;
  std::vector<bjcore::DealerKey> keys;

  explicit Kept(const std::vector<const Request*>& requests) {
    if (requests.size() < bjcore::kKeptEntries) {
      throw std::runtime_error("the reference file holds too few occupancy keys");
    }
    entries.reserve(bjcore::kKeptEntries);
    for (std::size_t k = 0; k < bjcore::kKeptEntries; ++k) {
      const Request& r = *requests[k];
      keys.push_back(bjcore::DealerKey{r.up, r.s17, r.shoe});
      entries.push_back(SearchEntry{keys[k], bjcore::hash_of(keys[k]), 0, nullptr});
    }
  }
};

// Times `run` in batches, once untimed first.
template <typename Run>
std::vector<std::uint64_t> batches_of(std::size_t count, Run run) {
  std::vector<std::uint64_t> ticks(count, 0);
  run();
  for (std::uint64_t& t : ticks) {
    barrier();
    const std::uint64_t start = now();
    run();
    const std::uint64_t stop = now();
    barrier();
    t = stop - start;
  }
  return ticks;
}

}  // namespace

// --- loads --------------------------------------------------------------------------

std::vector<std::uint64_t> chase_sizes(int per_octave) {
  std::vector<std::uint64_t> sizes;
  for (int i = 0;; ++i) {
    const double exact =
        static_cast<double>(kSmallestChase) * std::exp2(static_cast<double>(i) / per_octave);
    const std::uint64_t bytes =
        static_cast<std::uint64_t>(std::llround(exact / kLineBytes)) * kLineBytes;
    if (bytes > kLargestChase) {
      return sizes;
    }
    sizes.push_back(bytes);
  }
}

std::vector<ChaseSize> chase_curve(const Effort& effort, std::uint64_t seed) {
  std::vector<ChaseSize> curve;
  for (const std::uint64_t bytes : chase_sizes(effort.sizes_per_octave)) {
    curve.push_back(ChaseSize{bytes, {}});
  }
  SplitMix draw{seed};
  for (int pass = 0; pass < effort.passes; ++pass) {
    const Buffer buffer(kLargestChase);
    for (ChaseSize& size : curve) {
      Line* at = link_chase(buffer, static_cast<std::size_t>(size.bytes / kLineBytes), draw);
      // Untimed, so a small buffer settles into its level.
      at = chase(at, effort.loads);
      barrier();
      const std::uint64_t start = now();
      barrier();
      at = chase(at, effort.loads);
      escape(at);
      const std::uint64_t stop = now();
      barrier();
      size.ticks.push_back(stop - start);
    }
  }
  return curve;
}

std::vector<CurvePoint> curve_of(const std::vector<ChaseSize>& sizes, std::uint64_t loads,
                                 double ticks_per_second) {
  std::vector<CurvePoint> curve;
  for (const ChaseSize& size : sizes) {
    curve.push_back(CurvePoint{size.bytes, static_cast<double>(median(size.ticks)) * 1e9 /
                                               ticks_per_second / static_cast<double>(loads)});
  }
  return curve;
}

std::vector<ChaseLevel> chase_levels(const std::vector<CurvePoint>& curve,
                                     const std::vector<Level>& levels, const Effort& effort,
                                     std::uint64_t seed) {
  std::vector<ChaseLevel> out;
  SplitMix draw{seed ^ kLargestChase};
  for (std::size_t i = 0; i < levels.size(); ++i) {
    const Stretch& flat = levels[i].flat;
    const std::size_t point =
        i + 1 == levels.size() ? curve.size() - 1 : (flat.first + flat.last) / 2;
    ChaseLevel found{levels[i], curve[point].bytes, {}};
    // Before the buffer settles, since writing this much would push it out again.
    found.singles.assign(effort.samples, 0);
    const Buffer buffer(found.single_bytes);
    Line* at =
        link_chase(buffer, static_cast<std::size_t>(found.single_bytes / kLineBytes), draw);
    at = chase(at, effort.loads);
    for (std::uint64_t& t : found.singles) {
      barrier();
      const std::uint64_t start = now();
      barrier();
      at = at->next;
      escape(at);
      const std::uint64_t stop = now();
      barrier();
      t = stop - start;
    }
    out.push_back(std::move(found));
  }
  return out;
}

const char* page_policy() {
#if defined(__linux__)
  return g_large_pages_declined ? "2 MiB pages declined with madvise"
                                : "the system refused to decline 2 MiB pages";
#else
  return "the system's default, no large pages asked for";
#endif
}

// --- a forced level -----------------------------------------------------------------

EvictionBuffer::EvictionBuffer(std::uint64_t bytes)
    : bytes_(bytes), buffer_(std::make_unique<Buffer>(bytes)) {
  // Written once, or the system could back every page with one page of zeros and
  // the walk would read that page alone.
  for (std::size_t i = 0; i < bytes_ / kLineBytes; ++i) {
    ::new (static_cast<void*>(buffer_->line(i))) Line{nullptr};
  }
  escape(buffer_->line(0));
}

EvictionBuffer::~EvictionBuffer() = default;
EvictionBuffer::EvictionBuffer(EvictionBuffer&&) noexcept = default;

void EvictionBuffer::walk() const {
  const std::size_t count = static_cast<std::size_t>(bytes_ / kLineBytes);
  const Line* const lines = buffer_->line(0);
  std::uint64_t linked = 0;
  for (std::size_t i = 0; i < count; ++i) {
    linked += lines[i].next != nullptr;
  }
  escape(&linked);
  for (int i = 0; i < 256; ++i) {
    fence();
  }
}

std::vector<std::uint64_t> time_probe(const EvictionBuffer& eviction, const Effort& effort,
                                      std::uint64_t seed) {
  const Buffer own(kProbeLines * kLineBytes);
  SplitMix draw{seed ^ eviction.bytes()};
  Line* at = link_chase(own, kProbeLines, kProbeLoads, draw);
  std::vector<std::uint64_t> ticks(effort.batches, 0);
  for (std::uint64_t& t : ticks) {
    at = chase(at, kProbeLoads);
    escape(at);
    eviction.walk();
    barrier();
    const std::uint64_t start = now();
    barrier();
    at = chase(at, kProbeLoads);
    escape(at);
    const std::uint64_t stop = now();
    barrier();
    t = stop - start;
  }
  return ticks;
}

std::size_t nearest_level(const std::vector<ChaseLevel>& levels, double latency) {
  // The clock's own cost can come out above a very short probe.
  const double least = 1e-3;
  std::size_t nearest = 0;
  double smallest = std::numeric_limits<double>::infinity();
  for (std::size_t i = 0; i < levels.size(); ++i) {
    const double gap =
        std::fabs(std::log(std::max(latency, least) / levels[i].level.flat.latency));
    if (gap < smallest) {
      smallest = gap;
      nearest = i;
    }
  }
  return nearest;
}

// --- steps --------------------------------------------------------------------------

const std::size_t kSearchEntryBytes = sizeof(SearchEntry);

std::vector<Step> mutex_steps(const Effort& effort) {
  std::vector<Step> out;
  Step empty;
  empty.name = "empty";
  empty.steps = effort.steps;
  empty.batches = batches_of(effort.batches, [&] { empty_steps(effort.steps); });
  out.push_back(std::move(empty));

  std::mutex mutex;
  Step lock;
  lock.name = "lock";
  lock.steps = effort.steps;
  lock.batches = batches_of(effort.batches, [&] { lock_steps(mutex, effort.steps); });
  lock.singles = batches_of(effort.samples, [&] { lock_steps(mutex, 1); });
  out.push_back(std::move(lock));
  return out;
}

std::vector<Step> scan_steps(const std::vector<const Request*>& keys, const Effort& effort,
                             std::uint64_t seed) {
  Kept held(keys);
  std::vector<Step> out;
  Step empty;
  empty.name = "empty";
  empty.steps = effort.steps;
  empty.batches = batches_of(effort.batches, [&] { empty_steps(effort.steps); });
  out.push_back(std::move(empty));

  for (std::size_t kept = 1; kept <= bjcore::kKeptEntries; kept *= 2) {
    const std::vector<const bjcore::DealerKey*> asked(static_cast<std::size_t>(effort.steps),
                                                      &held.keys[kept - 1]);
    Step step;
    step.name = "search";
    step.kept = kept;
    step.position = "last";
    step.steps = effort.steps;
    step.batches = batches_of(effort.batches, [&] {
      std::uint64_t positions = search_steps(held.entries, kept, asked);
      escape(&positions);
    });
    out.push_back(std::move(step));
  }

  for (const std::size_t kept : {std::size_t{1}, std::size_t{16}, std::size_t{64}}) {
    SplitMix draw{seed + kept};
    std::vector<const bjcore::DealerKey*> asked(static_cast<std::size_t>(effort.steps));
    Step step;
    step.name = "search";
    step.kept = kept;
    step.position = "random";
    step.steps = effort.steps;
    // Each batch asks in a new order, drawn between batches and not timed, so the
    // branch predictor cannot learn one.
    step.batches.assign(effort.batches, 0);
    for (std::uint64_t& t : step.batches) {
      for (const bjcore::DealerKey*& key : asked) {
        key = &held.keys[draw.next() % kept];
      }
      barrier();
      const std::uint64_t start = now();
      std::uint64_t positions = search_steps(held.entries, kept, asked);
      escape(&positions);
      const std::uint64_t stop = now();
      barrier();
      t = stop - start;
    }
    std::vector<const bjcore::DealerKey*> one(1);
    step.singles.assign(effort.samples, 0);
    for (std::uint64_t& t : step.singles) {
      one[0] = &held.keys[draw.next() % kept];
      barrier();
      const std::uint64_t start = now();
      std::uint64_t positions = search_steps(held.entries, kept, one);
      escape(&positions);
      const std::uint64_t stop = now();
      barrier();
      t = stop - start;
    }
    out.push_back(std::move(step));
  }
  return out;
}

double ns_per_step(const Step& step, double ticks_per_second) {
  return static_cast<double>(median(step.batches)) * 1e9 / ticks_per_second /
         static_cast<double>(step.steps);
}

double ns_per_kept(const std::vector<Step>& steps, double ticks_per_second) {
  double n = 0.0, x = 0.0, y = 0.0, xx = 0.0, xy = 0.0;
  for (const Step& step : steps) {
    if (step.position == "last") {
      const double kept = static_cast<double>(step.kept);
      const double ns = ns_per_step(step, ticks_per_second);
      n += 1.0;
      x += kept;
      y += ns;
      xx += kept * kept;
      xy += kept * ns;
    }
  }
  return (n * xy - x * y) / (n * xx - x * x);
}

double ns_per_kept_random(const std::vector<Step>& steps, double ticks_per_second) {
  double few = 0.0, many = 0.0;
  for (const Step& step : steps) {
    if (step.position == "random" && step.kept == 16) {
      few = ns_per_step(step, ticks_per_second);
    } else if (step.position == "random" && step.kept == 64) {
      many = ns_per_step(step, ticks_per_second);
    }
  }
  // A random one of n entries ends the search after (n + 1) / 2 on average.
  return (many - few) / ((65.0 - 17.0) / 2.0);
}

// --- checks with no timing ------------------------------------------------------------

std::size_t check_machine_plans(const std::vector<const Request*>& keys, std::uint64_t seed) {
  std::size_t checked = 0;
  SplitMix draw{seed};
  // Lines in the buffer, and how many of them the chase visits. The last pair is
  // the probe's.
  const std::pair<std::size_t, std::size_t> chases[] = {
      {64, 64}, {192, 192}, {16384, 16384}, {81920, 81920}, {kProbeLines, kProbeLoads}};
  for (const auto& [among, count] : chases) {
    const Buffer buffer(among * kLineBytes);
    Line* const start = link_chase(buffer, among, count, draw);
    std::vector<bool> seen(among, false);
    Line* at = start;
    for (std::size_t i = 0; i < count; ++i) {
      const std::size_t index = static_cast<std::size_t>(at - buffer.line(0));
      if (index >= among || seen[index]) {
        throw std::runtime_error("a chase came back to a line before it saw every line");
      }
      seen[index] = true;
      at = at->next;
    }
    if (at != start || chase(start, 16 * count) != start) {
      throw std::runtime_error("a chase does not close where it began");
    }
    checked += count;
  }

  // Runs the walk and the probe and ignores their times.
  if (time_probe(EvictionBuffer(kSmallestChase), kQuick, seed).size() != kQuick.batches) {
    throw std::runtime_error("the probe took the wrong number of samples");
  }

  Kept held(keys);
  for (std::size_t kept = 1; kept <= held.entries.size(); ++kept) {
    for (std::size_t k = 0; k < kept; ++k) {
      if (search_steps(held.entries, kept, {&held.keys[k]}) != k) {
        throw std::runtime_error("a search found a kept key in the wrong place");
      }
      ++checked;
    }
  }
  return checked;
}

}  // namespace bjlatency
