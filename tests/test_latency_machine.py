"""The machine plans of the native timing harness, run through its own binary.

`bj_latency` finds the levels of a memory latency curve in C++. These tests
plant curves whose levels are known, have the harness read them with
`--plan plateaus`, and check what it finds and what it refuses. They then run the
quick `cachelat`, `mutex`, `scan` and `level` plans and check the shape of what each
one saves. Of the times themselves they ask only that `cachelat` and `level` find two
levels, that a load takes longer after the longest walk than after the shortest, and
that a longer search takes longer.

They need a Release build of the harness, named by `BJ_LATENCY_HARNESS`, and are
skipped without one:

    cmake -S compiled_core -B build/latency -DBJ_BUILD_LATENCY=ON
    cmake --build build/latency --target bj_latency --config Release
    BJ_LATENCY_HARNESS=build/latency/bj_latency python -m pytest tests/test_latency_machine.py

With the Visual Studio generator the binary is in `build/latency/Release`.
"""
from __future__ import annotations

import json
import math
import os
import random
import re
import subprocess
from pathlib import Path
from statistics import median

import pytest

from tools import compiled_latency as lat

HARNESS = os.environ.get('BJ_LATENCY_HARNESS')
pytestmark = pytest.mark.skipif(
    not HARNESS, reason='BJ_LATENCY_HARNESS does not name a build of the harness')

KIB = 1024
MIB = 1024 * KIB
SMALLEST, LARGEST = 4 * KIB, 512 * MIB
# Capacity and latency of each level of an invented desktop.
DESKTOP = [(32 * KIB, 0.9), (1 * MIB, 3.0), (64 * MIB, 11.0), (None, 90.0)]


def run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([str(Path(HARNESS).resolve()), *args], capture_output=True, text=True,
                          timeout=300, check=False)


def sizes(per_octave: int = 4) -> list[int]:
    count = 17 * per_octave
    return [round(SMALLEST * 2 ** (i / per_octave) / 64) * 64 for i in range(count + 1)]


def planted(levels, per_octave: int = 4, noise: float = 0.0, seed: int = 1,
            climb: float = 0.0) -> list[tuple[int, float]]:
    """A curve with these levels, each reached over the octave past the last one's end.

    `noise` is the largest relative error of a point. `climb` is what the latency
    gains over each octave inside a level, as address translation makes it do.
    """
    rng = random.Random(seed)
    curve = []
    for size in sizes(per_octave):
        latency, start = levels[0][1], SMALLEST
        for (end, _), (_, slower) in zip(levels, levels[1:]):
            if size > end:
                share = min(1.0, (size / end - 1.0))
                latency += (slower - latency) * share
                start = end
        while size > 2 * start:
            latency *= 1 + climb
            start *= 2
        curve.append((size, latency * (1 + rng.uniform(-noise, noise))))
    return curve


def find(tmp_path: Path, curve) -> subprocess.CompletedProcess:
    path = tmp_path / 'curve.txt'
    path.write_text('# a planted curve\n' + ''.join(f'{b} {ns!r}\n' for b, ns in curve),
                    encoding='utf-8')
    return run('--plan', 'plateaus', '--curve', str(path))


def levels_of(text: str) -> list[tuple[int, int, float]]:
    found = re.findall(r'^level \d+: (\d+) to (\d+) bytes, (\S+) ns a load$', text, re.MULTILINE)
    return [(int(a), int(b), float(ns)) for a, b, ns in found]


@pytest.mark.parametrize('per_octave', [2, 4])
@pytest.mark.parametrize('seed', range(8))
def test_one_latency_is_found_for_each_planted_level(tmp_path, per_octave, seed):
    done = find(tmp_path, planted(DESKTOP, per_octave, noise=0.04, seed=seed))
    assert done.returncode == 0, done.stderr
    found = levels_of(done.stdout)
    assert [ns for _, _, ns in found] == pytest.approx([ns for _, ns in DESKTOP], rel=0.06)
    for (first, last, _), (end, _) in zip(found, DESKTOP):
        assert first < last <= (end or LARGEST) * 1.5


def test_a_level_that_climbs_slowly_is_still_one_level(tmp_path):
    done = find(tmp_path, planted(DESKTOP, climb=0.08))
    assert done.returncode == 0, done.stderr
    assert len(levels_of(done.stdout)) == len(DESKTOP)


@pytest.mark.parametrize('walk', [6.0, 9.0])
def test_a_level_keeps_the_latency_of_its_smallest_buffers(tmp_path, walk):
    # A 96 MiB cache at 10 ns whose translations are held up to 12 MiB. Past that
    # each load also pays part of a page walk, more of them as the buffer grows.
    curve = []
    for size, ns in planted([(32 * KIB, 0.9), (1 * MIB, 3.0), (96 * MIB, 10.0), (None, 90.0)]):
        curve.append((size, ns + walk * max(0.0, 1 - 12 * MIB / size)))
    done = find(tmp_path, curve)
    assert done.returncode == 0, done.stderr
    third = levels_of(done.stdout)[2]
    assert third[2] == pytest.approx(10.0, rel=0.03)
    assert 'also in level 3' in done.stdout
    assert len(levels_of(done.stdout)) == 4


def test_the_last_level_takes_the_latency_of_its_largest_buffers(tmp_path):
    # Two flat stretches less than a factor of two apart, as a shared machine gave.
    done = find(tmp_path, planted([(32 * KIB, 1.4), (1 * MIB, 4.5), (6 * MIB, 36.7),
                                   (48 * MIB, 80.1), (None, 158.0)]))
    assert done.returncode == 0, done.stderr
    found = levels_of(done.stdout)
    assert [ns for _, _, ns in found] == pytest.approx([1.4, 4.5, 36.7, 158.0], rel=0.03)
    assert found[-1][1] == LARGEST
    assert 'also in level 4' in done.stdout


def test_a_memory_level_that_climbs_a_little_still_ends_flat(tmp_path):
    # Memory gains 5 percent an octave and a little more at its last point, which is
    # then more than 25 percent above its first. Its last four octaves are flat all
    # the same, and a longer flat stretch stops one point short of the end.
    curve = planted([(32 * KIB, 0.9), (512 * KIB, 3.3), (8 * MIB, 14.0), (None, 108.0)])
    curve = [(size, ns * 1.05 ** max(0.0, math.log2(size / (16 * MIB)))) for size, ns in curve]
    curve[-1] = (LARGEST, curve[-1][1] * 1.02)
    memory = [ns for size, ns in curve if size >= 16 * MIB]
    assert memory[-1] > 1.25 * memory[0]
    assert memory[-1] < 1.25 * memory[4]
    assert memory[-2] < 1.25 * memory[1]
    done = find(tmp_path, curve)
    assert done.returncode == 0, done.stderr
    found = levels_of(done.stdout)
    assert len(found) == 4
    assert found[-1][1] == LARGEST
    assert 108.0 < found[-1][2] < curve[-1][1]


def test_a_curve_still_climbing_at_its_largest_buffer_fails(tmp_path):
    # The last octave of a 96 MiB cache that keeps part of a buffer it cannot hold.
    curve = planted([(32 * KIB, 0.9), (1 * MIB, 3.0), (None, 10.0)])
    tail = [30.0, 42.0, 54.0, 61.0, 67.4, 73.6, 79.2, 84.0, 88.4]
    curve[-len(tail):] = [(size, ns) for (size, _), ns in zip(curve[-len(tail):], tail)]
    done = find(tmp_path, curve)
    assert done.returncode == 1
    assert 'still climbing' in done.stderr
    assert len(levels_of(done.stdout)) == 3


def test_a_machine_with_two_levels_has_two(tmp_path):
    done = find(tmp_path, planted([(256 * KIB, 1.5), (None, 60.0)]))
    assert [ns for _, _, ns in levels_of(done.stdout)] == pytest.approx([1.5, 60.0])


@pytest.mark.parametrize('slope', [0.4, 0.5, 1.0])
def test_a_curve_that_only_climbs_has_no_plateau_and_fails(tmp_path, slope):
    done = find(tmp_path, [(b, (b / SMALLEST) ** slope) for b in sizes()])
    assert done.returncode == 1
    assert 'no plateau' in done.stderr
    assert levels_of(done.stdout) == []


def test_a_curve_of_noise_has_no_plateau_and_fails(tmp_path):
    rng = random.Random(5)
    done = find(tmp_path, [(b, 10 ** rng.uniform(0, 3)) for b in sizes()])
    assert done.returncode == 1
    assert 'no plateau' in done.stderr


def test_a_chase_that_never_leaves_a_level_fails(tmp_path):
    done = find(tmp_path, [(b, 1.0) for b in sizes()])
    assert done.returncode == 1
    assert 'one plateau' in done.stderr


def test_a_curve_that_falls_fails(tmp_path):
    curve = planted(DESKTOP)
    done = find(tmp_path, list(zip((b for b, _ in curve), (ns for _, ns in reversed(curve)))))
    assert done.returncode == 1
    assert 'falls' in done.stderr


@pytest.mark.parametrize('line', ['4096', '4096 fast', '4096 1.0 2.0', '4096 -1', '4096 0',
                                  '4096 1\n4096 1'])
def test_a_curve_that_cannot_be_read_fails(tmp_path, line):
    path = tmp_path / 'curve.txt'
    path.write_text(line + '\n', encoding='utf-8')
    done = run('--plan', 'plateaus', '--curve', str(path))
    assert done.returncode == 1
    assert 'FAILED' in done.stderr


@pytest.mark.parametrize('args', [
    ('--plan', 'warm', '--quick'),
    ('--plan', 'plateaus'),
    ('--plan', 'smoke', '--curve', 'curve.txt'),
    ('--plan', 'cachelat'),
    ('--plan', 'level'),
    ('--plan', 'mutex', '--quick', '--samples', '5'),
    ('--plan', 'scan', '--quick', '--raw', '.'),
])
def test_a_command_the_harness_cannot_use_exits_two_with_the_usage(args):
    done = run(*args)
    assert done.returncode == 2
    assert 'usage: bj_latency' in done.stderr


def middle(histogram: list[list[int]]) -> int:
    """The nearest rank median of [ticks, count] pairs, as the harness takes it."""
    ticks = sorted(t for t, n in histogram for _ in range(n))
    return ticks[math.ceil(len(ticks) / 2) - 1]


def quick(plan: str, tmp_path: Path) -> tuple[dict, str]:
    path = tmp_path / f'{plan}.json'
    done = run('--plan', plan, '--quick', '--output', str(path))
    assert done.returncode == 0, done.stdout + done.stderr
    data = json.loads(path.read_text(encoding='utf-8'))
    assert data['plan'] == plan and data['quick'] is True
    assert sum(n for _, n in data['overhead']['histogram']) == data['overhead']['samples']
    return data, done.stdout


def test_the_quick_cachelat_plan_saves_a_curve_and_its_levels(tmp_path):
    data, printed = quick('cachelat', tmp_path)
    curve = data['curve']
    assert [point['bytes'] for point in curve] == sizes(per_octave=2)
    assert (curve[0]['bytes'], curve[-1]['bytes']) == (SMALLEST, LARGEST)
    rate = data['clock']['ticks_per_second']
    for point in curve:
        assert len(point['ticks']) == 3
        assert point['ns_per_load'] == pytest.approx(
            median(point['ticks']) * 1e9 / rate / data['loads'])

    # One latency for each level, the median of the points it covers.
    assert len(data['levels']) == len(levels_of(printed)) >= 2
    assert data['levels'][-1]['single_bytes'] == LARGEST
    for level in data['levels']:
        inside = [point['ns_per_load'] for point in curve
                  if level['from_bytes'] <= point['bytes'] <= level['to_bytes']]
        assert level['ns_per_load'] == pytest.approx(median(inside))
        assert all(level['ns_per_load'] / 2 < other['ns_per_load'] < level['ns_per_load'] * 2
                   for other in level['others'])
        assert sum(n for _, n in level['histogram']) == level['samples'] == 20000

    # The saved curve gives the same levels again.
    again = find(tmp_path, [(point['bytes'], point['ns_per_load']) for point in curve])
    assert levels_of(again.stdout) == levels_of(printed)


def test_the_quick_mutex_plan_saves_the_lock_beside_an_empty_batch(tmp_path):
    data, _ = quick('mutex', tmp_path)
    empty, lock = data['steps']
    assert (empty['name'], lock['name']) == ('empty', 'lock')
    assert empty['samples'] == 0 and lock['samples'] == 20000
    assert sum(n for _, n in lock['histogram']) == lock['samples']
    assert lock['ns_per_step'] > 0


def test_the_quick_scan_plan_gives_the_cost_of_each_further_kept_problem(tmp_path):
    data, _ = quick('scan', tmp_path)
    steps = data['steps']
    assert [(s['name'], s['kept'], s['position']) for s in steps] == [
        ('empty', 0, ''), *(('search', n, 'last') for n in (1, 2, 4, 8, 16, 32, 64)),
        *(('search', n, 'random') for n in (1, 16, 64))]
    rate = data['clock']['ticks_per_second']
    for step in steps:
        assert step['ns_per_step'] == pytest.approx(
            median(step['batches']) * 1e9 / rate / step['steps'])
    last = [(s['kept'], s['ns_per_step']) for s in steps if s['position'] == 'last']
    mean_n = sum(n for n, _ in last) / len(last)
    mean_ns = sum(ns for _, ns in last) / len(last)
    slope = (sum((n - mean_n) * (ns - mean_ns) for n, ns in last)
             / sum((n - mean_n) ** 2 for n, _ in last))
    assert data['ns_per_kept'] == pytest.approx(slope)
    assert data['ns_per_kept'] > 0
    few, many = (s['ns_per_step'] for s in steps[-2:])
    assert data['ns_per_kept_random'] == pytest.approx((many - few) / 24)
    # Eight bytes each for the hash, the last use and the pointer, after a key of
    # ten counts, a rank and a flag.
    assert data['entry_bytes'] == 112


def test_the_quick_level_plan_checks_every_cell_and_times_none(tmp_path):
    data, printed = quick('level', tmp_path)
    count = len(data['levels'])
    assert [probe['level'] for probe in data['probes']] == list(range(1, count + 1))
    # Each walk is as long as the chase that found the level. The first level gets
    # the smallest one.
    walks = [SMALLEST] + [level['single_bytes'] for level in data['levels'][1:]]
    assert [probe['walk_bytes'] for probe in data['probes']] == walks
    rate = data['clock']['ticks_per_second']
    for probe in data['probes']:
        assert probe['samples'] == sum(n for _, n in probe['histogram']) == 101
        ticks = middle(probe['histogram']) - middle(data['overhead']['histogram'])
        assert probe['ns_per_load'] == pytest.approx(ticks * 1e9 / rate / probe['loads'])
        ratio = probe['ns_per_load'] / data['levels'][probe['level'] - 1]['ns_per_load']
        slow_enough = probe['level'] == 1 or ratio >= 1 / 1.5
        fast_enough = probe['level'] == count or ratio <= 1.5
        assert probe['fits'] is (slow_enough and fast_enough)
    # A walk that read nothing would leave every probe in the first level.
    assert data['probes'][-1]['ns_per_load'] > 2 * data['probes'][0]['ns_per_load']

    cells = [(run['level'], run['kept']) for run in data['runs']]
    assert cells == [(level, kept) for level in range(1, count + 1) for kept in (1, 16, 64)]
    for cell in data['runs']:
        assert cell['walk_bytes'] == walks[cell['level'] - 1]
        # Seven values each: filling the cache, then 50 lookups made twice.
        assert cell['values_checked'] == 7 * (cell['kept'] + 2 * 50)
        assert 0 <= cell['largest_difference'] <= 1e-12
        assert cell['samples'] == 0 and cell['histogram'] == []
    assert printed.count('values agree, lookups not timed') == len(cells)


def test_a_quick_plan_needs_no_file(tmp_path):
    done = run('--plan', 'mutex', '--quick')
    assert done.returncode == 0, done.stderr
    assert 'saved' not in done.stdout


def test_the_summary_tool_refuses_a_machine_plan(tmp_path):
    data, _ = quick('mutex', tmp_path)
    source = tmp_path / 'mutex.json'
    out = tmp_path / 'out.json'
    assert data['schema'] == lat.HARNESS_SCHEMA
    assert lat.main(['--summarize', str(source), '--output', str(out)]) == 1
    assert not out.exists()
