"""Set the predictions of the warm lookup model beside what the level plan measured.

`docs/latency-model.md` predicts the median and the 99th percentile of a warm
dealer lookup with the core's tables in each level of the memory hierarchy, from
three saved calibration runs of `bj_latency`. This script recomputes those
predictions from the runs, reads one saved level plan and writes both into a
results file with an interval for each measured percentile and the error of each
prediction.

    python tools/latency_model.py --build level.json \\
        --output docs/latency-model.json
    python tools/latency_model.py --check docs/latency-model.json

The calibration files are read from the folder of the results file. `--check`
recomputes every prediction from them, and every percentile, interval and error
from the histograms the results file holds. It also recomputes the latency each
probe found. It takes the probe's word that this latency fits its level.

Lookups made one after another are not independent samples, so the level plan
saves each cell in 32 consecutive blocks too. An interval comes from a block
bootstrap: draw 32 blocks with replacement, take the percentile of the samples in
them, repeat 1,000 times with a fixed seed and keep the middle 95 percent.

The error is the measured value over the predicted value less 1, in percent. A
positive error means the lookup took longer than the model said.
"""
from __future__ import annotations

import argparse
import json
import random
import sys
from fractions import Fraction
from pathlib import Path

if __package__:
    from tools.compiled_latency import (RATE_AGREEMENT, TOLERANCE, Histogram,
                                        histogram_problems, load, nearest_rank, same, to_ns,
                                        usable_rate)
else:
    from compiled_latency import (RATE_AGREEMENT, TOLERANCE, Histogram, histogram_problems,
                                  load, nearest_rank, same, to_ns, usable_rate)

RESULTS_SCHEMA = 1
CALIBRATION = {name: f'latency-calibration-{name}.json'
               for name in ('cachelat', 'mutex', 'scan')}
LEVELS = (1, 2, 3, 4)
KEPT = (1, 16, 64)
BLOCKS = 32
# The fewest samples that give a distribution free 95 percent interval on the
# 99.9th percentile an upper end.
MIN_SAMPLES = 3687
RESAMPLES = 1000
SEED = 20261227
QUANTILES = {'p50': Fraction(1, 2), 'p99': Fraction(99, 100)}
LARGE_ERROR = 25.0


def percentile_ns(pairs, q: Fraction, rate: float) -> float:
    hist = Histogram(pairs)
    return to_ns(hist.at_rank(nearest_rank(hist.total, q)), rate)


def predictions(calibration: dict) -> dict:
    """The predicted p50 and p99 of each cell, from the three calibration runs.

    p50 is two clock reads, the lock, the search and three dependent loads. p99
    adds the tail of the search and of one load, each the 99th percentile less
    the median of that step timed one at a time.
    """
    chase, mutex, scan = (calibration[name] for name in CALIBRATION)

    def median_and_tail(plan, histogram):
        rate = plan['clock']['ticks_per_second']
        median = percentile_ns(histogram, QUANTILES['p50'], rate)
        return median, percentile_ns(histogram, QUANTILES['p99'], rate) - median

    def step(plan, name, **wanted):
        found = [s for s in plan['steps']
                 if s['name'] == name and all(s[k] == v for k, v in wanted.items())]
        if len(found) != 1:
            raise ValueError(f'the calibration holds {len(found)} steps named {name} {wanted}')
        return found[0]

    clock, _ = median_and_tail(mutex, mutex['overhead']['histogram'])
    lock = step(mutex, 'lock')['ns_per_step'] - step(mutex, 'empty')['ns_per_step']
    empty = step(scan, 'empty')['ns_per_step']
    if len(chase['levels']) != len(LEVELS):
        raise ValueError(f'the calibration found {len(chase["levels"])} levels, not 4')
    cells = {}
    for level, found in zip(LEVELS, chase['levels']):
        _, load_tail = median_and_tail(chase, found['histogram'])
        for kept in KEPT:
            search = step(scan, 'search', kept=kept, position='random')
            _, search_tail = median_and_tail(scan, search['histogram'])
            p50 = (clock + lock + search['ns_per_step'] - empty
                   + 3 * found['ns_per_load'])
            cells[level, kept] = {'p50': p50, 'p99': p50 + search_tail + load_tail}
    return cells


def interval(blocks, q: Fraction, rate: float) -> tuple[float, float]:
    """The middle 95 percent of the percentile over resampled sets of blocks."""
    ticks = sorted({t for block in blocks for t, _ in block})
    where = {t: i for i, t in enumerate(ticks)}
    rows = []
    for block in blocks:
        row = [0] * len(ticks)
        for t, count in block:
            row[where[t]] = count
        rows.append(row)
    draw = random.Random(SEED)
    found = []
    for _ in range(RESAMPLES):
        chosen = [rows[int(draw.random() * len(rows))] for _ in rows]
        counts = [sum(column) for column in zip(*chosen)]
        rank = nearest_rank(sum(counts), q)
        running = 0
        for tick, count in zip(ticks, counts):
            running += count
            if running >= rank:
                found.append(tick)
                break
    found.sort()
    low = found[nearest_rank(RESAMPLES, Fraction(25, 1000)) - 1]
    high = found[nearest_rank(RESAMPLES, Fraction(975, 1000)) - 1]
    return to_ns(low, rate), to_ns(high, rate)


def level_problems(plan, calibration: dict) -> list[str]:
    """Why a saved level plan cannot be compared with the predictions."""
    if not isinstance(plan, dict) or plan.get('plan') != 'level':
        return ['the measurement is not a level plan']
    problems = []
    if plan.get('quick') is not False:
        problems.append('the level plan is a quick run, which times nothing to report')
    if plan['tolerance'] != TOLERANCE:
        problems.append(f'tolerance {plan["tolerance"]!r}, expected {TOLERANCE}')
    for name, other in calibration.items():
        for key in ('build', 'machine'):
            if plan[key] != other[key]:
                problems.append(f'the level plan and the {name} run differ in {key}')
    clock = plan['clock']
    rate = clock['ticks_per_second']
    if not usable_rate(rate):
        return problems + ['ticks_per_second is not a positive finite number']
    if clock['invariant'] is not True:
        problems.append('the counter of the level plan is not invariant')
    for name, other in calibration.items():
        theirs = other['clock']
        if (clock['name'] != theirs['name']
                or abs(rate / theirs['ticks_per_second'] - 1) > RATE_AGREEMENT):
            problems.append(f'the level plan and the {name} run differ in clock')
    probes = {probe['level']: probe for probe in plan['probes']}
    for level in LEVELS:
        if level not in probes or probes[level]['fits'] is not True:
            problems.append(f'no probe shows that the walk for level {level} reaches it')
            continue
        probe = probes[level]
        median = QUANTILES['p50']
        latency = ((percentile_ns(probe['histogram'], median, rate)
                    - percentile_ns(plan['overhead']['histogram'], median, rate))
                   / probe['loads'])
        # The harness does the same sum in another order, so the last digits may differ.
        if not abs(latency - probe['ns_per_load']) <= 1e-9 * abs(latency):
            problems.append(f'the probe of level {level} says {probe["ns_per_load"]} ns a load, '
                            f'its histogram says {latency}')
    seen = [(run['level'], run['kept']) for run in plan['runs']]
    if sorted(seen) != [(level, kept) for level in LEVELS for kept in KEPT]:
        return problems + ['the runs are not the 12 cells of 4 levels at 1, 16 and 64 kept']
    for run in plan['runs']:
        where = f'level {run["level"]} kept {run["kept"]}'
        probe = probes.get(run['level'], {})
        if run['walk_bytes'] != probe.get('walk_bytes'):
            problems.append(f'{where}: the walk is not the one its level was probed with')
        if run['samples'] < MIN_SAMPLES:
            problems.append(f'{where}: {run["samples"]} samples, fewer than {MIN_SAMPLES}')
        if run['values_checked'] < 1 or not 0 <= run['largest_difference'] <= TOLERANCE:
            problems.append(f'{where}: the values were not all equal to the reference')
        broken = histogram_problems(where, run['histogram'], run['samples'])
        blocks = run.get('blocks')
        if not isinstance(blocks, list) or len(blocks) != BLOCKS:
            broken.append(f'{where}: not saved in {BLOCKS} blocks, so no interval can account '
                          'for the dependence between samples')
        else:
            total: dict = {}
            for i, block in enumerate(blocks):
                count = sum(pair[1] for pair in block)
                n = run['samples']
                if count != (i + 1) * n // BLOCKS - i * n // BLOCKS:
                    broken.append(f'{where} block {i}: not one of {BLOCKS} consecutive parts of '
                                  'equal size')
                broken += histogram_problems(f'{where} block {i}', block, count)
                for tick, many in block:
                    total[tick] = total.get(tick, 0) + many
            if [list(pair) for pair in sorted(total.items())] != run['histogram']:
                broken.append(f'{where}: the blocks do not add up to the histogram')
        problems += broken
    return problems


def compare(plan: dict, calibration: dict) -> list[dict]:
    """One row for each cell: predicted, measured with its interval, and error."""
    predicted = predictions(calibration)
    rate = plan['clock']['ticks_per_second']
    cells = []
    for run in sorted(plan['runs'], key=lambda r: (r['level'], r['kept'])):
        cell = {'level': run['level'], 'kept': run['kept'], 'samples': run['samples']}
        for name, q in QUANTILES.items():
            expected = predicted[run['level'], run['kept']][name]
            measured = percentile_ns(run['histogram'], q, rate)
            low, high = interval(run['blocks'], q, rate)
            cell[name] = {'predicted_ns': expected, 'measured_ns': measured,
                          'low_ns': low, 'high_ns': high,
                          'error_percent': 100 * (measured / expected - 1)}
        cells.append(cell)
    return cells


def build_results(plan: dict, calibration: dict) -> dict:
    return {'results_schema': RESULTS_SCHEMA, 'resamples': RESAMPLES, 'seed': SEED,
            'calibration': CALIBRATION, 'cells': compare(plan, calibration), 'level': plan}


def large_errors(results: dict) -> list[str]:
    """The cells whose error the page has to explain or call not explained."""
    return [f'level {cell["level"]} kept {cell["kept"]} {name}: '
            f'{cell[name]["error_percent"]:+.0f} percent'
            for cell in results['cells'] for name in QUANTILES
            if abs(cell[name]['error_percent']) > LARGE_ERROR]


def cell_differences(found, wanted) -> list[str]:
    if not isinstance(found, list) or len(found) != len(wanted):
        return [f'the file does not hold {len(wanted)} cells']
    problems = []
    for have, want in zip(found, wanted):
        where = f'level {want["level"]} kept {want["kept"]}'
        for key in ('level', 'kept', 'samples'):
            if have.get(key) != want[key]:
                problems.append(f'{where}: {key} is {have.get(key)!r}, recomputed {want[key]!r}')
        for name in QUANTILES:
            for key, value in want[name].items():
                held = have.get(name, {}).get(key)
                if not isinstance(held, (int, float)) or not same(held, value):
                    problems.append(f'{where}: {name} {key} is {held!r}, recomputed {value!r}')
    return problems


def check(data, calibration: dict) -> list[str]:
    """Every problem found in a results file. An empty list means it holds."""
    if not isinstance(data, dict) or data.get('results_schema') != RESULTS_SCHEMA:
        return [f'not a results file of schema {RESULTS_SCHEMA}']
    for key, want in (('resamples', RESAMPLES), ('seed', SEED), ('calibration', CALIBRATION)):
        if data.get(key) != want:
            return [f'{key} is {data.get(key)!r}, expected {want!r}']
    try:
        problems = level_problems(data.get('level'), calibration)
        if problems:
            return problems
        return cell_differences(data.get('cells'), compare(data['level'], calibration))
    except (KeyError, TypeError, ValueError, AttributeError, IndexError) as error:
        return [f'malformed, {type(error).__name__}: {error}']


def read_calibration(folder: Path):
    found = {name: load(folder / file) for name, file in CALIBRATION.items()}
    return None if any(plan is None for plan in found.values()) else found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description='Compare the latency model with a saved level plan.')
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--build', type=Path, metavar='LEVEL', help='a saved level plan')
    mode.add_argument('--check', type=Path, metavar='RESULTS', help='a results file to check')
    parser.add_argument('--output', type=Path, help='where --build writes the file')
    args = parser.parse_args(argv)
    if args.build and not args.output:
        parser.error('--build needs --output')

    data = load(args.check or args.build)
    calibration = read_calibration((args.check or args.output).parent)
    if data is None or calibration is None:
        return 1
    if args.check:
        results, problems = data, check(data, calibration)
    else:
        try:
            problems = level_problems(data, calibration)
            results = None if problems else build_results(data, calibration)
        except (KeyError, TypeError, ValueError, AttributeError, IndexError) as error:
            problems = [f'malformed, {type(error).__name__}: {error}']
    for problem in problems:
        print(problem, file=sys.stderr)
    if problems:
        print(f'{len(problems)} problems', file=sys.stderr)
        return 1
    if args.check:
        print(f'{args.check}: every prediction, percentile, interval and error agrees')
    else:
        args.output.write_text(json.dumps(results, separators=(',', ':')) + '\n',
                               encoding='utf-8')
        print(f'saved {args.output}')
    for line in large_errors(results):
        print(f'over {LARGE_ERROR:.0f} percent: {line}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
