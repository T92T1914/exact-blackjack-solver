#include "steps.hpp"

#include <stdexcept>

#include "sink.hpp"

namespace bjlatency {

void empty_steps(std::uint64_t count) {
  for (std::uint64_t i = 0; i < count; ++i) {
    fence();
  }
}

void lock_steps(std::mutex& mutex, std::uint64_t count) {
  for (std::uint64_t i = 0; i < count; ++i) {
    {
      const std::lock_guard<std::mutex> lock(mutex);
      barrier();
    }
    fence();
  }
}

std::uint64_t search_steps(std::vector<SearchEntry>& entries, std::size_t kept,
                           const std::vector<const bjcore::DealerKey*>& asked) {
  std::uint64_t positions = 0;
  for (const bjcore::DealerKey* key : asked) {
    const SearchEntry* found =
        bjcore::find_kept(entries.data(), kept, bjcore::hash_of(*key), *key);
    if (!found) {
      throw std::runtime_error("the search did not find a kept key");
    }
    positions += static_cast<std::uint64_t>(found - entries.data());
    fence();
  }
  return positions;
}

}  // namespace bjlatency
