# Compiled core

[The wrapper](../bj/compiled_core.py) | [The C++ source](../compiled_core/src) | [Saved timings](compiled-benchmark-kept-tables.json) | [The first run](compiled-benchmark-results.json) | [The hand checks run](compiled-benchmark-hand-checks.json) | [The benchmark](../tools/compiled_benchmark.py)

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
`double_ev`, `action_values` and `derive_table`, and `kept_info` and
`clear_kept` for what the core keeps between calls. Without the core,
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

## What the core keeps

Python keeps every dealer distribution and every hit and double value it
computes for as long as the process runs, and works a stand value out again
from the kept distribution each time. The core keeps whole requests instead. For a dealer
request it keeps the object that holds the flat table for that upcard, shoe and
soft 17 rule. For a hand it keeps the object that holds the hand's two tables,
keyed on the same three and the starting total and softness. A later request
with the same arguments answers from that object and computes nothing again.
Stand, hit and double on one hand share one object, whichever of them comes
first. The dealer tables behind a hand's stand values are made and dropped
inside the call, as before, and never kept.

Each of the two caches keeps 64 objects. When one is full, the new object takes
the place of the one used least recently. A table indexes only cards worth a
fixed number of hard points, so its size has a ceiling whatever the shoe. A
dealer problem has at most 658 slots, which is the table against an ace. A hand
has at most 1,900 stand slots and 1,477 hit slots, which is a soft 12. A dealer
slot holds six probabilities in 48 bytes and a hand slot one value in 8, and
each has one more byte that marks it filled. So the most the core keeps is 64
dealer tables of 658 slots and 64 hands of 1,900 and 1,477 slots, with their
index tables and keys. `kept_info()` reports each cache's count of that in
bytes, from the sizes and capacities of what it holds. On the build I timed,
both caches full of the largest objects counted 4,445,136 bytes. The count
leaves out what the allocator adds, and I did not measure the memory of the
process.

Each table entry is written once, when its value is complete, and a refused
request puts every drawn card back, so a kept object answers the next request
exactly as a new one would. A lock guards each cache for the whole of a call.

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
6. What the core keeps. A kept answer must equal a new one bit for bit, and
   one request must never answer for another. A full cache must drop the
   object used least recently. After a refusal a kept object must answer as a
   new one would. A seeded run of 4,000 requests on small shoes, across five
   times as many dealer keys as a cache holds, compares every answer with
   Python, refusals included.

CI builds the core on Linux and Windows for Python 3.11, 3.12 and 3.13 and
fails if it is missing. To run the same comparison with the core built, in a
Unix shell:

```sh
BJ_REQUIRE_COMPILED_CORE=1 python -m pytest -q tests/test_compiled_core.py tests/test_compiled_actions.py tests/test_compiled_kept_tables.py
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

One run of the benchmark, recorded at revision `f37fec1`, with the core keeping
what it computes as the section above describes.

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

The two routes do not make the same checks. A dealer request goes through
`bj.dealer.dealer_distribution` or the core's `dealer_distribution`, and both
check and normalize their arguments on every call. A hand request goes through
the core's `action_values`, which checks them too. On the Python side it calls
`_stand_ev`, `_hit_ev` and `_double_ev` in `bj.ev` directly, and on a repeat
those answer from the memo tables without normalizing or checking anything.

A cold call starts with every Python memo table and both of the core's caches
empty, in a process that is already running, and the clearing is not timed. A
warm call repeats a request the process has just made, so Python answers from
its memo tables and the core from the object it kept. The ratio is mean Python
time over mean core time, so above 1 means the core took less. The range is a
95 percent bootstrap over the process means.

### Cold

| Request | Python | Core | Ratio | Range |
|---|---|---|---|---|
| dealer ace up | 2.02 ms | 30.5 us | 66.3 | 65.3 to 67.4 |
| dealer six up | 971 us | 16.4 us | 59.1 | 57.9 to 60.8 |
| dealer ten up | 237 us | 7.54 us | 31.5 | 31.1 to 31.9 |
| hard 5 against 2 | 978 ms | 35 ms | 27.9 | 27.7 to 28.2 |
| hard 16 against ten | 3.59 ms | 67.4 us | 53.3 | 52.5 to 54.1 |
| soft 18 against 9 | 74 ms | 1.75 ms | 42.4 | 41.8 to 42.9 |

### Warm

| Request | Python | Core | Ratio | Range |
|---|---|---|---|---|
| dealer ace up | 4.1 us | 4.25 us | 0.966 | 0.949 to 0.987 |
| dealer six up | 4.21 us | 4.4 us | 0.957 | 0.94 to 0.981 |
| dealer ten up | 4.08 us | 4.28 us | 0.953 | 0.931 to 0.977 |
| hard 5 against 2 | 681 ns | 4.59 us | 0.148 | 0.145 to 0.151 |
| hard 16 against ten | 675 ns | 4.56 us | 0.148 | 0.144 to 0.152 |
| soft 18 against 9 | 674 ns | 4.63 us | 0.145 | 0.142 to 0.149 |

On the cold requests the core took less time than Python on all six. On the
warm requests it took more on all six. On the dealer requests the core's mean
was 3.5 to 4.9 percent above Python's. On the hands it was 6.7 to 6.9 times
Python's, and there only the core's route checks its arguments, so this run
cannot say how much of that gap is the lookup itself. The section after this
one times the hands again with the checks left out on both routes.

The first run, at `24ed41d`, timed the core before it kept anything. It is
saved in [compiled-benchmark-results.json](compiled-benchmark-results.json).
Its cold ratios ran from 32.5 to 80.1. Its warm ratios ran from 0.0000249 to
0.621, because the core computed every repeated request again, and its slowest
warm core mean, on a hand, was 36.3 ms. In this run the slowest warm core mean
was 4.63 us.

## The hands with the same checks on both routes

A third run, recorded at revision `0aec87f` on the same desktop with the same
software and settings, times the three hand requests again, warm, on three
routes. It is saved in
[compiled-benchmark-hand-checks.json](compiled-benchmark-hand-checks.json).

1. Python is the hand route above. It calls `_stand_ev`, `_hit_ev` and
   `_double_ev` and checks nothing.
2. Native calls the core's own `action_values` with the arguments the wrapper
   checked and converted once, before the timing, and builds the same dict
   the wrapper returns. It makes none of the wrapper's checks while it is
   timed.
3. Core is the hand route above, through the wrapper, which checks and
   converts its arguments on every call.

They ran in that order for each hand, so native ran next to each of the
routes it is compared with. The ratio is mean Python time over mean native
time, so above 1 means the core took less. The range is the same bootstrap as
above.

| Request | Python | Native | Core | Ratio | Range |
|---|---|---|---|---|---|
| hard 5 against 2 | 639 ns | 192 ns | 4.33 us | 3.33 | 3.27 to 3.39 |
| hard 16 against ten | 648 ns | 191 ns | 4.23 us | 3.39 | 3.28 to 3.55 |
| soft 18 against 9 | 638 ns | 192 ns | 4.37 us | 3.32 | 3.24 to 3.41 |

The checks are the core's mean less the native mean, with the same bootstrap
over the difference, so they hold everything the wrapper does in Python before
the native call, its own function calls included. The share is that
difference over the core's mean.

| Request | Checks | Range | Share of the core's time |
|---|---|---|---|
| hard 5 against 2 | 4.14 us | 4.1 us to 4.17 us | 95.6 percent |
| hard 16 against ten | 4.04 us | 3.97 us to 4.12 us | 95.5 percent |
| soft 18 against 9 | 4.18 us | 4.11 us to 4.27 us | 95.6 percent |

With neither route checking, Python took 3.3 to 3.4 times as long as the core
on all three hands. The core's route through the wrapper spent 95.5 to 95.6
percent of its time on the checks. In this run the checks took longer than the
whole gap between the core's route and Python's, so without them the core took
less time. Python over core in this run was 0.146 to 0.153, near the 0.145 to
0.148 of the run above.

This run has limits of its own, besides those below.

1. Native skips only the checks the wrapper makes in Python. It still pays for
   nanobind checking and converting its arguments and for the tuple it
   returns, and the Python route still hashes its arguments for its memo
   tables. Both are timed through a small Python function that builds the same
   dict, a cost that both means share and that pulls the ratio toward 1.
   Neither number is the lookup alone.
2. The routes do different work on a repeat. Python makes three memo lookups
   and works the stand value out again from the kept dealer distribution. The
   core finds one kept hand and returns all three values from it. The ratio
   compares the two routes as they are built.
3. Native is a route for the benchmark. A caller of `bj.compiled_core` pays
   for the checks on every call, so the core route above is what that caller
   sees.
4. The dealer requests were not timed this way. Both dealer routes check and
   normalize their arguments on every call, and this run does not say how much
   of their time that takes.

## What the timings do not show

1. Each run is one session on one desktop. pyperf warned during each run that
   results may be unstable. I did not tune or isolate the machine, and other
   work may have been running. The Python code is the same at all three
   revisions, yet its means in the second run were 13 to 30 percent below those
   of the first run, which shows how far two runs on this desktop can differ.
2. The range covers the spread between worker processes. The processes for one
   route ran as a block, so it does not cover drift between blocks, other days
   or other machines.
3. They cover six requests. No split or resplit request is timed, so nothing
   here describes the whole chart or a whole game value, both of which spend
   time in the Python split routes.
4. They compare this C++ with this Python. They do not show how fast either
   language can be, and I compare no other project.
5. The core was built with nanobind's default release options. I tried no other
   optimization settings. The memory figure above counts what the caches hold,
   and I did not measure the memory of the process.
6. Each timed process repeats one request, so a warm core call finds one object
   in its cache. A cache is searched in order, and no timing here shows the
   cost of a search through 64 objects.
7. The benchmark cannot tell whether an installed binary came from the revision
   it records. I rebuilt the core from `f37fec1` right before the second run
   and from `0aec87f` right before the third.

`python tools/compiled_benchmark.py --check` rebuilds the ratios and ranges
from the saved samples and compares the saved values with the Python reference.
It does not time anything. `--results` points it at another saved run, such as
`docs/compiled-benchmark-hand-checks.json`. To record a run of your own, build
the core again, then:

```sh
python -m pip install -r requirements-bench.txt
python tools/compiled_benchmark.py --results timings.json
python tools/compiled_benchmark.py --plan checks --results checks.json
```

The first command times the six requests on both routes. The second times the
three hands on the Python, native and core routes.
