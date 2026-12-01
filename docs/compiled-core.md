# Compiled core

[The wrapper](../bj/compiled_core.py) | [The C++ source](../compiled_core/src) | [Saved timings](compiled-benchmark-results.json) | [The benchmark](../tools/compiled_benchmark.py)

I wrote part of the default model again in C++ to see what it buys and to have
a second implementation that has to match the first. The core holds the dealer
distribution and the stand, hit and double values. The split and resplit routes
are not in it. The Python route in `bj.dealer` and `bj.ev` stays the default
and the reference, and nothing else in the package calls the core.

## Build it

The package installs and runs without a compiler. The core is a separate step
that needs a C++17 compiler. From the repository root:

```sh
python -m pip install ./compiled_core
```

`bj.compiled_core` then gives `dealer_distribution`, `stand_ev`, `hit_ev`,
`double_ev`, `action_values` and `derive_table`. Without the core,
`available()` returns False and those calls raise `CompiledCoreUnavailable`.
`derive_table` takes stand, hit and double from the core and every split value
from Python.

## The composition index

Python remembers a dealer state under the hand and the whole shoe, a tuple of
ten counts, and finds it by hashing. The core uses something one call already knows. The
upcard and the starting shoe are fixed, so each dealer state is that shoe minus
the cards drawn since, and those cards alone fix the dealer's total and
softness. Their order does not matter.

A dealer who still has to draw has a hard total of at most 16. So the drawn
cards are worth at most 16 minus the upcard, counting an ace as 1. Only a
limited set of card counts fits under that budget. The core counts them before
it starts and numbers them in lexicographic order over the counts of A, 2 to 9
and T. For one set of drawn cards, it adds up how many earlier sets take fewer
of each rank while matching on the ranks before it. That sum is the slot in a
flat array. Every admitted set gets its own slot, so the numbering has no gaps,
though a calculation does not visit all of them. For a six deck shoe less the
upcard the table has 658 slots against an ace and 30 against a ten.

The player's hand works the same way. One flat table holds hit values and one
holds stand values, both indexed by the cards the player has drawn. Each new
stand value asks for the dealer distribution of the shoe that hand leaves.

## Why the values agree

The C++ follows the Python functions step by step, with the same rank order,
the same draw probabilities and the same order of addition. Both use binary64.
The build asks the compiler not to fuse a multiply and an add. Within the
inputs the core accepts, a call that Python refuses must be refused by the core
with the same message.

The tests compare the two within `1e-12`:

1. The dealer distribution after the peek for every upcard and shoe Python asks
   the dealer about while it derives the default chart, the H17 chart and the
   chart without double after split. That is 161,890 distinct pairs of upcard
   and shoe for each chart. They include those Python asks about while it values
   splits, though no split route is in the core. Each must sum to 1.
2. The dealer distribution against every upcard for six decks less the upcard,
   alone and less each two card hand, under S17 and H17, after the peek and
   before it. Each must sum to 1.
3. Every stand, hit and double value behind the chart for the same three
   tables, and the three derived charts cell by cell.
4. The 45 published cells, held to 0.0001 through the core.
5. The named small shoes of the [rational cross check](rational-cross-check.md)
   and random small shoes where refusals are common. On the named shoes the
   core is also compared with exact fractions.

CI builds the core on Linux and Windows for Python 3.11, 3.12 and 3.13 and
fails if it is missing. To run the same comparison with the core built, in a
Unix shell:

```sh
BJ_REQUIRE_COMPILED_CORE=1 python -m pytest -q tests/test_compiled_core.py tests/test_compiled_actions.py
```

In PowerShell set `$env:BJ_REQUIRE_COMPILED_CORE = '1'` first, then run the
`python` command.

The core refuses a shoe of more than 2,147,483,647 cards. It also refuses a
hand total outside 2 to 21, or below 12 when soft, except that a stand above 21
is worth -1 on both routes. Agreement with Python shows that two
implementations of one model match. It says nothing about whether the model is
the right one, and writing the second from the first means they can share a
mistake. The exact fractions come from a third implementation that imports
nothing from `bj`.

## Timings from one run

One run of the benchmark, recorded at revision `24ed41d`.

| Item | Value |
|---|---|
| Processor | AMD Ryzen 7 7800X3D, 16 logical processors |
| Operating system | Windows, build 10.0.26300 |
| Python | CPython 3.11.8, 64 bit |
| Compiler | MSVC 194435228 |
| Packages | nanobind 3.1.0, scikit-build-core 1.1.2, pyperf 2.11.0, numpy 2.4.6 |
| Processes | 20 for each request, route and state, with 3 values and 1 warmup each |

All six requests use a fresh six deck shoe less the cards named, under the
default rules. The three dealer requests ask for the distribution after the
peek with an ace, a six or a ten up. The three hand requests ask for stand, hit
and double on 2,3 against 2, T,6 against T and A,7 against 9.

A cold call starts with every Python memo table empty, in a process that is
already running, and the clearing is not timed. A warm call repeats a request
the process has just made. The ratio is mean Python time over mean core time,
so above 1 means the core took less. The range is a 95 percent bootstrap over
the process means.

### Cold

| Request | Python | Core | Ratio | Range |
|---|---|---|---|---|
| dealer ace up | 2.41 ms | 30.1 us | 80.1 | 78.1 to 82.3 |
| dealer six up | 1.16 ms | 17 us | 68.1 | 66 to 70.3 |
| dealer ten up | 274 us | 8.44 us | 32.5 | 31.3 to 33.6 |
| hard 5 against 2 | 1.35 s | 35.8 ms | 37.8 | 36.2 to 39.5 |
| hard 16 against ten | 4.7 ms | 67.3 us | 69.9 | 66.8 to 73 |
| soft 18 against 9 | 106 ms | 1.85 ms | 57.4 | 54.6 to 60.3 |

### Warm

| Request | Python | Core | Ratio | Range |
|---|---|---|---|---|
| dealer ace up | 4.79 us | 30.2 us | 0.159 | 0.153 to 0.164 |
| dealer six up | 5.12 us | 16.5 us | 0.311 | 0.297 to 0.327 |
| dealer ten up | 5.04 us | 8.12 us | 0.621 | 0.599 to 0.642 |
| hard 5 against 2 | 903 ns | 36.3 ms | 0.0000249 | 0.0000237 to 0.0000261 |
| hard 16 against ten | 864 ns | 69 us | 0.0125 | 0.0118 to 0.0133 |
| soft 18 against 9 | 851 ns | 1.78 ms | 0.000478 | 0.00045 to 0.000507 |

On the cold requests the core took less time than Python on all six. On the
warm requests it took more on all six. Python answers a repeated request from
what its memo tables hold. The core keeps nothing between calls and computes it again, so
on these six repeated requests the Python route was the faster one.

## What the timings do not show

1. They are one run on one desktop in one session. pyperf warned during the run
   that results may be unstable. I did not tune or isolate the machine, and
   other work may have been running.
2. The range covers the spread between worker processes. The processes for one
   route ran as a block, so it does not cover drift between blocks, other days
   or other machines.
3. They cover six requests. No split or resplit request is timed, so nothing
   here describes the whole chart or a whole game value, both of which spend
   time in the Python split routes.
4. They compare this C++ with this Python. They do not show how fast either
   language can be, and I compare no other project.
5. The core was built with nanobind's default release options. I tried no other
   optimization settings, and I did not measure memory.
6. The benchmark cannot tell whether an installed binary came from the revision
   it records. I rebuilt the core from `24ed41d` right before this run.

`python tools/compiled_benchmark.py --check` rebuilds the ratios and ranges
from the saved samples and compares the saved values with the Python reference.
It does not time anything. To record a run of your own, build the core again,
then:

```sh
python -m pip install -r requirements-bench.txt
python tools/compiled_benchmark.py --results timings.json
```
