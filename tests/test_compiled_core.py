"""The compiled dealer against the Python reference, value by value.

`bj.compiled_core` reaches the optional C++ core in `compiled_core/`. These
tests compare its dealer distribution with `bj.dealer`, which stays the
reference and the default, on every upcard and shoe `bj.ev` asks the dealer
about while it derives the default, H17 and no DAS charts, after the peek,
161,890 distinct pairs for each six deck chart. They compare it on the six deck shoe
less the upcard, alone and less each two card hand, under S17 and H17, also
before the peek. They compare it again on the named small shoes of
`docs/rational-cross-check.md`, there also with the exact fractions of
`tests/rational_reference.py`, and on seeded random small shoes where refusals
are common. A refusal must match the Python route word for word. They also
check that the composition index of the flat table gives each admitted multiset
of removed cards its own slot, with none left over.

Without the core the comparisons skip, so the suite passes where no compiler
was available. Where the core was built, set BJ_REQUIRE_COMPILED_CORE=1 and a
missing core fails instead of skipping.
"""
from __future__ import annotations

import os
import random
import re
import tomllib
from dataclasses import replace
from fractions import Fraction
from pathlib import Path

import pytest

import bj
import rational_reference as exact
from bj import compiled_core, dealer, ev
from bj.core import RANKS, STANDARD, Rules, fresh_shoe, remove_cards
from tools import rational_named_shoes as named

ROOT = Path(__file__).resolve().parents[1]
REQUIRED = os.environ.get('BJ_REQUIRE_COMPILED_CORE') == '1'
needs_core = pytest.mark.skipif(
    not compiled_core.available() and not REQUIRED,
    reason='the optional compiled core is not installed',
)

#: The agreement the item asks for. Every value so far has matched exactly.
TOLERANCE = 1e-12
#: Distance from exact fractions on the named small shoes, recursions of at
#: most a dozen cards.
EXACT_BOUND = 1e-15
#: (stand on soft 17, dealer has peeked)
RULES = [(True, True), (True, False), (False, True), (False, False)]
RULE_IDS = ['S17-peeked', 'S17-unpeeked', 'H17-peeked', 'H17-unpeeked']
EXACT_KEYS = (17, 18, 19, 20, 21, 'bust', 'natural')
#: The three derived charts, each with the number of distinct upcard and shoe
#: pairs `bj.ev` asks the dealer about while it derives that chart.
CHART_TABLES = {
    'default': (STANDARD, 161_890),
    'H17': (replace(STANDARD, s17=False), 161_890),
    'no DAS': (replace(STANDARD, das=False), 161_890),
}


def python_route(up, shoe, s17, peek):
    """The reference distribution, or the message it refuses with."""
    try:
        return dealer.dealer_distribution(RANKS[up], shoe, Rules(s17=s17), peek_resolved=peek)
    except ValueError as error:
        return str(error)


def core_route(up, shoe, s17, peek):
    try:
        return compiled_core.dealer_distribution(RANKS[up], shoe, Rules(s17=s17),
                                                 peek_resolved=peek)
    except ValueError as error:
        return str(error)


def player_removals(shoe):
    """The shoe as it stands, then minus each two card player hand it can deal."""
    yield shoe
    for a in range(10):
        for b in range(a, 10):
            try:
                yield remove_cards(shoe, (a, b))
            except ValueError:
                continue


def player_draws(shoe):
    """The shoe as it stands, then minus each one or two cards a player can draw."""
    yield shoe
    for a in range(10):
        if shoe[a]:
            yield remove_cards(shoe, (a,))
    yield from list(player_removals(shoe))[1:]


def compare(up, shoe, s17, peek):
    """The largest gap from the reference, or None when both refuse alike."""
    expected = python_route(up, shoe, s17, peek)
    found = core_route(up, shoe, s17, peek)
    where = f'{RANKS[up]} up, shoe {shoe}, s17={s17}, peek={peek}'
    if isinstance(expected, str):
        assert found == expected, f'{where}: the reference refused with {expected!r}'
        return None
    assert not isinstance(found, str), f'{where}: only the core refused, {found!r}'
    assert len(found) == len(expected) == 7, where
    assert abs(sum(found) - 1.0) <= TOLERANCE, where
    if peek:
        assert found[6] == 0.0, where
    gap = max(abs(a - b) for a, b in zip(found, expected))
    assert gap <= TOLERANCE, f'{where}: {found} against {expected}'
    return gap


@needs_core
@pytest.mark.parametrize(('s17', 'peek'), RULES, ids=RULE_IDS)
def test_every_starting_shoe_matches_the_python_dealer(s17, peek):
    gaps = []
    for up in range(10):
        shoe = remove_cards(fresh_shoe(6), (up,))
        for after_player in player_removals(shoe):
            gaps.append(compare(up, after_player, s17, peek))
    # Ten upcards, each with the shoe alone and its 55 two card hands.
    assert len(gaps) == 560
    assert None not in gaps


def dealer_requests(rules, monkeypatch):
    """Every dealer distribution `bj.ev` asks for while it derives one chart.

    The memo tables are emptied first, because a remembered hand value would
    never reach the dealer again.
    """
    ev.clear_caches()
    dealer.clear_caches()
    asked = set()
    reference = ev._distribution

    def record(up, shoe, s17, peek):
        asked.add((up, shoe, s17, peek))
        return reference(up, shoe, s17, peek)

    with monkeypatch.context() as patch:
        patch.setattr(ev, '_distribution', record)
        ev.derive_table(rules)
    # The Python dealer holds one entry for each request it has answered since
    # the clear, so a request that went around the recorder would show here.
    assert reference.cache_info().currsize == len(asked)
    return asked


@needs_core
@pytest.mark.parametrize('table', list(CHART_TABLES))
def test_every_dealer_shoe_the_chart_asks_for_matches(table, monkeypatch):
    rules, expected_count = CHART_TABLES[table]
    asked = dealer_requests(rules, monkeypatch)
    assert {(s17, peek) for _up, _shoe, s17, peek in asked} == {(rules.s17, True)}
    gaps = [compare(RANKS.index(up), shoe, s17, peek)
            for up, shoe, s17, peek in sorted(asked)]
    assert None not in gaps
    assert len(asked) == expected_count


def _exact_distribution(table, up, shoe, peek):
    try:
        found = table.after_peek(up, shoe) if peek else table.unpeeked(up, shoe)
    except exact.Refused:
        return None
    return [found.get(key, Fraction(0)) for key in EXACT_KEYS]


@needs_core
@pytest.mark.parametrize('name', list(named.SHOES))
def test_named_small_shoes_match_the_reference_and_exact_fractions(name):
    # As in tools/rational_named_shoes.py, the counts are the unseen cards
    # against every upcard, the hole card included. A player who hits or
    # doubles leaves the dealer one or two cards fewer, so those shoes count too.
    counts = named.SHOES[name]
    compared = refused = 0
    for s17, peek in RULES:
        table = exact._Dealer(stand_soft_17=s17)
        for up in range(10):
            for shoe in player_draws(counts):
                gap = compare(up, shoe, s17, peek)
                fractions = _exact_distribution(table, up, shoe, peek)
                if gap is None:
                    assert fractions is None, (name, up, shoe, s17, peek)
                    refused += 1
                    continue
                assert fractions is not None, (name, up, shoe, s17, peek)
                found = compiled_core.dealer_distribution(RANKS[up], shoe, Rules(s17=s17),
                                                          peek_resolved=peek)
                worst = max(abs(Fraction(value) - fraction)
                            for value, fraction in zip(found, fractions))
                assert worst <= EXACT_BOUND, (name, up, shoe, s17, peek, float(worst))
                compared += 1
    assert compared > 0
    # Each shoe and its one and two card draws, against ten upcards and four rules.
    assert compared + refused == 40 * len(list(player_draws(counts)))


@needs_core
def test_random_small_shoes_refuse_and_agree_like_the_reference():
    rng = random.Random(20261129)
    outcomes = {'compared': 0, 'refused': 0}
    for _ in range(600):
        # Up to nine cards, so the dealer often runs out and must refuse.
        counts = [0] * 10
        for rank in rng.choices(range(10), k=rng.randint(0, 9)):
            counts[rank] += 1
        shoe = tuple(counts)
        up = rng.randrange(10)
        s17, peek = rng.choice(RULES)
        gap = compare(up, shoe, s17, peek)
        outcomes['refused' if gap is None else 'compared'] += 1
    # The seed must exercise both paths, or the refusal check proves nothing.
    assert outcomes['compared'] > 100 and outcomes['refused'] > 20, outcomes


def admitted_multisets(up, shoe):
    """Every multiset the index should admit, listed rank by rank.

    The dealer draws only below a hard 17, so the cards drawn after the upcard
    hold at most 16 minus its hard value. This walks those multisets in
    lexicographic order over the counts of A, 2 to 9, T.
    """
    budget = 16 - (up + 1)

    def walk(rank, points):
        if rank == 10:
            yield ()
            return
        value = rank + 1
        for count in range(min(shoe[rank], points // value) + 1):
            for rest in walk(rank + 1, points - count * value):
                yield (count,) + rest

    return list(walk(0, budget))


def _index_shoes():
    rng = random.Random(1129)
    for up in range(10):
        yield up, remove_cards(fresh_shoe(6), (up,))
        yield up, remove_cards(fresh_shoe(1), (up,))
    for counts in named.SHOES.values():
        for up in range(10):
            if counts[up]:
                yield up, remove_cards(counts, (up,))
    for _ in range(20):
        yield rng.randrange(10), tuple(rng.randint(0, 4) for _ in range(10))


@needs_core
def test_the_composition_index_is_a_bijection_in_lexicographic_order():
    for up, shoe in _index_shoes():
        multisets = admitted_multisets(up, shoe)
        size = compiled_core.composition_table_size(RANKS[up], shoe)
        assert size == len(multisets), (up, shoe)
        slots = [compiled_core.composition_index(RANKS[up], shoe, removed)
                 for removed in multisets]
        assert slots == list(range(size)), (up, shoe)


@needs_core
def test_the_flat_table_sizes_for_the_six_deck_shoe():
    sizes = [compiled_core.composition_table_size(rank, remove_cards(fresh_shoe(6), (rank,)))
             for rank in RANKS]
    assert sizes == [658, 494, 366, 269, 194, 139, 97, 67, 45, 30]


@needs_core
def test_the_index_refuses_cards_the_dealer_could_not_have_drawn():
    shoe = remove_cards(fresh_shoe(6), ('T',))
    # Ten up allows six hard points of drawn cards. Seven is one too many.
    with pytest.raises(ValueError, match='does not admit'):
        compiled_core.composition_index('T', shoe, (0, 0, 0, 0, 0, 0, 1, 0, 0, 0))
    with pytest.raises(ValueError, match='does not admit'):
        compiled_core.composition_index('T', (1, 0, 0, 0, 0, 0, 0, 0, 0, 0),
                                        (2, 0, 0, 0, 0, 0, 0, 0, 0, 0))
    with pytest.raises(ValueError, match='does not admit'):
        compiled_core.composition_index('T', shoe, (2 ** 63,) + (0,) * 9)
    with pytest.raises(ValueError, match='removed must contain'):
        compiled_core.composition_index('T', shoe, (-1,) + (0,) * 9)


@needs_core
def test_the_wrapper_validates_like_the_python_route():
    shoe = fresh_shoe(6)
    for bad_up, bad_shoe in (('X', shoe), ('5', shoe[:9]), ('5', (True,) + shoe[1:]),
                             ('5', (-1,) + shoe[1:]), ('5', (1.0,) + shoe[1:])):
        with pytest.raises(ValueError) as reference:
            dealer.dealer_distribution(bad_up, bad_shoe)
        with pytest.raises(ValueError) as core:
            compiled_core.dealer_distribution(bad_up, bad_shoe)
        assert str(core.value) == str(reference.value)
    # Spellings the Python route accepts reach the same answer.
    assert (compiled_core.dealer_distribution('K', remove_cards(shoe, ('T',)))
            == dealer.dealer_distribution(10, remove_cards(shoe, ('T',))))


@needs_core
def test_the_core_refuses_a_shoe_too_large_for_exact_counts():
    huge = (compiled_core.MAX_CARDS + 1,) + (0,) * 9
    with pytest.raises(ValueError, match='at most 2147483647 cards'):
        compiled_core.dealer_distribution('5', huge)


def test_without_the_core_the_wrapper_says_so(monkeypatch):
    monkeypatch.setattr(compiled_core, '_native', None)
    assert not compiled_core.available()
    with pytest.raises(compiled_core.CompiledCoreUnavailable, match='not installed'):
        compiled_core.dealer_distribution('5', fresh_shoe(6))
    assert issubclass(compiled_core.CompiledCoreUnavailable, ImportError)


@pytest.mark.skipif(not REQUIRED, reason='BJ_REQUIRE_COMPILED_CORE is not set')
def test_the_core_is_installed_where_it_is_required():
    assert compiled_core.available()


def test_the_package_never_calls_the_core():
    """The Python route stays the default, because only the wrapper imports the core."""
    imports_core = re.compile(r'^\s*(from|import)\s[^\n]*compiled_core', re.MULTILINE)
    for path in sorted((ROOT / 'bj').glob('*.py')):
        if path.name == 'compiled_core.py':
            continue
        assert not imports_core.search(path.read_text(encoding='utf-8')), path.name


def test_the_core_version_follows_the_package():
    project = tomllib.loads((ROOT / 'compiled_core/pyproject.toml').read_text(encoding='utf-8'))
    assert project['project']['version'] == bj.__version__
