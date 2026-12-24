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
            f'It reports scikit-build-core {first["software"]["scikit_build_core"]} where they '
            'report 1.2.0'):
        assert text in TEXT, text
    build = f'the four of December 24 one build from `{before[:7]}`, each made before'
    assert build in re.sub(r'\s+', ' ', PAGE)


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
        '| Request | Core checks before | Core checks after | Python route before '
        '| Python route after |', *hands]


def test_the_gap_between_six_up_and_ace_up_is_as_the_page_says():
    def gap(when, route):
        found = dealer(when, route)
        return (found['dealer six up']['difference_seconds'] -
                found['dealer ace up']['difference_seconds'])

    assert (f'On the Python route the six up checks took {ns(gap("before", "python"))} more than '
            f'the ace up checks before the change and {ns(-gap("after", "python"))} less after '
            f'it. On the core route they took {ns(gap("before", "core"))} more before and '
            f'{ns(gap("after", "core"))} more after.') in TEXT


def test_the_strict_reading_fails_and_the_looser_one_holds_after_the_change():
    def readings(when, route):
        six, others = split(when, route)
        means = [row['difference_seconds'] for row in others]
        value = six['difference_seconds']
        return (min(means) <= value <= max(means),
                min(row['difference_low'] for row in others) <= value
                <= max(row['difference_high'] for row in others))

    for route in ('python', 'core'):
        assert readings('before', route) == (False, False)
        assert readings('after', route) == (False, True)
    for text in (
            'The strict one asks the six up mean to lie between the other two means. It fails on '
            'both routes before the change and on both after it.',
            'The looser one asks the six up mean to lie within the span of the other two ranges. '
            'It fails on both routes before the change and holds on both after it.'):
        assert text in TEXT, text


def test_what_the_looser_reading_could_have_caught_is_as_the_page_says():
    def apart(when, route):
        found = dealer(when, route)
        return abs(found['dealer ace up']['difference_seconds'] -
                   found['dealer ten up']['difference_seconds'])

    def excess(route):
        six, others = split('before', route)
        return six['difference_seconds'] - max(row['difference_seconds'] for row in others)

    def end(route):
        return max(row['difference_high'] for row in split('after', route)[1])

    python, core = dealer('after', 'python'), dealer('after', 'core')
    assert python['dealer ten up']['difference_high'] == end('python')
    # On the Python route the old excess, which was over the ace, still fits the span.
    assert dealer('before', 'python')['dealer six up']['difference_seconds'] - excess('python') \
        == pytest.approx(dealer('before', 'python')['dealer ace up']['difference_seconds'])
    assert python['dealer ace up']['difference_seconds'] + excess('python') < end('python')
    # On the core route the old excess over the larger mean does not.
    old = max(core[name]['difference_seconds'] for name in ('dealer ace up', 'dealer ten up')
              ) + excess('core')
    assert old > end('core')
    assert core['dealer six up']['difference_high'] > end('core')
    for text in (
            f'their checks differ by {ns(apart("after", "python"))} after the change against '
            f'{ns(apart("before", "python"))} before it.',
            'because the ten up checks '
            f'set the upper end of its span at {ns(end("python"))}, and the old excess of '
            f'{ns(excess("python"))} over the ace would have passed too.',
            f'On the core route the ace and the ten differ by {ns(apart("after", "core"))}, and '
            f'the old excess of {ns(excess("core"))} over the larger of the two would have put '
            f'the six up mean at {ns(old)}, past the end of the span at {ns(end("core"))}. The six '
            f'up range there runs to {ns(core["dealer six up"]["difference_high"])}, past that '
            'end as well,'):
        assert text in TEXT, text


def drift(runs: dict) -> list[float]:
    """Percent change, before to after, of every route that makes no checks while timed."""
    def means(when):
        return [row[f'{side}_mean_seconds']
                for plan, pair in (('dealer-checks', (bench.UNCHECKED, bench.NATIVE)),
                                   ('checks', ('python', bench.NATIVE)))
                for row in runs[plan, when]['comparisons']
                if (row['numerator'], row['denominator']) == pair
                for side in ('numerator', 'denominator')]

    found = [100 * (after / before - 1) for before, after in zip(means('before'), means('after'))]
    assert len(found) == 12
    return found


def test_the_drift_the_page_states_is_that_of_the_routes_with_no_checks():
    earlier = {key: json.loads(path.read_text(encoding='utf-8'))
               for key, path in bench.PLAIN_INT_RUNS.items()}
    now = drift(RUNS)
    assert min(now) > 0
    assert ('The desktop was slower in the runs after the change. The routes that make no checks '
            "while they are timed, Python's hand route, unchecked and native, took "
            f'{min(now):.1f} to {max(now):.1f} percent longer than in the runs before, where on '
            f'December 17 they moved by at most {max(map(abs, drift(earlier))):.1f} percent.'
            ) in TEXT


def test_the_hands_rose_on_both_routes():
    for route, key in (('core', 'difference_seconds'), ('python', 'numerator_mean_seconds')):
        for before, after in zip(rows('checks', 'before', route, bench.NATIVE),
                                 rows('checks', 'after', route, bench.NATIVE)):
            assert after[key] > before[key]
    assert ("On the hands the core route's checks rose on all three requests, and so did the time "
            'of the whole Python hand route, which makes no checks there.') in TEXT


def test_the_python_route_is_faster_on_five_requests_and_the_ten_up_is_open():
    found = {row['request']: row for plan in ('dealer-checks', 'checks')
             for row in rows(plan, 'after', 'python', 'core')}
    ten = found.pop('dealer ten up')
    assert ten['ratio_low'] < 1 < ten['ratio_high']
    assert (f'On the ten up request after the change Python over core was {ten["ratio"]:.3g} with '
            f'a range of {ten["ratio_low"]:.3g} to {ten["ratio_high"]:.3g}, so that run does not '
            'show which route took less time there.') in TEXT
    assert len(found) == 5 and all(row['ratio_high'] < 1 for row in found.values())
    earlier = [row['ratio_high'] for path in bench.PLAIN_INT_RUNS.values()
               for row in json.loads(path.read_text(encoding='utf-8'))['comparisons']
               if (row['numerator'], row['denominator']) == ('python', 'core')]
    assert len(earlier) == 12 and max(earlier) < 1
    assert ('On the other five requests the Python route took less time than the core route in the '
            'runs after the change, as on all six in the runs above.') in TEXT


def test_the_refused_ranks_the_page_counts_are_the_tests():
    import test_core_validation as validation

    marks = validation.test_a_refused_rank_is_named_in_the_message.pytestmark
    (cases,) = [mark.args[1] for mark in marks if mark.name == 'parametrize']
    assert f'pins the message of {len(cases)} refused ranks.' in TEXT
