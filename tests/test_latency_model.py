"""`tools/latency_model.py` against the saved calibration and planted level plans.

The level plans here are made up, so no number in them is a measurement. The
calibration files are the committed ones, and the predictions they give have to
equal the table of `docs/latency-model.md`, which was committed before any level
plan was timed.
"""
import copy
import json
import re
import shutil
from fractions import Fraction
from pathlib import Path

import pytest

from tools import latency_model as model

ROOT = Path(__file__).resolve().parents[1]
CALIBRATION = model.read_calibration(ROOT / 'docs')
RATE = CALIBRATION['cachelat']['clock']['ticks_per_second']


def planted_plan():
    """A level plan with 12 cells of 3,840 made up samples each, in 32 blocks."""
    block = [[210, 60], [252, 58], [420, 2]]
    histogram = [[tick, count * model.BLOCKS] for tick, count in block]
    first = CALIBRATION['cachelat']
    return {
        'plan': 'level', 'quick': False, 'tolerance': 1e-12,
        'build': first['build'], 'machine': first['machine'],
        'clock': dict(first['clock']),
        'overhead': {'histogram': [[84, 5]]},
        'probes': [{'level': level, 'fits': True, 'loads': 64, 'walk_bytes': 4096 * level,
                    'histogram': [[924, 5]], 'ns_per_load': (924 - 84) * 1e9 / RATE / 64}
                   for level in model.LEVELS],
        'runs': [{'level': level, 'kept': kept, 'samples': 3840, 'values_checked': 7,
                  'largest_difference': 0, 'histogram': copy.deepcopy(histogram),
                  'walk_bytes': 4096 * level,
                  'blocks': [copy.deepcopy(block) for _ in range(model.BLOCKS)]}
                 for level in model.LEVELS for kept in model.KEPT],
    }


def test_the_predictions_of_the_page_come_from_the_saved_calibration():
    page = (ROOT / 'docs/latency-model.md').read_text(encoding='utf-8')
    rows = re.findall(r'^\| (first|second|third|memory) \| (\d+) \| ([\d.]+) ns \| '
                      r'([\d.]+) ns \|$', page, re.MULTILINE)
    levels = {'first': 1, 'second': 2, 'third': 3, 'memory': 4}
    cells = model.predictions(CALIBRATION)
    assert len(rows) == len(cells) == 12
    for level, kept, p50, p99 in rows:
        cell = cells[levels[level], int(kept)]
        assert (f'{cell["p50"]:.1f}', f'{cell["p99"]:.1f}') == (p50, p99), (level, kept)


def test_a_planted_plan_builds_and_checks():
    plan = planted_plan()
    assert model.level_problems(plan, CALIBRATION) == []
    results = model.build_results(plan, CALIBRATION)
    assert model.check(results, CALIBRATION) == []
    cell = results['cells'][0]
    assert cell['p50']['measured_ns'] == pytest.approx(210 * 1e9 / RATE)
    assert cell['p99']['measured_ns'] == pytest.approx(420 * 1e9 / RATE)
    assert cell['p50']['error_percent'] == pytest.approx(
        100 * (cell['p50']['measured_ns'] / cell['p50']['predicted_ns'] - 1))
    # 50 ns measured against 344.2 ns predicted from memory is one the page owes.
    assert any(line.startswith('level 4 kept 1 p50') for line in model.large_errors(results))


def test_the_interval_resamples_blocks_and_not_samples():
    # 13 of 32 blocks are slow, so 41 percent of the samples are. Drawing single
    # samples would put both ends of the median at 100 ticks. Drawing blocks
    # reaches 200 often enough to move the upper end.
    blocks = [[[200 if i < 13 else 100, 100]] for i in range(model.BLOCKS)]
    low, high = model.interval(blocks, Fraction(1, 2), RATE)
    assert (low, high) == pytest.approx((100 * 1e9 / RATE, 200 * 1e9 / RATE))


@pytest.mark.parametrize('field', ['predicted_ns', 'measured_ns', 'low_ns', 'high_ns',
                                   'error_percent'])
def test_check_refuses_an_altered_number(field):
    results = model.build_results(planted_plan(), CALIBRATION)
    results['cells'][5]['p99'][field] += 0.5
    assert any(field in problem for problem in model.check(results, CALIBRATION))


def short_cell(plan):
    run = plan['runs'][0]
    run['samples'] = model.MIN_SAMPLES - 1
    run['histogram'] = [[210, run['samples']]]


def uneven_blocks(plan):
    run = plan['runs'][0]
    run['blocks'] = [[[210, 1]] for _ in range(model.BLOCKS - 1)]
    run['blocks'].append([[210, run['samples'] - model.BLOCKS + 1]])
    run['histogram'] = [[210, run['samples']]]


@pytest.mark.parametrize('change, words', [
    (short_cell, 'fewer than 3687'),
    (lambda p: p['runs'][0].pop('blocks'), 'dependence between samples'),
    (lambda p: p['runs'][0].update(blocks=[p['runs'][0]['histogram']]),
     'dependence between samples'),
    (lambda p: p['runs'][0]['blocks'][3][0].__setitem__(1, 61), 'do not add up'),
    (lambda p: p['runs'].pop(), '12 cells'),
    (uneven_blocks, 'consecutive parts of equal size'),
    (lambda p: p['clock'].update(ticks_per_second=0), 'positive finite'),
    (lambda p: p['clock'].update(ticks_per_second=RATE * 2), 'differ in clock'),
    (lambda p: p['clock'].update(invariant=False), 'not invariant'),
    (lambda p: p['probes'][1].update(ns_per_load=1.0), 'its histogram says'),
    (lambda p: p['runs'][0].update(walk_bytes=1), 'probed with'),
    (lambda p: p['probes'][2].update(fits=False), 'level 3 reaches it'),
    (lambda p: p.update(quick=True), 'quick run'),
    (lambda p: p.update(machine={'cpu': 'another'}), 'differ in machine'),
    (lambda p: p['runs'][0].update(largest_difference=1e-9), 'equal to the reference'),
])
def test_a_level_plan_that_cannot_be_compared_is_refused(change, words):
    plan = planted_plan()
    change(plan)
    assert any(words in problem for problem in model.level_problems(plan, CALIBRATION))


def test_the_command_writes_a_file_its_check_accepts(tmp_path, capsys):
    for name in model.CALIBRATION.values():
        shutil.copy(ROOT / 'docs' / name, tmp_path / name)
    level = tmp_path / 'level.json'
    level.write_text(json.dumps(planted_plan()), encoding='utf-8')
    out = tmp_path / 'latency-model.json'
    assert model.main(['--build', str(level), '--output', str(out)]) == 0
    assert model.main(['--check', str(out)]) == 0
    held = json.loads(out.read_text(encoding='utf-8'))
    held['cells'][0]['p50']['predicted_ns'] += 1
    out.write_text(json.dumps(held), encoding='utf-8')
    assert model.main(['--check', str(out)]) == 1
    assert 'predicted_ns' in capsys.readouterr().err
