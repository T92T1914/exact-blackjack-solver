"""The saved timing results and the check that reads them.

`tools/compiled_benchmark.py` times the Python route and the compiled core and
saves every sample. Two runs are saved, the first from before the core kept
anything between calls and the second with the core keeping its tables. These
tests run the check mode on both files, change one thing at a time in a copy of
the second and expect the check to notice, and run each timer for one loop.
They need neither pyperf nor the core. With the core installed the check also
compares its values with the saved ones, and the tests check that a cold call
starts with nothing kept and a warm one answers from what was kept. No test
asserts that either route is faster.
"""
from __future__ import annotations

import copy
import json
import os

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


def test_the_ratio_is_python_time_over_core_time():
    row = bench.compare([[4.0, 4.0], [4.0, 4.0]], [[1.0, 1.0], [1.0, 1.0]])
    assert row['ratio'] == row['ratio_low'] == row['ratio_high'] == 4.0
    spread = bench.compare([[3.0], [5.0], [4.0]], [[1.0], [2.0], [1.5]])
    assert spread['ratio_low'] < spread['ratio'] < spread['ratio_high']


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
