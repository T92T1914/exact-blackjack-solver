// The keys of the two caches in kept.cpp, one entry of a cache, and the search
// along a cache's entries.
//
// They have a header of their own so the native timing harness can time the
// search the core runs, on entries of the size the core keeps.
#pragma once

#include <cstddef>
#include <cstdint>
#include <memory>

#include "dealer.hpp"

namespace bjcore {

struct DealerKey {
  int up;
  bool s17;
  Counts shoe;

  bool operator==(const DealerKey& other) const {
    return up == other.up && s17 == other.s17 && shoe == other.shoe;
  }
};

struct HandKey {
  int up;
  bool s17;
  int total;
  bool soft;
  Counts shoe;

  bool operator==(const HandKey& other) const {
    return up == other.up && s17 == other.s17 && total == other.total && soft == other.soft &&
           shoe == other.shoe;
  }
};

// FNV-1a over 64 bit words. The hash only rules entries out quickly. A match
// still compares the whole key.
inline std::uint64_t mix(std::uint64_t hash, std::uint64_t word) {
  hash ^= word;
  return hash * 0x100000001b3ULL;
}

inline std::uint64_t mix_counts(std::uint64_t hash, const Counts& shoe) {
  for (const std::int64_t count : shoe) {
    hash = mix(hash, static_cast<std::uint64_t>(count));
  }
  return hash;
}

constexpr std::uint64_t kHashStart = 0xcbf29ce484222325ULL;

inline std::uint64_t hash_of(const DealerKey& key) {
  std::uint64_t hash = mix(kHashStart, static_cast<std::uint64_t>(key.up));
  hash = mix(hash, key.s17 ? 1 : 0);
  return mix_counts(hash, key.shoe);
}

inline std::uint64_t hash_of(const HandKey& key) {
  std::uint64_t hash = mix(kHashStart, static_cast<std::uint64_t>(key.up));
  hash = mix(hash, key.s17 ? 1 : 0);
  hash = mix(hash, static_cast<std::uint64_t>(key.total));
  hash = mix(hash, key.soft ? 1 : 0);
  return mix_counts(hash, key.shoe);
}

// One kept object with its key, the hash of that key and when it was last used.
template <typename Key, typename Value>
struct KeptEntry {
  Key key;
  std::uint64_t hash;
  std::uint64_t last_used;
  std::unique_ptr<Value> value;
};

// The entry kept for `key`, whose hash is `hash`, or null. The entries are read
// in order from the first.
template <typename Key, typename Value>
inline KeptEntry<Key, Value>* find_kept(KeptEntry<Key, Value>* entries, std::size_t count,
                                        std::uint64_t hash, const Key& key) {
  for (KeptEntry<Key, Value>* entry = entries; entry != entries + count; ++entry) {
    if (entry->hash == hash && entry->key == key) {
      return entry;
    }
  }
  return nullptr;
}

}  // namespace bjcore
