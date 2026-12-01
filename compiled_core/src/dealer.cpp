#include "dealer.hpp"

#include <algorithm>
#include <stdexcept>
#include <string>

namespace bjcore {

namespace {

constexpr char kRankNames[kRanks] = {'A', '2', '3', '4', '5', '6', '7', '8', '9', 'T'};
// A dealer who must draw has a hard total of at most 16.
constexpr int kLastDrawingHardTotal = 16;

constexpr DrawOutcome kBust = {0.0, 0.0, 0.0, 0.0, 0.0, 1.0};

DrawOutcome stand_on(int total) {
  DrawOutcome outcome{};
  outcome[total - 17] = 1.0;
  return outcome;
}

}  // namespace

char rank_name(int rank) { return kRankNames[rank]; }

int dealer_budget(int up) { return kLastDrawingHardTotal - hard_value(up); }

void check_up(int up) {
  if (up < 0 || up >= kRanks) {
    throw std::invalid_argument("upcard index must be 0 to 9, in the order A, 2 to 9, T");
  }
}

std::int64_t check_shoe(const Counts& shoe) {
  std::int64_t left = 0;
  for (const std::int64_t count : shoe) {
    if (count < 0) {
      throw std::invalid_argument("shoe must contain ten nonnegative integer counts");
    }
    if (count > kMaxCards) {
      throw std::invalid_argument("the compiled core takes at most 2147483647 cards");
    }
    left += count;
  }
  if (left > kMaxCards) {
    throw std::invalid_argument("the compiled core takes at most 2147483647 cards");
  }
  return left;
}

// Takes one card from the shoe into the dealer's hand and puts it back when it
// goes out of scope, so a refusal deep in the recursion leaves the problem as
// it found it.
class DealerProblem::Draw {
 public:
  Draw(DealerProblem& problem, int rank) : problem_(problem), rank_(rank) {
    --problem_.shoe_[rank_];
    ++problem_.removed_[rank_];
    --problem_.left_;
  }
  ~Draw() {
    ++problem_.shoe_[rank_];
    --problem_.removed_[rank_];
    ++problem_.left_;
  }
  Draw(const Draw&) = delete;
  Draw& operator=(const Draw&) = delete;

 private:
  DealerProblem& problem_;
  int rank_;
};

DealerProblem::DealerProblem(int up, const Counts& shoe, bool s17)
    : up_((check_up(up), up)),
      s17_(s17),
      shoe_(shoe),
      removed_{},
      left_(check_shoe(shoe)),
      index_(dealer_budget(up), shoe),
      table_(index_.size()),
      filled_(index_.size(), 0) {}

Distribution DealerProblem::distribution(bool peek_resolved) {
  std::optional<Distribution>& answer = peek_resolved ? after_peek_ : before_peek_;
  if (!answer) {
    answer = compute(peek_resolved);
  }
  return *answer;
}

std::size_t DealerProblem::held_bytes() const {
  return sizeof(*this) + index_.held_bytes() + table_.capacity() * sizeof(DrawOutcome) +
         filled_.capacity() * sizeof(unsigned char);
}

Distribution DealerProblem::compute(bool peek_resolved) {
  if (left_ == 0) {
    throw std::invalid_argument("empty shoe: the dealer has no hole card to draw");
  }
  // Only an ace or a ten up can make a natural, each with one hole rank.
  const int natural_hole = up_ == kAce ? kTen : (up_ == kTen ? kAce : -1);
  std::int64_t denominator = left_;
  if (peek_resolved && natural_hole >= 0) {
    denominator = left_ - shoe_[natural_hole];
    if (denominator <= 0) {
      throw std::invalid_argument(
          std::string("after the peek there is no possible hole card for upcard ") +
          rank_name(up_));
    }
  }

  const double n = static_cast<double>(left_);
  const double d = static_cast<double>(denominator);
  Distribution acc{};
  for (int rank = 0; rank < kRanks; ++rank) {
    const std::int64_t count = shoe_[rank];
    if (count == 0) {
      continue;
    }
    if (rank == natural_hole) {
      if (!peek_resolved) {
        acc[kOutcomes - 1] += static_cast<double>(count) / n;
      }
      continue;
    }
    const double p = static_cast<double>(count) / d;
    DrawOutcome sub;
    {
      const Draw draw(*this, rank);
      sub = resolve(hard_value(up_) + hard_value(rank), up_ == kAce || rank == kAce);
    }
    for (int k = 0; k < kDrawOutcomes; ++k) {
      acc[k] += p * sub[k];
    }
  }
  return acc;
}

// The hand is the upcard plus removed_, summarised by its hard total and
// whether it holds an ace. At most one ace can count 11.
DrawOutcome DealerProblem::resolve(int hard, bool has_ace) {
  const bool soft = has_ace && hard + 10 <= 21;
  const int total = soft ? hard + 10 : hard;
  if (total > 21) {
    return kBust;
  }
  if (total >= 18) {
    return stand_on(total);
  }
  if (total == 17 && (s17_ || !soft)) {
    return stand_on(17);
  }

  const std::size_t slot = index_.index(removed_);
  if (filled_[slot]) {
    return table_[slot];
  }
  if (left_ == 0) {
    // A real shoe never runs out under a dealer, but a small one can.
    throw std::invalid_argument("dealer must draw to " + std::to_string(total) +
                                " but the shoe is empty");
  }

  const double n = static_cast<double>(left_);
  DrawOutcome acc{};
  for (int rank = 0; rank < kRanks; ++rank) {
    const std::int64_t count = shoe_[rank];
    if (count == 0) {
      continue;
    }
    const double p = static_cast<double>(count) / n;
    DrawOutcome sub;
    {
      const Draw draw(*this, rank);
      sub = resolve(hard + hard_value(rank), has_ace || rank == kAce);
    }
    for (int k = 0; k < kDrawOutcomes; ++k) {
      acc[k] += p * sub[k];
    }
  }
  table_[slot] = acc;
  filled_[slot] = 1;
  return acc;
}

CompositionIndex::CompositionIndex(int budget, const Counts& shoe)
    : budget_(budget), limit_{}, size_(0) {
  check_shoe(shoe);
  if (budget_ < 0) {
    return;  // nothing fits, so the table is empty
  }
  for (int rank = 0; rank < kRanks; ++rank) {
    limit_[rank] = std::min<std::int64_t>(shoe[rank], budget_ / hard_value(rank));
  }
  ways_[kRanks].assign(budget_ + 1, 1);
  for (int rank = kRanks - 1; rank >= 0; --rank) {
    const int value = hard_value(rank);
    const std::vector<std::uint64_t>& next = ways_[rank + 1];
    std::vector<std::uint64_t>& here = ways_[rank];
    here.assign(budget_ + 1, 0);
    for (int points = 0; points <= budget_; ++points) {
      for (std::int64_t c = 0; c <= limit_[rank] && c * value <= points; ++c) {
        here[points] += next[points - c * value];
      }
    }
  }
  size_ = static_cast<std::size_t>(ways_[0][budget_]);
}

std::size_t CompositionIndex::held_bytes() const {
  std::size_t bytes = 0;
  for (const std::vector<std::uint64_t>& ways : ways_) {
    bytes += ways.capacity() * sizeof(std::uint64_t);
  }
  return bytes;
}

bool CompositionIndex::admits(const Counts& removed) const {
  if (budget_ < 0) {
    return false;
  }
  std::int64_t points = 0;
  for (int rank = 0; rank < kRanks; ++rank) {
    if (removed[rank] < 0 || removed[rank] > limit_[rank]) {
      return false;
    }
    points += removed[rank] * hard_value(rank);
  }
  return points <= budget_;
}

std::size_t CompositionIndex::index(const Counts& removed) const {
  if (budget_ < 0) {
    throw std::logic_error("a removal multiset outside the composition index");
  }
  std::uint64_t slot = 0;
  std::int64_t points = budget_;
  for (int rank = 0; rank < kRanks; ++rank) {
    const int value = hard_value(rank);
    const std::int64_t taken = removed[rank];
    if (taken < 0 || taken > limit_[rank] || taken * value > points) {
      // The solver only asks for drawing states, which always fit the budget.
      throw std::logic_error("a removal multiset outside the composition index");
    }
    const std::vector<std::uint64_t>& next = ways_[rank + 1];
    for (std::int64_t c = 0; c < taken; ++c) {
      slot += next[points - c * value];
    }
    points -= taken * value;
  }
  return static_cast<std::size_t>(slot);
}

Distribution dealer_distribution(int up, const Counts& shoe, bool s17, bool peek_resolved) {
  DealerProblem problem(up, shoe, s17);
  return problem.distribution(peek_resolved);
}

}  // namespace bjcore
