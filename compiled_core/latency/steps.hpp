// The steps of a warm lookup that the harness times alone: the lock, and the
// hash of a key with the search along the kept entries.
//
// steps.cpp is compiled with the size and stack protector options of bj_core, so
// the search here is the core's find_kept with the core's optimization options.
#pragma once

#include <cstddef>
#include <cstdint>
#include <mutex>
#include <vector>

#include "kept_search.hpp"

namespace bjlatency {

// An entry of the size and layout the dealer cache keeps. The search never
// reads what an entry points to, so nothing is attached.
using SearchEntry = bjcore::KeptEntry<bjcore::DealerKey, int>;

// `count` fences and nothing else: what a batch costs before any step.
void empty_steps(std::uint64_t count);

// `count` times: take the free mutex, let it go, fence.
void lock_steps(std::mutex& mutex, std::uint64_t count);

// For each key in `asked`: hash it, find its entry among the first `kept`,
// fence. Returns the sum of the positions found, or throws std::runtime_error
// for a key it does not find.
std::uint64_t search_steps(std::vector<SearchEntry>& entries, std::size_t kept,
                           const std::vector<const bjcore::DealerKey*>& asked);

}  // namespace bjlatency
