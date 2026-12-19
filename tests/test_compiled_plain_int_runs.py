"""The four runs around the shorter path for plain int counts, and the page that reports them.

`tools/compiled_benchmark.py` saved both checks plans once before plain int
shoe counts took a shorter path through `bj.core.normalize_shoe` and once
after. These tests run the check mode on all four files, check that they come
from one desktop and one session with the before and after runs at two
revisions, and check every table and number in the section of
`docs/compiled-core.md` that reports them. They need neither pyperf nor the
core, and they assert no comparison of speed that the page does not state,
that the checks fell and that the Python dealer route took less time than the
core route.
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
        for key, path in bench.PLAIN_INT_RUNS.items()}
HEADING = '## Cheaper checks on plain int counts\n'
SECTION = PAGE.split(HEADING, 1)[1].split('\n## ', 1)[0]
TEXT = re.sub(r'\s+', ' ', SECTION)


def duration(seconds: float) -> str:
    for unit, scale in (('s', 1.0), ('ms', 1e3), ('us', 1e6), ('ns', 1e9)):
        if seconds * scale >= 1:
            return f'{seconds * scale:.3g} {unit}'
    raise AssertionError(seconds)


def ratio(value: float) -> str:
    return f'{value:.3g}'


def rows(plan: str, when: str, top: str, bottom: str) -> list[dict]:
    found = [row for row in RUNS[plan, when]['comparisons']
             if (row['numerator'], row['denominator']) == (top, bottom)]
    names = bench.DEALERS if plan == 'dealer-checks' else bench.HANDS
    assert [row['request'] for row in found] == list(names)
    return found


def span(values, show) -> str:
    return f'{show(min(values))} to {show(max(values))}'


@pytest.mark.parametrize('key', list(bench.PLAIN_INT_RUNS), ids=lambda key: '-'.join(key))
def test_check_mode_passes_on_each_run(key, capsys):
    path = bench.PLAIN_INT_RUNS[key]
    assert bench.main(['--check', '--results', str(path)]) == 0, capsys.readouterr().err


def test_the_four_runs_follow_their_plans_on_one_desktop_at_two_revisions():
    for (plan, _when), run in RUNS.items():
        assert (run['schema'], run['plan']) == (bench.SCHEMA, plan)
    first = RUNS['dealer-checks', 'before']
    for run in RUNS.values():
        for key in ('machine', 'software', 'settings', 'interval'):
            assert run[key] == first[key], key
    before = {RUNS[plan, 'before']['source_revision'] for plan in ('checks', 'dealer-checks')}
    after = {RUNS[plan, 'after']['source_revision'] for plan in ('checks', 'dealer-checks')}
    assert len(before) == len(after) == 1 and before != after
    earlier = {json.loads(path.read_text(encoding='utf-8'))['source_revision']
               for path in (bench.RESULTS, bench.FIRST_RESULTS, bench.CHECKS_RESULTS,
                            bench.DEALER_CHECKS_RESULTS)}
    assert not (before | after) & earlier
    # The order the page gives, from the times each file was saved.
    saved = [RUNS[key]['recorded_utc'] for key in (
        ('dealer-checks', 'before'), ('checks', 'before'),
        ('dealer-checks', 'after'), ('checks', 'after'))]
    assert saved == sorted(saved)
    # The same desktop, software and settings as the earlier runs, apart from
    # the scikit-build-core of the new build.
    earlier_run = json.loads(bench.DEALER_CHECKS_RESULTS.read_text(encoding='utf-8'))
    for key in ('machine', 'settings', 'interval'):
        assert first[key] == earlier_run[key], key
    software = {**first['software'], 'scikit_build_core': '1.1.2'}
    assert software == earlier_run['software']
    assert {run['recorded_utc'][:10] for run in RUNS.values()} == {'2026-12-17'}
    for text in (
            'on December 17, 2026.',
            f'The fifth and sixth runs are at revision `{before.pop()[:7]}`',
            f'and the seventh and eighth are at `{after.pop()[:7]}`.',
            f'saved between {saved[0][11:16]} and {saved[-1][11:16]} UTC',
            f'reports scikit-build-core {first["software"]["scikit_build_core"]} where the runs '
            'above report 1.1.2'):
        assert text in TEXT, text


def test_the_page_links_all_four_files():
    for path in bench.PLAIN_INT_RUNS.values():
        assert f']({path.name})' in SECTION, path.name


def test_the_tables_are_the_saved_comparisons():
    tables = [line for line in SECTION.splitlines() if line.startswith('| ')]
    dealer = [
        f'| {b["request"]} | {duration(b["numerator_mean_seconds"])} '
        f'| {duration(a["numerator_mean_seconds"])} | {duration(b["denominator_mean_seconds"])} '
        f'| {duration(a["denominator_mean_seconds"])} |'
        for b, a in zip(rows('dealer-checks', 'before', 'python', 'core'),
                        rows('dealer-checks', 'after', 'python', 'core'))]
    checks = [
        f'| {pb["request"]} | {duration(pb["difference_seconds"])} '
        f'| {duration(pa["difference_seconds"])} | {duration(cb["difference_seconds"])} '
        f'| {duration(ca["difference_seconds"])} |'
        for pb, pa, cb, ca in zip(rows('dealer-checks', 'before', 'python', 'unchecked'),
                                  rows('dealer-checks', 'after', 'python', 'unchecked'),
                                  rows('dealer-checks', 'before', 'core', 'native'),
                                  rows('dealer-checks', 'after', 'core', 'native'))]
    hands = [
        f'| {b["request"]} | {duration(b["denominator_mean_seconds"])} '
        f'| {duration(a["denominator_mean_seconds"])} | {duration(cb["difference_seconds"])} '
        f'| {duration(ca["difference_seconds"])} |'
        for b, a, cb, ca in zip(rows('checks', 'before', 'python', 'core'),
                                rows('checks', 'after', 'python', 'core'),
                                rows('checks', 'before', 'core', 'native'),
                                rows('checks', 'after', 'core', 'native'))]
    fall = [
        f'| {b["request"]} | {ratio(b["ratio"])} | {ratio(b["ratio_low"])} to '
        f'{ratio(b["ratio_high"])} | {ratio(a["ratio"])} | {ratio(a["ratio_low"])} to '
        f'{ratio(a["ratio_high"])} |'
        for plan in ('dealer-checks', 'checks')
        for b, a in zip(rows(plan, 'before', 'core', 'native'),
                        rows(plan, 'after', 'core', 'native'))]
    assert tables == [
        '| Request | Python before | Python after | Core before | Core after |', *dealer,
        '| Request | Python checks before | Python checks after | Core checks before '
        '| Core checks after |', *checks,
        '| Request | Core before | Core after | Checks before | Checks after |', *hands,
        '| Request | Before | Range | After | Range |', *fall]


def test_the_checks_fell_on_every_request_and_route():
    for route, found in (
            ('python', [(rows('dealer-checks', when, 'python', 'unchecked'))
                        for when in ('before', 'after')]),
            ('core', [rows('dealer-checks', when, 'core', 'native') +
                      rows('checks', when, 'core', 'native') for when in ('before', 'after')])):
        before, after = found
        # Every range after lies below every range before, across requests too.
        assert max(row['difference_high'] for row in after) < min(
            row['difference_low'] for row in before), route
        assert max(row['ratio_high'] for row in after) < min(
            row['ratio_low'] for row in before), route


def test_the_sentences_hold_in_every_comparison():
    def core(plan, when):
        return rows(plan, when, 'core', 'native')

    def checks(found):
        return [row['difference_seconds'] for row in found]

    python = {when: rows('dealer-checks', when, 'python', 'unchecked')
              for when in ('before', 'after')}
    ratios = {when: [row['ratio'] for plan in ('dealer-checks', 'checks')
                     for row in core(plan, when)] for when in ('before', 'after')}
    for text in (
            "Before the change the core's checks took "
            f'{span(checks(core("dealer-checks", "before")), duration)} on the dealer requests '
            f'and {span(checks(core("checks", "before")), duration)} on the hands. After it '
            f'they took {span(checks(core("dealer-checks", "after")), duration)} and '
            f'{span(checks(core("checks", "after")), duration)}.',
            f'Core over native was {span(ratios["before"], ratio)} before and '
            f'{span(ratios["after"], ratio)} after.',
            'The Python dealer route took '
            f'{span([r["numerator_mean_seconds"] for r in python["before"]], duration)} before '
            f'and {span([r["numerator_mean_seconds"] for r in python["after"]], duration)} after, '
            f'and its checks {span(checks(python["before"]), duration)} before and '
            f'{span(checks(python["after"]), duration)} after.'):
        assert text in TEXT, text


def test_the_routes_that_skip_the_checks_moved_little():
    controls = []
    for plan, (top, bottom) in (('dealer-checks', ('unchecked', 'native')),
                                ('checks', ('python', 'native'))):
        for before, after in zip(rows(plan, 'before', top, bottom),
                                 rows(plan, 'after', top, bottom)):
            for side in ('numerator', 'denominator'):
                key = f'{side}_mean_seconds'
                controls.append(abs(after[key] / before[key] - 1))
    assert f'moved by at most {100 * max(controls):.1f} percent' in TEXT
    # The page calls this drift small beside the fall in the checks.
    assert max(controls) < 0.1


def test_the_shares_and_the_direction_the_limits_state_hold():
    def share(found):
        return [100 * row['difference_seconds'] / row['numerator_mean_seconds'] for row in found]

    python = share(rows('dealer-checks', 'after', 'python', 'unchecked'))
    core = share(rows('dealer-checks', 'after', 'core', 'native') +
                 rows('checks', 'after', 'core', 'native'))

    def tenth(value):
        return f'{value:.1f}'.removesuffix('.0')

    assert (f'{tenth(min(python))} to {tenth(max(python))} percent of the Python dealer route '
            f'and {tenth(min(core))} to {tenth(max(core))} percent of the core route') in TEXT
    # The six up request kept the most of its checks on both routes.
    for pair in (('python', 'unchecked'), ('core', 'native')):
        left = {row['request']: row['difference_seconds']
                for row in rows('dealer-checks', 'after', *pair)}
        assert max(left, key=left.get) == 'dealer six up'
    dealer = [row['ratio'] for row in rows('dealer-checks', 'after', 'python', 'core')]
    assert max(dealer) < 1
    hands = {when: [row['ratio'] for row in rows('checks', when, 'python', 'core')]
             for when in ('before', 'after')}
    assert f'Python over core {span(dealer, ratio)}, because' in TEXT
    assert (f'On the hands Python over core was {span(hands["before"], ratio)} before and '
            f'{span(hands["after"], ratio)} after.') in TEXT


def test_the_validation_counts_the_page_gives_are_the_tests():
    import test_core_validation as validation

    assert 'compares the two paths on 211 shoes and on 18 refused or converted forms' in TEXT
    assert len(list(validation._shoes())) == 211
    assert len(validation.OTHER_FORMS) == 18
