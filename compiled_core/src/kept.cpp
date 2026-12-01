#include "kept.hpp"

#include <memory>
#include <mutex>
#include <utility>
#include <vector>

namespace bjcore {

// A full cache replaces the entry at the front of its scan, so it needs one.
static_assert(kKeptEntries > 0, "each cache must keep at least one object");

namespace {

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
std::uint64_t mix(std::uint64_t hash, std::uint64_t word) {
  hash ^= word;
  return hash * 0x100000001b3ULL;
}

std::uint64_t mix_counts(std::uint64_t hash, const Counts& shoe) {
  for (const std::int64_t count : shoe) {
    hash = mix(hash, static_cast<std::uint64_t>(count));
  }
  return hash;
}

constexpr std::uint64_t kHashStart = 0xcbf29ce484222325ULL;

std::uint64_t hash_of(const DealerKey& key) {
  std::uint64_t hash = mix(kHashStart, static_cast<std::uint64_t>(key.up));
  hash = mix(hash, key.s17 ? 1 : 0);
  return mix_counts(hash, key.shoe);
}

std::uint64_t hash_of(const HandKey& key) {
  std::uint64_t hash = mix(kHashStart, static_cast<std::uint64_t>(key.up));
  hash = mix(hash, key.s17 ? 1 : 0);
  hash = mix(hash, static_cast<std::uint64_t>(key.total));
  hash = mix(hash, key.soft ? 1 : 0);
  return mix_counts(hash, key.shoe);
}

// At most `capacity` objects, found by a scan of a fixed array, which for 64
// entries costs less than the call that reaches it. The slots are reserved up
// front, so a full cache never reallocates.
template <typename Key, typename Value>
class KeptTables {
 public:
  explicit KeptTables(std::size_t capacity) : capacity_(capacity) { entries_.reserve(capacity_); }

  // Calls use(value) on the object kept for key. A new key first gets an
  // object from make(), and if make() throws nothing is kept. If use() throws,
  // the object stays kept, since its tables hold only finished values.
  template <typename Make, typename Use>
  auto with(const Key& key, Make make, Use use) {
    const std::lock_guard<std::mutex> lock(mutex_);
    const std::uint64_t hash = hash_of(key);
    ++clock_;
    for (Entry& entry : entries_) {
      if (entry.hash == hash && entry.key == key) {
        ++hits_;
        entry.last_used = clock_;
        return use(*entry.value);
      }
    }
    ++misses_;
    std::unique_ptr<Value> value = make();
    Entry* slot = nullptr;
    if (entries_.size() < capacity_) {
      entries_.push_back(Entry{key, hash, clock_, std::move(value)});
      slot = &entries_.back();
    } else {
      slot = &entries_.front();
      for (Entry& entry : entries_) {
        if (entry.last_used < slot->last_used) {
          slot = &entry;
        }
      }
      *slot = Entry{key, hash, clock_, std::move(value)};
    }
    return use(*slot->value);
  }

  KeptStats stats() const {
    const std::lock_guard<std::mutex> lock(mutex_);
    std::size_t bytes = sizeof(*this) + entries_.capacity() * sizeof(Entry);
    for (const Entry& entry : entries_) {
      bytes += entry.value->held_bytes();
    }
    return KeptStats{hits_, misses_, entries_.size(), capacity_, bytes};
  }

  void clear() {
    const std::lock_guard<std::mutex> lock(mutex_);
    entries_.clear();
    hits_ = 0;
    misses_ = 0;
    clock_ = 0;
  }

 private:
  struct Entry {
    Key key;
    std::uint64_t hash;
    std::uint64_t last_used;
    std::unique_ptr<Value> value;
  };

  std::size_t capacity_;
  std::vector<Entry> entries_;
  std::uint64_t clock_ = 0;
  std::uint64_t hits_ = 0;
  std::uint64_t misses_ = 0;
  mutable std::mutex mutex_;
};

KeptTables<DealerKey, DealerProblem>& dealer_kept() {
  static KeptTables<DealerKey, DealerProblem> kept(kKeptEntries);
  return kept;
}

KeptTables<HandKey, PlayerValues>& hand_kept() {
  static KeptTables<HandKey, PlayerValues> kept(kKeptEntries);
  return kept;
}

template <typename Use>
auto with_hand(int up, const Counts& shoe, bool s17, int total, bool soft, Use use) {
  return hand_kept().with(
      HandKey{up, s17, total, soft, shoe},
      [&] { return std::make_unique<PlayerValues>(up, shoe, s17, total, soft); }, use);
}

}  // namespace

Distribution kept_dealer_distribution(int up, const Counts& shoe, bool s17, bool peek_resolved) {
  return dealer_kept().with(
      DealerKey{up, s17, shoe}, [&] { return std::make_unique<DealerProblem>(up, shoe, s17); },
      [&](DealerProblem& problem) { return problem.distribution(peek_resolved); });
}

double kept_stand(int up, const Counts& shoe, bool s17, int total, bool soft) {
  return with_hand(up, shoe, s17, total, soft, [](PlayerValues& hand) { return hand.stand(); });
}

double kept_hit(int up, const Counts& shoe, bool s17, int total, bool soft) {
  return with_hand(up, shoe, s17, total, soft, [](PlayerValues& hand) { return hand.hit(); });
}

double kept_double(int up, const Counts& shoe, bool s17, int total, bool soft) {
  return with_hand(up, shoe, s17, total, soft,
                   [](PlayerValues& hand) { return hand.double_down(); });
}

std::array<double, 3> kept_action_values(int up, const Counts& shoe, bool s17, int total,
                                         bool soft) {
  return with_hand(up, shoe, s17, total, soft, [](PlayerValues& hand) {
    // A braced list runs left to right, so stand, then hit, then double.
    return std::array<double, 3>{hand.stand(), hand.hit(), hand.double_down()};
  });
}

KeptStats kept_dealer_stats() { return dealer_kept().stats(); }

KeptStats kept_hand_stats() { return hand_kept().stats(); }

void clear_kept() {
  dealer_kept().clear();
  hand_kept().clear();
}

}  // namespace bjcore
