"""Write and check the Python reference values the native timing harness reads.

`bj_latency`, the timing harness in `compiled_core/latency`, links the compiled
core with no Python in the process, so it cannot ask `bj` what a request should
return. This script asks `bj` instead and writes every answer into
`compiled_core/latency/reference.txt`. The harness compares each value it gets
from the core with that file and fails the run on any difference above `1e-12`,
so a fast wrong answer cannot pass.

The file holds two groups of requests. The six named requests are the ones
`tools/compiled_benchmark.py` times, from a fresh six deck shoe less the cards
named, under the default rules, after the peek. The 64 occupancy keys are dealer
problems from a seeded random draw, each a six deck shoe less its upcard and up
to twelve more cards, all distinct, so the harness can fill the core's dealer
cache to 1, 16 or 64 problems and time a lookup among them.

Every line is one request:

    group name kind up s17 total soft count_A count_2 ... count_T value ...

`up` is a rank index in the order A, 2 to 9, T. A dealer request has seven
values in the order of `bj.dealer.OUTCOMES` and a hand request three, stand,
hit and double. Values are written as hexadecimal floats, so the file holds
each double exactly. Lines that start with `#` are comments.

    python tools/latency_reference.py --write
    python tools/latency_reference.py --check

The check recomputes every value from `bj` and compares the file with what it
would write now, byte for byte. It needs neither the core nor a compiler.
"""
from __future__ import annotations

import argparse
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from bj import dealer, ev  # noqa: E402
from bj.core import (  # noqa: E402
    RANK_INDEX, RANKS, STANDARD, fresh_shoe, hand_total, remove_card, remove_cards)

REFERENCE = ROOT / 'compiled_core/latency/reference.txt'
DECKS = 6
#: The named requests of tools/compiled_benchmark.py, with names the harness can read.
NAMED = (
    ('dealer_ace_up', 'A', None),
    ('dealer_six_up', '6', None),
    ('dealer_ten_up', 'T', None),
    ('hard_5_against_2', '2', ('2', '3')),
    ('hard_16_against_ten', 'T', ('T', '6')),
    ('soft_18_against_9', '9', ('A', '7')),
)
OCCUPANCY_KEYS = 64
OCCUPANCY_SEED = 20261217
#: The most cards an occupancy key takes out of the shoe besides its upcard.
OCCUPANCY_MAX_REMOVED = 12

HEADER = """\
# Python reference values for bj_latency. Do not edit: run
#     python tools/latency_reference.py --write
# and check with --check. One request per line:
#     group name kind up s17 total soft count_A count_2 ... count_T value ...
# up is a rank index in the order A, 2 to 9, T. A dealer request has seven values,
# 17, 18, 19, 20, 21, bust and natural, after the peek. A hand request has three,
# stand, hit and double. Values are hexadecimal floats.
"""


def named_requests() -> list[tuple]:
    """(group, name, kind, up, s17, total, soft, shoe, values) for the six named requests."""
    s17 = STANDARD.s17
    rows = []
    for name, up, cards in NAMED:
        shoe = remove_cards(fresh_shoe(DECKS), (up,) + (cards or ()))
        if cards is None:
            values = dealer.dealer_distribution(up, shoe, STANDARD, peek_resolved=True)
            rows.append(('named', name, 'dealer', RANK_INDEX[up], s17, 0, False, shoe, values))
            continue
        total, soft = hand_total(cards)
        values = (ev._stand_ev(total, up, shoe, s17), ev._hit_ev(total, soft, up, shoe, s17),
                  ev._double_ev(total, soft, up, shoe, s17))
        rows.append(('named', name, 'hand', RANK_INDEX[up], s17, total, soft, shoe, values))
    return rows


def occupancy_keys() -> list[tuple]:
    """The seeded dealer problems that fill the core's cache, all distinct."""
    draw = random.Random(OCCUPANCY_SEED)
    seen = set()
    rows = []
    while len(rows) < OCCUPANCY_KEYS:
        up = draw.randrange(10)
        shoe = remove_card(fresh_shoe(DECKS), up)
        for _ in range(draw.randint(0, OCCUPANCY_MAX_REMOVED)):
            # One card drawn from what is left, each card equally likely.
            card = draw.randrange(sum(shoe))
            rank = 0
            while card >= shoe[rank]:
                card -= shoe[rank]
                rank += 1
            shoe = remove_card(shoe, rank)
        if (up, shoe) in seen:
            continue
        seen.add((up, shoe))
        values = dealer.dealer_distribution(RANKS[up], shoe, STANDARD, peek_resolved=True)
        rows.append(('occupancy', f'key_{len(rows)}', 'dealer', up, STANDARD.s17, 0, False, shoe,
                     values))
    return rows


def render() -> str:
    lines = [HEADER]
    rows = named_requests() + occupancy_keys()
    for group, name, kind, up, s17, total, soft, shoe, values in rows:
        fields = [group, name, kind, str(up), str(int(s17)), str(total), str(int(soft)),
                  *(str(count) for count in shoe), *(float(value).hex() for value in values)]
        lines.append(' '.join(fields) + '\n')
    return ''.join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n', 1)[0])
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--write', action='store_true', help='write the reference file')
    group.add_argument('--check', action='store_true', help='compare the file with bj now')
    parser.add_argument('--reference', type=Path, default=REFERENCE)
    args = parser.parse_args(argv)
    text = render()
    if args.write:
        args.reference.write_text(text, encoding='utf-8', newline='\n')
        print(f'wrote {args.reference}')
        return 0
    found = args.reference.read_text(encoding='utf-8') if args.reference.exists() else ''
    if found != text:
        print(f'{args.reference} differs from what bj gives now, run --write', file=sys.stderr)
        return 1
    print(f'{args.reference.name}: {text.count(chr(10)) - HEADER.count(chr(10))} requests '
          'match bj')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
