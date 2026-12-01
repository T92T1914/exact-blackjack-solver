"""The optional C++ core, called the same way as the Python reference.

`bj.dealer` and `bj.ev` are the reference and the default. Nothing else in the
package calls this module, so every result the solver gives still comes from
Python whether or not the core is installed. This module is how a test or a
benchmark reaches the compiled core, with the same arguments, the same
validation and the same return values as the Python functions it restates:
`bj.dealer.dealer_distribution`, and `_stand_ev`, `_hit_ev` and `_double_ev`
in `bj.ev`, for hands whose total is 2 to 21, and 12 to 21 when soft. The
core refuses any other total, where Python still returns a number, and a
stand above 21 is worth -1 on both routes. `derive_table` derives the chart
the way `bj.ev.derive_table` does, with stand, hit and double from the core
and every split value still from Python, because no split route is in the core.

The core lives in `compiled_core/` at the top of the repository and builds
with scikit-build-core and nanobind:

    python -m pip install ./compiled_core

That needs a C++17 compiler. Installing the package itself does not, and
without the core `available()` is False and the functions below raise
`CompiledCoreUnavailable`.

What it computes. One dealer call fixes the upcard and the shoe, so every
dealer state is that shoe minus a multiset of removed cards, and the multiset
alone fixes the dealer's total and softness. Each state that still has to draw
has a hard total of at most 16, which bounds the removed cards. The core counts
the admitted multisets and gives each one a slot in a flat array, so its memo
is an array lookup with no hashing. `composition_table_size` and
`composition_index` expose that index so the tests can check that it is a
bijection onto the slots. The player's hand works the same way: one hand fixes
the shoe and the starting total, every later hand is a multiset of drawn cards,
and one flat table holds the hit values and another the stand values. The
arithmetic follows the Python functions step by step, in the same rank order
and the same accumulation order.

Limits. The core refuses a shoe of more than `MAX_CARDS` cards, so every count
converts to a float exactly. The Python route has no such limit.
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import replace

from . import ev
from .core import (DOUBLE, HIT, RANK_INDEX, RANKS, SPLIT, STAND, STANDARD, CardLike, Rules, Shoe,
                   fresh_shoe, normalize, normalize_shoe, remove_card, remove_cards)

try:
    import _bj_compiled_core as _native
except ImportError:  # the core is optional
    _native = None

#: The largest shoe the core takes, 2**31 - 1 cards.
MAX_CARDS = 2 ** 31 - 1


class CompiledCoreUnavailable(ImportError):
    """The compiled core is not installed in this environment."""


def available() -> bool:
    """True when the compiled core imported."""
    return _native is not None


def _core():
    if _native is None:
        raise CompiledCoreUnavailable(
            'the compiled core is not installed, see `python -m pip install ./compiled_core`')
    return _native


def _counts(shoe: Iterable[int]) -> Shoe:
    counts = normalize_shoe(shoe)
    if sum(counts) > MAX_CARDS:
        raise ValueError(f'the compiled core takes at most {MAX_CARDS} cards')
    return counts


def dealer_distribution(up: CardLike, shoe: Shoe, rules: Rules = STANDARD, *,
                        peek_resolved: bool = True) -> tuple[float, ...]:
    """The compiled twin of `bj.dealer.dealer_distribution`.

    Same arguments, and the same tuple of seven floats in the order of
    `bj.dealer.OUTCOMES`.
    Where the Python route raises ValueError, this raises ValueError with the
    same message.
    """
    core = _core()
    up_index = RANK_INDEX[normalize(up)]
    return core.dealer_distribution(up_index, _counts(shoe), bool(rules.s17),
                                    bool(peek_resolved))


def composition_table_size(up: CardLike, shoe: Shoe) -> int:
    """How many slots the flat dealer table holds for this upcard and shoe."""
    return _core().composition_table_size(RANK_INDEX[normalize(up)], _counts(shoe))


def composition_index(up: CardLike, shoe: Shoe, removed: Iterable[int]) -> int:
    """The slot of one multiset of cards the dealer drew after the upcard.

    `removed` counts those cards in the order A, 2 to 9, T, hole card included.
    Raises ValueError for a multiset the index does not admit.
    """
    core = _core()
    up_index = RANK_INDEX[normalize(up)]
    counts = _counts(shoe)
    try:
        cards = normalize_shoe(removed)
    except ValueError:
        raise ValueError('removed must contain ten nonnegative integer counts') from None
    if any(count > MAX_CARDS for count in cards):
        raise ValueError('the composition index does not admit these removed cards')
    return core.composition_index(up_index, counts, cards)


def _player(total: int, soft: bool, up: CardLike, shoe: Shoe, rules: Rules):
    core = _core()
    up_index = RANK_INDEX[normalize(up)]
    return core.PlayerValues(up_index, _counts(shoe), bool(rules.s17), int(total), bool(soft))


def stand_ev(total: int, up: CardLike, shoe: Shoe, rules: Rules = STANDARD) -> float:
    """The compiled twin of `bj.ev._stand_ev`, in units of the original bet."""
    _core()
    if total > 21:
        return -1.0
    return _player(total, False, up, shoe, rules).stand()


def hit_ev(total: int, soft: bool, up: CardLike, shoe: Shoe, rules: Rules = STANDARD) -> float:
    """The compiled twin of `bj.ev._hit_ev`: one card, then the better of stand and hit."""
    return _player(total, soft, up, shoe, rules).hit()


def double_ev(total: int, soft: bool, up: CardLike, shoe: Shoe,
              rules: Rules = STANDARD) -> float:
    """The compiled twin of `bj.ev._double_ev`: one card, then stand, two units."""
    return _player(total, soft, up, shoe, rules).double_down()


def action_values(total: int, soft: bool, up: CardLike, shoe: Shoe,
                  rules: Rules = STANDARD) -> dict[str, float]:
    """Stand, hit and double for one hand from one table of stand values.

    The values equal the three functions above. The first refusal raises, as
    it would from the first of them to refuse.
    """
    values = _player(total, soft, up, shoe, rules)
    return {STAND: values.stand(), HIT: values.hit(), DOUBLE: values.double_down()}


def derive_table(rules: Rules = STANDARD) -> dict[str, dict[tuple[object, str], str]]:
    """The chart `bj.ev.derive_table` derives, with the core's stand, hit and double.

    The loop, the weights, the order of every sum and the code for each cell
    follow `bj.ev.derive_table` line for line. Split values come from
    `bj.ev._split_total_ev`, the Python route, as the split column always does.
    """
    _core()
    ups = tuple(RANKS[i] for i in range(1, 10)) + ('A',)
    hard: dict[tuple[object, str], str] = {}
    soft: dict[tuple[object, str], str] = {}
    pairs: dict[tuple[object, str], str] = {}
    base = fresh_shoe(rules.decks)

    for up in ups:
        u = RANK_INDEX[up]
        buckets: dict[int, list] = {}
        for a in range(1, 10):
            for b in range(a, 10):
                shoe = remove_cards(base, (RANKS[a], RANKS[b], up))
                after_up = remove_card(base, u)
                if a == b:
                    weight = after_up[a] * (after_up[a] - 1)
                else:
                    weight = 2 * after_up[a] * after_up[b]
                if weight <= 0:
                    continue
                total, _soft = ev._two_card_state(a, b)
                buckets.setdefault(total, []).append((weight, a, b, shoe))

        for total, comps in buckets.items():
            wsum = sum(w for w, _a, _b, _s in comps)
            acc = {STAND: 0.0, HIT: 0.0, DOUBLE: 0.0}
            for weight, a, b, shoe in comps:
                _t, is_soft = ev._two_card_state(a, b)
                values = action_values(total, is_soft, up, shoe, rules)
                acc[STAND] += weight * values[STAND]
                acc[HIT] += weight * values[HIT]
                acc[DOUBLE] += weight * values[DOUBLE]
            hard[(total, up)] = ev._code_for({k: v / wsum for k, v in acc.items()})

        for d in range(1, 9):
            kicker = RANKS[d]
            shoe = remove_cards(base, ('A', kicker, up))
            total, is_soft = ev._two_card_state(RANK_INDEX['A'], d)
            soft[(f'A,{kicker}', up)] = ev._code_for(action_values(total, is_soft, up, shoe, rules))

        for r in range(10):
            rank = RANKS[r]
            shoe = remove_cards(base, (rank, rank, up))
            total, is_soft = ev._two_card_state(r, r)
            evs = action_values(total, is_soft, up, shoe, rules)
            evs[SPLIT] = ev._split_total_ev(r, up, shoe, rules)
            das_evs = None
            if max(evs.items(), key=lambda kv: kv[1])[0] == SPLIT and rules.das:
                das_evs = dict(evs)
                das_evs[SPLIT] = ev._split_total_ev(r, up, shoe, replace(rules, das=False))
            pairs[(f'{rank},{rank}', up)] = ev._code_for(evs, das_evs)

    return {'hard': hard, 'soft': soft, 'pairs': pairs}
