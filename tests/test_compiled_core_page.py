"""`docs/compiled-core.md` and the README say what the saved timings say."""
from __future__ import annotations

import json
import re
from pathlib import Path

import test_compiled_core as compiled
from bj import compiled_core
from test_compiled_kept_tables import ceiling
from tools import compiled_benchmark as bench

ROOT = Path(__file__).resolve().parents[1]
PAGE = (ROOT / 'docs/compiled-core.md').read_text(encoding='utf-8')
README = (ROOT / 'README.md').read_text(encoding='utf-8')
SAVED = json.loads(bench.RESULTS.read_text(encoding='utf-8'))
FIRST = json.loads(bench.FIRST_RESULTS.read_text(encoding='utf-8'))
CHECKS = json.loads(bench.CHECKS_RESULTS.read_text(encoding='utf-8'))
DEALER = json.loads(bench.DEALER_CHECKS_RESULTS.read_text(encoding='utf-8'))


def duration(seconds: float) -> str:
    for unit, scale in (('s', 1.0), ('ms', 1e3), ('us', 1e6), ('ns', 1e9)):
        if seconds * scale >= 1:
            return f'{seconds * scale:.3g} {unit}'
    raise AssertionError(seconds)


def ratio(value: float) -> str:
    """Three significant figures, written out without an exponent."""
    text = f'{value:.3g}'
    if 'e' not in text:
        return text
    return f'{float(text):.12f}'.rstrip('0')


def rows(state: str) -> list[str]:
    return [f'| {row["request"]} | {duration(row["python_mean_seconds"])} '
            f'| {duration(row["core_mean_seconds"])} | {ratio(row["ratio"])} '
            f'| {ratio(row["ratio_low"])} to {ratio(row["ratio_high"])} |'
            for row in SAVED['comparisons'] if row['state'] == state]


def table_under(heading: str) -> list[str]:
    section = PAGE.split(f'### {heading}\n', 1)[1].split('\n#', 1)[0]
    return [line for line in section.splitlines() if line.startswith('| ')]


def test_the_timing_tables_are_the_saved_comparisons():
    header = '| Request | Python | Core | Ratio | Range |'
    assert table_under('Cold') == [header, *rows('cold')]
    assert table_under('Warm') == [header, *rows('warm')]


def test_the_page_names_the_recorded_machine_and_software():
    software = SAVED['software']
    for text in (
            f'revision `{SAVED["source_revision"][:7]}`',
            f'I rebuilt the core from `{SAVED["source_revision"][:7]}` right before the second run',
            SAVED['machine']['cpu_model_name'].replace(' 8-Core Processor', ''),
            f'{SAVED["machine"]["cpu_count"]} logical processors',
            f'CPython {software["python_version"].split()[0]}',
            software['compiler'],
            *(f'{name} {software[key]}' for name, key in (
                ('nanobind', 'nanobind'), ('scikit-build-core', 'scikit_build_core'),
                ('pyperf', 'pyperf'), ('numpy', 'numpy'))),
            f'build {SAVED["machine"]["platform"].split("-")[2]}',
            '64 bit' if '(64-bit)' in software['python_version'] else '32 bit',
            f'{SAVED["settings"]["processes"]} for each request, route and state, with '
            f'{SAVED["settings"]["values"]} values and '
            f'{SAVED["settings"]["warmups"]} warmup each'):
        assert text in PAGE, text


def test_the_page_gives_the_number_of_chart_shoes_the_comparison_pins():
    counts = {count for _rules, count in compiled.CHART_TABLES.values()}
    assert len(counts) == 1
    sentence = f'{counts.pop():,} distinct pairs of upcard and shoe for each chart'
    assert sentence in re.sub(r'\s+', ' ', PAGE)


def comparisons(saved: dict, state: str) -> list[dict]:
    return [row for row in saved['comparisons'] if row['state'] == state]


def warm_shares(kind: str) -> list[float]:
    """Mean core time over mean Python time for the warm requests of one kind."""
    kinds = {request['name']: request['kind'] for request in SAVED['requests']}
    return [row['core_mean_seconds'] / row['python_mean_seconds']
            for row in comparisons(SAVED, 'warm') if kinds[row['request']] == kind]


def link(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


def plain_int_after(plan: str) -> list[dict]:
    path = bench.PLAIN_INT_RUNS[plan, 'after']
    return json.loads(path.read_text(encoding='utf-8'))['comparisons']


def test_the_direction_the_page_and_the_readme_state_holds_in_every_comparison():
    cold, warm = comparisons(SAVED, 'cold'), comparisons(SAVED, 'warm')
    assert len(cold) == len(warm) == 6
    assert all(row['ratio_low'] > 1 for row in cold)
    assert all(row['ratio_high'] < 1 for row in warm)
    dealer, hands = warm_shares('dealer'), warm_shares('hand')
    assert len(dealer) == len(hands) == 3
    assert all(1 < share < 1.05 for share in dealer)
    assert {round(share) for share in hands} == {7}
    low = round(min(row['ratio'] for row in cold))
    high = round(max(row['ratio'] for row in cold))
    unchecked = [row['ratio'] for row in checks_rows('python', 'native')]
    slower = dealer_lookup_slowdown()
    after = {kind: [row for row in plain_int_after(plan)
                    if (row['numerator'], row['denominator']) == ('python', 'core')]
             for kind, plan in (('dealer', 'dealer-checks'), ('hand', 'checks'))}
    assert all(len(rows) == 3 and all(row['ratio_high'] < 1 for row in rows)
               for rows in after.values())
    after = {kind: [row['ratio'] for row in rows] for kind, rows in after.items()}
    sentences = (
        'The timings below are saved runs on one desktop. In the [kept tables run]'
        f'({link(bench.RESULTS)}), Python took {low} to {high} times as long as the core on '
        'six cold requests. On the same requests repeated, the core took longer on all six '
        'in that run, by less than 5 percent on the dealer and about 7 times as long on the '
        "hands, where only the core's route checked its arguments. Two later runs removed "
        'the checks from both sides of the timing. In the [hands run]'
        f'({link(bench.CHECKS_RESULTS)}), '
        f'Python took {min(unchecked):.1f} to {max(unchecked):.1f} times as long as the '
        "core's own function on the repeated hands. In the [dealer run]"
        f'({link(bench.DEALER_CHECKS_RESULTS)}), that function took {min(slower):.1f} to '
        f"{max(slower):.1f} times as long as Python's on the repeated dealer requests. "
        'The checks have since been made cheaper for shoes given as plain int counts. In the '
        '[December 17 runs](docs/compiled-core.md#cheaper-checks-on-plain-int-counts) that time '
        'the same routes after that change, the core still took longer on all six '
        f"repeated requests. Python took {min(after['dealer']):.2f} to "
        f"{max(after['dealer']):.2f} times as long as the core on the dealer and "
        f"{min(after['hand']):.2f} to {max(after['hand']):.2f} times as long on the hands, "
        "where again only the core's route checked its arguments. In the "
        '[December 24 runs](docs/compiled-core.md#the-first-lookup-for-every-rank) after a '
        'later change to the rank lookup, the core took longer on five of the six. The dealer '
        'ten up, which that change does not affect, was too close to call.')
    # tests/test_compiled_digit_rank_runs.py holds the direction of those last runs.
    covers = (
        '(docs/compiled-core.md) in C++ covers the dealer distribution and the '
        'stand, hit and double values, not splits, and is tested against the '
        'Python route within 1e-12. '
    )
    readme = re.sub(r'\s+', ' ', README)
    # The whole paragraph: what the core covers, then these sentences and no more.
    paragraph = readme.split('An optional [compiled core]', 1)[1].split(' ## ', 1)[0]
    # tests/test_compiled_latency_page.py holds these figures to the saved run.
    harness = (' A [native harness](docs/compiled-core.md#single-calls-in-the-native-harness) '
               'times one core call at a time with no Python and no nanobind. In its '
               '[saved run](docs/compiled-latency.json) the median repeated call took 40 ns '
               'on the dealer and 50 ns on the hands, and the p99 was 90 ns or less on all six, '
               'clock reads included.')
    assert paragraph.rstrip() == covers + sentences + harness
    page = re.sub(r'\s+', ' ', PAGE)
    assert ('On the cold requests the core took less time than Python on all six. On the '
            'warm requests it took more on all six.') in page


def test_the_page_states_how_far_apart_the_warm_routes_were():
    dealer, hands = warm_shares('dealer'), warm_shares('hand')
    sentence = (f"On the dealer requests the core's mean was {100 * (min(dealer) - 1):.1f} to "
                f"{100 * (max(dealer) - 1):.1f} percent above Python's. On the hands it was "
                f"{min(hands):.1f} to {max(hands):.1f} times Python's")
    assert sentence in re.sub(r'\s+', ' ', PAGE)


def test_the_page_compares_this_run_with_the_first():
    assert FIRST['source_revision'] != SAVED['source_revision']
    first_cold, first_warm = comparisons(FIRST, 'cold'), comparisons(FIRST, 'warm')
    assert all(row['ratio_high'] < 1 for row in first_warm)
    slowest = max(first_warm, key=lambda row: row['core_mean_seconds'])
    kinds = {request['name']: request['kind'] for request in FIRST['requests']}
    assert kinds[slowest['request']] == 'hand'
    now = max(row['core_mean_seconds'] for row in comparisons(SAVED, 'warm'))
    first_python = {(row['request'], row['state']): row['python_mean_seconds']
                    for row in FIRST['comparisons']}
    lower = [1 - row['python_mean_seconds'] / first_python[row['request'], row['state']]
             for row in SAVED['comparisons']]
    page = re.sub(r'\s+', ' ', PAGE)
    for text in (
            f'The first run, at `{FIRST["source_revision"][:7]}`, timed the core before it kept',
            f'Its cold ratios ran from {ratio(min(row["ratio"] for row in first_cold))} to '
            f'{ratio(max(row["ratio"] for row in first_cold))}.',
            f'Its warm ratios ran from {ratio(min(row["ratio"] for row in first_warm))} to '
            f'{ratio(max(row["ratio"] for row in first_warm))},',
            f'its slowest warm core mean, on a hand, was {duration(slowest["core_mean_seconds"])}.',
            f'In this run the slowest warm core mean was {duration(now)}.',
            f'its means in the second run were {round(100 * min(lower))} to '
            f'{round(100 * max(lower))} percent below those of the first run'):
        assert text in page, text


def checks_rows(numerator: str, denominator: str) -> list[dict]:
    """The rows of the hand checks run for one pair of routes, in request order."""
    rows = [row for row in CHECKS['comparisons']
            if (row['numerator'], row['denominator']) == (numerator, denominator)]
    assert [row['request'] for row in rows] == list(bench.HANDS)
    return rows


def test_the_hand_checks_run_follows_the_checks_plan_on_the_same_desktop():
    assert (CHECKS['schema'], CHECKS['plan']) == (bench.SCHEMA, 'checks')
    for key in ('machine', 'software', 'settings', 'interval'):
        assert CHECKS[key] == SAVED[key], key
    assert CHECKS['source_revision'] not in (SAVED['source_revision'], FIRST['source_revision'])
    page = re.sub(r'\s+', ' ', PAGE)
    for text in (
            f'A third run, recorded at revision `{CHECKS["source_revision"][:7]}` on the same '
            'desktop with the same software and settings,',
            f'from `{CHECKS["source_revision"][:7]}` right before the third'):
        assert text in page, text


def test_the_hand_checks_tables_are_the_saved_comparisons():
    section = PAGE.split('## The hands with the same checks on both routes\n', 1)[1]
    section = section.split('\n## ', 1)[0]
    tables = [line for line in section.splitlines() if line.startswith('| ')]
    core = {row['request']: row for row in checks_rows('core', 'native')}
    first = [f'| {row["request"]} | {duration(row["numerator_mean_seconds"])} '
             f'| {duration(row["denominator_mean_seconds"])} '
             f'| {duration(core[row["request"]]["numerator_mean_seconds"])} '
             f'| {ratio(row["ratio"])} | {ratio(row["ratio_low"])} to {ratio(row["ratio_high"])} |'
             for row in checks_rows('python', 'native')]
    second = [f'| {row["request"]} | {duration(row["difference_seconds"])} '
              f'| {duration(row["difference_low"])} to {duration(row["difference_high"])} '
              f'| {100 * row["difference_seconds"] / row["numerator_mean_seconds"]:.1f} percent |'
              for row in checks_rows('core', 'native')]
    assert tables == ['| Request | Python | Native | Core | Ratio | Range |', *first,
                      '| Request | Checks | Range | Share of the core\'s time |', *second]


def test_the_hand_checks_sentences_hold_in_every_comparison():
    unchecked = checks_rows('python', 'native')
    checked = checks_rows('python', 'core')
    cost = checks_rows('core', 'native')
    # The core took less time on every hand once neither route checked.
    assert all(row['ratio_low'] > 1 for row in unchecked)
    # Through the wrapper it still took more, as in the second run.
    assert all(row['ratio_high'] < 1 for row in checked)
    # The checks cost more than the whole gap, so they are all of it.
    assert all(row['difference_low'] > -wrapped['difference_seconds']
               for row, wrapped in zip(cost, checked))
    shares = [row['difference_seconds'] / row['numerator_mean_seconds'] for row in cost]
    kept = [row['ratio'] for row in comparisons(SAVED, 'warm')
            if row['request'] in bench.HANDS]
    page = re.sub(r'\s+', ' ', PAGE)
    for text in (
            f'With neither route checking, Python took {min(r["ratio"] for r in unchecked):.1f} '
            f'to {max(r["ratio"] for r in unchecked):.1f} times as long as the core on all '
            'three hands.',
            f"The core's route through the wrapper spent {100 * min(shares):.1f} to "
            f'{100 * max(shares):.1f} percent of its time on the checks.',
            f'Python over core in this run was {ratio(min(r["ratio"] for r in checked))} to '
            f'{ratio(max(r["ratio"] for r in checked))}, near the {ratio(min(kept))} to '
            f'{ratio(max(kept))} of the run above.'):
        assert text in page, text


def dealer_rows(numerator: str, denominator: str) -> list[dict]:
    """The rows of the dealer checks run for one pair of routes, in request order."""
    rows = [row for row in DEALER['comparisons']
            if (row['numerator'], row['denominator']) == (numerator, denominator)]
    assert [row['request'] for row in rows] == list(bench.DEALERS)
    return rows


def dealer_lookup_slowdown() -> list[float]:
    """Mean native time over mean unchecked time for each dealer request."""
    return [row['denominator_mean_seconds'] / row['numerator_mean_seconds']
            for row in dealer_rows('unchecked', 'native')]


def test_the_dealer_checks_run_is_check_clean_and_from_the_same_desktop():
    assert bench.check(DEALER) == []
    assert (DEALER['schema'], DEALER['plan']) == (bench.SCHEMA, 'dealer-checks')
    for key in ('machine', 'software', 'settings', 'interval'):
        assert DEALER[key] == SAVED[key], key
    revision = DEALER['source_revision']
    assert revision not in {run['source_revision'] for run in (FIRST, SAVED, CHECKS)}
    page = re.sub(r'\s+', ' ', PAGE)
    for text in (
            f'A fourth run, recorded at revision `{revision[:7]}` on the same desktop with the '
            'same software and settings,',
            f'and from `{revision[:7]}` right before the fourth.'):
        assert text in page, text


def test_the_dealer_checks_tables_are_the_saved_comparisons():
    section = PAGE.split('## The dealer requests with the same checks on both routes\n', 1)[1]
    section = section.split('\n## ', 1)[0]
    tables = [line for line in section.splitlines() if line.startswith('| ')]
    first = [f'| {row["request"]} | {duration(row["numerator_mean_seconds"])} '
             f'| {duration(row["denominator_mean_seconds"])} | {ratio(row["ratio"])} '
             f'| {ratio(row["ratio_low"])} to {ratio(row["ratio_high"])} |'
             for row in dealer_rows('unchecked', 'native')]
    second = [
        f'| {python["request"]} | {duration(python["numerator_mean_seconds"])} '
        f'| {duration(core["numerator_mean_seconds"])} '
        f'| {duration(python["difference_seconds"])} '
        f'| {duration(python["difference_low"])} to {duration(python["difference_high"])} '
        f'| {duration(core["difference_seconds"])} '
        f'| {duration(core["difference_low"])} to {duration(core["difference_high"])} |'
        for python, core in zip(dealer_rows('python', 'unchecked'), dealer_rows('core', 'native'))]
    assert tables == [
        '| Request | Unchecked | Native | Ratio | Range |', *first,
        '| Request | Python | Core | Python checks | Range | Core checks | Range |', *second]


def test_the_dealer_checks_sentences_hold_in_every_comparison():
    # The Python lookup took less time on every dealer request once neither side checked.
    assert all(row['ratio_high'] < 1 for row in dealer_rows('unchecked', 'native'))
    wrapped = dealer_rows('python', 'core')
    assert all(row['ratio_high'] < 1 for row in wrapped)
    slower = dealer_lookup_slowdown()
    shares = {pair: [100 * row['difference_seconds'] / row['numerator_mean_seconds']
                     for row in dealer_rows(*pair)]
              for pair in (('python', 'unchecked'), ('core', 'native'))}
    python, core = shares.values()
    assert min(python + core) > 95  # what "nearly all" stands for
    above = [100 * (row['denominator_mean_seconds'] / row['numerator_mean_seconds'] - 1)
             for row in wrapped]
    page = re.sub(r'\s+', ' ', PAGE)
    # One figure, because the three shares round to the same tenth.
    share, = {f'{value:.1f}' for value in python}
    for text in (
            f"With neither route checking, the core's function took {min(slower):.1f} to "
            f"{max(slower):.1f} times as long as Python's on all three dealer requests.",
            f'The checks took {share} percent of the time of the public Python function on '
            f'all three requests and {min(core):.1f} to {max(core):.1f} percent of the core '
            "route's time,",
            f'Python over core in this run was {ratio(min(r["ratio"] for r in wrapped))} to '
            f'{ratio(max(r["ratio"] for r in wrapped))}, which puts the core\'s mean '
            f"{min(above):.1f} to {max(above):.1f} percent above Python's."):
        assert text in page, text


def test_the_page_states_the_ceilings_of_what_the_core_keeps():
    page = re.sub(r'\s+', ' ', PAGE)
    entries = compiled_core.KEPT_ENTRIES
    dealer, stand, hit = ceiling(15), ceiling(19), ceiling(18)
    for sentence in (
            f'Each of the two caches keeps {entries} objects.',
            f'A dealer problem has at most {dealer} slots, which is the table against an ace.',
            f'A hand has at most {stand:,} stand slots and {hit:,} hit slots, which is a soft 12.',
            f'So the most the core keeps is {entries} dealer tables of {dealer} slots and '
            f'{entries} hands of {stand:,} and {hit:,} slots'):
        assert sentence in page, sentence
