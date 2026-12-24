"""The four runs around the first lookup that holds every rank, and the page that reports them.

`tools/compiled_benchmark.py` saved both checks plans once before
`bj.core.normalize` found `2` to `9` at its first lookup and once after. These
tests run the check mode on all four files, check that they come from one
desktop and one build at two revisions, and check every table and number in the
section of `docs/compiled-core.md` that reports them, with the two readings of
the result that were fixed before the runs. They need neither pyperf nor the
core.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from tools import compiled_benchmark as bench

ROOT = Path(__file__).resolve().parents[1]
PAGE = (ROOT / 'docs/compiled-core.md').read_text(encoding='utf-8')
RUNS = {key: json.loads(path.read_text(encoding='utf-8'))
        for key, path in bench.DIGIT_RANK_RUNS.items()}
HEADING = '## The first lookup for every rank\n'
SECTION = PAGE.split(HEADING, 1)[1].split('\n## ', 1)[0]
TEXT = re.sub(r'\s+', ' ', SECTION)
#: The runs in the order the session made them.
ORDER = (('dealer-checks', 'before'), ('checks', 'before'),
         ('dealer-checks', 'after'), ('checks', 'after'))
#: Each public dealer route and the function behind it that checks nothing.
ROUTES = (('python', bench.UNCHECKED), ('core', bench.NATIVE))


def ns(seconds: float) -> str:
    return f'{seconds * 1e9:.0f} ns'


def duration(seconds: float) -> str:
    return f'{seconds * 1e6:.3g} us' if seconds >= 1e-6 else ns(seconds)


def rows(plan: str, when: str, top: str, bottom: str) -> list[dict]:
    found = [row for row in RUNS[plan, when]['comparisons']
             if (row['numerator'], row['denominator']) == (top, bottom)]
    names = bench.DEALERS if plan == 'dealer-checks' else bench.HANDS
    assert [row['request'] for row in found] == list(names)
    return found


def dealer(when: str, route: str) -> dict[str, dict]:
    """The checks of one public dealer route by request, its mean less the mean behind it."""
    return {row['request']: row
            for row in rows('dealer-checks', when, route, dict(ROUTES)[route])}


def cells(row: dict) -> str:
    return (f'{ns(row["difference_seconds"])} | {ns(row["difference_low"])} to '
            f'{ns(row["difference_high"])}')


def split(when: str, route: str) -> tuple[dict, list[dict]]:
    """The six up row and the other two."""
    found = dict(dealer(when, route))
    return found.pop('dealer six up'), list(found.values())


@pytest.mark.parametrize('key', list(bench.DIGIT_RANK_RUNS), ids=lambda key: '-'.join(key))
def test_check_mode_passes_on_each_run(key, capsys):
    path = bench.DIGIT_RANK_RUNS[key]
    assert bench.main(['--check', '--results', str(path)]) == 0, capsys.readouterr().err


def test_the_page_links_all_four_files():
    for path in bench.DIGIT_RANK_RUNS.values():
        assert f']({path.name})' in SECTION, path.name


def test_the_four_runs_follow_their_plans_on_one_desktop_at_two_revisions():
    first = RUNS[ORDER[0]]
    for (plan, _when), run in RUNS.items():
        assert (run['schema'], run['plan']) == (bench.SCHEMA, plan)
        for key in ('machine', 'software', 'settings', 'interval'):
            assert run[key] == first[key], key
    (before,), (after,) = ({RUNS[plan, when]['source_revision']
                            for plan in ('checks', 'dealer-checks')}
                           for when in ('before', 'after'))
    assert before != after
    saved = [RUNS[key]['recorded_utc'] for key in ORDER]
    assert saved == sorted(saved)
    assert {stamp[:10] for stamp in saved} == {'2026-12-24'}
    # The same desktop, software and settings as the December 17 runs, apart
    # from the scikit-build-core of the new build.
    earlier = json.loads(bench.PLAIN_INT_RUNS['dealer-checks', 'after'].read_text(encoding='utf-8'))
    for key in ('machine', 'settings', 'interval'):
        assert first[key] == earlier[key], key
    assert {**first['software'], 'scikit_build_core': '1.2.0'} == earlier['software']
    for text in (
            f'From revision `{after[:7]}` `bj.core.normalize`',
            f'The first two are at revision `{before[:7]}` and the last two at `{after[:7]}`.',
            f'saved between {saved[0][11:16]} and {saved[2][11:16]} UTC on December 24, 2026, '
            f'and the fourth at {saved[3][11:16]}',
            f'reports scikit-build-core {first["software"]["scikit_build_core"]} where the four '
            'runs above report 1.2.0'):
        assert text in TEXT, text


def test_the_tables_are_the_saved_comparisons():
    tables = [line for line in SECTION.splitlines() if line.startswith('| ')]
    checks = [f'| {request} | {name} | {cells(row)} | {cells(dealer("after", route)[request])} |'
              for route, name in (('python', 'Python'), ('core', 'core'))
              for request, row in dealer('before', route).items()]
    hands = [
        f'| {cb["request"]} | {duration(cb["difference_seconds"])} '
        f'| {duration(ca["difference_seconds"])} | {duration(pb["numerator_mean_seconds"])} '
        f'| {duration(pa["numerator_mean_seconds"])} |'
        for cb, ca, pb, pa in zip(rows('checks', 'before', 'core', bench.NATIVE),
                                  rows('checks', 'after', 'core', bench.NATIVE),
                                  rows('checks', 'before', 'python', bench.NATIVE),
                                  rows('checks', 'after', 'python', bench.NATIVE))]
    assert tables == [
        '| Request | Route | Before | Range | After | Range |', *checks,
        '| Request | Core checks before | Core checks after | Python before | Python after |',
        *hands]


def test_the_six_up_checks_against_the_other_two_are_as_the_page_says():
    def over(when, route):
        six, others = split(when, route)
        return six['difference_seconds'] - max(row['difference_seconds'] for row in others)

    assert (f'Before the change the six up checks took {ns(over("before", "python"))} more than '
            f'the larger of the other two on the Python route and {ns(over("before", "core"))} '
            'more on the core route.') in TEXT
    six, others = split('after', 'python')
    assert six['difference_seconds'] < min(row['difference_seconds'] for row in others)
    after = dealer('after', 'core')
    assert max(after, key=lambda name: after[name]['difference_seconds']) == 'dealer six up'
    assert max(split('after', 'core')[1], key=lambda row: row['difference_seconds'])[
        'request'] == 'dealer ten up'
    assert (f'the least of the three on the Python route and {ns(over("after", "core"))} more than '
            'the ten up checks on the core route.') in TEXT


@pytest.mark.parametrize(('route', 'alone'), [
    ('python', 'dealer ace up'), ('core', 'dealer ten up')])
def test_the_strict_reading_fails_and_the_looser_one_holds(route, alone):
    def readings(when):
        six, others = split(when, route)
        means = [row['difference_seconds'] for row in others]
        value = six['difference_seconds']
        return (min(means) <= value <= max(means),
                min(row['difference_low'] for row in others) <= value
                <= max(row['difference_high'] for row in others))

    assert readings('before') == (False, False)
    assert readings('after') == (False, True)
    six, others = split('after', route)
    assert [row['request'] for row in others
            if row['difference_low'] <= six['difference_seconds'] <= row['difference_high']
            ] == [alone]
    assert ('The strict one asks the six up mean to lie between the other two means, and it '
            'fails on both routes. The looser one asks it to lie within the span of the other '
            'two ranges, and it holds on both.') in TEXT


def test_the_drift_the_page_states_is_that_of_the_routes_with_no_checks():
    drift = []
    for plan, (top, bottom) in (('dealer-checks', (bench.UNCHECKED, bench.NATIVE)),
                                ('checks', ('python', bench.NATIVE))):
        for before, after in zip(rows(plan, 'before', top, bottom),
                                 rows(plan, 'after', top, bottom)):
            for side in ('numerator', 'denominator'):
                key = f'{side}_mean_seconds'
                drift.append(100 * (after[key] / before[key] - 1))
    assert len(drift) == 12
    assert (f'took {min(drift):.1f} to {max(drift):.1f} percent longer than in the runs '
            'before') in TEXT
    # No hand shows a fall in its checks, so the page reports no gain.
    for before, after in zip(rows('checks', 'before', 'core', bench.NATIVE),
                             rows('checks', 'after', 'core', bench.NATIVE)):
        assert after['difference_seconds'] > before['difference_seconds']


def test_the_python_route_is_faster_on_five_requests_and_the_ten_up_is_open():
    found = {row['request']: row for plan in ('dealer-checks', 'checks')
             for row in rows(plan, 'after', 'python', 'core')}
    ten = found.pop('dealer ten up')
    assert ten['ratio_low'] < 1 < ten['ratio_high']
    assert (f'On the ten up request after the change Python over core was {ten["ratio"]:.3g} with '
            f'a range of {ten["ratio_low"]:.3g} to {ten["ratio_high"]:.3g}, so that run does not '
            'show which route took less time there.') in TEXT
    assert len(found) == 5 and all(row['ratio_high'] < 1 for row in found.values())


def test_the_refused_ranks_the_page_counts_are_the_tests():
    import test_core_validation as validation

    marks = validation.test_a_refused_rank_is_named_in_the_message.pytestmark
    (cases,) = [mark.args[1] for mark in marks if mark.name == 'parametrize']
    assert f'pins the message of {len(cases)} refused ranks.' in TEXT
