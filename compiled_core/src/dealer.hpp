// The dealer's outcome distribution over a flat table indexed by composition.
//
// This restates `_resolve_body` and `_distribution_body` from bj/dealer.py. The
// Python module stays the reference and the default route. The arithmetic here
// follows it step by step: the same rank order, the same draw probabilities
// `count / cards left`, and the same accumulation order, so the two agree to
// rounding and usually bit for bit.
//
// The difference is the memo. Python keys its cache on the whole shoe tuple.
// Here one call fixes the upcard and the starting shoe, so every state the
// dealer can reach is that shoe minus a multiset of removed cards, and the
// removed multiset alone fixes the dealer's total and softness. Every state
// that still has to draw has a hard total of at most 16, so the removed cards
// have a hard value of at most 16 minus the upcard's. CompositionIndex counts
// those multisets and maps each one to a unique slot in a flat array, with no
// hashing and no gaps.
//
// A DealerProblem owns one such table. Its entries are final once written, so
// the object can answer later calls for the same upcard, shoe and rule from
// what it already holds. kept.hpp keeps a bounded number of them between calls.
#pragma once

#include <array>
#include <cstddef>
#include <cstdint>
#include <optional>
#include <vector>

namespace bjcore {

constexpr int kRanks = 10;  // A, 2 to 9, T, the order of bj.core.RANKS
constexpr int kAce = 0;
constexpr int kTen = 9;

// Outcome order of bj.dealer.OUTCOMES: 17, 18, 19, 20, 21, bust, natural.
constexpr int kOutcomes = 7;
// A natural is settled by the first two cards, so the draw loop has six.
constexpr int kDrawOutcomes = 6;

// The core refuses shoes larger than this, so every count and every total
// converts to a double exactly.
constexpr std::int64_t kMaxCards = 2147483647;

using Counts = std::array<std::int64_t, kRanks>;
using DrawOutcome = std::array<double, kDrawOutcomes>;
using Distribution = std::array<double, kOutcomes>;

// Hard value of a rank index: the ace counts 1, a ten counts 10.
constexpr int hard_value(int rank) { return rank + 1; }

// Hard points the dealer's drawn cards may use: 16 minus the upcard's.
int dealer_budget(int up);

// A minimal perfect index for removal multisets.
//
// The multisets admitted for one budget and one starting shoe are the count
// vectors r with 0 <= r[i] <= shoe[i] and sum of hard_value(i) * r[i] at most
// the budget. ways_[i][b] counts the admitted choices for ranks i to 9 with b
// hard points left. The index of r is its position in lexicographic order over
// (r[A], r[2], ..., r[T]), which is the sum, rank by rank, of the choices that
// take fewer cards of that rank and match r on every earlier rank. A negative
// budget admits nothing.
class CompositionIndex {
 public:
  CompositionIndex(int budget, const Counts& shoe);

  // Hard points the removed cards may use.
  int budget() const { return budget_; }

  // How many multisets are admitted, which is the length of the flat table.
  std::size_t size() const { return size_; }

  // True when r is a count vector the index admits.
  bool admits(const Counts& removed) const;

  // The slot of an admitted multiset, in 0 to size() - 1.
  std::size_t index(const Counts& removed) const;

  // Bytes the index tables hold, counted from their capacities.
  std::size_t held_bytes() const;

 private:
  int budget_;
  Counts limit_;
  std::size_t size_;
  std::array<std::vector<std::uint64_t>, kRanks + 1> ways_;
};

// One dealer problem: one upcard, one starting shoe that excludes the upcard
// and the player's cards, and one soft 17 rule. Every table entry is written
// once, when its value is complete, and every drawn card goes back to the shoe
// on the way out, a refusal included. So after any call, refused or not, the
// object answers the next call exactly as a new one would.
class DealerProblem {
 public:
  // Throws std::invalid_argument for an upcard or a shoe bj.dealer refuses.
  DealerProblem(int up, const Counts& shoe, bool s17);

  // The final distribution. With peek_resolved the dealer has peeked and has
  // no natural, so the last entry is 0. Throws std::invalid_argument where
  // bj.dealer raises ValueError, with the same message.
  Distribution distribution(bool peek_resolved);

  // Slots in the flat table, and bytes the object holds, counted from the
  // capacities of its tables.
  std::size_t table_size() const { return index_.size(); }
  std::size_t held_bytes() const;

 private:
  class Draw;

  DrawOutcome resolve(int hard, bool has_ace);
  Distribution compute(bool peek_resolved);

  int up_;
  bool s17_;
  Counts shoe_;
  Counts removed_;
  std::int64_t left_;
  CompositionIndex index_;
  std::vector<DrawOutcome> table_;
  std::vector<unsigned char> filled_;
  // The two answers, once each is complete.
  std::optional<Distribution> after_peek_;
  std::optional<Distribution> before_peek_;
};

// The distribution from a new DealerProblem that nothing keeps.
Distribution dealer_distribution(int up, const Counts& shoe, bool s17, bool peek_resolved);

// Argument checks shared by every entry point. Each throws
// std::invalid_argument with the message bj gives for the same input.
void check_up(int up);
std::int64_t check_shoe(const Counts& shoe);

// The rank names of bj.core.RANKS, for messages.
char rank_name(int rank);

}  // namespace bjcore
