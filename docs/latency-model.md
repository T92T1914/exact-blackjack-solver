# A model of the warm dealer lookup

[The harness](../compiled_core/latency/bj_latency.cpp) | [Loads](latency-calibration-cachelat.json) | [The lock](latency-calibration-mutex.json) | [The search](latency-calibration-scan.json) | [The compiled core](compiled-core.md)

The model predicts the median and the 99th percentile of one warm dealer lookup
when the core's kept tables sit in a chosen level of the memory hierarchy, with
1, 16 or 64 problems kept. These predictions were committed before the level
plan of `bj_latency` had timed any lookup. They are estimates, not measurements.

## The lookup

A warm lookup locks the dealer cache's mutex, hashes the request, searches the
kept entries in order, copies the kept answer and unlocks. Three loads wait on
one another: the cache object, its array of entries and the kept problem that
holds the answer.

## Measured inputs

One full run of each calibration plan, built from revision `b429288` with MSVC
in the Release configuration, on an AMD Ryzen 7 7800X3D desktop under Windows
with the Balanced power plan, on December 27, 2026 from 03:58 to 04:00 CST. No
game was open. Processor load was 14 to 15 percent before each run and 21 to 25
percent during it. The desktop was not isolated.

| Input | Symbol | Value |
|---|---|---|
| Two clock reads, median | C | 20.0 ns |
| Lock and unlock, less the empty step | M | 10.350 ns |
| Hash and search, less the empty step, 1 kept | S(1) | 15.080 ns |
| Hash and search, 16 kept | S(16) | 23.990 ns |
| Hash and search, 64 kept | S(64) | 27.590 ns |
| One dependent load, first level cache | L(1) | 0.853 ns |
| One dependent load, second level cache | L(2) | 3.217 ns |
| One dependent load, third level cache | L(3) | 12.214 ns |
| One dependent load, memory | L(4) | 99.600 ns |

The empty step is the fence that separates the steps of a batch. The loads are
load to use latency inside a dependent chain, not the latency of an isolated
instruction.

S(k) is the search that ends at a random one of the k kept entries.

The third level cache of this processor holds 96 MiB, but the load curve rises
from about 13 ns at 4 MB to about 26 ns at 40 MB and about 86 ns at 56 MB. The
cause is not known.

## Median

`p50 = C + M + S(k) + 3 L(level)`

## 99th percentile

`p99 = p50 + tail of the search + tail of one load`

A tail is the 99th percentile less the median of the same step timed one at a
time. The search tails are 10, 20 and 50 ns at 1, 16 and 64 kept. The load tails
are 10, 20, 20 and 140 ns from the first level to memory. The model assumes that
one slow load, not three, sits in a slow lookup. The lock's tail is not added.

## Predictions

| Level | Kept | Predicted p50 | Predicted p99 |
|---|---|---|---|
| first | 1 | 48.0 ns | 68.0 ns |
| first | 16 | 56.9 ns | 86.9 ns |
| first | 64 | 60.5 ns | 120.5 ns |
| second | 1 | 55.1 ns | 85.1 ns |
| second | 16 | 64.0 ns | 104.0 ns |
| second | 64 | 67.6 ns | 137.6 ns |
| third | 1 | 82.1 ns | 112.1 ns |
| third | 16 | 91.0 ns | 131.0 ns |
| third | 64 | 94.6 ns | 164.6 ns |
| memory | 1 | 344.2 ns | 494.2 ns |
| memory | 16 | 353.1 ns | 513.1 ns |
| memory | 64 | 356.7 ns | 546.7 ns |

The first level cells are not blind. The [saved occupancy
run](compiled-latency.json) times nearly the same lookup, and its results were
published before this model was written.

The clock of this processor advances 10 ns at a time, so a measured percentile
is a multiple of about 10 ns, and an error smaller than that is not resolved.

## What the model leaves out

1. The other entry lines. The search was timed with every entry in the first
   level, and the model charges one load for the whole array. Reading further
   entries from a lower level is not counted, and hardware prefetchers may hide
   part of that cost.
2. The copy of the kept answer, which was not timed.
3. Loads and other work that overlap. The batches put a fence between steps and
   a lookup does not, so the sum of the parts can be too high.
4. Address translation after a long walk. L(level) includes the translation cost
   of the chase that measured it, and a lookup whose pages have all been pushed
   out can pay more.
5. Stack and code. A walk past the first level can push out the stack the lookup
   writes to. A walk past the second level also pushes out the code of the
   lookup, the mutex and the clock.
6. Clock changes of the processor during a run.

Items 1, 2, 4 and 5 are costs the model does not count, so the cells past the
first level can measure above their predictions, the third level and memory
cells most.
