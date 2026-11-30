"""The compiled stand, hit and double against `bj.ev`, value by value.

`bj.compiled_core` restates `_stand_ev`, `_hit_ev` and `_double_ev` in C++.
These tests compare every stand, hit and double value the derived chart uses,
for the default table, the H17 table and the no DAS table, with `bj.ev`, which
stays the reference and the default. They compare the chart the core derives
with `bj.ev.derive_table` cell by cell, with split values from Python in both,
because no split route is in the core. They compare every two card hand on the
named small shoes of `docs/rational-cross-check.md` with `bj.ev` and with the
exact fractions of `tests/rational_reference.py`, and seeded small shoes where
refusals are common. A refusal must match the Python route word for word. The
45 published cells must still hold to 0.0001 through the core.

Without the core these tests skip, like `tests/test_compiled_core.py`, and
BJ_REQUIRE_COMPILED_CORE=1 turns a missing core into a failure.
"""
from __future__ import annotations

import os
import random
from dataclasses import replace
from fractions import Fraction

import pytest

import rational_reference as exact
from bj import compiled_core, ev
from bj.core import (DOUBLE, HIT, RANKS, STAND, STANDARD, Rules, fresh_shoe, hand_total,
                     remove_cards)
from test_ev import PUBLISHED, TOL_TIGHT
from tools import rational_named_shoes as named

REQUIRED = os.environ.get('BJ_REQUIRE_COMPILED_CORE') == '1'
pytestmark = pytest.mark.skipif(
    not compiled_core.available() and not REQUIRED,
    reason='the optional compiled core is not installed',
)

#: The agreement the item asks for. Every value so far has matched exactly.
TOLERANCE = 1e-12
TABLES = {
    'default': STANDARD,
    'H17': replace(STANDARD, s17=False),
    'no DAS': replace(STANDARD, das=False),
}


def python_values(total, soft, up, shoe, s17):
    """Stand, hit and double from `bj.ev`, each a value or its refusal message."""
    out = {}
    for action, call in ((STAND, lambda: ev._stand_ev(total, up, shoe, s17)),
                         (HIT, lambda: ev._hit_ev(total, soft, up, shoe, s17)),
                         (DOUBLE, lambda: ev._double_ev(total, soft, up, shoe, s17))):
        try:
            out[action] = call()
        except ValueError as error:
            out[action] = str(error)
    return out


def core_values(total, soft, up, shoe, s17):
    """The same three from the core, each through its own entry point."""
    rules = Rules(s17=s17)
    out = {}
    for action, call in ((STAND, lambda: compiled_core.stand_ev(total, up, shoe, rules)),
                         (HIT, lambda: compiled_core.hit_ev(total, soft, up, shoe, rules)),
                         (DOUBLE, lambda: compiled_core.double_ev(total, soft, up, shoe, rules))):
        try:
            out[action] = call()
        except ValueError as error:
            out[action] = str(error)
    return out


def assert_same(expected, found, where):
    """Equal refusals, or values within the tolerance. Returns the largest gap."""
    gap = 0.0
    for action in (STAND, HIT, DOUBLE):
        a, b = expected[action], found[action]
        if isinstance(a, str) or isinstance(b, str):
            assert a == b, f'{where} {action}: {b!r} against the reference {a!r}'
            continue
        gap = max(gap, abs(a - b))
        assert abs(a - b) <= TOLERANCE, f'{where} {action}: {b!r} against {a!r}'
    return gap


def chart_hands():
    """Every two card hand that is not a natural, as rank index pairs."""
    for a in range(10):
        for b in range(a, 10):
            total, soft = ev._two_card_state(a, b)
            if total < 21:
                yield a, b, total, soft


@pytest.mark.parametrize('table', list(TABLES))
def test_every_chart_value_matches_bj_ev(table):
    rules = TABLES[table]
    compared = 0
    for up in range(10):
        for a, b, total, soft in chart_hands():
            shoe = remove_cards(fresh_shoe(rules.decks), (a, b, up))
            expected = python_values(total, soft, RANKS[up], shoe, rules.s17)
            shared = compiled_core.action_values(total, soft, RANKS[up], shoe, rules)
            assert_same(expected, shared, f'{RANKS[a]},{RANKS[b]} v {RANKS[up]}')
            compared += 3
    # Ten upcards, 54 hands each (55 two card hands less A,T), three actions.
    assert compared == 1620


def test_each_entry_point_gives_the_shared_table_value():
    shoe = remove_cards(fresh_shoe(6), ('T', '6', 'T'))
    shared = compiled_core.action_values(16, False, 'T', shoe)
    alone = core_values(16, False, 'T', shoe, True)
    assert alone == shared


@pytest.mark.parametrize('table', list(TABLES))
def test_the_core_derives_the_same_chart(table, derived):
    rules = TABLES[table]
    reference = derived if table == 'default' else ev.derive_table(rules)
    chart = compiled_core.derive_table(rules)
    assert set(chart) == set(reference)
    differing = [(part, key, chart[part][key], reference[part][key])
                 for part in reference for key in reference[part]
                 if chart[part].get(key) != reference[part][key]]
    assert not differing
    assert all(set(chart[part]) == set(reference[part]) for part in reference)
    assert sum(len(cells) for cells in chart.values()) == 350


@pytest.mark.parametrize('row', PUBLISHED, ids=[r[0] for r in PUBLISHED])
def test_the_published_cells_hold_through_the_core(row):
    label, cards, up, p_stand, p_hit, p_double, _p_split, _best = row
    shoe = ev.initial_shoe_for(cards, up)
    total, soft = hand_total(cards)
    values = compiled_core.action_values(total, soft, up, shoe)
    for action, published in ((STAND, p_stand), (HIT, p_hit), (DOUBLE, p_double)):
        assert values[action] == pytest.approx(published, abs=TOL_TIGHT), (label, action)


def _exact_or_refusal(call):
    try:
        return call()
    except exact.Refused:
        return None


@pytest.mark.parametrize('name', list(named.SHOES))
def test_named_small_shoes_match_bj_ev_and_exact_fractions(name):
    # As in tools/rational_named_shoes.py, the counts are the unseen cards
    # against every upcard, the hole card included, for every hand below 21.
    counts = named.SHOES[name]
    compared = refused = 0
    for s17 in (True, False):
        for up in range(10):
            fractions = exact.PostPeekHand(up, s17)
            for cards in named.hands():
                total, soft = exact._hand(cards)
                expected = python_values(total, soft, RANKS[up], counts, s17)
                found = core_values(total, soft, RANKS[up], counts, s17)
                where = f'{name} {named.hand_name(cards)} v {RANKS[up]} s17={s17}'
                assert_same(expected, found, where)
                for action, call in (
                        (STAND, lambda: fractions.stand(total, counts)),
                        (HIT, lambda: fractions.hit(total, soft, counts)),
                        (DOUBLE, lambda: fractions.double(total, soft, counts))):
                    value = _exact_or_refusal(call)
                    if isinstance(found[action], str):
                        assert value is None, (where, action, found[action])
                        refused += 1
                        continue
                    assert value is not None, (where, action)
                    assert abs(Fraction(found[action]) - value) <= named.BOUND, (where, action)
                    compared += 1
    assert compared > 0
    assert compared + refused == 2 * 10 * len(named.hands()) * 3


def test_random_small_shoes_refuse_and_agree_like_bj_ev():
    rng = random.Random(1129)
    outcomes = {'compared': 0, 'refused': 0}
    for _ in range(400):
        counts = [0] * 10
        for rank in rng.choices(range(10), k=rng.randint(0, 10)):
            counts[rank] += 1
        shoe = tuple(counts)
        up = RANKS[rng.randrange(10)]
        a, b, total, soft = rng.choice(list(chart_hands()))
        s17 = rng.random() < 0.5
        expected = python_values(total, soft, up, shoe, s17)
        found = core_values(total, soft, up, shoe, s17)
        assert_same(expected, found, f'{RANKS[a]},{RANKS[b]} v {up} shoe {shoe}')
        for value in found.values():
            outcomes['refused' if isinstance(value, str) else 'compared'] += 1
    # The seed must reach both paths, or the refusal check proves nothing.
    assert outcomes['compared'] > 300 and outcomes['refused'] > 100, outcomes


def test_a_refusal_leaves_the_hand_object_as_it_was():
    """A refusal deep in the hit recursion must put every drawn card back."""
    rng = random.Random(29)
    checked = 0
    for _ in range(400):
        counts = [0] * 10
        for rank in rng.choices(range(10), k=rng.randint(3, 9)):
            counts[rank] += 1
        shoe, up = tuple(counts), RANKS[rng.randrange(10)]
        _a, _b, total, soft = rng.choice(list(chart_hands()))
        values = compiled_core._player(total, soft, up, shoe, STANDARD)
        try:
            values.hit()
        except ValueError:
            pass
        else:
            continue
        for method in ('stand', 'double_down'):
            fresh = compiled_core._player(total, soft, up, shoe, STANDARD)
            try:
                expected = getattr(fresh, method)()
            except ValueError as error:
                expected = str(error)
            try:
                after = getattr(values, method)()
            except ValueError as error:
                after = str(error)
            assert after == expected, (shoe, up, total, soft, method)
        checked += 1
    assert checked > 20


@pytest.mark.parametrize(('total', 'soft'), [(21, False), (21, True), (20, False), (2, False)])
def test_starting_totals_at_the_edges_match_bj_ev(total, soft):
    """Hard 21 leaves the hit table empty, since its budget is negative."""
    for up in range(10):
        shoe = remove_cards(fresh_shoe(6), (up,))
        for s17 in (True, False):
            assert_same(python_values(total, soft, RANKS[up], shoe, s17),
                        core_values(total, soft, RANKS[up], shoe, s17),
                        f'{total} soft={soft} v {RANKS[up]}')
    values = compiled_core._player(total, soft, '5', fresh_shoe(6), STANDARD)
    hard = total - 10 if soft else total
    # Only a hand above a hard 20 has no later hand that may still hit.
    assert (values.hit_table_size == 0) == (hard > 20)
    assert values.stand_table_size > 0


def test_the_core_refuses_a_total_outside_its_domain():
    shoe = fresh_shoe(6)
    for total, soft in ((1, False), (22, False), (11, True), (22, True)):
        with pytest.raises(ValueError, match='total must be 2 to 21'):
            compiled_core.hit_ev(total, soft, '5', shoe)
    assert compiled_core.stand_ev(22, '5', shoe) == ev._stand_ev(22, '5', shoe, True) == -1.0
