"""Summarize and check the samples `bj_latency` saves.

`bj_latency`, the native timing harness in `compiled_core/latency`, times one
call per sample with the processor's counter and saves, for every request, a
histogram of the tick counts it saw. A histogram of ticks holds every sample
except the order they came in, so every percentile can be recomputed from it
exactly. This script turns saved plans into one results file and checks that
file again later.

A results file holds a list of plans. Each plan is the harness's own output,
with one `summary` added to the overhead run and to every request run:

    samples   how many calls were timed
    p50, p99, p99.9
              the value of the sample at rank ceil(q * n) once the samples
              are sorted, in ticks and in nanoseconds
    p99, p99.9 also hold `low` and `high`, a 95 percent interval for that
              percentile from the order statistics of the sample, and
    max       the largest sample

An interval with no end on one side says so with `null`. That happens when the
rank the interval needs lies below the first sample or past the last, which is
what a tail percentile of a short run does. The counter advances a few ticks at
a time, so many samples tie. A tie changes nothing here, because a rank picks
a value from the cumulative counts of the histogram.

The interval is distribution free. It uses the ranks

    low  = floor(n q - z sqrt(n q (1 - q)))
    high = ceil(n q + z sqrt(n q (1 - q))) + 1

with z the 97.5 percent point of the normal distribution, and reports the
samples at those ranks. It treats the samples as independent and identically
distributed, which a closed loop of single calls only approximates. The page
that reports a recorded run says so.

    python tools/compiled_latency.py --summarize warm.json cold.json \\
        --output docs/compiled-latency.json
    python tools/compiled_latency.py --check docs/compiled-latency.json

`--check` reads the file with no help from the harness. It checks the shape of
every field, that every histogram adds up to the sample count it names, that
no value the core returned differed from the Python reference by more than
`1e-12`, that every plan comes from one build, one machine and one clock with
measured rates that agree within one part in 10,000, that each warm and
occupancy run holds at least `--min-warm` samples, and that every summary
equals the one it computes from the histogram now. It does not compare the
smallest advance the plans saw. A changed histogram or a
changed percentile fails the check. A change to a histogram that moves no
reported number, such as one sample from a bin to its neighbour far below the
percentiles, still adds up and is not caught, because the summary is all the
file promises.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from fractions import Fraction
from pathlib import Path

RESULTS_SCHEMA = 1
HARNESS_SCHEMA = 1
TOLERANCE = 1e-12
MIN_WARM = 1_000_000
# How far apart the measured rates of two plans may lie, as a fraction. A rate
# off by this much moves a 100 ns reading by 0.01 ns.
RATE_AGREEMENT = 1e-4
Z = 1.959963984540054
CONFIDENCE = 0.95
PLANS = ('overhead', 'warm', 'cold', 'occupancy')
STATES = {'warm', 'cold', 'occupancy', 'overhead'}
KINDS = {'dealer', 'hand', 'none'}
QUANTILES = {'p50': Fraction(1, 2), 'p99': Fraction(99, 100), 'p99.9': Fraction(999, 1000)}
INTERVAL_OF = ('p99', 'p99.9')
METHOD = ('order statistics, ranks floor(n q - z s) and ceil(n q + z s) + 1 with '
          's = sqrt(n q (1 - q)) and z = 1.959963984540054, null past either end')


class Histogram:
    """The samples of one run, as sorted ticks with the count of each."""

    def __init__(self, pairs):
        self.ticks = [t for t, _ in pairs]
        self.counts = [c for _, c in pairs]
        self.total = sum(self.counts)
        self.cumulative = []
        running = 0
        for count in self.counts:
            running += count
            self.cumulative.append(running)

    def at_rank(self, rank: int) -> int:
        """The sample at a 1 based rank among the sorted samples."""
        if not 1 <= rank <= self.total:
            raise ValueError(f'rank {rank} is outside 1 to {self.total}')
        low, high = 0, len(self.cumulative) - 1
        while low < high:
            middle = (low + high) // 2
            if self.cumulative[middle] >= rank:
                high = middle
            else:
                low = middle + 1
        return self.ticks[low]


def nearest_rank(n: int, q: Fraction) -> int:
    """ceil(q n), at least 1, in exact arithmetic."""
    return max(1, -((-q.numerator * n) // q.denominator))


def interval_ranks(n: int, q: Fraction) -> tuple[int, int]:
    """The 1 based ranks of the two ends. Either may fall outside 1 to n."""
    spread = Z * math.sqrt(n * float(q) * (1 - float(q)))
    centre = n * float(q)
    return math.floor(centre - spread), math.ceil(centre + spread) + 1


def to_ns(ticks: int, ticks_per_second: float) -> float:
    return ticks * 1e9 / ticks_per_second


def summarize_run(pairs, ticks_per_second: float) -> dict:
    """Every number the results file reports for one run."""
    hist = Histogram(pairs)
    n = hist.total
    summary: dict = {'samples': n}
    for name, q in QUANTILES.items():
        ticks = hist.at_rank(nearest_rank(n, q))
        entry = {'ticks': ticks, 'ns': to_ns(ticks, ticks_per_second)}
        if name in INTERVAL_OF:
            low_rank, high_rank = interval_ranks(n, q)
            for end, rank in (('low', low_rank), ('high', high_rank)):
                inside = 1 <= rank <= n
                found = hist.at_rank(rank) if inside else None
                entry[end] = ({'ticks': found, 'ns': to_ns(found, ticks_per_second)}
                              if inside else None)
        summary[name] = entry
    biggest = hist.ticks[-1]
    summary['max'] = {'ticks': biggest, 'ns': to_ns(biggest, ticks_per_second)}
    return summary


def add_summaries(plan: dict) -> dict:
    """The plan as the harness wrote it, plus a summary on every run."""
    rate = plan['clock']['ticks_per_second']
    done = json.loads(json.dumps(plan))
    done['overhead']['summary'] = summarize_run(plan['overhead']['histogram'], rate)
    for run in done['runs']:
        run['summary'] = summarize_run(run['histogram'], rate)
    return done


def build_results(plans: list[dict]) -> dict:
    return {
        'results_schema': RESULTS_SCHEMA,
        'confidence': CONFIDENCE,
        'interval_method': METHOD,
        'plans': [add_summaries(plan) for plan in plans],
    }


def to_text(results: dict) -> str:
    """The results as JSON with each histogram on one line, so the file stays short."""
    held = json.loads(json.dumps(results))
    lines = []
    for plan in held['plans']:
        for run in (plan['overhead'], *plan['runs']):
            lines.append(json.dumps(run['histogram']))
            run['histogram'] = f'histogram {len(lines) - 1}'
    text = json.dumps(held, indent=1) + '\n'
    # Only the value of a histogram field is replaced. The quotes in the pattern
    # cannot occur inside a JSON string, where they are escaped.
    return re.sub(r'"histogram": "histogram (\d+)"',
                  lambda found: f'"histogram": {lines[int(found[1])]}', text)


def same(a: float, b: float) -> bool:
    return math.isclose(a, b, rel_tol=1e-12, abs_tol=0.0)


def whole(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def usable_rate(value) -> bool:
    """A positive number that a float can hold."""
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and 0 < value <= sys.float_info.max)


def histogram_problems(where: str, histogram, claimed: int) -> list[str]:
    if not isinstance(histogram, list) or not histogram:
        return [f'{where}: the histogram is missing or empty']
    problems = []
    previous = -1
    total = 0
    for pair in histogram:
        if (not isinstance(pair, list) or len(pair) != 2
                or not whole(pair[0]) or not whole(pair[1])):
            return problems + [f'{where}: a histogram entry is not a pair of whole numbers']
        if pair[0] < 0 or pair[1] < 1:
            problems.append(f'{where}: a histogram entry has a negative tick or a count below 1')
        if pair[0] <= previous:
            problems.append(f'{where}: the histogram ticks are not strictly increasing')
        previous = pair[0]
        total += pair[1]
    if total != claimed:
        problems.append(f'{where}: the counts add to {total} but the run names {claimed} samples')
    return problems


def summary_problems(where: str, summary, pairs, rate: float) -> list[str]:
    if not isinstance(summary, dict):
        return [f'{where}: the summary is missing']
    expected = summarize_run(pairs, rate)
    problems = []

    def compare(path: str, found, wanted) -> None:
        if isinstance(wanted, dict):
            if not isinstance(found, dict) or set(found) != set(wanted):
                problems.append(f'{where}: {path} has the wrong fields')
                return
            for key in wanted:
                compare(f'{path}.{key}', found[key], wanted[key])
        elif wanted is None or found is None:
            if found is not wanted:
                problems.append(f'{where}: {path} is {found!r}, recomputed {wanted!r}')
        elif isinstance(wanted, float):
            if not isinstance(found, (int, float)) or not same(found, wanted):
                problems.append(f'{where}: {path} is {found!r}, recomputed {wanted!r}')
        elif found != wanted or not whole(found):
            problems.append(f'{where}: {path} is {found!r}, recomputed {wanted!r}')

    compare('summary', summary, expected)
    return problems


def plan_problems(index: int, plan, min_warm: int) -> list[str]:
    where = f'plan {index}'
    if not isinstance(plan, dict):
        return [f'{where}: not an object']
    needed = ('schema', 'plan', 'build', 'machine', 'clock', 'tolerance', 'seed',
              'overhead', 'runs')
    missing = [key for key in needed if key not in plan]
    if missing:
        return [f'{where}: missing {", ".join(missing)}']
    problems = []
    if plan['schema'] != HARNESS_SCHEMA:
        problems.append(f'{where}: harness schema {plan["schema"]!r}, expected {HARNESS_SCHEMA}')
    if plan['plan'] not in PLANS:
        problems.append(f'{where}: unknown plan {plan["plan"]!r}')
    where = f'plan {plan["plan"]}'
    clock = plan['clock']
    for key in ('name', 'invariant', 'ticks_per_second', 'smallest_advance_ticks'):
        if not isinstance(clock, dict) or key not in clock:
            return problems + [f'{where}: the clock lacks {key}']
    rate = clock['ticks_per_second']
    if not usable_rate(rate):
        return problems + [f'{where}: ticks_per_second is not a positive finite number']
    if clock['invariant'] is not True:
        problems.append(f'{where}: the counter is not invariant')
    if not whole(clock['smallest_advance_ticks']) or clock['smallest_advance_ticks'] < 1:
        problems.append(f'{where}: smallest_advance_ticks is not a whole number of at least 1')
    if plan['tolerance'] != TOLERANCE:
        problems.append(f'{where}: tolerance {plan["tolerance"]!r}, expected {TOLERANCE}')
    for key in ('build', 'machine'):
        if not isinstance(plan[key], dict) or not all(isinstance(v, str) and v
                                                      for v in plan[key].values()):
            problems.append(f'{where}: {key} must hold nonempty strings')

    overhead = plan['overhead']
    if not isinstance(overhead, dict) or not whole(overhead.get('samples')):
        return problems + [f'{where}: the overhead run is malformed']
    problems += histogram_problems(f'{where} overhead', overhead.get('histogram'),
                                   overhead['samples'])
    if not problems:
        problems += summary_problems(f'{where} overhead', overhead.get('summary'),
                                     overhead['histogram'], rate)

    runs = plan['runs']
    if not isinstance(runs, list) or not runs:
        return problems + [f'{where}: no runs']
    seen = set()
    for run in runs:
        fields = ('request', 'kind', 'state', 'kept', 'samples', 'values_checked',
                  'largest_difference', 'histogram')
        if not isinstance(run, dict) or any(key not in run for key in fields):
            problems.append(f'{where}: a run lacks one of {", ".join(fields)}')
            continue
        if (not isinstance(run['request'], str) or not isinstance(run['kind'], str)
                or not isinstance(run['state'], str) or not whole(run['kept'])):
            problems.append(f'{where}: a run has a request, kind or state that is not text '
                            'or a kept count that is not a whole number')
            continue
        name = f'{where} {run["state"]} {run["request"]} kept {run["kept"]}'
        if (run['request'], run['state'], run['kept']) in seen:
            problems.append(f'{name}: appears twice')
        seen.add((run['request'], run['state'], run['kept']))
        if run['kind'] not in KINDS or run['state'] not in STATES:
            problems.append(f'{name}: unknown kind or state')
        if plan['plan'] in ('warm', 'cold', 'occupancy') and run['state'] != plan['plan']:
            problems.append(f'{name}: a {plan["plan"]} plan holds a {run["state"]} run')
        if not whole(run['samples']) or run['samples'] < 1:
            problems.append(f'{name}: samples is not a whole number of at least 1')
            continue
        if not whole(run['values_checked']) or run['values_checked'] < 1:
            problems.append(f'{name}: no value was checked against the reference')
        gap = run['largest_difference']
        if (not isinstance(gap, (int, float)) or isinstance(gap, bool)
                or not math.isfinite(gap) or not 0 <= gap <= TOLERANCE):
            problems.append(f'{name}: the largest difference from the reference is '
                            f'{run["largest_difference"]!r}, above {TOLERANCE}')
        if run['state'] in ('warm', 'occupancy') and run['samples'] < min_warm:
            problems.append(f'{name}: {run["samples"]} samples, fewer than {min_warm}')
        before = len(problems)
        problems += histogram_problems(name, run['histogram'], run['samples'])
        if len(problems) == before:
            problems += summary_problems(name, run.get('summary'), run['histogram'], rate)
    return problems


def check(data, min_warm: int = MIN_WARM) -> list[str]:
    """Every problem found in a results file. An empty list means it holds."""
    if not isinstance(data, dict):
        return ['the file is not a JSON object']
    problems = []
    if data.get('results_schema') != RESULTS_SCHEMA:
        return [f'results_schema is {data.get("results_schema")!r}, expected {RESULTS_SCHEMA}']
    if data.get('confidence') != CONFIDENCE:
        problems.append(f'confidence is {data.get("confidence")!r}, expected {CONFIDENCE}')
    if data.get('interval_method') != METHOD:
        problems.append('interval_method does not name the method this script computes')
    plans = data.get('plans')
    if not isinstance(plans, list) or not plans:
        return problems + ['the file holds no plans']
    names = [plan.get('plan') if isinstance(plan, dict) and isinstance(plan.get('plan'), str)
             else None for plan in plans]
    if len(set(names)) != len(names):
        problems.append('a plan appears twice')
    for index, plan in enumerate(plans):
        try:
            problems += plan_problems(index, plan, min_warm)
        except (KeyError, TypeError, ValueError, AttributeError, IndexError) as error:
            problems.append(f'plan {index}: malformed, {type(error).__name__}: {error}')
    firsts = [plan for plan in plans if isinstance(plan, dict)]
    for key in ('build', 'machine'):
        if len({json.dumps(plan.get(key), sort_keys=True) for plan in firsts}) > 1:
            problems.append(f'the plans do not share one {key}')
    clocks = [plan['clock'] for plan in firsts if isinstance(plan.get('clock'), dict)]
    if len({json.dumps([clock.get('name'), clock.get('invariant')]) for clock in clocks}) > 1:
        problems.append('the plans do not share one clock')
    # Every run of the harness measures the rate and the smallest advance again,
    # so neither has to be equal in plans of one machine. The advance is not
    # compared, because no reported number depends on it.
    rates = [clock['ticks_per_second'] for clock in clocks
             if usable_rate(clock.get('ticks_per_second'))]
    if rates and max(rates) > min(rates) * (1 + RATE_AGREEMENT):
        problems.append(f'the plans measured ticks_per_second from {min(rates)} to {max(rates)}, '
                        f'further apart than {RATE_AGREEMENT} of the lowest')
    return problems


def load(path: Path):
    """The JSON in a file, or None after saying on stderr why it could not be read."""
    try:
        with path.open(encoding='utf-8') as handle:
            return json.load(handle)
    except (OSError, ValueError) as error:
        print(f'{path}: cannot be read as JSON, {type(error).__name__}: {error}', file=sys.stderr)
        return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description='Summarize the plans bj_latency saved, or check a results file.')
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--summarize', nargs='+', type=Path, metavar='PLAN',
                      help='saved plans to combine into one results file')
    mode.add_argument('--check', type=Path, metavar='RESULTS',
                      help='a results file to check from its histograms')
    parser.add_argument('--output', type=Path, help='where --summarize writes the file')
    parser.add_argument('--min-warm', type=int, default=MIN_WARM,
                        help='fewest samples a warm or occupancy run may hold '
                             f'(default {MIN_WARM})')
    args = parser.parse_args(argv)

    if args.check:
        data = load(args.check)
        if data is None:
            return 1
        problems = check(data, args.min_warm)
        for problem in problems:
            print(problem, file=sys.stderr)
        if problems:
            print(f'{args.check}: {len(problems)} problems', file=sys.stderr)
            return 1
        print(f'{args.check}: every histogram, percentile and interval agrees')
        return 0

    if not args.output:
        parser.error('--summarize needs --output')
    plans = [load(path) for path in args.summarize]
    if any(plan is None for plan in plans):
        return 1
    try:
        results = build_results(plans)
    except (KeyError, TypeError, ValueError, AttributeError, IndexError) as error:
        print(f'a file is not a plan bj_latency saved, {type(error).__name__}: {error}',
              file=sys.stderr)
        return 1
    problems = check(results, args.min_warm)
    if problems:
        for problem in problems:
            print(problem, file=sys.stderr)
        print('nothing was written', file=sys.stderr)
        return 1
    args.output.write_text(to_text(results), encoding='utf-8')
    print(f'saved {args.output}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
