"""What the compiled core keeps between calls, and that keeping changes no value.

`bj.compiled_core` keeps the dealer problem or the hand it made for a request,
tables and all, in one of two caches of `KEPT_ENTRIES` objects each. These
tests check that a repeated request is answered by the kept object with the
value a new object gives, bit for bit, and within `1e-12` of the Python route.
They check that no key answers for another request, that a refusal leaves a
kept object answering as a new one would, that a full cache drops the object
used least recently, and that the tables never pass the slot ceilings that
`docs/compiled-core.md` states. A long seeded run mixes all of it, with
evictions and refusals, and compares every answer with the Python route.

Without the core these tests skip, and BJ_REQUIRE_COMPILED_CORE=1 turns a
missing core into a failure.
"""
from __future__ import annotations

import json
import os
import random
import re
from functools import lru_cache
from pathlib import Path

import pytest

from bj import compiled_core, dealer, ev
from bj.core import DOUBLE, HIT, RANKS, STAND, STANDARD, Rules, fresh_shoe, remove_cards
from test_compiled_actions import assert_same, chart_hands, core_values, python_values
from tools import compiled_benchmark as bench

REQUIRED = os.environ.get('BJ_REQUIRE_COMPILED_CORE') == '1'
pytestmark = pytest.mark.skipif(
    not compiled_core.available() and not REQUIRED,
    reason='the optional compiled core is not installed',
)

ROOT = Path(__file__).resolve().parents[1]
TOLERANCE = 1e-12
H17 = Rules(s17=False)


@pytest.fixture(autouse=True)
def empty_caches():
    compiled_core.clear_kept()
    yield
    compiled_core.clear_kept()


def counters(kind):
    info = compiled_core.kept_info()[kind]
    return info.hits, info.misses, info.entries


def python_dealer(up, shoe, rules, peek):
    try:
        return dealer.dealer_distribution(up, shoe, rules, peek_resolved=peek)
    except ValueError as error:
        return str(error)


def core_dealer(up, shoe, rules, peek):
    try:
        return compiled_core.dealer_distribution(up, shoe, rules, peek_resolved=peek)
    except ValueError as error:
        return str(error)


def assert_close(found, expected, where):
    if isinstance(found, str) or isinstance(expected, str):
        assert found == expected, where
        return
    assert len(found) == len(expected), where
    for a, b in zip(found, expected):
        assert abs(a - b) <= TOLERANCE, f'{where}: {found} against {expected}'


@lru_cache(maxsize=None)
def ceiling(budget: int) -> int:
    """How many multisets of cards worth 1 to 10 hard points fit in the budget.

    This counts without the core, so it checks the core's table sizes from the
    outside. With every rank deep enough, a table has exactly this many slots.
    """
    def ways(rank: int, left: int) -> int:
        if rank == 10:
            return 1
        value = rank + 1
        return sum(ways(rank + 1, left - c * value) for c in range(left // value + 1))
    return ways(0, budget) if budget >= 0 else 0


def test_the_ceilings_the_page_states():
    # A dealer draws only to a hard 16, so his drawn cards are worth at most
    # 16 less the upcard. An ace up leaves the most room.
    assert max(ceiling(16 - (up + 1)) for up in range(10)) == ceiling(15) == 658
    # A hand starting at a hard 2, which a soft 12 is, stands up to a hard 21
    # and hits up to a hard 20.
    assert (ceiling(21 - 2), ceiling(20 - 2)) == (1900, 1477)
    assert compiled_core.KEPT_ENTRIES == compiled_core._native.KEPT_ENTRIES == 64


def test_a_repeated_dealer_request_is_answered_by_the_kept_problem():
    shoe = remove_cards(fresh_shoe(6), ('A',))
    first = compiled_core.dealer_distribution('A', shoe)
    assert counters('dealer') == (0, 1, 1)
    assert compiled_core.dealer_distribution('A', shoe) == first
    before = compiled_core.dealer_distribution('A', shoe, peek_resolved=False)
    # Both peeks share one problem and one table.
    assert counters('dealer') == (2, 1, 1)

    compiled_core.clear_kept()
    assert counters('dealer') == (0, 0, 0)
    assert compiled_core.dealer_distribution('A', shoe, peek_resolved=False) == before
    assert compiled_core.dealer_distribution('A', shoe) == first
    assert_close(first, dealer.dealer_distribution('A', shoe, STANDARD), 'after the peek')
    assert_close(before, dealer.dealer_distribution('A', shoe, STANDARD, peek_resolved=False),
                 'before the peek')


def test_no_key_answers_for_another_request():
    base = fresh_shoe(6)
    requests = [
        ('6', remove_cards(base, ('6',)), STANDARD),
        ('6', remove_cards(base, ('6',)), H17),
        ('6', remove_cards(base, ('6', '5')), STANDARD),
        ('5', remove_cards(base, ('6',)), STANDARD),
        ('A', remove_cards(base, ('A',)), STANDARD),
        ('A', remove_cards(base, ('A',)), H17),
    ]
    found = [compiled_core.dealer_distribution(up, shoe, rules) for up, shoe, rules in requests]
    assert counters('dealer') == (0, len(requests), len(requests))
    again = [compiled_core.dealer_distribution(up, shoe, rules)
             for up, shoe, rules in reversed(requests)]
    assert counters('dealer') == (len(requests), len(requests), len(requests))
    assert again[::-1] == found
    for (up, shoe, rules), values in zip(requests, found):
        assert_close(values, dealer.dealer_distribution(up, shoe, rules), (up, rules))
    assert len(set(found)) == len(found)


def test_stand_hit_and_double_share_one_kept_hand():
    shoe = remove_cards(fresh_shoe(6), ('T', '6', 'T'))
    stand = compiled_core.stand_ev(16, 'T', shoe)
    hit = compiled_core.hit_ev(16, False, 'T', shoe)
    double = compiled_core.double_ev(16, False, 'T', shoe)
    assert counters('hand') == (2, 1, 1)
    assert compiled_core.action_values(16, False, 'T', shoe) == {
        STAND: stand, HIT: hit, DOUBLE: double}
    assert counters('hand') == (3, 1, 1)
    # The dealer problems behind the stand values are not kept.
    assert counters('dealer') == (0, 0, 0)

    # A soft 16 on the same shoe is another hand.
    compiled_core.hit_ev(16, True, 'T', shoe)
    assert counters('hand') == (3, 2, 2)

    fresh = compiled_core._player(16, False, 'T', shoe, STANDARD)
    assert (fresh.stand(), fresh.hit(), fresh.double_down()) == (stand, hit, double)
    assert_same(python_values(16, False, 'T', shoe, True),
                {STAND: stand, HIT: hit, DOUBLE: double}, 'T,6 v T')


def test_no_hand_key_answers_for_another_hand():
    """Hands that differ in one argument only, each kept apart and each right."""
    # Against a 6 the dealer can reach a soft 17, so the soft 17 rule matters.
    shoe = remove_cards(fresh_shoe(6), ('T', '6', '6'))
    requests = [
        (16, False, '6', STANDARD),
        (16, False, '6', H17),
        (15, False, '6', STANDARD),
        (16, True, '6', STANDARD),
        (16, False, '5', STANDARD),
        (16, False, '6', STANDARD, remove_cards(shoe, ('2',))),
    ]
    found = []
    for total, soft, up, rules, *other in requests:
        hand_shoe = other[0] if other else shoe
        found.append(compiled_core.action_values(total, soft, up, hand_shoe, rules))
    assert counters('hand') == (0, len(requests), len(requests))
    for (total, soft, up, rules, *other), values in zip(requests, found):
        hand_shoe = other[0] if other else shoe
        assert compiled_core.action_values(total, soft, up, hand_shoe, rules) == values
        assert_same(python_values(total, soft, up, hand_shoe, rules.s17), values,
                    (total, soft, up, rules.s17))
    assert counters('hand') == (len(requests), len(requests), len(requests))
    # The H17 hand differs from the S17 one, so a key without the rule would show.
    assert found[0] != found[1]
    assert len({tuple(values.values()) for values in found}) == len(found)


def test_a_full_cache_drops_the_request_used_least_recently():
    capacity = compiled_core.KEPT_ENTRIES
    shoes = [remove_cards(fresh_shoe(6), ('5',) + ('T',) * k) for k in range(capacity + 1)]
    for shoe in shoes[:capacity]:
        compiled_core.dealer_distribution('5', shoe)
    assert counters('dealer') == (0, capacity, capacity)
    compiled_core.dealer_distribution('5', shoes[0])
    compiled_core.dealer_distribution('5', shoes[capacity])
    # shoes[1] was used least recently, so it went.
    assert counters('dealer') == (1, capacity + 1, capacity)
    compiled_core.dealer_distribution('5', shoes[0])
    assert counters('dealer') == (2, capacity + 1, capacity)
    compiled_core.dealer_distribution('5', shoes[1])
    assert counters('dealer') == (2, capacity + 2, capacity)


def test_a_refusal_leaves_a_kept_problem_answering_as_a_new_one():
    """A dealer refused deep in his draws must put every card back."""
    rng = random.Random(1201)
    checked = 0
    for _ in range(600):
        counts = [0] * 10
        for rank in rng.choices(range(10), k=rng.randint(2, 7)):
            counts[rank] += 1
        shoe, up, rules = tuple(counts), RANKS[rng.randrange(10)], rng.choice((STANDARD, H17))
        first_peek = rng.random() < 0.5
        refused = core_dealer(up, shoe, rules, first_peek)
        # Both peeks walk the same states, so a problem refused once stays
        # refused. A card left out of the shoe would change the message.
        if not isinstance(refused, str) or 'dealer must draw' not in refused:
            compiled_core.clear_kept()
            continue
        # The kept problem has been refused once. Ask it both ways now.
        kept = [core_dealer(up, shoe, rules, peek) for peek in (not first_peek, first_peek)]
        compiled_core.clear_kept()
        new = [core_dealer(up, shoe, rules, peek) for peek in (not first_peek, first_peek)]
        compiled_core.clear_kept()
        assert kept == new, (shoe, up, rules.s17, first_peek)
        for peek, value in zip((not first_peek, first_peek), kept):
            assert_close(value, python_dealer(up, shoe, rules, peek), (shoe, up, peek))
        checked += 1
    assert checked > 40, checked


def test_a_refusal_leaves_a_kept_hand_answering_as_a_new_one():
    rng = random.Random(1202)
    hands = list(chart_hands())
    checked = 0
    for _ in range(400):
        counts = [0] * 10
        for rank in rng.choices(range(10), k=rng.randint(3, 9)):
            counts[rank] += 1
        shoe, up = tuple(counts), RANKS[rng.randrange(10)]
        _a, _b, total, soft = rng.choice(hands)
        try:
            compiled_core.hit_ev(total, soft, up, shoe)
        except ValueError:
            pass
        else:
            compiled_core.clear_kept()
            continue
        kept = core_values(total, soft, up, shoe, True)
        compiled_core.clear_kept()
        new = core_values(total, soft, up, shoe, True)
        compiled_core.clear_kept()
        assert kept == new, (shoe, up, total, soft)
        assert_same(python_values(total, soft, up, shoe, True), kept, (shoe, up, total, soft))
        checked += 1
    assert checked > 20, checked


#: The least one kept object of the largest kind can hold, from its slots alone.
#: A dealer slot is six 8 byte probabilities and a 1 byte flag, and its index
#: has 11 rows of 16 counts of 8 bytes. A hand slot is one 8 byte value and a
#: flag, and its two indexes have 11 rows of 20 and of 19 counts.
LEAST_DEALER_BYTES = ceiling(15) * (6 * 8 + 1) + 11 * 16 * 8
LEAST_HAND_BYTES = (ceiling(19) + ceiling(18)) * (8 + 1) + 11 * (20 + 19) * 8


def fill_with_the_largest():
    """Fill both caches with the largest objects and return what they report."""
    capacity = compiled_core.KEPT_ENTRIES
    base = fresh_shoe(6)
    for k in range(capacity):
        shoe = remove_cards(base, ('A',) + ('T',) * k)
        assert compiled_core.composition_table_size('A', shoe) == ceiling(15)
        compiled_core.dealer_distribution('A', shoe)
    for k in range(capacity):
        shoe = remove_cards(base, ('A', 'A', '5') + ('T',) * k)
        hand = compiled_core._player(12, True, '5', shoe, STANDARD)
        assert (hand.stand_table_size, hand.hit_table_size) == (ceiling(19), ceiling(18))
        compiled_core.double_ev(12, True, '5', shoe)
    return compiled_core.kept_info()


def test_the_byte_count_includes_every_table():
    """The count must not leave a table out, or the stated bound would be low."""
    empty = compiled_core.kept_info()
    base = fresh_shoe(6)
    compiled_core.dealer_distribution('A', remove_cards(base, ('A',)))
    compiled_core.double_ev(12, True, '5', remove_cards(base, ('A', 'A', '5')))
    one = compiled_core.kept_info()
    assert one['dealer'].bytes - empty['dealer'].bytes >= LEAST_DEALER_BYTES
    assert one['hand'].bytes - empty['hand'].bytes >= LEAST_HAND_BYTES
    compiled_core.clear_kept()
    full = fill_with_the_largest()
    capacity = compiled_core.KEPT_ENTRIES
    assert full['dealer'].bytes - empty['dealer'].bytes >= capacity * LEAST_DEALER_BYTES
    assert full['hand'].bytes - empty['hand'].bytes >= capacity * LEAST_HAND_BYTES


def test_the_page_gives_the_byte_count_of_the_timed_build():
    """Only a build like the one the saved run names can check the page's number."""
    saved = json.loads(bench.RESULTS.read_text(encoding='utf-8'))
    if compiled_core._native.COMPILER != saved['software']['compiler']:
        pytest.skip('the page gives the count of the build the saved run names')
    full = fill_with_the_largest()
    total = full['dealer'].bytes + full['hand'].bytes
    page = re.sub(r'\s+', ' ', (ROOT / 'docs/compiled-core.md').read_text(encoding='utf-8'))
    assert f'both caches full of the largest objects counted {total:,} bytes' in page


def test_the_tables_stay_under_their_ceilings_and_the_bytes_with_them():
    capacity = compiled_core.KEPT_ENTRIES
    base = fresh_shoe(6)
    full = fill_with_the_largest()
    assert full['dealer'].entries == full['hand'].entries == capacity

    # Other requests take their place, and nothing holds more than the largest.
    rng = random.Random(1203)
    hands = list(chart_hands())
    for _ in range(3 * capacity):
        up = RANKS[rng.randrange(10)]
        drawn = tuple(RANKS[rng.randrange(10)] for _ in range(rng.randint(1, 30)))
        shoe = remove_cards(base, drawn)
        assert compiled_core.composition_table_size(up, shoe) <= ceiling(15 - RANKS.index(up))
        compiled_core.dealer_distribution(up, shoe, rng.choice((STANDARD, H17)))
        _a, _b, total, soft = rng.choice(hands)
        hand = compiled_core._player(total, soft, up, shoe, STANDARD)
        hard = total - 10 if soft else total
        assert hand.stand_table_size <= ceiling(21 - hard)
        assert hand.hit_table_size <= ceiling(20 - hard)
        compiled_core.double_ev(total, soft, up, shoe)
        now = compiled_core.kept_info()
        for kind in ('dealer', 'hand'):
            assert now[kind].entries == capacity
            assert now[kind].bytes <= full[kind].bytes, kind


def test_mixed_requests_with_evictions_match_the_python_route():
    """Seeded requests over more keys than a cache holds, refusals included."""
    rng = random.Random(1204)
    hands = list(chart_hands())
    # 40 shoes, four upcards and two rules make 320 dealer keys, five times
    # what a cache holds, so a request is often kept and often made again.
    pool = []
    for _ in range(40):
        counts = [0] * 10
        for rank in rng.choices(range(10), k=rng.randint(3, 24)):
            counts[rank] += 1
        pool.append(tuple(counts))
    ups = ('A', '5', '9', 'T')
    outcomes = {'compared': 0, 'refused': 0}
    for _ in range(4000):
        shoe, up = rng.choice(pool), rng.choice(ups)
        rules = rng.choice((STANDARD, H17))
        if rng.random() < 0.5:
            peek = rng.random() < 0.8
            found = core_dealer(up, shoe, rules, peek)
            assert_close(found, python_dealer(up, shoe, rules, peek), (shoe, up, peek))
            outcomes['refused' if isinstance(found, str) else 'compared'] += 1
            continue
        _a, _b, total, soft = rng.choice(hands)
        found = core_values(total, soft, up, shoe, rules.s17)
        assert_same(python_values(total, soft, up, shoe, rules.s17), found, (shoe, up, total))
        for value in found.values():
            outcomes['refused' if isinstance(value, str) else 'compared'] += 1
    info = compiled_core.kept_info()
    for kind in ('dealer', 'hand'):
        # More keys than a cache holds, so objects were dropped and made again.
        assert info[kind].misses > 2 * compiled_core.KEPT_ENTRIES, kind
        assert info[kind].hits > 300, kind
    # The seed must reach both paths, or the refusal check proves nothing.
    assert outcomes['compared'] > 5000 and outcomes['refused'] > 300, outcomes


def test_the_chart_values_are_the_same_kept_or_new():
    """Every stand, hit and double of the default chart, from kept and from new hands."""
    base = fresh_shoe(6)
    for up in ('2', 'T', 'A'):
        for a, b, total, soft in chart_hands():
            shoe = remove_cards(base, (RANKS[a], RANKS[b], up))
            kept = compiled_core.action_values(total, soft, up, shoe)
            assert compiled_core.action_values(total, soft, up, shoe) == kept
            new = compiled_core._player(total, soft, up, shoe, STANDARD)
            assert kept == {STAND: new.stand(), HIT: new.hit(), DOUBLE: new.double_down()}
            assert abs(kept[STAND] - ev._stand_ev(total, up, shoe, True)) <= TOLERANCE


def test_without_the_core_the_cache_calls_say_so(monkeypatch):
    monkeypatch.setattr(compiled_core, '_native', None)
    for call in (compiled_core.kept_info, compiled_core.clear_kept,
                 lambda: compiled_core.hit_ev(16, False, 'T', fresh_shoe(6))):
        with pytest.raises(compiled_core.CompiledCoreUnavailable, match='not installed'):
            call()
