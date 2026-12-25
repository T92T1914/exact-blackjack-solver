"""The runs that time the core with and without its size flag, and their section.

`BJ_CORE_SIZE_FLAGS=OFF` builds `bj_core` without its size flag. One turn built
the harness both ways and ran the warm and cold plans twice for each build.
These tests run the check mode on the four saved files, hold the builds to that
one difference and compare the section with what was saved. They need neither
the core nor a compiler.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from tools import compiled_latency as lat

ROOT = Path(__file__).resolve().parents[1]
ORDER = (('flag', 1), ('no-flag', 1), ('no-flag', 2), ('flag', 2))
FILES = {key: ROOT / f'docs/compiled-latency-size-{key[0]}-{key[1]}.json' for key in ORDER}
SAVED = {key: {plan['plan']: plan for plan in json.loads(path.read_text(encoding='utf-8'))['plans']}
         for key, path in FILES.items()}
LOAD = json.loads((ROOT / 'docs/compiled-latency-size-load.json').read_text(encoding='utf-8'))
PAGE = (ROOT / 'docs/compiled-core.md').read_text(encoding='utf-8')
SECTION = PAGE.split('## The size flag\n', 1)[1].split('\n## ', 1)[0]
TEXT = re.sub(r'\s+', ' ', SECTION)


def duration(ns: float) -> str:
    """Three significant figures, or whole clock steps below a microsecond."""
    for unit, scale in (('ms', 1e6), ('us', 1e3)):
        if ns >= scale:
            return f'{ns / scale:.3g} {unit}'
    return f'{ns:.0f} ns'


def medians(plan: str, index: int) -> dict[tuple[str, int], float]:
    found = {key: SAVED[key][plan]['runs'][index]['summary']['p50']['ns'] for key in ORDER}
    # A warm median is a few whole clock steps of about 10 ns, and each run
    # measures the rate again, so equal tick counts differ in far decimals.
    return {key: round(value, -1) if plan == 'warm' else value for key, value in found.items()}


def requests(plan: str) -> list[str]:
    return [run['request'] for run in SAVED['flag', 1][plan]['runs']]


def table(plan: str) -> list[str]:
    rows = ['| Request | Flag, first | No flag, first | No flag, second | Flag, second |',
            '|---|---|---|---|---|']
    for index, request in enumerate(requests(plan)):
        values = medians(plan, index)
        rows.append(f'| {request.replace("_", " ")} | '
                    + ' | '.join(duration(values[key]) for key in ORDER) + ' |')
    return rows


def test_check_mode_passes_on_all_four_files(capsys):
    for path in FILES.values():
        assert lat.main(['--check', str(path)]) == 0, capsys.readouterr().err


def test_the_builds_differ_in_the_size_flag_alone():
    builds = {key: saved['warm']['build'] for key, saved in SAVED.items()}
    flagged, plain = builds['flag', 1], builds['no-flag', 1]
    assert builds['flag', 2] == flagged and builds['no-flag', 2] == plain
    assert flagged['core_options'] == '/Os ' + plain['core_options']
    assert {**flagged, 'core_options': ''} == {**plain, 'core_options': ''}


def test_the_tables_are_the_saved_medians():
    for plan in ('warm', 'cold'):
        part = SECTION.split(f'### {plan.capitalize()} medians\n', 1)[1].split('\n### ', 1)[0]
        assert [line for line in part.splitlines() if line.startswith('|')] == table(plan)


def test_the_count_of_separated_medians():
    faster = {'flag': 0, 'no-flag': 0, 'neither': 0}
    for plan in ('warm', 'cold'):
        for index in range(len(requests(plan))):
            v = medians(plan, index)
            a, b = ([v[name, 1], v[name, 2]] for name in ('flag', 'no-flag'))
            faster['flag' if max(a) < min(b) else 'no-flag' if max(b) < min(a) else 'neither'] += 1
    assert faster == {'flag': 2, 'no-flag': 4, 'neither': 6}
    assert ('Of the twelve medians, both runs without the flag were faster than both runs '
            'with it on four, slower on two, and on six the two builds overlapped.') in TEXT


def test_the_hands_named_in_the_section():
    soft = requests('cold').index('soft_18_against_9')
    cold = medians('cold', soft)
    closest = max(cold['no-flag', 1], cold['no-flag', 2]), min(cold['flag', 1], cold['flag', 2])
    assert [f'{ns / 1e6:.3f}' for ns in closest] == ['1.830', '1.833']
    assert 'took 1.830 ms and the faster run with it 1.833 ms' in TEXT
    for plan in ('warm', 'cold'):
        v = medians(plan, requests(plan).index('soft_18_against_9'))
        assert max(v['no-flag', 1], v['no-flag', 2]) < min(v['flag', 1], v['flag', 2])
    hard = medians('cold', requests('cold').index('hard_5_against_2'))
    assert hard['no-flag', 1] < hard['flag', 1] and hard['no-flag', 2] > hard['flag', 2]


def test_the_misses_of_the_prediction():
    warm = cold = 0
    for plan in ('warm', 'cold'):
        for index in range(len(requests(plan))):
            v = medians(plan, index)
            for turn in (1, 2):
                flag, plain = v['flag', turn], v['no-flag', turn]
                if plan == 'warm':
                    warm += abs(plain - flag) > 10
                else:
                    cold += abs(plain / flag - 1) > 0.15
    assert (warm, cold) == (2, 4)
    assert 'two warm pairs of twelve were two steps apart' in TEXT
    assert 'four cold pairs of twelve differed by more than 15 percent' in TEXT


def test_one_build_moved_as_much_between_its_own_runs():
    spread = {}
    for name in ('flag', 'no-flag'):
        spread[name] = max(max(v[name, 1], v[name, 2]) / min(v[name, 1], v[name, 2]) - 1
                           for v in (medians('cold', i) for i in range(len(requests('cold')))))
    assert (round(100 * spread['flag']), round(100 * spread['no-flag'])) == (29, 49)
    assert 'by up to 29 percent with the flag and 49 percent without it' in TEXT


def test_the_prose_is_the_saved_load_record():
    assert f'`{LOAD["revision"]}`' in SECTION
    assert [(t['plan'], t['build'], t['turn']) for t in LOAD['tries']] == [
        (plan, *key) for plan in ('warm', 'cold') for key in ORDER]
    assert all(t['kept'] and t['mean_load'] <= 30 for t in LOAD['tries'])
    loads = [t['mean_load'] for t in LOAD['tries']]
    assert f'between {min(loads)} and {max(loads)} percent' in TEXT
