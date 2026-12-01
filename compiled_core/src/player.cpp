#include "player.hpp"

#include <stdexcept>
#include <string>

namespace bjcore {

namespace {

// A hand that may still draw has a hard total of at most 20, and a hand that
// has not bust has one of at most 21.
constexpr int kLastHittingHardTotal = 20;
constexpr int kLastStandingHardTotal = 21;

int peek_out(int up) { return up == kAce ? kTen : (up == kTen ? kAce : -1); }

int checked_root_hard(int total, bool soft) {
  if (total < 2 || total > 21 || (soft && total < 12)) {
    throw std::invalid_argument("total must be 2 to 21, and 12 to 21 when soft");
  }
  return soft ? total - 10 : total;
}

}  // namespace

// Takes one card from the shoe into the player's hand and puts it back when
// it goes out of scope, so a refusal deep in the recursion leaves the object
// as it found it.
class PlayerValues::Draw {
 public:
  Draw(PlayerValues& values, int rank) : values_(values), rank_(rank) {
    --values_.shoe_[rank_];
    ++values_.drawn_[rank_];
    --values_.left_;
  }
  ~Draw() {
    ++values_.shoe_[rank_];
    --values_.drawn_[rank_];
    ++values_.left_;
  }
  Draw(const Draw&) = delete;
  Draw& operator=(const Draw&) = delete;

 private:
  PlayerValues& values_;
  int rank_;
};

PlayerValues::PlayerValues(int up, const Counts& shoe, bool s17, int total, bool soft)
    : up_((check_up(up), up)),
      s17_(s17),
      root_hard_(checked_root_hard(total, soft)),
      root_ace_(soft),
      shoe_(shoe),
      drawn_{},
      left_(check_shoe(shoe)),
      hit_index_(kLastHittingHardTotal - root_hard_, shoe),
      stand_index_(kLastStandingHardTotal - root_hard_, shoe),
      hit_table_(hit_index_.size()),
      hit_filled_(hit_index_.size(), 0),
      stand_table_(stand_index_.size()),
      stand_filled_(stand_index_.size(), 0) {}

std::array<double, kRanks> PlayerValues::draw_probabilities() const {
  if (left_ == 0) {
    throw std::invalid_argument("no cards left to draw");
  }
  if (left_ < 2) {
    throw std::invalid_argument(
        "the only card left is the dealer hole card; the player cannot draw");
  }
  std::array<double, kRanks> p{};
  const double n = static_cast<double>(left_);
  const int out = peek_out(up_);
  if (out < 0) {
    // Against 2 to 9 the peek rules nothing out, so the next card is uniform.
    for (int rank = 0; rank < kRanks; ++rank) {
      p[rank] = static_cast<double>(shoe_[rank]) / n;
    }
    return p;
  }
  const std::int64_t live = left_ - shoe_[out];
  if (live <= 0) {
    throw std::invalid_argument(
        std::string("after the peek there is no possible hole card for upcard ") +
        rank_name(up_));
  }
  // The hole card is one of the live cards, so the ruled out rank is the one
  // rank certain to be in the draw pile.
  const double l = static_cast<double>(live);
  const double m = static_cast<double>(left_ - 1);
  for (int rank = 0; rank < kRanks; ++rank) {
    const double c = static_cast<double>(shoe_[rank]);
    p[rank] = (rank == out ? c : c - c / l) / m;
  }
  return p;
}

double PlayerValues::stand() {
  return stand_here();
}

double PlayerValues::stand_here() {
  const std::size_t slot = stand_index_.index(drawn_);
  if (stand_filled_[slot]) {
    return stand_table_[slot];
  }
  int hard = root_hard_;
  for (int rank = 0; rank < kRanks; ++rank) {
    hard += static_cast<int>(drawn_[rank]) * hard_value(rank);
  }
  const int total = total_of(hard, root_ace_ || drawn_[kAce] > 0);
  const Distribution d = dealer_distribution(up_, shoe_, s17_, true);
  double ev = d[kDrawOutcomes - 1];  // the dealer busts
  for (int k = 0; k < 5; ++k) {
    const int dealer_total = 17 + k;
    if (total > dealer_total) {
      ev += d[k];
    } else if (total < dealer_total) {
      ev -= d[k];
    }
  }
  stand_table_[slot] = ev;
  stand_filled_[slot] = 1;
  return ev;
}

double PlayerValues::hit() {
  // The starting hand has no slot in the hit table, so hard 21 needs none.
  if (!hit_root_) {
    hit_root_ = hit_from(root_hard_, root_ace_);
  }
  return *hit_root_;
}

std::size_t PlayerValues::held_bytes() const {
  return sizeof(*this) + hit_index_.held_bytes() + stand_index_.held_bytes() +
         hit_table_.capacity() * sizeof(double) +
         hit_filled_.capacity() * sizeof(unsigned char) +
         stand_table_.capacity() * sizeof(double) +
         stand_filled_.capacity() * sizeof(unsigned char);
}

double PlayerValues::hit_memo(int hard, bool ace) {
  const std::size_t slot = hit_index_.index(drawn_);
  if (hit_filled_[slot]) {
    return hit_table_[slot];
  }
  const double ev = hit_from(hard, ace);
  hit_table_[slot] = ev;
  hit_filled_[slot] = 1;
  return ev;
}

double PlayerValues::hit_from(int hard, bool ace) {
  const int total = total_of(hard, ace);
  if (left_ == 0) {
    throw std::invalid_argument("player wants to hit " + std::to_string(total) +
                                " but the shoe is empty");
  }
  const std::int64_t n = left_;
  const std::array<double, kRanks> p = draw_probabilities();
  double ev = 0.0;
  for (int rank = 0; rank < kRanks; ++rank) {
    if (p[rank] <= 0.0) {
      continue;
    }
    const int next_hard = hard + hard_value(rank);
    const bool next_ace = ace || rank == kAce;
    const int next_total = total_of(next_hard, next_ace);
    if (next_total > 21) {
      ev -= p[rank];
      continue;
    }
    const Draw draw(*this, rank);
    const double stand_value = stand_here();
    if (next_total == 21 || n == 2) {
      // 21 cannot improve, and after the last drawable card the hand stands.
      ev += p[rank] * stand_value;
      continue;
    }
    const double hit_value = hit_memo(next_hard, next_ace);
    ev += p[rank] * (stand_value > hit_value ? stand_value : hit_value);
  }
  return ev;
}

double PlayerValues::double_down() {
  if (!double_root_) {
    double_root_ = double_from_root();
  }
  return *double_root_;
}

double PlayerValues::double_from_root() {
  const int total = total_of(root_hard_, root_ace_);
  if (left_ == 0) {
    throw std::invalid_argument("player wants to double " + std::to_string(total) +
                                " but the shoe is empty");
  }
  const std::array<double, kRanks> p = draw_probabilities();
  double ev = 0.0;
  for (int rank = 0; rank < kRanks; ++rank) {
    if (p[rank] <= 0.0) {
      continue;
    }
    const int next_total = total_of(root_hard_ + hard_value(rank), root_ace_ || rank == kAce);
    if (next_total > 21) {
      ev -= p[rank];
    } else {
      const Draw draw(*this, rank);
      ev += p[rank] * stand_here();
    }
  }
  return 2.0 * ev;
}

}  // namespace bjcore
