"""Time the Python route and the compiled core on the same named requests.

Six requests are named. Three ask for the dealer distribution after the peek
and three ask for the stand, hit and double values of one two card hand, all
from a fresh six deck shoe less the cards named, under the default rules. No
split or resplit request is here, because the core holds no split route. The
Python side calls `bj.dealer` and `bj.ev`, which stay the reference, and the
core side calls `bj.compiled_core` with the same arguments.

A run follows one of three plans.

`routes` times all six requests twice on each route.

* cold. Every Python memo table and everything the core keeps is cleared
  before each timed call, and the clearing is not timed. The process itself is
  already running, so interpreter start and imports are not in the number.
* warm. One call fills whatever the route keeps, then the same call is timed.
  The Python route answers from its memo tables and the core from the dealer
  problem or the hand it kept from the first call.

On a dealer request both routes check and normalize their arguments on every
call. On a hand request only the core's route does, because the Python side
calls the private functions of `bj.ev` directly.

`checks` times the three hand requests warm on three routes, so that one
comparison makes the same checks on both sides. `python` is the hand route
above. `native` calls the core's own function with arguments the wrapper
prepared once before the timing, so like the Python route it checks nothing
when it is timed. `core` goes through the wrapper as above. Python over native
compares the two lookups, and core over native is what the wrapper's checks
cost. `native` runs between the other two, so both of its comparisons ran in
blocks next to each other. Python over core repeats the warm comparison of
the `routes` plan in the same session.

`dealer-checks` does the same for the three dealer requests, warm, on four
routes, because both dealer routes of the `routes` plan check their arguments.
`python` is the public `bj.dealer.dealer_distribution`. `unchecked` calls
`bj.dealer._distribution`, the memoized function behind it, with arguments
normalized once before the timing. `native` calls the core's own function with
arguments the wrapper's helpers prepared once, and `core` goes through the
wrapper. Unchecked over native compares the two lookups with neither side
checking. Core over native is what the wrapper's checks cost, and python over
unchecked is what the public Python function's checks cost. Each of those
three comparisons ran in blocks next to each other. Python over core repeats
the warm comparison of the `routes` plan.

pyperf runs every one of these in its own worker processes and calibrates the
loop count. The results file keeps each process's values, the values every
route returned and the ratio of mean times with a bootstrap interval over the
process means. It keeps no host name and no path. The numbers describe one
machine in one session and nothing wider.

    python -m pip install -r requirements-bench.txt ./compiled_core
    python tools/compiled_benchmark.py --results timings.json
    python tools/compiled_benchmark.py --plan checks --results checks.json
    python tools/compiled_benchmark.py --plan dealer-checks --results dealer.json
    python tools/compiled_benchmark.py --check
    python tools/compiled_benchmark.py --check --results docs/compiled-benchmark-results.json

Build the core again from the checkout before every run. The results name the
checkout's revision, and nothing here can tell whether the installed binary
came from it. The run refuses a dirty checkout and an existing results path, so
a new run goes to a new file. The check needs neither pyperf nor the core. It
recomputes every summary from the saved samples and every saved value from the
Python reference, and with the core installed it compares the core with the
saved values too.

Twelve runs are saved. `docs/compiled-benchmark-results.json` is the first, from
before the core kept anything between calls, and the check reads it with
`--results`. `RESULTS` is the second, with the core keeping its tables. Both
follow the `routes` plan in schema 1. `CHECKS_RESULTS` follows the `checks`
plan and `DEALER_CHECKS_RESULTS` the `dealer-checks` plan. `PLAIN_INT_RUNS`
holds four more, both plans timed once before and once after plain int shoe
counts took a shorter path through `bj.core.normalize_shoe`, and
`DIGIT_RANK_RUNS` the last four, around the change that lets
`bj.core.normalize` find every rank at its first lookup. A new run of any plan
is saved in schema 2, which names its plan and the two routes of each
comparison, and adds the difference of the two means with its interval.
"""
from __future__ import annotations

import argparse
import json
import math
import platform
import random
import subprocess
import sys
import time
from dataclasses import dataclass
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from bj import caches, compiled_core, dealer, ev  # noqa: E402
from bj.core import (  # noqa: E402
    DOUBLE, HIT, RANK_INDEX, STAND, STANDARD, fresh_shoe, hand_total, normalize, normalize_shoe,
    remove_cards)

#: The run with the core keeping its tables between calls, which the check reads by default.
RESULTS = ROOT / 'docs/compiled-benchmark-kept-tables.json'
#: The first run, before the core kept anything between calls.
FIRST_RESULTS = ROOT / 'docs/compiled-benchmark-results.json'
#: The run of the hand requests with the same checks on both sides.
CHECKS_RESULTS = ROOT / 'docs/compiled-benchmark-hand-checks.json'
#: The run of the dealer requests with the same checks on both sides.
DEALER_CHECKS_RESULTS = ROOT / 'docs/compiled-benchmark-dealer-checks.json'
#: (plan, 'before' or 'after'): both checks plans around the shorter path for plain int counts.
PLAIN_INT_RUNS = {
    ('dealer-checks', 'before'): ROOT / 'docs/compiled-benchmark-plain-int-dealer-before.json',
    ('checks', 'before'): ROOT / 'docs/compiled-benchmark-plain-int-hands-before.json',
    ('dealer-checks', 'after'): ROOT / 'docs/compiled-benchmark-plain-int-dealer.json',
    ('checks', 'after'): ROOT / 'docs/compiled-benchmark-plain-int-hands.json',
}
#: The same four around the lookup that finds every rank the first time in bj.core.normalize.
DIGIT_RANK_RUNS = {
    ('dealer-checks', 'before'): ROOT / 'docs/compiled-benchmark-digit-rank-dealer-before.json',
    ('checks', 'before'): ROOT / 'docs/compiled-benchmark-digit-rank-hands-before.json',
    ('dealer-checks', 'after'): ROOT / 'docs/compiled-benchmark-digit-rank-dealer.json',
    ('checks', 'after'): ROOT / 'docs/compiled-benchmark-digit-rank-hands.json',
}
#: Schema 1 is the `routes` plan with Python over core rows. A new run writes schema 2.
SCHEMA = 2
DECKS = 6
#: A difference above this between a route and a saved value is a failure.
TOLERANCE = 1e-12
ROUTES = ('python', 'core')
STATES = ('cold', 'warm')
#: The core's own function, called with arguments the wrapper prepared before the timing.
NATIVE = 'native'
#: The memoized dealer function, called with arguments normalized before the timing.
UNCHECKED = 'unchecked'

#: Fewer processes than this is not the run this file describes.
PROCESSES = 20
VALUES = 3
WARMUPS = 1
#: pyperf raises the loop count until one value takes at least this long.
MIN_TIME = 0.1

RESAMPLES = 10_000
SEED = 20261129
CONFIDENCE = 0.95

#: name: (dealer upcard, the player's two cards, or None for a dealer request)
REQUESTS = {
    'dealer ace up': ('A', None),
    'dealer six up': ('6', None),
    'dealer ten up': ('T', None),
    'hard 5 against 2': ('2', ('2', '3')),
    'hard 16 against ten': ('T', ('T', '6')),
    'soft 18 against 9': ('9', ('A', '7')),
}
HANDS = tuple(name for name, (_up, cards) in REQUESTS.items() if cards is not None)
DEALERS = tuple(name for name in REQUESTS if name not in HANDS)


@dataclass(frozen=True)
class Plan:
    """What one run times and what it compares, for every request it names."""

    requests: tuple[str, ...]
    #: (route, state) in the order the run times them.
    cells: tuple[tuple[str, str], ...]
    #: (state, numerator route, denominator route), one comparison row each.
    pairs: tuple[tuple[str, str, str], ...]

    @property
    def routes(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(route for route, _state in self.cells))


PLANS = {
    'routes': Plan(tuple(REQUESTS), tuple((r, s) for r in ROUTES for s in STATES),
                   tuple((s, 'python', 'core') for s in STATES)),
    'checks': Plan(HANDS, (('python', 'warm'), (NATIVE, 'warm'), ('core', 'warm')),
                   (('warm', 'python', NATIVE), ('warm', 'python', 'core'),
                    ('warm', 'core', NATIVE))),
    'dealer-checks': Plan(
        DEALERS,
        (('python', 'warm'), (UNCHECKED, 'warm'), (NATIVE, 'warm'), ('core', 'warm')),
        (('warm', UNCHECKED, NATIVE), ('warm', 'python', 'core'), ('warm', 'core', NATIVE),
         ('warm', 'python', UNCHECKED))),
}
#: The only plan a schema 1 file can follow.
SCHEMA_1_PLAN = 'routes'

SETTINGS_KEYS = ('processes', 'values', 'warmups', 'min_time_seconds')
SAMPLE_KEYS = ('loops', 'processes')
MACHINE_KEYS = ('cpu_model_name', 'cpu_count', 'platform')
SOFTWARE_KEYS = ('python_version', 'python_implementation', 'compiler', 'nanobind',
                 'scikit_build_core', 'pyperf', 'numpy')


def describe(name: str) -> dict:
    """The request as saved. Every one uses the default rules, after the peek."""
    up, cards = REQUESTS[name]
    entry = {'name': name, 'kind': 'dealer' if cards is None else 'hand', 'up': up,
             'decks': DECKS}
    if cards is not None:
        total, soft = hand_total(cards)
        entry.update(cards=list(cards), total=total, soft=soft)
    return entry


def call(name: str, route: str):
    """A function of no arguments that makes one request on one route.

    The arguments are made here, once, and only the returned function is timed.
    The unchecked route has a dealer request only, because the Python side of a
    hand request already checks nothing.
    """
    up, cards = REQUESTS[name]
    shoe = remove_cards(fresh_shoe(DECKS), (up,) + (cards or ()))
    if cards is None:
        if route in ('python', 'core'):
            module = dealer if route == 'python' else compiled_core
            return lambda: module.dealer_distribution(up, shoe, STANDARD)
        # The arguments each public function checks and passes on, after the
        # peek, with the checks made before the timing.
        if route == UNCHECKED:
            function = dealer._distribution
            arguments = (normalize(up), normalize_shoe(shoe), bool(STANDARD.s17), True)
        elif route == NATIVE:
            function = compiled_core._core().dealer_distribution
            arguments = (RANK_INDEX[normalize(up)], compiled_core._counts(shoe),
                         bool(STANDARD.s17), True)
        else:
            raise ValueError(f'no route {route!r}')
        return lambda: function(*arguments)
    total, soft = hand_total(cards)
    if route == 'core':
        return lambda: compiled_core.action_values(total, soft, up, shoe, STANDARD)
    if route == NATIVE:
        # The arguments `compiled_core.action_values` checks and passes on, and
        # the same dict it returns, with the checks made before the timing.
        arguments = compiled_core._hand(total, soft, up, shoe, STANDARD)
        native = compiled_core._native.action_values

        def run():
            stand, hit, double = native(*arguments)
            return {STAND: stand, HIT: hit, DOUBLE: double}
        return run
    if route != 'python':
        raise ValueError(f'no route {route!r}')
    s17 = STANDARD.s17
    return lambda: {STAND: ev._stand_ev(total, up, shoe, s17),
                    HIT: ev._hit_ev(total, soft, up, shoe, s17),
                    DOUBLE: ev._double_ev(total, soft, up, shoe, s17)}


def values_of(name: str, route: str) -> list[float]:
    """The numbers one request returns, in a fixed order."""
    result = call(name, route)()
    if isinstance(result, dict):
        return [result[STAND], result[HIT], result[DOUBLE]]
    return list(result)


def require_close(found: list[float], expected: list[float], where: str) -> None:
    if len(found) != len(expected):
        raise ValueError(f'{where}: {len(found)} values against {len(expected)}')
    for a, b in zip(found, expected):
        if not abs(a - b) <= TOLERANCE:
            raise ValueError(f'{where}: {a!r} against {b!r}')


def clear_everything() -> None:
    """Empty the Python memo tables and whatever the core keeps."""
    caches.clear_all_caches()
    if compiled_core.available():
        compiled_core.clear_kept()


def time_cold(loops: int, name: str, route: str) -> float:
    run = call(name, route)
    total = 0.0
    for _ in range(loops):
        clear_everything()
        start = time.perf_counter()
        run()
        total += time.perf_counter() - start
    return total


def time_warm(loops: int, name: str, route: str) -> float:
    run = call(name, route)
    run()
    steps = range(loops)
    start = time.perf_counter()
    for _ in steps:
        run()
    return time.perf_counter() - start


TIMERS = {'cold': time_cold, 'warm': time_warm}


def sample_key(name: str, route: str, state: str) -> str:
    return f'{name} | {route} | {state}'


def mean(values) -> float:
    return math.fsum(values) / len(values)


def compare_pair(numerator_runs: list[list[float]], denominator_runs: list[list[float]]) -> dict:
    """Mean seconds per call on two routes, their ratio and difference, and intervals.

    The ratio is the numerator mean over the denominator mean, and the
    difference is the numerator mean less the denominator mean. The intervals
    are a percentile bootstrap. Each resample draws process means with
    replacement, separately for each route, and takes the ratio and the
    difference of their means. They cover the spread between the worker
    processes of one session and nothing else.
    """
    top = [mean(run) for run in numerator_runs]
    bottom = [mean(run) for run in denominator_runs]
    draw = random.Random(SEED)
    ratios, differences = [], []
    for _ in range(RESAMPLES):
        a = mean(draw.choices(top, k=len(top)))
        b = mean(draw.choices(bottom, k=len(bottom)))
        ratios.append(a / b)
        differences.append(a - b)
    ratios.sort()
    differences.sort()
    tail = (1.0 - CONFIDENCE) / 2.0
    low, high = round(tail * (RESAMPLES - 1)), round((1.0 - tail) * (RESAMPLES - 1))
    return {
        'numerator_mean_seconds': mean(top),
        'denominator_mean_seconds': mean(bottom),
        'ratio': mean(top) / mean(bottom),
        'ratio_low': ratios[low],
        'ratio_high': ratios[high],
        'difference_seconds': mean(top) - mean(bottom),
        'difference_low': differences[low],
        'difference_high': differences[high],
    }


def compare(python_runs: list[list[float]], core_runs: list[list[float]]) -> dict:
    """Python over core as a schema 1 row holds it: the means, the ratio and its interval.

    A ratio above one means the core took less time. The resamples are the
    ones `compare_pair` draws, in the same order.
    """
    row = compare_pair(python_runs, core_runs)
    return {
        'python_mean_seconds': row['numerator_mean_seconds'],
        'core_mean_seconds': row['denominator_mean_seconds'],
        'ratio': row['ratio'],
        'ratio_low': row['ratio_low'],
        'ratio_high': row['ratio_high'],
    }


def comparisons(samples: dict, plan: str = SCHEMA_1_PLAN, schema: int = 1) -> list[dict]:
    """One row for each request of the plan and each of its pairs, in that order."""
    rows = []
    for name in PLANS[plan].requests:
        for state, top, bottom in PLANS[plan].pairs:
            a = samples[sample_key(name, top, state)]['processes']
            b = samples[sample_key(name, bottom, state)]['processes']
            if schema == 1:
                rows.append({'request': name, 'state': state, **compare(a, b)})
            else:
                rows.append({'request': name, 'state': state, 'numerator': top,
                             'denominator': bottom, **compare_pair(a, b)})
    return rows


def interval_settings() -> dict:
    return {'method': 'percentile bootstrap of the ratio of means over process means',
            'confidence': CONFIDENCE, 'resamples': RESAMPLES, 'seed': SEED}


def check(data: dict) -> list[str]:
    """Every way the saved results fail to stand up. An empty list passes."""
    problems = []
    expected_keys = {'schema', 'source_revision', 'recorded_utc', 'machine', 'software',
                     'settings', 'requests', 'samples', 'interval', 'comparisons'}
    schema = data.get('schema')
    if schema not in (1, SCHEMA):
        return [f'schema {schema!r} is neither 1 nor {SCHEMA}']
    if schema != 1:
        expected_keys.add('plan')
    if set(data) != expected_keys:
        return [f'top level keys differ: {sorted(set(data) ^ expected_keys)}']
    plan_name = SCHEMA_1_PLAN if schema == 1 else data['plan']
    if plan_name not in PLANS:
        return [f'no plan {plan_name!r}']
    plan = PLANS[plan_name]
    revision = data['source_revision']
    if not (isinstance(revision, str) and len(revision) == 40
            and set(revision) <= set('0123456789abcdef')):
        problems.append('source_revision is not a full commit hash')
    for key, allowed in (('machine', MACHINE_KEYS), ('software', SOFTWARE_KEYS)):
        if set(data[key]) != set(allowed):
            problems.append(f'{key} must hold exactly {allowed}')
    settings = data['settings']
    if set(settings) != set(SETTINGS_KEYS):
        return problems + [f'settings must hold exactly {SETTINGS_KEYS}']
    if (settings['processes'] < PROCESSES or settings['values'] < VALUES
            or settings['warmups'] < WARMUPS or settings['min_time_seconds'] < MIN_TIME):
        problems.append('the settings ask for less than this script runs')
    if data['interval'] != interval_settings():
        problems.append('the interval settings differ from this script')

    names = [entry.get('name') for entry in data['requests']]
    if names != list(plan.requests):
        return problems + [f'the request set differs: {names}']
    others = [route for route in plan.routes if route != 'python']
    for entry in data['requests']:
        name = entry['name']
        saved = entry.get('values', {})
        if {k: v for k, v in entry.items() if k != 'values'} != describe(name):
            problems.append(f'{name}: the saved request differs from this script')
        if set(saved) != set(plan.routes):
            problems.append(f'{name}: values for every route of the plan are needed')
            continue
        try:
            for route in others:
                require_close(saved[route], saved['python'],
                              f'{name}, saved {route} against Python')
            require_close(values_of(name, 'python'), saved['python'], f'{name}, Python now')
            for route in others:
                if route == UNCHECKED or compiled_core.available():
                    require_close(values_of(name, route), saved['python'],
                                  f'{name}, {route} now')
        except ValueError as error:
            problems.append(str(error))

    samples = data['samples']
    wanted = {sample_key(n, r, s) for n in plan.requests for r, s in plan.cells}
    if set(samples) != wanted:
        return problems + [f'the sample set differs: {sorted(set(samples) ^ wanted)}']
    for key, sample in samples.items():
        if set(sample) != set(SAMPLE_KEYS):
            return problems + [f'{key}: a sample set must hold exactly {SAMPLE_KEYS}']
        runs = sample['processes']
        if len(runs) != settings['processes'] or sample['loops'] < 1:
            problems.append(f'{key}: {len(runs)} processes or no loop count')
        if any(len(run) != settings['values'] for run in runs):
            problems.append(f'{key}: a process has the wrong number of values')
        if not all(isinstance(v, float) and math.isfinite(v) and v > 0
                   for run in runs for v in run):
            problems.append(f'{key}: a value is not a positive time')
    if problems:
        return problems

    found = data['comparisons']
    fresh = comparisons(samples, plan_name, schema)
    if len(found) != len(fresh):
        return [f'{len(found)} comparisons against {len(fresh)}']
    for saved, row in zip(found, fresh):
        where = f'{row["request"]}, {row["state"]}'
        if set(saved) != set(row) or any(
                saved[k] != row[k] if isinstance(row[k], str)
                else not math.isclose(saved[k], row[k], rel_tol=1e-9)
                for k in row):
            problems.append(f'{where}: the saved summary does not follow from the samples')
    return problems


def git(*arguments: str) -> str:
    return subprocess.run(['git', *arguments], cwd=ROOT, check=True, capture_output=True,
                          text=True).stdout.strip()


def core_build() -> dict:
    """What the installed core says it was built with."""
    native = compiled_core._native
    if native.ASSERTS_ENABLED:
        raise SystemExit('the core was built with assertions on, so it is not timed')
    wheel = metadata.distribution('exact-blackjack-solver-compiled-core').read_text('WHEEL')
    generator = next(line.split(':', 1)[1].strip() for line in wheel.splitlines()
                     if line.startswith('Generator:'))
    return {'compiler': native.COMPILER, 'nanobind': native.NANOBIND_VERSION,
            'scikit_build_core': generator.removeprefix('scikit-build-core').strip()}


def cpu_model() -> str:
    """The processor's own name. pyperf reports it only where /proc has it."""
    if sys.platform == 'win32':
        import winreg
        key = r'HARDWARE\DESCRIPTION\System\CentralProcessor\0'
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key) as handle:
            return winreg.QueryValueEx(handle, 'ProcessorNameString')[0].strip()
    return platform.processor() or 'not reported'


def collect(benchmarks: dict, args, revision: str, saved_values: dict, build: dict) -> dict:
    """The results file from the pyperf benchmarks, keeping only listed metadata."""
    samples = {}
    seen: dict = {}
    for key, benchmark in benchmarks.items():
        runs = [run for run in benchmark.get_runs() if run.values]
        loops = {run.get_loops() for run in runs}
        if len(loops) != 1:
            raise SystemExit(f'{key}: the processes ran different loop counts {loops}')
        samples[key] = {'loops': loops.pop(), 'processes': [list(run.values) for run in runs]}
        found = benchmark.get_metadata()
        for field in MACHINE_KEYS + ('python_version', 'python_implementation', 'perf_version'):
            if field in found:
                seen.setdefault(field, found[field])
    unknown = 'not reported'
    software = {
        'python_version': seen.get('python_version', unknown),
        'python_implementation': seen.get('python_implementation', unknown),
        'pyperf': metadata.version('pyperf'),
        'numpy': metadata.version('numpy'),
        **build,
    }
    return {
        'schema': SCHEMA,
        'plan': args.plan,
        'source_revision': revision,
        'recorded_utc': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
        'machine': {**{key: seen.get(key, unknown) for key in MACHINE_KEYS},
                    'cpu_model_name': seen.get('cpu_model_name') or cpu_model()},
        'software': software,
        'settings': {'processes': args.processes, 'values': args.values,
                     'warmups': args.warmups, 'min_time_seconds': args.min_time},
        'requests': [{**describe(name), 'values': saved_values[name]}
                     for name in PLANS[args.plan].requests],
        'samples': samples,
        'interval': interval_settings(),
        'comparisons': comparisons(samples, args.plan, SCHEMA),
    }


def pass_plan(command: list[str], args) -> None:
    """Give each worker process the plan, so it times the same benchmarks in the same order."""
    command.extend(('--plan', args.plan))


def run_benchmarks(argv: list[str]) -> int:
    try:
        import pyperf
    except ImportError:
        raise SystemExit('pyperf is not installed, see requirements-bench.txt') from None

    runner = pyperf.Runner(processes=PROCESSES, values=VALUES, warmups=WARMUPS,
                           add_cmdline_args=pass_plan)
    runner.argparser.add_argument('--results', type=Path, help='where to save the results file')
    runner.argparser.add_argument('--plan', choices=list(PLANS), default=SCHEMA_1_PLAN,
                                  help='what to time, see the docstring')
    args = runner.parse_args(argv)
    if not compiled_core.available():
        raise SystemExit('the compiled core is not installed')
    plan = PLANS[args.plan]

    if not args.worker:
        if args.results is None or args.results.exists() or not args.results.parent.is_dir():
            raise SystemExit('--results must name a new file in a directory that exists')
        if (args.processes < PROCESSES or args.values < VALUES or args.warmups < WARMUPS
                or args.min_time < MIN_TIME):
            raise SystemExit(f'use at least {PROCESSES} processes, {VALUES} values, '
                             f'{WARMUPS} warmup and a minimum time of {MIN_TIME} s')
        # Read before timing, so a core this script will not time fails at once.
        build = core_build()
        if git('status', '--porcelain'):
            raise SystemExit('commit the source first, the results name one revision')
        revision = git('rev-parse', 'HEAD')
        saved_values = {}
        for name in plan.requests:
            saved_values[name] = {route: values_of(name, route) for route in plan.routes}
            for route in plan.routes:
                require_close(saved_values[name][route], saved_values[name]['python'],
                              f'{name}, {route}')

    benchmarks = {}
    for name in plan.requests:
        for route, state in plan.cells:
            key = sample_key(name, route, state)
            benchmarks[key] = runner.bench_time_func(key, TIMERS[state], name, route)

    if args.worker:
        return 0
    if git('rev-parse', 'HEAD') != revision or git('status', '--porcelain'):
        raise SystemExit('the checkout changed during the run, so nothing was saved')
    data = collect(benchmarks, args, revision, saved_values, build)
    args.results.write_text(json.dumps(data, indent=1) + '\n', encoding='utf-8', newline='\n')
    problems = check(data)
    for problem in problems:
        print(problem, file=sys.stderr)
    print(f'saved {args.results}')
    return 1 if problems else 0


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if '--check' not in argv:
        return run_benchmarks(argv)
    parser = argparse.ArgumentParser(description='Check a saved results file.')
    parser.add_argument('--check', action='store_true', required=True)
    parser.add_argument('--results', type=Path, default=RESULTS)
    args = parser.parse_args(argv)
    data = json.loads(args.results.read_text(encoding='utf-8'))
    problems = check(data)
    for problem in problems:
        print(problem, file=sys.stderr)
    if not problems:
        core = 'every route' if compiled_core.available() else 'the Python route only'
        print(f'{args.results.name}: {len(data["samples"])} sample sets and '
              f'{len(data["comparisons"])} comparisons check out, values compared on {core}')
    return 1 if problems else 0


if __name__ == '__main__':
    raise SystemExit(main())
