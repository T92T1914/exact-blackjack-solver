"""`docs/compiled-core.md` and the README say what the saved timings say."""
from __future__ import annotations

import json
import re
from pathlib import Path

import test_compiled_core as compiled
from tools import compiled_benchmark as bench

ROOT = Path(__file__).resolve().parents[1]
PAGE = (ROOT / 'docs/compiled-core.md').read_text(encoding='utf-8')
README = (ROOT / 'README.md').read_text(encoding='utf-8')
SAVED = json.loads(bench.RESULTS.read_text(encoding='utf-8'))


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


def test_the_direction_the_page_and_the_readme_state_holds_in_every_comparison():
    cold = [row for row in SAVED['comparisons'] if row['state'] == 'cold']
    warm = [row for row in SAVED['comparisons'] if row['state'] == 'warm']
    assert len(cold) == len(warm) == 6
    assert all(row['ratio_low'] > 1 for row in cold)
    assert all(row['ratio_high'] < 1 for row in warm)
    low = round(min(row['ratio'] for row in cold))
    high = round(max(row['ratio'] for row in cold))
    sentence = (f'Python took {low} to {high} times as long as the core on six cold requests, '
                "and the core took longer than Python on all six once Python's memo tables "
                'were filled.')
    assert sentence in re.sub(r'\s+', ' ', README)
    page = re.sub(r'\s+', ' ', PAGE)
    assert ('On the cold requests the core took less time than Python on all six. On the '
            'warm requests it took more on all six.') in page
