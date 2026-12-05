// Python binding for the compiled core. bj/compiled_core.py is the only caller
// the package has. It normalizes the upcard and the shoe first, the same way
// bj.dealer does, and passes rank indices and counts in the order A, 2 to 9, T.
#include <nanobind/nanobind.h>
#include <nanobind/stl/array.h>

#include <array>
#include <stdexcept>
#include <utility>

#include "dealer.hpp"
#include "kept.hpp"
#include "player.hpp"

namespace nb = nanobind;

#define BJ_TEXT_(value) #value
#define BJ_TEXT(value) BJ_TEXT_(value)
// Clang comes first because clang-cl defines _MSC_VER too.
#if defined(__clang__)
#define BJ_COMPILER "Clang " __clang_version__
#elif defined(_MSC_VER)
#define BJ_COMPILER "MSVC " BJ_TEXT(_MSC_FULL_VER)
#elif defined(__GNUC__)
#define BJ_COMPILER "GCC " __VERSION__
#else
#define BJ_COMPILER "unknown"
#endif

NB_MODULE(_bj_compiled_core, m) {
  m.doc() =
      "Optional C++ core of exact-blackjack-solver. The pure Python route in bj "
      "is the default and the reference, and the tests compare this module with it.";

  m.attr("MAX_CARDS") = bjcore::kMaxCards;
  // What this binary was built with, so a timing can name it.
  m.attr("COMPILER") = BJ_COMPILER;
  m.attr("NANOBIND_VERSION") =
      BJ_TEXT(NB_VERSION_MAJOR) "." BJ_TEXT(NB_VERSION_MINOR) "." BJ_TEXT(NB_VERSION_PATCH);
#ifdef NDEBUG
  m.attr("ASSERTS_ENABLED") = false;
#else
  m.attr("ASSERTS_ENABLED") = true;
#endif
  m.attr("KEPT_ENTRIES") = bjcore::kKeptEntries;

  m.def(
      "dealer_distribution",
      [](int up, const bjcore::Counts& shoe, bool s17, bool peek_resolved) {
        const bjcore::Distribution d =
            bjcore::kept_dealer_distribution(up, shoe, s17, peek_resolved);
        return nb::make_tuple(d[0], d[1], d[2], d[3], d[4], d[5], d[6]);
      },
      nb::arg("up"), nb::arg("shoe"), nb::arg("s17"), nb::arg("peek_resolved"),
      "Dealer outcome probabilities for 17, 18, 19, 20, 21, bust and natural, from the "
      "dealer problem kept for this upcard, shoe and rule.");

  m.def("stand", &bjcore::kept_stand, nb::arg("up"), nb::arg("shoe"), nb::arg("s17"),
        nb::arg("total"), nb::arg("soft"), "Stand, from the hand kept for this request.");
  m.def("hit", &bjcore::kept_hit, nb::arg("up"), nb::arg("shoe"), nb::arg("s17"),
        nb::arg("total"), nb::arg("soft"), "Hit, from the hand kept for this request.");
  m.def("double_down", &bjcore::kept_double, nb::arg("up"), nb::arg("shoe"), nb::arg("s17"),
        nb::arg("total"), nb::arg("soft"), "Double, from the hand kept for this request.");
  m.def(
      "action_values",
      [](int up, const bjcore::Counts& shoe, bool s17, int total, bool soft) {
        const std::array<double, 3> v = bjcore::kept_action_values(up, shoe, s17, total, soft);
        return nb::make_tuple(v[0], v[1], v[2]);
      },
      nb::arg("up"), nb::arg("shoe"), nb::arg("s17"), nb::arg("total"), nb::arg("soft"),
      "Stand, hit and double in that order, from the hand kept for this request.");

  m.def(
      "kept_stats",
      []() {
        nb::dict out;
        for (const auto& [name, stats] :
             {std::pair{"dealer", bjcore::kept_dealer_stats()},
              std::pair{"hand", bjcore::kept_hand_stats()}}) {
          out[name] = nb::make_tuple(stats.hits, stats.misses, stats.entries, stats.capacity,
                                     stats.bytes);
        }
        return out;
      },
      "For each cache: hits, misses, entries, capacity and bytes held.");
  m.def("clear_kept", &bjcore::clear_kept, "Drop every kept object and reset the counters.");

  m.def(
      "composition_table_size",
      [](int up, const bjcore::Counts& shoe) {
        bjcore::check_up(up);
        return bjcore::CompositionIndex(bjcore::dealer_budget(up), shoe).size();
      },
      nb::arg("up"), nb::arg("shoe"),
      "How many slots the flat dealer table has for this upcard and shoe.");

  m.def(
      "composition_index",
      [](int up, const bjcore::Counts& shoe, const bjcore::Counts& removed) {
        bjcore::check_up(up);
        const bjcore::CompositionIndex index(bjcore::dealer_budget(up), shoe);
        if (!index.admits(removed)) {
          throw std::invalid_argument("the composition index does not admit these removed cards");
        }
        return index.index(removed);
      },
      nb::arg("up"), nb::arg("shoe"), nb::arg("removed"),
      "The slot of one multiset of removed cards in the flat dealer table.");

  nb::class_<bjcore::PlayerValues>(
      m, "PlayerValues",
      "Stand, hit and double for one hand, sharing one table of stand values.")
      .def(nb::init<int, const bjcore::Counts&, bool, int, bool>(), nb::arg("up"),
           nb::arg("shoe"), nb::arg("s17"), nb::arg("total"), nb::arg("soft"))
      .def("stand", &bjcore::PlayerValues::stand)
      .def("hit", &bjcore::PlayerValues::hit)
      .def("double_down", &bjcore::PlayerValues::double_down)
      .def_prop_ro("hit_table_size", &bjcore::PlayerValues::hit_table_size)
      .def_prop_ro("stand_table_size", &bjcore::PlayerValues::stand_table_size);
}
