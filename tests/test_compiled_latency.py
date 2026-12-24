"""The script that summarizes and checks the samples the native harness saves.

`tools/compiled_latency.py` recomputes every percentile and interval from the
histograms in a results file. These tests build small plans in the shape
`bj_latency` writes, compare the percentiles with a brute force reading of the
expanded samples, and check that a changed histogram, a changed percentile, a
run with too few samples or a value that left the reference by more than
`1e-12` each fail the check. They need neither the core nor a compiler.
"""
from __future__ import annotations

import copy
import json
import math
import random
from fractions import Fraction

import pytest

from tools import compiled_latency as lat

RATE = 4_000_000_000


def plan(name: str = 'warm', samples: int = 2000, seed: int = 7) -> dict:
    """A plan in the shape the harness writes, with random tick counts."""
    rng = random.Random(seed)

    def histogram(n: int) -> list[list[int]]:
        counts: dict[int, int] = {}
        for _ in range(n):
            ticks = 42 * (1 + int(rng.expovariate(1 / 3)))
            counts[ticks] = counts.get(ticks, 0) + 1
        return [[t, counts[t]] for t in sorted(counts)]

    runs = []
    for request in ('dealer_ace_up', 'hard_16_against_ten'):
        runs.append({'request': request, 'kind': 'dealer', 'state': name, 'kept': 1,
                     'samples': samples, 'values_checked': 70, 'largest_difference': 0,
                     'histogram': histogram(samples)})
    return {
        'schema': 1, 'plan': name,
        'build': {'compiler': 'test compiler', 'config': 'Release', 'flags': '-O2',
                  'core_options': '-Os'},
        'machine': {'cpu': 'test cpu'},
        'clock': {'name': 'test counter', 'invariant': True, 'ticks_per_second': RATE,
                  'smallest_advance_ticks': 42},
        'tolerance': 1e-12, 'seed': 1,
        'overhead': {'samples': samples, 'histogram': histogram(samples)},
        'runs': runs,
    }


def results(**kwargs) -> dict:
    return lat.build_results([plan(**kwargs)])


def expand(pairs) -> list[int]:
    return [t for t, n in pairs for _ in range(n)]


def test_percentiles_match_the_sorted_samples():
    rng = random.Random(3)
    for _ in range(40):
        counts = {rng.randrange(0, 60) * 42: rng.randrange(1, 40) for _ in range(12)}
        pairs = [[t, counts[t]] for t in sorted(counts)]
        samples = sorted(expand(pairs))
        n = len(samples)
        summary = lat.summarize_run(pairs, RATE)
        for name, q in lat.QUANTILES.items():
            rank = max(1, math.ceil(Fraction(q) * n))
            assert summary[name]['ticks'] == samples[rank - 1]
        assert summary['max']['ticks'] == samples[-1]
        assert summary['samples'] == n


def test_a_tie_at_the_percentile_is_one_value():
    pairs = [[42, 98], [84, 2]]
    summary = lat.summarize_run(pairs, RATE)
    assert summary['p50']['ticks'] == 42
    assert summary['p99']['ticks'] == 84
    assert summary['p99.9']['ticks'] == 84
    assert summary['p99']['low']['ticks'] == 42


def test_nearest_rank_is_ceil_of_q_times_n_in_whole_numbers():
    pairs = [[42 * (i + 1), 1] for i in range(100)]
    assert lat.summarize_run(pairs, RATE)['p99']['ticks'] == 42 * 99
    assert lat.nearest_rank(100, Fraction(99, 100)) == 99
    assert lat.nearest_rank(1000, Fraction(999, 1000)) == 999
    assert lat.nearest_rank(1, Fraction(1, 2)) == 1


def test_interval_ranks_follow_the_order_statistic_formula():
    # n q is 990 and z s is 6.18, so the ranks are floor(983.82) and ceil(996.18) + 1.
    assert lat.interval_ranks(1000, Fraction(99, 100)) == (983, 998)
    # n q is 999000 and z s is 61.9 at p99.9 for a million samples.
    assert lat.interval_ranks(1_000_000, Fraction(999, 1000)) == (998938, 999063)
    # A short run asks for ranks outside the samples.
    assert lat.interval_ranks(100, Fraction(999, 1000))[1] > 100


def test_the_interval_holds_the_percentile_and_has_no_end_past_the_samples():
    summary = lat.summarize_run(plan(samples=3000)['runs'][0]['histogram'], RATE)
    for name in lat.INTERVAL_OF:
        entry = summary[name]
        if entry['low']:
            assert entry['low']['ticks'] <= entry['ticks']
        if entry['high']:
            assert entry['high']['ticks'] >= entry['ticks']
    short = lat.summarize_run([[42, 500], [84, 500]], RATE)
    assert short['p99.9']['high'] is None
    assert short['p99.9']['low'] is not None


def test_nanoseconds_come_from_the_clock_rate():
    summary = lat.summarize_run([[4, 10]], 2e9)
    assert summary['p50']['ns'] == pytest.approx(2.0)


def test_a_built_results_file_passes_its_own_check():
    assert lat.check(results(), min_warm=1000) == []


def test_the_minimum_for_warm_runs_is_a_million_by_default():
    problems = lat.check(results())
    assert any('fewer than 1000000' in p for p in problems)
    cold = lat.build_results([plan(name='cold', samples=500)])
    assert lat.check(cold) == []


def test_an_altered_percentile_fails_the_check():
    data = results()
    data['plans'][0]['runs'][0]['summary']['p99']['ticks'] += 42
    problems = lat.check(data, min_warm=1000)
    assert any('p99.ticks' in p for p in problems)


def test_an_altered_interval_end_fails_the_check():
    data = results()
    summary = data['plans'][0]['runs'][0]['summary']['p99']
    summary['high'] = None
    assert any('p99.high' in p for p in lat.check(data, min_warm=1000))


def test_an_altered_histogram_fails_the_check():
    data = results()
    data['plans'][0]['runs'][1]['histogram'][0][1] += 1
    problems = lat.check(data, min_warm=1000)
    assert any('add to' in p for p in problems)


def test_samples_moved_to_the_tail_with_the_total_kept_fail_the_summary_check():
    data = results()
    histogram = data['plans'][0]['runs'][0]['histogram']
    moved = histogram[0][1] - 1
    histogram[0][1] -= moved
    histogram[-1][1] += moved
    assert min(count for _, count in histogram) >= 1
    problems = lat.check(data, min_warm=1000)
    assert problems
    assert all('summary' in p for p in problems)


def test_ticks_that_do_not_increase_fail_the_check():
    data = results()
    data['plans'][0]['runs'][0]['histogram'][1][0] = 0
    assert any('increasing' in p for p in lat.check(data, min_warm=1000))


def test_a_value_that_left_the_reference_fails_the_check():
    data = results()
    data['plans'][0]['runs'][0]['largest_difference'] = 2e-12
    assert any('above' in p for p in lat.check(data, min_warm=1000))


def test_a_loosened_tolerance_fails_the_check():
    data = results()
    data['plans'][0]['tolerance'] = 1e-9
    assert any('tolerance' in p for p in lat.check(data, min_warm=1000))


def test_plans_from_two_machines_fail_the_check():
    other = plan(name='cold', samples=500)
    other['machine']['cpu'] = 'another cpu'
    data = lat.build_results([plan(), other])
    assert any('share one machine' in p for p in lat.check(data, min_warm=1000))


def two_plans(**clock) -> dict:
    """A warm and a cold plan, with `clock` changed in the cold one."""
    other = plan(name='cold', samples=500)
    other['clock'].update(clock)
    return lat.build_results([plan(), other])


def test_plans_whose_rates_were_measured_apart_pass_the_check():
    # Each run of the harness measures the counter's rate again. Three plans
    # saved on one desktop held rates 2 parts in 10 million apart.
    data = two_plans(ticks_per_second=RATE * (1 + 2e-7), smallest_advance_ticks=84)
    assert lat.check(data, min_warm=1000) == []


def test_rates_may_lie_one_part_in_ten_thousand_apart_and_no_more():
    # 4,000,000,000 and one ten thousandth of it, in whole ticks.
    assert lat.check(two_plans(ticks_per_second=RATE + 400_000), min_warm=1000) == []
    for rate in (RATE + 400_100, RATE - 400_100):
        problems = lat.check(two_plans(ticks_per_second=rate), min_warm=1000)
        assert any('further apart' in p for p in problems)


@pytest.mark.parametrize('rate', ['4e9', None, True, [1], 0, float('nan'), float('inf'), 10 ** 400],
                         ids=lambda rate: str(rate)[:8])
def test_a_rate_that_is_no_number_is_reported_once_and_not_compared(rate):
    data = two_plans()
    data['plans'][1]['clock']['ticks_per_second'] = rate
    problems = [p for p in lat.check(data, min_warm=1000) if 'ticks_per_second' in p]
    assert problems == ['plan cold: ticks_per_second is not a positive finite number']


def test_plans_from_two_clocks_fail_the_check():
    data = two_plans(name='another counter')
    assert any('share one clock' in p for p in lat.check(data, min_warm=1000))


def test_a_counter_that_is_not_invariant_fails_the_check():
    raw = plan()
    raw['clock']['invariant'] = False
    assert any('invariant' in p for p in lat.check(lat.build_results([raw]), min_warm=1000))


def test_a_run_with_no_checked_values_fails_the_check():
    raw = plan()
    raw['runs'][0]['values_checked'] = 0
    assert any('checked' in p for p in lat.check(lat.build_results([raw]), min_warm=1000))


def test_a_missing_field_and_a_wrong_schema_are_refused_and_do_not_raise():
    assert lat.check([]) == ['the file is not a JSON object']
    assert lat.check({'results_schema': 2}) != []
    data = results()
    del data['plans'][0]['clock']
    assert any('missing' in p for p in lat.check(data, min_warm=1000))


@pytest.mark.parametrize('change', [
    lambda d: d['plans'][0].update(plan=[1]),
    lambda d: d['plans'][0]['runs'][0].update(kept=[1]),
    lambda d: d['plans'][0]['runs'][0].update(kind=[1]),
    lambda d: d['plans'][0].update(clock=[1]),
    lambda d: d['plans'][0]['runs'][0].update(histogram=[[1]]),
    lambda d: d['plans'][0]['runs'][0].update(histogram=[]),
    lambda d: d['plans'][0]['clock'].update(ticks_per_second=float('inf')),
    lambda d: d['plans'][0]['runs'][0].update(largest_difference=float('nan')),
    lambda d: d['plans'][0]['runs'][0].update(largest_difference=-5),
    lambda d: d['plans'][0].update(runs='none'),
    lambda d: d.update(plans=[None]),
])
def test_a_malformed_file_is_reported_and_never_raises(change):
    data = results()
    change(data)
    assert lat.check(data, min_warm=1000)


def test_unreadable_files_return_one_without_a_traceback(tmp_path, capsys):
    broken = tmp_path / 'broken.json'
    broken.write_text('{bad', encoding='utf-8')
    assert lat.main(['--check', str(broken)]) == 1
    assert lat.main(['--check', str(tmp_path / 'missing.json')]) == 1
    odd = tmp_path / 'odd.json'
    odd.write_text(json.dumps({'schema': 1, 'plan': 'warm'}), encoding='utf-8')
    out = tmp_path / 'out.json'
    assert lat.main(['--summarize', str(odd), '--output', str(out)]) == 1
    assert not out.exists()
    assert 'cannot be read' in capsys.readouterr().err


def test_the_command_line_writes_a_file_it_then_checks(tmp_path, capsys):
    source = tmp_path / 'warm.json'
    source.write_text(json.dumps(plan()), encoding='utf-8')
    out = tmp_path / 'results.json'
    assert lat.main(['--summarize', str(source), '--output', str(out), '--min-warm', '1000']) == 0
    assert lat.main(['--check', str(out), '--min-warm', '1000']) == 0
    assert 'agrees' in capsys.readouterr().out
    assert out.read_text(encoding='utf-8') == lat.to_text(lat.build_results([plan()]))

    data = json.loads(out.read_text(encoding='utf-8'))
    data['plans'][0]['runs'][0]['summary']['p50']['ticks'] += 42
    altered = tmp_path / 'altered.json'
    altered.write_text(json.dumps(data), encoding='utf-8')
    assert lat.main(['--check', str(altered), '--min-warm', '1000']) == 1
    assert 'p50.ticks' in capsys.readouterr().err


def test_the_written_text_holds_the_same_data_with_a_line_for_each_histogram():
    data = lat.build_results([plan(), plan(name='cold', samples=500)])
    data['plans'][0]['runs'][0]['histogram'] = [[42, 2000]]
    text = lat.to_text(data)
    assert json.loads(text) == data
    lines = [line for line in text.splitlines() if '"histogram"' in line]
    assert len(lines) == 6
    assert all(line.endswith((']]', ']],')) for line in lines)


@pytest.mark.parametrize('name', ['histogram 0', 'histogram 9', 'a"histogram 0',
                                  '"histogram": "histogram 0"'])
def test_a_name_that_looks_like_a_histogram_stays_a_name(name):
    raw = plan()
    raw['runs'][0]['request'] = raw['machine']['cpu'] = name
    data = lat.build_results([raw])
    assert json.loads(lat.to_text(data)) == data


def test_the_command_line_writes_nothing_when_a_plan_fails(tmp_path):
    raw = plan()
    raw['runs'][0]['largest_difference'] = 1.0
    source = tmp_path / 'warm.json'
    source.write_text(json.dumps(raw), encoding='utf-8')
    out = tmp_path / 'results.json'
    assert lat.main(['--summarize', str(source), '--output', str(out), '--min-warm', '1000']) == 1
    assert not out.exists()


def test_a_check_leaves_the_data_it_was_given_alone():
    data = results()
    before = copy.deepcopy(data)
    lat.check(data, min_warm=1000)
    assert data == before
