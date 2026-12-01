// What the core keeps from one call to the next.
//
// A dealer request names an upcard, a shoe and the soft 17 rule. A hand
// request names those and the starting total and whether it is soft. The core
// keeps the DealerProblem or the PlayerValues object it made for a request,
// tables and all, so a later request with the same key answers from what that
// object already holds. Each object writes a table entry only once its value is
// complete and puts every drawn card back on the way out, so a kept object
// answers exactly as a new one would.
//
// There are two caches, one for dealer problems and one for hands, and each
// keeps at most kKeptEntries objects. When a cache is full, a new object
// replaces the one used least recently. The size of one object has a ceiling
// whatever the shoe, because its tables only index cards worth at most a fixed
// number of hard points: 658 slots for a dealer problem, and 1,900 stand slots
// and 1,477 hit slots for a hand. So the two caches together have a ceiling
// too, which `stats` reports in bytes.
//
// A mutex guards each cache for the whole of a call, so a kept object is never
// used by two calls at once. The dealer problems behind a hand's stand values
// are made and dropped inside that call and never enter the dealer cache.
#pragma once

#include <array>
#include <cstddef>
#include <cstdint>

#include "dealer.hpp"
#include "player.hpp"

namespace bjcore {

// How many objects each of the two caches keeps.
constexpr std::size_t kKeptEntries = 64;

struct KeptStats {
  std::uint64_t hits;    // requests answered by a kept object
  std::uint64_t misses;  // requests that made a new object, refusals included
  std::size_t entries;   // objects kept now
  std::size_t capacity;  // the most it keeps
  // Bytes the cache holds in its slots, keys, objects, tables and indexes,
  // counted from sizes and capacities. Allocator overhead is not counted.
  std::size_t bytes;
};

// The same values and refusals as dealer_distribution and the PlayerValues
// methods, through the caches.
Distribution kept_dealer_distribution(int up, const Counts& shoe, bool s17, bool peek_resolved);
double kept_stand(int up, const Counts& shoe, bool s17, int total, bool soft);
double kept_hit(int up, const Counts& shoe, bool s17, int total, bool soft);
double kept_double(int up, const Counts& shoe, bool s17, int total, bool soft);
// Stand, hit and double in that order. The first refusal throws.
std::array<double, 3> kept_action_values(int up, const Counts& shoe, bool s17, int total,
                                         bool soft);

KeptStats kept_dealer_stats();
KeptStats kept_hand_stats();

// Drops every kept object and resets the counters.
void clear_kept();

}  // namespace bjcore
