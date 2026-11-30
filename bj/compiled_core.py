"""The optional C++ core, called the same way as the Python reference.

`bj.dealer` is the reference and the default. Nothing in the package calls this
module, so every result the solver gives still comes from Python whether or not
the core is installed. This module is how a test or a benchmark reaches the
compiled dealer, with the same arguments, the same validation and the same
return value as `bj.dealer.dealer_distribution`.

The core lives in `compiled_core/` at the top of the repository and builds
with scikit-build-core and nanobind:

    python -m pip install ./compiled_core

That needs a C++17 compiler. Installing the package itself does not, and
without the core `available()` is False and the functions below raise
`CompiledCoreUnavailable`.

What it computes. One call fixes the upcard and the shoe, so every dealer
state is that shoe minus a multiset of removed cards, and the multiset alone
fixes the dealer's total and softness. Each state that still has to draw has a
hard total of at most 16, which bounds the removed cards. The core counts the
admitted multisets and gives each one a slot in a flat array, so its memo is
an array lookup with no hashing. `composition_table_size` and
`composition_index` expose that index so the tests can check that it is a
bijection onto the slots. The arithmetic follows `bj.dealer` step by step, in
the same rank order and the same accumulation order.

Limits. The core refuses a shoe of more than `MAX_CARDS` cards, so every count
converts to a float exactly. The Python route has no such limit.
"""
from __future__ import annotations

from collections.abc import Iterable

from .core import RANK_INDEX, STANDARD, CardLike, Rules, Shoe, normalize, normalize_shoe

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
