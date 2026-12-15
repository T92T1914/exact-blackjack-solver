"""The saved timing results and the check that reads them.

`tools/compiled_benchmark.py` times the Python route and the compiled core and
saves every sample. Four runs are saved, the first from before the core kept
anything between calls, the second with the core keeping its tables, the third
timing the hands with and without the core's checks and the fourth the dealer
requests with and without the checks of either route. These tests run the check
mode on all four files, change one thing at a time in a copy of the second,
third and fourth and expect the check to notice, and run each timer for one
loop. They need neither pyperf nor the core. With the core installed the
check also compares its values with the saved ones, and the tests check that a
cold call starts with nothing kept, a warm one answers from what was kept, and
the native route makes no check while it is timed. No test asserts that either
route is faster.
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import sys
import types

import pytest

from bj import caches, compiled_core
from tools import compiled_benchmark as bench

REQUIRED = os.environ.get('BJ_REQUIRE_COMPILED_CORE') == '1'
needs_core = pytest.mark.skipif(
    not compiled_core.available() and not REQUIRED,
    reason='the optional compiled core is not installed',
)


@pytest.fixture(scope='module')
def saved():
    return json.loads(bench.RESULTS.read_text(encoding='utf-8'))


def test_check_mode_passes_on_the_saved_results(capsys):
    assert bench.main(['--check']) == 0, capsys.readouterr().err


def test_check_mode_passes_on_the_first_run(capsys):
    assert bench.main(['--check', '--results', str(bench.FIRST_RESULTS)]) == 0, \
        capsys.readouterr().err


def test_check_mode_passes_on_the_hand_checks_run(capsys):
    assert bench.main(['--check', '--results', str(bench.CHECKS_RESULTS)]) == 0, \
        capsys.readouterr().err


@pytest.fixture(scope='module')
def checks():
    return json.loads(bench.CHECKS_RESULTS.read_text(encoding='utf-8'))


def test_the_hand_checks_run_covers_the_hands_on_three_routes(checks):
    assert (checks['schema'], checks['plan']) == (2, 'checks')
    assert [entry['name'] for entry in checks['requests']] == list(bench.HANDS)
    for entry in checks['requests']:
        assert set(entry['values']) == {'python', 'native', 'core'}
    assert set(checks['samples']) == {
        bench.sample_key(name, route, 'warm')
        for name in bench.HANDS for route in ('python', 'native', 'core')}
    assert [(row['request'], row['numerator'], row['denominator'])
            for row in checks['comparisons']] == [
        (name, top, bottom) for name in bench.HANDS
        for top, bottom in (('python', 'native'), ('python', 'core'), ('core', 'native'))]
    for sample in checks['samples'].values():
        assert len(sample['processes']) >= bench.PROCESSES


def test_check_mode_passes_on_the_dealer_checks_run(capsys):
    assert bench.main(['--check', '--results', str(bench.DEALER_CHECKS_RESULTS)]) == 0, \
        capsys.readouterr().err


def _lost_unchecked_set(data):
    del data['samples'][bench.sample_key('dealer six up', 'unchecked', 'warm')]


def _wrong_unchecked_value(data):
    data['requests'][0]['values']['unchecked'][0] += 1e-9


def _hands_plan(data):
    data['plan'] = 'checks'


@pytest.mark.parametrize('change', [_lost_unchecked_set, _wrong_unchecked_value, _hands_plan],
                         ids=lambda change: change.__name__.strip('_'))
def test_check_mode_notices_a_changed_dealer_checks_file(change):
    data = json.loads(bench.DEALER_CHECKS_RESULTS.read_text(encoding='utf-8'))
    change(data)
    assert bench.check(data)


@pytest.mark.parametrize('path', [bench.RESULTS, bench.FIRST_RESULTS], ids=['kept', 'first'])
def test_the_saved_results_cover_every_request_on_both_routes(path):
    saved = json.loads(path.read_text(encoding='utf-8'))
    assert [entry['name'] for entry in saved['requests']] == list(bench.REQUESTS)
    assert len(saved['samples']) == len(bench.REQUESTS) * 4
    assert len(saved['comparisons']) == len(bench.REQUESTS) * 2
    for sample in saved['samples'].values():
        assert len(sample['processes']) >= bench.PROCESSES


def test_the_two_runs_name_different_revisions():
    first = json.loads(bench.FIRST_RESULTS.read_text(encoding='utf-8'))
    kept = json.loads(bench.RESULTS.read_text(encoding='utf-8'))
    assert first['source_revision'] != kept['source_revision']


def _first_sample(data):
    return data['samples'][bench.sample_key('dealer ace up', 'python', 'cold')]


def _slower_sample(data):
    _first_sample(data)['processes'][0][0] *= 1.5


def _lost_process(data):
    _first_sample(data)['processes'].pop()


def _negative_time(data):
    _first_sample(data)['processes'][0][0] = -1.0


def _lost_sample_set(data):
    del data['samples'][bench.sample_key('dealer ten up', 'core', 'warm')]


def _edited_ratio(data):
    data['comparisons'][0]['ratio'] *= 1.01


def _edited_interval(data):
    data['comparisons'][-1]['ratio_high'] *= 1.01


def _wrong_python_value(data):
    data['requests'][0]['values']['python'][0] += 1e-9


def _wrong_core_value(data):
    data['requests'][-1]['values']['core'][1] += 1e-9


def _other_request(data):
    data['requests'][3]['up'] = '3'


def _extra_machine_field(data):
    data['machine']['hostname'] = 'example'


def _short_run(data):
    data['settings']['processes'] = 2


def _short_minimum_time(data):
    data['settings']['min_time_seconds'] = 0.0


def _extra_setting(data):
    data['settings']['path'] = 'example'


def _extra_sample_field(data):
    _first_sample(data)['hostname'] = 'example'


def _other_resamples(data):
    data['interval']['resamples'] = 100


def _short_revision(data):
    data['source_revision'] = data['source_revision'][:7]


@pytest.mark.parametrize('change', [
    _slower_sample, _lost_process, _negative_time, _lost_sample_set, _edited_ratio,
    _edited_interval, _wrong_python_value, _wrong_core_value, _other_request,
    _extra_machine_field, _short_run, _short_minimum_time, _extra_setting, _extra_sample_field,
    _other_resamples, _short_revision,
], ids=lambda change: change.__name__.strip('_'))
def test_check_mode_notices_a_changed_file(saved, change):
    data = copy.deepcopy(saved)
    change(data)
    assert bench.check(data)


def _native_sample(data):
    return data['samples'][bench.sample_key('hard 16 against ten', 'native', 'warm')]


def _slower_native(data):
    _native_sample(data)['processes'][3][1] *= 1.5


def _lost_native_set(data):
    del data['samples'][bench.sample_key('soft 18 against 9', 'native', 'warm')]


def _edited_difference(data):
    data['comparisons'][2]['difference_seconds'] *= 1.01


def _edited_difference_interval(data):
    data['comparisons'][-1]['difference_low'] *= 1.01


def _swapped_routes(data):
    row = data['comparisons'][0]
    row['numerator'], row['denominator'] = row['denominator'], row['numerator']


def _wrong_native_value(data):
    data['requests'][1]['values']['native'][2] += 1e-9


def _no_plan(data):
    del data['plan']


def _other_plan(data):
    data['plan'] = 'routes'


def _unknown_plan(data):
    data['plan'] = 'fast'


def _schema_1(data):
    data['schema'] = 1


def _dealer_request(data):
    data['requests'][0]['name'] = 'dealer ace up'


@pytest.mark.parametrize('change', [
    _slower_native, _lost_native_set, _edited_difference, _edited_difference_interval,
    _swapped_routes, _wrong_native_value, _no_plan, _other_plan, _unknown_plan, _schema_1,
    _dealer_request, _short_run, _extra_machine_field,
], ids=lambda change: change.__name__.strip('_'))
def test_check_mode_notices_a_changed_hand_checks_file(checks, change):
    data = copy.deepcopy(checks)
    change(data)
    assert bench.check(data)


def test_the_ratio_is_python_time_over_core_time():
    row = bench.compare([[4.0, 4.0], [4.0, 4.0]], [[1.0, 1.0], [1.0, 1.0]])
    assert row['ratio'] == row['ratio_low'] == row['ratio_high'] == 4.0
    spread = bench.compare([[3.0], [5.0], [4.0]], [[1.0], [2.0], [1.5]])
    assert spread['ratio_low'] < spread['ratio'] < spread['ratio_high']


def test_a_pair_gives_the_difference_of_the_means_and_its_interval():
    row = bench.compare_pair([[4.0, 4.0], [4.0, 4.0]], [[1.0, 1.0], [1.0, 1.0]])
    assert row['difference_seconds'] == row['difference_low'] == row['difference_high'] == 3.0
    spread = bench.compare_pair([[3.0], [5.0], [4.0]], [[1.0], [2.0], [1.5]])
    assert spread['difference_low'] < spread['difference_seconds'] < spread['difference_high']
    assert spread['difference_seconds'] == 4.0 - 1.5


def test_a_schema_1_row_is_the_pair_row_under_its_old_names():
    python, core = [[3.0, 3.1], [5.0, 4.9], [4.0, 4.2]], [[1.0, 1.1], [2.0, 2.2], [1.5, 1.4]]
    row, pair = bench.compare(python, core), bench.compare_pair(python, core)
    assert row == {'python_mean_seconds': pair['numerator_mean_seconds'],
                   'core_mean_seconds': pair['denominator_mean_seconds'],
                   **{key: pair[key] for key in ('ratio', 'ratio_low', 'ratio_high')}}


def test_the_routes_plan_is_the_one_both_saved_runs_follow():
    plan = bench.PLANS['routes']
    assert plan.requests == tuple(bench.REQUESTS)
    assert plan.cells == (('python', 'cold'), ('python', 'warm'), ('core', 'cold'),
                          ('core', 'warm'))
    assert plan.pairs == (('cold', 'python', 'core'), ('warm', 'python', 'core'))


def test_the_checks_plan_times_the_hands_with_native_between_the_other_two():
    plan = bench.PLANS['checks']
    assert plan.requests == bench.HANDS == (
        'hard 5 against 2', 'hard 16 against ten', 'soft 18 against 9')
    assert plan.cells == (('python', 'warm'), ('native', 'warm'), ('core', 'warm'))
    assert plan.pairs == (('warm', 'python', 'native'), ('warm', 'python', 'core'),
                          ('warm', 'core', 'native'))
    # Both comparisons with native ran in blocks next to each other.
    order = [route for route, _state in plan.cells]
    for _state, top, bottom in plan.pairs:
        if 'native' in (top, bottom):
            assert abs(order.index(top) - order.index(bottom)) == 1, (top, bottom)


def test_every_worker_is_told_the_plan():
    command = ['python', 'tools/compiled_benchmark.py', '--worker']
    bench.pass_plan(command, type('Args', (), {'plan': 'checks'})())
    assert command[-2:] == ['--plan', 'checks']


class _Runner:
    """Stands in for `pyperf.Runner` in a worker, recording what the script asks of it."""

    made: list = []

    def __init__(self, **options):
        self.options = options
        self.argparser = argparse.ArgumentParser()
        self.argparser.add_argument('--worker', action='store_true')
        self.timed: list[tuple] = []
        _Runner.made.append(self)

    def parse_args(self, argv):
        return self.argparser.parse_args(argv)

    def bench_time_func(self, key, timer, *arguments):
        self.timed.append((key, timer, arguments))


@pytest.mark.parametrize('plan', list(bench.PLANS))
def test_a_worker_gets_the_plan_and_times_its_benchmarks_in_order(monkeypatch, plan):
    # pyperf picks a worker's benchmark by its position, so a worker that built
    # another plan's list would time the wrong request under the right name.
    _Runner.made.clear()
    monkeypatch.setitem(sys.modules, 'pyperf', types.SimpleNamespace(Runner=_Runner))
    monkeypatch.setattr(bench.compiled_core, 'available', lambda: True)
    assert bench.run_benchmarks(['--worker', '--plan', plan]) == 0
    runner, = _Runner.made
    assert runner.options['add_cmdline_args'] is bench.pass_plan
    expected = [(bench.sample_key(name, route, state), bench.TIMERS[state], (name, route))
                for name in bench.PLANS[plan].requests for route, state in bench.PLANS[plan].cells]
    assert runner.timed == expected


def test_the_dealer_checks_plan_times_four_routes_with_each_pair_of_checks_adjacent():
    plan = bench.PLANS['dealer-checks']
    assert plan.requests == bench.DEALERS == ('dealer ace up', 'dealer six up', 'dealer ten up')
    assert plan.cells == (('python', 'warm'), ('unchecked', 'warm'), ('native', 'warm'),
                          ('core', 'warm'))
    assert plan.pairs == (('warm', 'unchecked', 'native'), ('warm', 'python', 'core'),
                          ('warm', 'core', 'native'), ('warm', 'python', 'unchecked'))
    order = [route for route, _state in plan.cells]
    for _state, top, bottom in plan.pairs:
        if (top, bottom) != ('python', 'core'):
            assert abs(order.index(top) - order.index(bottom)) == 1, (top, bottom)


def test_the_unchecked_route_has_no_hand_request():
    with pytest.raises(ValueError, match='no route'):
        bench.call('hard 16 against ten', 'unchecked')


def _refuse(*_args, **_kwargs):
    raise AssertionError('a check ran inside the timed call')


@pytest.mark.parametrize('name', bench.DEALERS)
def test_the_unchecked_route_makes_its_checks_before_the_timing(monkeypatch, name):
    expected = bench.values_of(name, 'python')
    run = bench.call(name, 'unchecked')
    for helper in ('normalize', 'normalize_shoe'):
        monkeypatch.setattr(bench.dealer, helper, _refuse)
        monkeypatch.setattr(bench, helper, _refuse)
    bench.require_close(list(run()), expected, name)
    with pytest.raises(AssertionError, match='inside the timed call'):
        bench.call(name, 'python')()


def test_a_warm_unchecked_call_answers_from_the_entry_the_public_route_uses():
    caches.clear_all_caches()
    assert bench.time_warm(3, 'dealer ten up', 'unchecked') > 0
    bench.call('dealer ten up', 'python')()
    info = caches.cache_info()['dealer.distribution']
    assert (info.misses, info.hits) == (1, 4)


def test_a_cold_python_call_starts_from_empty_tables():
    name = 'hard 16 against ten'
    assert bench.time_cold(2, name, 'python') > 0
    filled = caches.cache_info()['dealer.distribution']
    # The second loop cleared the first one's entries, so nothing was reused.
    bench.time_cold(1, name, 'python')
    assert caches.cache_info()['dealer.distribution'] == filled


def test_a_warm_python_call_answers_from_the_tables():
    caches.clear_all_caches()
    assert bench.time_warm(3, 'dealer ten up', 'python') > 0
    info = caches.cache_info()['dealer.distribution']
    assert (info.misses, info.hits) == (1, 3)


@needs_core
@pytest.mark.parametrize('name', list(bench.REQUESTS))
def test_both_routes_return_the_same_values(name):
    bench.require_close(bench.values_of(name, 'core'), bench.values_of(name, 'python'), name)
    for state in bench.STATES:
        assert bench.TIMERS[state](1, name, 'core') > 0


def _kept_counts():
    return {kind: (info.hits, info.misses) for kind, info in compiled_core.kept_info().items()}


@needs_core
def test_a_cold_core_call_starts_with_nothing_kept():
    # Clearing also resets the counters, so a last call that found its object
    # still kept would count one hit and no miss.
    assert bench.time_cold(3, 'dealer six up', 'core') > 0
    assert _kept_counts()['dealer'] == (0, 1)
    assert bench.time_cold(2, 'soft 18 against 9', 'core') > 0
    assert _kept_counts() == {'dealer': (0, 0), 'hand': (0, 1)}


@needs_core
def test_a_warm_core_call_answers_from_what_was_kept():
    compiled_core.clear_kept()
    assert bench.time_warm(3, 'dealer six up', 'core') > 0
    assert bench.time_warm(3, 'soft 18 against 9', 'core') > 0
    assert _kept_counts() == {'dealer': (3, 1), 'hand': (3, 1)}
    compiled_core.clear_kept()


@needs_core
@pytest.mark.parametrize('name', bench.HANDS)
def test_the_native_route_returns_what_the_core_route_returns(name):
    native = bench.call(name, 'native')()
    assert native == bench.call(name, 'core')()
    assert list(native) == [bench.STAND, bench.HIT, bench.DOUBLE]
    bench.require_close(bench.values_of(name, 'native'), bench.values_of(name, 'python'), name)


@needs_core
def test_a_warm_native_call_answers_from_the_hand_the_core_kept():
    compiled_core.clear_kept()
    assert bench.time_warm(4, 'hard 16 against ten', 'native') > 0
    assert _kept_counts() == {'dealer': (0, 0), 'hand': (4, 1)}
    # The core's route finds the same hand, so the two routes time one lookup.
    bench.call('hard 16 against ten', 'core')()
    assert _kept_counts()['hand'] == (5, 1)
    compiled_core.clear_kept()


@needs_core
def test_the_native_route_makes_its_checks_before_the_timing(monkeypatch):
    name = 'soft 18 against 9'
    expected = bench.values_of(name, 'python')
    run = bench.call(name, 'native')

    def refuse(*_args, **_kwargs):
        raise AssertionError('a check ran inside the timed call')

    for helper in ('_core', '_counts', '_hand', 'normalize', 'normalize_shoe'):
        monkeypatch.setattr(compiled_core, helper, refuse)
    found = run()
    bench.require_close([found[bench.STAND], found[bench.HIT], found[bench.DOUBLE]], expected, name)
    with pytest.raises(AssertionError, match='inside the timed call'):
        bench.call('soft 18 against 9', 'core')()


@needs_core
@pytest.mark.parametrize('name', bench.DEALERS)
def test_the_native_dealer_route_returns_what_the_core_route_returns(name):
    assert bench.call(name, 'native')() == bench.call(name, 'core')()
    bench.require_close(bench.values_of(name, 'native'), bench.values_of(name, 'python'), name)


@needs_core
def test_a_warm_native_dealer_call_answers_from_the_problem_the_core_kept():
    compiled_core.clear_kept()
    assert bench.time_warm(4, 'dealer six up', 'native') > 0
    assert _kept_counts() == {'dealer': (4, 1), 'hand': (0, 0)}
    bench.call('dealer six up', 'core')()
    assert _kept_counts()['dealer'] == (5, 1)
    compiled_core.clear_kept()


@needs_core
@pytest.mark.parametrize('name', bench.DEALERS)
def test_the_native_dealer_route_makes_its_checks_before_the_timing(monkeypatch, name):
    expected = bench.values_of(name, 'python')
    run = bench.call(name, 'native')
    for helper in ('_core', '_counts', 'normalize', 'normalize_shoe'):
        monkeypatch.setattr(compiled_core, helper, _refuse)
    for helper in ('normalize', 'normalize_shoe'):
        monkeypatch.setattr(bench, helper, _refuse)
    bench.require_close(list(run()), expected, name)
    with pytest.raises(AssertionError, match='inside the timed call'):
        bench.call(name, 'core')()
