"""The Python reference values the native timing harness compares the core with.

`compiled_core/latency/reference.txt` holds every value `bj_latency` checks,
written by `tools/latency_reference.py` from `bj.dealer` and `bj.ev`. These
tests run its check mode, read the file back as the harness does and compare
it with the requests of `tools/compiled_benchmark.py`, and check the occupancy
keys. They need neither the core nor a compiler. With the core installed they
also compare the core with every value in the file.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

import pytest

from bj import compiled_core
from bj.core import RANKS, STANDARD, fresh_shoe, remove_card
from tools import compiled_benchmark as bench
from tools import latency_reference as ref

ROOT = Path(__file__).resolve().parents[1]
REQUIRED = os.environ.get('BJ_REQUIRE_COMPILED_CORE') == '1'
needs_core = pytest.mark.skipif(
    not compiled_core.available() and not REQUIRED,
    reason='the optional compiled core is not installed',
)


def read() -> list[dict]:
    """The file as the harness reads it, one dict per request line."""
    rows = []
    for line in ref.REFERENCE.read_text(encoding='utf-8').splitlines():
        if not line or line.startswith('#'):
            continue
        group, name, kind, up, s17, total, soft, *rest = line.split()
        shoe, values = rest[:10], rest[10:]
        rows.append({'group': group, 'name': name, 'kind': kind, 'up': int(up),
                     's17': s17 == '1', 'total': int(total), 'soft': soft == '1',
                     'shoe': tuple(int(count) for count in shoe),
                     'values': [float.fromhex(value) for value in values]})
    return rows


ROWS = read()
NAMED = [row for row in ROWS if row['group'] == 'named']
KEYS = [row for row in ROWS if row['group'] == 'occupancy']


def test_check_mode_passes_on_the_saved_file(capsys):
    assert ref.main(['--check']) == 0, capsys.readouterr().err


def test_check_mode_notices_a_changed_value(tmp_path, capsys):
    text = ref.REFERENCE.read_text(encoding='utf-8')
    value = text.rsplit(' ', 1)[1].strip()
    changed = tmp_path / 'reference.txt'
    changed.write_text(text.replace(value, float.hex(float.fromhex(value) + 1e-9)),
                       encoding='utf-8', newline='\n')
    assert ref.main(['--check', '--reference', str(changed)]) == 1
    assert 'differs' in capsys.readouterr().err


def test_the_named_requests_are_the_ones_the_benchmark_times():
    assert [row['name'].replace('_', ' ') for row in NAMED] == list(bench.REQUESTS)
    for row, (name, (up, cards)) in zip(NAMED, bench.REQUESTS.items()):
        assert RANKS[row['up']] == up
        assert row['kind'] == ('dealer' if cards is None else 'hand'), name
        assert row['shoe'] == bench.remove_cards(bench.fresh_shoe(bench.DECKS),
                                                 (up,) + (cards or ()))
        # The Python route of the benchmark gives exactly these values.
        assert row['values'] == bench.values_of(name, 'python'), name


def test_every_value_has_the_count_its_kind_gives():
    for row in ROWS:
        assert len(row['values']) == (7 if row['kind'] == 'dealer' else 3), row['name']
        assert row['s17'] is STANDARD.s17


def test_the_occupancy_keys_fill_the_dealer_cache_with_distinct_problems():
    assert len(KEYS) == ref.OCCUPANCY_KEYS == compiled_core.KEPT_ENTRIES
    assert len({(row['up'], row['shoe']) for row in KEYS}) == len(KEYS)
    for row in KEYS:
        assert row['kind'] == 'dealer'
        start = remove_card(fresh_shoe(ref.DECKS), row['up'])
        removed = [a - b for a, b in zip(start, row['shoe'])]
        assert min(removed) >= 0 and sum(removed) <= ref.OCCUPANCY_MAX_REMOVED
        assert sum(row['values']) == pytest.approx(1.0, abs=1e-12)


def test_every_value_is_written_exactly():
    for row in ROWS:
        assert all(float.fromhex(value.hex()) == value for value in row['values'])


@needs_core
def test_the_core_gives_every_value_in_the_file():
    for row in ROWS:
        up = RANKS[row['up']]
        if row['kind'] == 'dealer':
            found = compiled_core.dealer_distribution(up, row['shoe'], STANDARD)
        else:
            values = compiled_core.action_values(row['total'], row['soft'], up, row['shoe'],
                                                 STANDARD)
            found = [values['S'], values['H'], values['D']]
        assert list(found) == pytest.approx(row['values'], abs=1e-12, rel=0), row['name']


def _block(text: str, opening: str) -> str:
    """The lines between `opening` and its matching endif(), for a flat CMake file."""
    start = text.index(opening)
    depth, index = 0, start
    for match in re.finditer(r'^\s*(if|endif)\(', text[start:], flags=re.MULTILINE):
        depth += 1 if match.group(1) == 'if' else -1
        if depth == 0:
            index = start + match.end()
            break
    return text[start:index]


def test_only_the_python_module_build_names_nanobind_or_python():
    text = (ROOT / 'compiled_core/CMakeLists.txt').read_text(encoding='utf-8')
    code = '\n'.join(line.split('#', 1)[0] for line in text.splitlines())
    module = _block(code, 'if(SKBUILD)')
    harness = _block(code, 'if(BJ_BUILD_LATENCY)')
    assert 'nanobind_add_module' in module
    assert code.replace(module, '').lower().count('nanobind') == 0
    assert 'Python' not in code.replace(module, '')
    assert 'target_link_libraries(bj_latency PRIVATE bj_core)' in harness


def test_the_core_library_keeps_the_flags_the_module_target_gave_it():
    text = (ROOT / 'compiled_core/CMakeLists.txt').read_text(encoding='utf-8')
    for flag in ('"$<${BJ_SIZE_CONFIGS}:/Os>"', '"$<${BJ_SIZE_CONFIGS}:-Os>"',
                 '"$<${BJ_UNPROTECTED_CONFIGS}:/GS->"',
                 '"$<${BJ_UNPROTECTED_CONFIGS}:-fno-stack-protector>"',
                 'CXX_VISIBILITY_PRESET hidden', 'POSITION_INDEPENDENT_CODE ON',
                 'target_compile_options(bj_core PUBLIC /fp:precise)',
                 'target_compile_options(bj_core PUBLIC -ffp-contract=off)'):
        assert flag in text, flag
    assert 'nanobind_add_module(_bj_compiled_core STABLE_ABI src/module.cpp)' in text


def test_the_predictions_name_every_plan_and_request():
    text = (ROOT / 'docs/compiled-latency-predictions.md').read_text(encoding='utf-8')
    rows = re.findall(r'^\| (overhead|warm|cold|occupancy) \| ([^|]+) \| ([^|]+) \|$', text,
                      flags=re.MULTILINE)
    named = [row['name'].replace('_', ' ') for row in NAMED]
    assert [r for p, r, _ in rows if p == 'warm'] == named
    assert [r for p, r, _ in rows if p == 'cold'] == named
    assert [r for p, r, _ in rows if p == 'occupancy'] == [
        '1 kept problem', '16 kept problems', '64 kept problems']
    assert len([r for p, r, _ in rows if p == 'overhead']) == 1
    for _plan, _request, value in rows:
        assert re.fullmatch(r'[\d.,]+ (ns|us|ms)', value.strip()), value
