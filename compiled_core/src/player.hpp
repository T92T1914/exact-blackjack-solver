// Stand, hit and double for one player hand, over flat tables indexed by the
// cards the player draws.
//
// This restates `_stand_ev`, `_hit_ev`, `_double_ev` and `_draw_probs` from
// bj/ev.py, which stay the reference and the default. One object fixes the
// upcard, the unseen shoe (hole card included), the soft 17 rule and the
// starting total. Every later hand is that start plus a multiset of drawn
// cards, and the multiset alone fixes its total and softness, so two flat
// tables cover the whole recursion. One holds hit values for hands that may
// still draw, whose hard total is at most 20. The other holds stand values for
// hands that have not bust, whose hard total is at most 21. Each stand value
// asks dealer_distribution for the shoe that hand leaves.
//
// Every table entry is written once, when its value is complete, and every
// drawn card goes back on the way out, a refusal included, so the object can
// answer later calls for the same hand from what it holds. kept.hpp keeps a
// bounded number of them between calls. The dealer problems behind the stand
// values are not kept: each one is made, used and dropped inside the call.
//
// Splits are not here. Their values come from the Python routes.
#pragma once

#include <array>
#include <cstddef>
#include <cstdint>
#include <optional>
#include <vector>

#include "dealer.hpp"

namespace bjcore {

class PlayerValues {
 public:
  // `total` and `soft` describe the hand as bj.ev does: the best total, and
  // whether an ace still counts 11. Throws std::invalid_argument for a total
  // outside 2 to 21, or below 12 when soft.
  PlayerValues(int up, const Counts& shoe, bool s17, int total, bool soft);

  double stand();
  double hit();
  double double_down();

  // Slots in the two flat tables, for the tests.
  std::size_t hit_table_size() const { return hit_index_.size(); }
  std::size_t stand_table_size() const { return stand_index_.size(); }

  // Bytes the object holds, counted from the capacities of its tables.
  std::size_t held_bytes() const;

 private:
  class Draw;

  static int total_of(int hard, bool ace) { return ace && hard + 10 <= 21 ? hard + 10 : hard; }

  std::array<double, kRanks> draw_probabilities() const;
  double stand_here();
  double hit_from(int hard, bool ace);
  double hit_memo(int hard, bool ace);
  double double_from_root();

  int up_;
  bool s17_;
  int root_hard_;
  bool root_ace_;
  Counts shoe_;
  Counts drawn_;
  std::int64_t left_;
  CompositionIndex hit_index_;
  CompositionIndex stand_index_;
  std::vector<double> hit_table_;
  std::vector<unsigned char> hit_filled_;
  std::vector<double> stand_table_;
  std::vector<unsigned char> stand_filled_;
  // The starting hand's hit and double values, once each is complete. Its
  // stand value already has a slot in the stand table.
  std::optional<double> hit_root_;
  std::optional<double> double_root_;
};

}  // namespace bjcore
