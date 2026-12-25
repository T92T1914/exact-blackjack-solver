# Compiled core

[The wrapper](../bj/compiled_core.py) | [The C++ source](../compiled_core/src) | [Saved timings](compiled-benchmark-kept-tables.json) | [The first run](compiled-benchmark-results.json) | [The hand checks run](compiled-benchmark-hand-checks.json) | [The dealer checks run](compiled-benchmark-dealer-checks.json) | [The plain int runs](#cheaper-checks-on-plain-int-counts) | [The first lookup runs](#the-first-lookup-for-every-rank) | [The benchmark](../tools/compiled_benchmark.py)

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

Addressing removed cards by their place in an enumeration is not new. Nairn
(2019) stores the dealer's results for a deck with some cards removed in a table
and finds each entry from the removed cards put in decreasing order, so the same
composition always lands on the same slot. His table holds up to a chosen number of
removed cards, and it serves his split calculation in
[Exact Calculation of Expected Values for Splitting Pairs in Blackjack](https://arxiv.org/abs/1909.13710).
The core instead numbers the sets of drawn cards that fit the dealer's hard total budget.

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
cannot say how much of that gap is the lookup itself. The two sections after
this one time the hands and then the dealer requests again with the checks left
out on both routes.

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
4. This run does not time the dealer requests. The next section does.

## The dealer requests with the same checks on both routes

A fourth run, recorded at revision `eda7ab5` on the same desktop with the same
software and settings, times the three dealer requests again, warm, on four
routes. It is saved in
[compiled-benchmark-dealer-checks.json](compiled-benchmark-dealer-checks.json).

1. Python is `bj.dealer.dealer_distribution`, the dealer route above. It checks
   and normalizes its arguments on every call.
2. Unchecked calls `_distribution`, the memoized function behind it, with the
   arguments normalized once, before the timing.
3. Native calls the core's own `dealer_distribution` with the arguments the
   wrapper's helpers checked and converted once, before the timing.
4. Core is the dealer route above, through the wrapper, which checks and
   converts its arguments on every call.

They ran in that order for each upcard. The ratio is mean unchecked time over
mean native time, so above 1 means the core took less. The range is the same
bootstrap as above.

| Request | Unchecked | Native | Ratio | Range |
|---|---|---|---|---|
| dealer ace up | 85.8 ns | 139 ns | 0.618 | 0.608 to 0.626 |
| dealer six up | 91.1 ns | 139 ns | 0.655 | 0.641 to 0.666 |
| dealer ten up | 86.4 ns | 140 ns | 0.616 | 0.608 to 0.625 |

The checks on each side are the public function's mean less the mean of the
function behind it, with the same bootstrap over the difference. The Python
checks are Python less unchecked and the core checks are core less native.

| Request | Python | Core | Python checks | Range | Core checks | Range |
|---|---|---|---|---|---|---|
| dealer ace up | 3.8 us | 4.04 us | 3.72 us | 3.69 us to 3.74 us | 3.9 us | 3.86 us to 3.96 us |
| dealer six up | 3.92 us | 4.09 us | 3.83 us | 3.79 us to 3.87 us | 3.95 us | 3.93 us to 3.98 us |
| dealer ten up | 3.82 us | 3.98 us | 3.73 us | 3.71 us to 3.75 us | 3.84 us | 3.81 us to 3.86 us |

With neither route checking, the core's function took 1.5 to 1.6 times as long
as Python's on all three dealer requests. So the Python lookup was the faster
one here, the reverse of the hands. I have not measured why. A repeat in Python
is one memo lookup that returns the tuple it kept. The core's function converts
its arguments, finds its kept problem and builds a new tuple. On a hand Python
has more to do on a repeat, as the section above says.

The checks took 97.7 percent of the time of the public Python function on
all three requests and 96.5 to 96.6 percent of the core route's time, so on
both routes a repeated dealer request was nearly all argument checking. Python over
core in this run was 0.941 to 0.96, which puts the core's mean 4.2 to
6.2 percent above Python's.

This run has limits of its own, besides those below.

1. Native skips only the checks the wrapper makes in Python. It still pays for
   nanobind checking and converting its arguments, and the unchecked route
   still hashes its arguments for its memo table. Both are timed through the
   same small Python function that passes the prepared arguments, a cost that
   both means share and that pulls the ratio toward 1. Neither number is the
   lookup alone.
2. Native and unchecked are routes for the benchmark. A caller of either public
   function pays for its checks on every call.
3. One request repeats in each process, so the core's cache holds one problem
   and Python's table one entry for it.

## Cheaper checks on plain int counts

Both public routes pass every shoe through `bj.core.normalize_shoe` on every
call. It asked `isinstance(count, Integral)` of each of the ten counts, and
`Integral` is an abstract base class, so each of those tests goes through its
registry. From revision `490b480` a tuple or list of ten counts whose type is
exactly `int` takes a shorter path, one identity test of each count's type and
one `min`, and returns the same tuple of counts. Every other input takes the
old path, so a bool, a float or a NumPy integer is refused or converted as
before, with the same message. `tests/test_core_validation.py` compares the two
paths on 211 shoes and on 18 refused or converted forms. On the 211 shoes the
`Integral` test is replaced by one that fails on use, so every answer there
comes from the shorter path.

Four more runs on the same desktop time the change, each checks plan once
before it and once after. The fifth and sixth runs are at revision `3b9bab2`,
which still has the old path, and the seventh and eighth are at `490b480`.
They ran in one session in the order dealer before, hands before, dealer
after, hands after, and their results files were saved between 11:02 and
11:30 UTC on December 17, 2026. A first pair of after runs at `92afa96`, which
tested the types with a set lookup, ran between the runs before and after and
was replaced when the test changed to identity. All four used one build of
the core, since the change touches no C++. That build reports scikit-build-core
1.2.0 where the runs above report 1.1.2, and the other software and the
settings are the same.
The files are
[compiled-benchmark-plain-int-dealer-before.json](compiled-benchmark-plain-int-dealer-before.json),
[compiled-benchmark-plain-int-hands-before.json](compiled-benchmark-plain-int-hands-before.json),
[compiled-benchmark-plain-int-dealer.json](compiled-benchmark-plain-int-dealer.json) and
[compiled-benchmark-plain-int-hands.json](compiled-benchmark-plain-int-hands.json).

The dealer requests on the two public routes, mean time per warm call:

| Request | Python before | Python after | Core before | Core after |
|---|---|---|---|---|
| dealer ace up | 3.95 us | 666 ns | 4.32 us | 899 ns |
| dealer six up | 4.03 us | 815 ns | 4.24 us | 1.06 us |
| dealer ten up | 3.83 us | 701 ns | 4.09 us | 902 ns |

The checks on each route, measured as in the section above, the public
function's mean less the mean of the function behind it:

| Request | Python checks before | Python checks after | Core checks before | Core checks after |
|---|---|---|---|---|
| dealer ace up | 3.86 us | 580 ns | 4.17 us | 756 ns |
| dealer six up | 3.93 us | 723 ns | 4.1 us | 925 ns |
| dealer ten up | 3.74 us | 615 ns | 3.95 us | 760 ns |

The hands on the core route, and its checks, core less native:

| Request | Core before | Core after | Checks before | Checks after |
|---|---|---|---|---|
| hard 5 against 2 | 4.36 us | 1.2 us | 4.16 us | 989 ns |
| hard 16 against ten | 4.22 us | 1.09 us | 4.02 us | 883 ns |
| soft 18 against 9 | 4.39 us | 1.2 us | 4.2 us | 995 ns |

Core over native for all six requests, with the same bootstrap as above:

| Request | Before | Range | After | Range |
|---|---|---|---|---|
| dealer ace up | 29.1 | 27.6 to 30.9 | 6.29 | 5.97 to 6.63 |
| dealer six up | 30.5 | 30 to 31.1 | 7.61 | 7.41 to 7.85 |
| dealer ten up | 29.2 | 28.6 to 30.1 | 6.38 | 6.15 to 6.64 |
| hard 5 against 2 | 22.3 | 21.9 to 22.7 | 5.75 | 5.65 to 5.85 |
| hard 16 against ten | 21.7 | 21.3 to 22 | 5.26 | 5.17 to 5.35 |
| soft 18 against 9 | 22.7 | 22.2 to 23.3 | 5.75 | 5.62 to 5.87 |

Before the change the core's checks took 3.95 us to 4.17 us on the dealer
requests and 4.02 us to 4.2 us on the hands. After it they took 756 ns to
925 ns and 883 ns to 995 ns. Core over native was 21.7 to 30.5 before and 5.26
to 7.61 after. The Python dealer route took 3.83 us to 4.03 us before and
666 ns to 815 ns after, and its checks 3.74 us to 3.93 us before and 580 ns to
723 ns after. Every range of the checks after the change lies below every range
before it, on both routes. The routes that make no checks while they are
timed, Python's hand route, unchecked and native, moved by at most 8.1 percent
between the runs before and after, so the drift between the two blocks is
small beside these changes.

The checks are still most of a warm public call, 87.1 to 88.7 percent of the
Python dealer route and 81 to 86.9 percent of the core route. On both routes
the six up request kept more of its checks than the other two.
At both revisions `bj.core.normalize` found `A` and `T` in its table of
spellings at the first lookup, while `6` fell through to a second lookup, and
these runs do not separate that cost. The next section reports the change that
followed.

These runs have limits of their own, besides those below.

1. What is left of the checks is the rest of each public function: `normalize`
   for the upcard, the conversion of the rule and the flags, the calls
   themselves, and on the core route the sum against `MAX_CARDS`. These runs
   do not split it further.
2. The shorter path covers a tuple or a list of plain ints. A NumPy array, an
   iterator or any count whose type is not exactly `int` takes the old path,
   and a tuple or list holding one pays for the shorter path's scan first.
   These runs do not time that case.
3. With the cheaper checks the Python dealer route still took less time than
   the core route, Python over core 0.741 to 0.778, because the Python lookup
   behind it took less than the core's function, as the section above found.
   On the hands Python over core was 0.145 to 0.152 before and 0.54 to 0.581
   after.

## The first lookup for every rank

The runs above left the six up request with more of its checks than the other
two. From revision `c6e7a3d` `bj.core.normalize` looks a rank up in a table that
holds every rank when its type is exactly `str`, or when it is an int, which is
turned into text first. A rank of any other type goes to the old table, which
lacks `2` to `9`, because a subclass of `str` can equal `6` and print as
something else, and such a rank has always been refused.
`tests/test_core_validation.py` checks every spelling the new table holds with
the old table replaced by one that fails on use, and pins the message of 19
refused ranks.

Four more runs on the same desktop time both checks plans around that change, in
the order dealer before, hands before, dealer after, hands after. The first two
are at revision `0cfd504` and the last two at `c6e7a3d`. The first three results
files were saved between 02:44 and 02:54 UTC on December 24, 2026, and the
fourth at 03:40, because other work had the desktop in between. All four used
one build of the core, made after the core became a static library, `bj_core`,
which the build of the four runs above predates. It reports scikit-build-core
1.2.1 where they report 1.2.0. The files are
[compiled-benchmark-digit-rank-dealer-before.json](compiled-benchmark-digit-rank-dealer-before.json),
[compiled-benchmark-digit-rank-hands-before.json](compiled-benchmark-digit-rank-hands-before.json),
[compiled-benchmark-digit-rank-dealer.json](compiled-benchmark-digit-rank-dealer.json) and
[compiled-benchmark-digit-rank-hands.json](compiled-benchmark-digit-rank-hands.json).

The checks of the dealer requests, the public function's mean less the mean of
the function behind it, with the bootstrap range of that difference:

| Request | Route | Before | Range | After | Range |
|---|---|---|---|---|---|
| dealer ace up | Python | 620 ns | 607 ns to 636 ns | 665 ns | 627 ns to 707 ns |
| dealer six up | Python | 737 ns | 726 ns to 748 ns | 635 ns | 616 ns to 659 ns |
| dealer ten up | Python | 612 ns | 594 ns to 635 ns | 912 ns | 834 ns to 991 ns |
| dealer ace up | core | 784 ns | 761 ns to 811 ns | 777 ns | 753 ns to 807 ns |
| dealer six up | core | 932 ns | 906 ns to 963 ns | 827 ns | 766 ns to 902 ns |
| dealer ten up | core | 873 ns | 841 ns to 912 ns | 806 ns | 777 ns to 841 ns |

On the Python route the six up checks took 116 ns more than the ace up checks
before the change and 29 ns less after it. On the core route they took 148 ns
more before and 49 ns more after. Two readings of the result were fixed before
the runs. The strict one asks the six up mean to lie between the other two
means. It fails on both routes before the change and on both after it. The
looser one asks the six up mean to lie within the span of the other two ranges.
It fails on both routes before the change and holds on both after it.

The desktop was slower in the runs after the change. The routes that make no
checks while they are timed, Python's hand route, unchecked and native, took 3.4
to 43.6 percent longer than in the runs before, where on December 17 they moved
by at most 8.1 percent. A fall or a rise from one run to the next is therefore
not evidence here. Only the gaps between requests within a run can be.

On the Python route the run after the change is weak even within itself. The ace
and the ten take the same lookup at both revisions, yet their checks differ by
247 ns after the change against 8 ns before it. The looser reading proves little
there, because the ten up checks set the upper end of its span at 991 ns, and
the old excess of 116 ns over the ace would have passed too. On the core route
the ace and the ten differ by 29 ns, and the old excess of 59 ns over the larger
of the two would have put the six up mean at 865 ns, past the end of the span at
841 ns. The six up range there runs to 902 ns, past that end as well, so the
pass on the core route is weak evidence too.

On the hands the core route's checks rose on all three requests, and so did the
time of the whole Python hand route, which makes no checks there. Hard 16
against ten could not gain, since `T` was already found at the first lookup. The
drift is too large to say whether the other two gained.

| Request | Core checks before | Core checks after | Python route before | Python route after |
|---|---|---|---|---|
| hard 5 against 2 | 1.09 us | 1.16 us | 685 ns | 780 ns |
| hard 16 against ten | 887 ns | 1.13 us | 646 ns | 884 ns |
| soft 18 against 9 | 1.13 us | 1.31 us | 631 ns | 906 ns |

On the ten up request after the change Python over core was 1.05 with a range of
0.967 to 1.14, so that run does not show which route took less time there. On
the other five requests the Python route took less time than the core route in
the runs after the change, as on all six in the runs above.

## Single calls in the native harness

`bj_latency` links the core as a C++ library, with no Python and no nanobind,
and times one call per sample. It checks every value it gets back against
[saved Python reference values](../compiled_core/latency/reference.txt) within
`1e-12`, outside the timed region. The [saved run](compiled-latency.json) holds
every sample as a histogram, and the [predictions](compiled-latency-predictions.md)
were committed before any timed sample. Each figure here is single thread,
closed loop service time: the next call starts when the last one has returned.
It is not response time under load.

The run is revision `69bf3c9` on an AMD Ryzen 7 7800X3D under Windows, build
10.0.26300, with the Balanced power plan and the process below normal priority.
The compiler is MSVC 194435228 in the Release configuration, `/O2 /Ob2`, and the
core adds `/Os /GS- /fp:precise` to those flags. The clock is the processor's
time stamp counter with `lfence` on each side, measured at 4199.9 MHz. It
advances 42 ticks, about 10 ns, at a time. On AMD processors the fence holds
later instructions back only where `LFENCE` is dispatch serializing, which the
harness does not check. A pair of reads with nothing between
them had a median of 20 ns, above the 15 ns predicted, and it is not subtracted
from any sample below.

A plan started once the whole processor stayed at or under 25 percent load for
five seconds, or after 90 seconds of waiting, and was kept if the mean load
while it ran was at or under 30 percent. That rule was fixed before the run and
reads the load and no timing. The [load record](compiled-latency-load.json),
written by the script that ran the plans, holds the revision, the power plan,
the priority, the rule and the load each second. The first warm try ran at 64.0 percent and was
dropped. The kept warm, cold and occupancy plans ran at 24.8, 21.8 and 15.4
percent.

### Warm calls

A warm call repeats a request whose answer the core already keeps.

| Request | Predicted p50 | Measured p50 | Measured over predicted |
|---|---|---|---|
| dealer ace up | 55 ns | 40 ns | 0.73 |
| dealer six up | 55 ns | 40 ns | 0.73 |
| dealer ten up | 55 ns | 40 ns | 0.73 |
| hard 5 against 2 | 60 ns | 50 ns | 0.83 |
| hard 16 against ten | 60 ns | 50 ns | 0.83 |
| soft 18 against 9 | 60 ns | 50 ns | 0.83 |

| Request | Samples | p99 | Interval | p99.9 | Interval | Largest |
|---|---|---|---|---|---|---|
| dealer ace up | 1,000,000 | 80 ns | 80 ns to 80 ns | 110 ns | 110 ns to 110 ns | 108 us |
| dealer six up | 1,000,000 | 80 ns | 80 ns to 80 ns | 120 ns | 120 ns to 120 ns | 139 us |
| dealer ten up | 1,000,000 | 60 ns | 60 ns to 60 ns | 80 ns | 80 ns to 90 ns | 81.8 us |
| hard 5 against 2 | 1,000,000 | 90 ns | 90 ns to 100 ns | 120 ns | 110 ns to 120 ns | 132 us |
| hard 16 against ten | 1,000,000 | 90 ns | 90 ns to 90 ns | 150 ns | 150 ns to 150 ns | 148 us |
| soft 18 against 9 | 1,000,000 | 90 ns | 90 ns to 90 ns | 120 ns | 110 ns to 120 ns | 115 us |

Every median is below its prediction. The prediction guessed the cost of each step of a
lookup, and no step is timed alone, so the miss is not explained.

### Cold calls

A cold sample clears the core's kept tables first, outside the timed region. The
processor's caches are not flushed, the branch predictors have just seen the
same request and the allocator mostly hands back memory the last call freed. A
cold run stops at 20,000 samples, or once 10 seconds have passed and it holds
at least 4,000, which is why two hands hold fewer. An interval that says no end has too few
samples above the percentile to bound it from above.

| Request | Predicted p50 | Measured p50 | Measured over predicted |
|---|---|---|---|
| dealer ace up | 25 us | 23.3 us | 0.93 |
| dealer six up | 13 us | 10.9 us | 0.84 |
| dealer ten up | 5 us | 2.82 us | 0.56 |
| hard 5 against 2 | 32 ms | 34.2 ms | 1.07 |
| hard 16 against ten | 60 us | 56.6 us | 0.94 |
| soft 18 against 9 | 1.6 ms | 1.67 ms | 1.04 |

| Request | Samples | p99 | Interval | p99.9 | Interval | Largest |
|---|---|---|---|---|---|---|
| dealer ace up | 20,000 | 40.6 us | 39.7 us to 41.8 us | 130 us | 116 us to 151 us | 274 us |
| dealer six up | 20,000 | 19.1 us | 18.7 us to 19.6 us | 40.5 us | 33 us to 83.3 us | 215 us |
| dealer ten up | 20,000 | 4.65 us | 4.6 us to 4.7 us | 9.48 us | 7.27 us to 14.5 us | 165 us |
| hard 5 against 2 | 4,000 | 45 ms | 44.6 ms to 45.7 ms | 48 ms | 47.1 ms to no end | 51 ms |
| hard 16 against ten | 20,000 | 101 us | 98.9 us to 104 us | 214 us | 197 us to 225 us | 338 us |
| soft 18 against 9 | 5,626 | 2.63 ms | 2.59 ms to 2.67 ms | 2.89 ms | 2.8 ms to no end | 3.97 ms |

The dealer ten up missed furthest, at 0.56 of its prediction. The estimate came
from a saved run through Python that held about 4 us of checks, and nothing has
measured why the ten differs more than the others. It is not explained.

### Occupancy calls

The dealer cache holds 1, 16 or 64 problems and each call looks one of them up
in a seeded random order.

| Request | Predicted p50 | Measured p50 | Measured over predicted |
|---|---|---|---|
| 1 kept problem | 55 ns | 40 ns | 0.73 |
| 16 kept problems | 65 ns | 60 ns | 0.92 |
| 64 kept problems | 80 ns | 60 ns | 0.75 |

| Request | Samples | p99 | Interval | p99.9 | Interval | Largest |
|---|---|---|---|---|---|---|
| 1 kept problem | 1,000,000 | 80 ns | 80 ns to 80 ns | 100 ns | 100 ns to 100 ns | 79 us |
| 16 kept problems | 1,000,000 | 90 ns | 90 ns to 90 ns | 130 ns | 120 ns to 130 ns | 130 us |
| 64 kept problems | 1,000,000 | 100 ns | 100 ns to 100 ns | 150 ns | 150 ns to 150 ns | 79.3 us |

With 64 problems kept the median was 20 ns above the median with one, two steps
of the clock, and the same as with 16. This answers the cost of the search that
the pyperf runs never timed, on these keys and this machine.

### What this run does not show

1. It is one run in one session on a desktop that was not isolated. No thread
   was pinned to a processor, and other work went on beside it.
2. The requests ran in a fixed order and the plans in the order warm, cold,
   occupancy. Neither was randomized. Only the occupancy lookups come in a
   random order.
3. The intervals treat the samples as independent and identically distributed,
   which a closed loop only approximates.
4. The clock advances in steps of about 10 ns, so a difference of one step
   between two warm figures is at the limit of what it can see.
5. In every warm and occupancy run the largest sample is over a thousand times
   the median. The run does not say what interrupted those calls.

`python tools/compiled_latency.py --check docs/compiled-latency.json`
recomputes every percentile and interval from the saved samples. It does not
time anything.

## The size flag

The module keeps the flags nanobind gave its sources, one of which asks the
compiler to favor small code: `/Os` on MSVC and `-Os` elsewhere.
[nanobind's documentation](https://nanobind.readthedocs.io/en/latest/api_cmake.html)
suggests size for the bindings and the configured optimization for project
code that benefits from it. `-DBJ_CORE_SIZE_FLAGS=OFF` builds `bj_core` without that flag and
changes nothing else, so the harness can time the difference. It is on by
default.

One turn at revision `2a43d72` built the harness both ways on the desktop of the
run above, with the same compiler, clock and load rule. Both builds agreed with
the Python reference on the smoke plan and on every timed value. The warm and
cold plans each ran in the order flag, no flag, no flag, flag. All eight runs
were kept on their first try, at mean loads between 20.0 and 29.3 percent. The
[load record](compiled-latency-size-load.json) holds each try, and the saved
samples are in four files:
[flag first](compiled-latency-size-flag-1.json),
[flag second](compiled-latency-size-flag-2.json),
[no flag first](compiled-latency-size-no-flag-1.json) and
[no flag second](compiled-latency-size-no-flag-2.json).

### Warm medians

| Request | Flag, first | No flag, first | No flag, second | Flag, second |
|---|---|---|---|---|
| dealer ace up | 40 ns | 50 ns | 50 ns | 40 ns |
| dealer six up | 40 ns | 50 ns | 40 ns | 40 ns |
| dealer ten up | 40 ns | 50 ns | 40 ns | 50 ns |
| hard 5 against 2 | 50 ns | 50 ns | 50 ns | 70 ns |
| hard 16 against ten | 60 ns | 50 ns | 60 ns | 60 ns |
| soft 18 against 9 | 70 ns | 50 ns | 50 ns | 60 ns |

### Cold medians

| Request | Flag, first | No flag, first | No flag, second | Flag, second |
|---|---|---|---|---|
| dealer ace up | 22.7 us | 21.9 us | 22.5 us | 23 us |
| dealer six up | 14.1 us | 10.7 us | 10.3 us | 10.9 us |
| dealer ten up | 2.78 us | 3.71 us | 3.15 us | 2.83 us |
| hard 5 against 2 | 36.7 ms | 35 ms | 37 ms | 36 ms |
| hard 16 against ten | 57 us | 53.7 us | 80.2 us | 56.7 us |
| soft 18 against 9 | 2.16 ms | 1.67 ms | 1.83 ms | 1.83 ms |

### What it settles

Of the twelve medians, both runs without the flag were faster than both runs
with it on four, slower on two, and on six the two builds overlapped. One of the
four is close to a tie. On the cold soft 18 against 9 the slower run without the
flag took 1.830 ms and the faster run with it 1.833 ms. Each build also moved
between its own two runs, on the cold medians by up to 29 percent with the flag
and 49 percent without it. Two runs of each build on a desktop that was not
isolated are too few to put a size on the flag's effect, and the directions are
mixed, so the module keeps it.

The [prediction](compiled-latency-predictions.md#the-size-flag) was written
before these runs and missed in places. Taking the runs in the order they were
timed, two warm pairs of twelve were two steps apart, where no pair was
expected to differ by more than one, and four cold pairs of twelve differed by
more than 15 percent. The hands did not gain consistently. Soft 18 against 9 was
faster without the flag in both runs, warm and cold, and hard 5 against 2 was
faster without it in one cold pair and slower in the other.

This compares one flag under one compiler on one machine. It says nothing about
GCC or Clang, or about the module reached through nanobind, and the occupancy
plan was not run.

## What the timings do not show

1. Each run is one session on one desktop. pyperf warned during each run that
   results may be unstable. I did not tune or isolate the machine, and other
   work may have been running. The code of the Python route is the same at the
   first four revisions, yet its means in the second run were 13 to 30 percent below those
   of the first run, which shows how far two runs on this desktop can differ.
2. The range covers the spread between worker processes. The processes for one
   route ran as a block, so it does not cover drift between blocks, other days
   or other machines.
3. They cover six requests. No split or resplit request is timed, so nothing
   here describes the whole chart or a whole game value, both of which spend
   time in the Python split routes.
4. They compare this C++ with this Python. They do not show how fast either
   language can be, and I compare no other project.
5. The core was built with nanobind's default release options. The Python
   benchmark tried no other optimization settings, and the native harness tried
   [one](#the-size-flag). The memory figure above counts what the caches hold,
   and I did not measure the memory of the process.
6. Each timed pyperf process repeats one request, so a warm core call finds one
   object in its cache. A cache is searched in order, and only the
   [native harness](#single-calls-in-the-native-harness) times a search through
   64 objects.
7. The benchmark cannot tell whether an installed binary came from the revision
   it records. I rebuilt the core from `f37fec1` right before the second run,
   from `0aec87f` right before the third and from `eda7ab5` right before the
   fourth. The four runs of December 17 used one build from `3b9bab2`, and the
   four of December 24 one build from `0cfd504`, each made before the first of
   its four.

`python tools/compiled_benchmark.py --check` rebuilds the ratios and ranges
from the saved samples and compares the saved values with the Python reference.
It does not time anything. `--results` points it at another saved run, such as
`docs/compiled-benchmark-hand-checks.json`. To record a run of your own, build
the core again, then:

```sh
python -m pip install -r requirements-bench.txt
python tools/compiled_benchmark.py --results timings.json
python tools/compiled_benchmark.py --plan checks --results checks.json
python tools/compiled_benchmark.py --plan dealer-checks --results dealer.json
```

The first command times the six requests on both routes. The second times the
three hands on the Python, native and core routes. The third times the three
dealer requests on the Python, unchecked, native and core routes.
