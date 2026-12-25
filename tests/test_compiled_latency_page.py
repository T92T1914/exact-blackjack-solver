"""The recorded run of the native harness, and the page section that reports it.

`bj_latency` saved a warm, a cold and an occupancy plan in one session, and
`tools/compiled_latency.py` joined them in `docs/compiled-latency.json`. These
tests run the check mode on that file, compare every table of the section with
it, and set each measured median beside the prediction committed before any
timed sample. They need neither the core nor a compiler.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from tools import compiled_latency as lat

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / 'docs/compiled-latency.json'
SAVED = json.loads(RESULTS.read_text(encoding='utf-8'))
PLANS = {plan['plan']: plan for plan in SAVED['plans']}
PAGE = (ROOT / 'docs/compiled-core.md').read_text(encoding='utf-8')
PREDICTIONS = (ROOT / 'docs/compiled-latency-predictions.md').read_text(encoding='utf-8')
HEADING = '## Single calls in the native harness\n'
SECTION = PAGE.split(HEADING, 1)[1].split('\n## ', 1)[0]
TEXT = re.sub(r'\s+', ' ', SECTION)
#: The predictions name a request in words where the harness names it with underscores.
SCALE = {'ns': 1.0, 'us': 1e3, 'ms': 1e6}


def duration(ns: float) -> str:
    """Three significant figures, or whole nanoseconds below a microsecond."""
    for unit in ('ms', 'us'):
        if ns >= SCALE[unit]:
            return f'{ns / SCALE[unit]:.3g} {unit}'
    return f'{ns:.0f} ns'


def name(run: dict) -> str:
    if run['state'] == 'occupancy':
        return f'{run["kept"]} kept problem' + ('s' if run['kept'] > 1 else '')
    return run['request'].replace('_', ' ')


def predicted() -> dict[tuple[str, str], float]:
    """Every row of the prediction table, in nanoseconds."""
    found = {}
    for plan, request, value, unit in re.findall(
            r'^\| (\w+) \| ([^|]+) \| ([\d.]+) (ns|us|ms) \|$', PREDICTIONS, re.M):
        found[plan, request] = float(value) * SCALE[unit]
    return found


def tail(entry: dict) -> str:
    low, high = ('no end' if entry[end] is None else duration(entry[end]['ns'])
                 for end in ('low', 'high'))
    return f'{duration(entry["ns"])} | {low} to {high}'


def median_row(plan: str, run: dict) -> str:
    guess, found = predicted()[plan, name(run)], run['summary']['p50']['ns']
    return f'| {name(run)} | {duration(guess)} | {duration(found)} | {found / guess:.2f} |'


def tail_row(run: dict) -> str:
    summary = run['summary']
    return (f'| {name(run)} | {summary["samples"]:,} | {tail(summary["p99"])} '
            f'| {tail(summary["p99.9"])} | {duration(summary["max"]["ns"])} |')


def tables(plan: str) -> list[str]:
    runs = PLANS[plan]['runs']
    return ['| Request | Predicted p50 | Measured p50 | Measured over predicted |',
            '|---|---|---|---|', *(median_row(plan, run) for run in runs), '',
            '| Request | Samples | p99 | Interval | p99.9 | Interval | Largest |',
            '|---|---|---|---|---|---|---|', *(tail_row(run) for run in runs)]


def part(plan: str) -> str:
    return SECTION.split(f'### {plan.capitalize()} calls\n', 1)[1].split('\n### ', 1)[0]


def test_check_mode_passes_on_the_recorded_run(capsys):
    assert lat.main(['--check', str(RESULTS)]) == 0, capsys.readouterr().err


def test_the_run_holds_every_predicted_request_and_no_other():
    assert list(PLANS) == ['warm', 'cold', 'occupancy']
    held = {(plan, name(run)) for plan, saved in PLANS.items() for run in saved['runs']}
    assert held | {('overhead', 'two counter reads')} == set(predicted())


def test_the_tables_are_the_saved_summaries():
    for plan in PLANS:
        lines = [line for line in part(plan).splitlines() if line.startswith('|')]
        assert lines == [line for line in tables(plan) if line]


def test_the_readme_sentence_says_no_more_than_the_saved_run():
    readme = re.sub(r'\s+', ' ', (ROOT / 'README.md').read_text(encoding='utf-8'))
    warm = PLANS['warm']['runs']
    medians = {kind: {run['summary']['p50']['ns'] for run in warm if run['kind'] == kind}
               for kind in ('dealer', 'hand')}
    assert [duration(ns) for ns in medians['dealer']] == ['40 ns']
    assert [duration(ns) for ns in medians['hand']] == ['50 ns']
    assert round(max(run['summary']['p99']['ns'] for run in warm)) == 90
    assert ('the median repeated call took 40 ns on the dealer and 50 ns on the hands, '
            'and the p99 was 90 ns or less on all six.') in readme


def test_the_prose_names_the_load_of_each_kept_plan():
    assert 'ran at 24.8, 21.8 and 15.4 percent' in TEXT

if __name__ == '__main__':
    for each in PLANS:
        print(f'### {each}', *tables(each), '', sep='\n')
