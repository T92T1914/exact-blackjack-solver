# Predictions for the native timing harness

[The harness](../compiled_core/latency/bj_latency.cpp) | [The reference values](../compiled_core/latency/reference.txt) | [The compiled core](compiled-core.md)

These are the median single call times expected from `bj_latency` before it
took any timed sample. They were committed ahead of the first timing run so
the recorded run can be compared with a guess made without it. They are
estimates, not measurements. The recorded run and the page section that
reports it say where each one missed.

The target is the desktop of the saved Python runs, an AMD Ryzen 7 7800X3D on
Windows with MSVC, built with `--config Release`. Each sample holds one call
and one pair of counter reads. The pair is timed alone as the overhead plan
and is not subtracted.

Cold means that the core's kept tables are cleared before each sample, outside
the timed region. The processor's caches are not flushed, so a cold sample
still finds the shoe, the code and much of what the last call touched in them.
The processor's branch predictors have just seen the same request, and the
allocator mostly hands back memory the last call freed, so few pages are new to
it. The warm and
occupancy plans take 1,000,000 samples a request by default. The cold plan
stops at 20,000 samples, or once 10 seconds have passed and it holds at least
4,000, enough for a 95 percent interval on p99.9 whose upper end is the largest
sample.

## What the estimates rest on

1. The Python native route of the dealer checks run took 139 ns per warm
   dealer call. That figure includes nanobind converting a list of ten counts
   and building a tuple of seven floats, which the harness does not pay.
2. A warm call in `compiled_core/src/kept.cpp` locks a `std::mutex`, hashes
   the key with FNV-1a, twelve words for a dealer key and fourteen for a hand,
   compares keys along the cache in order and copies the kept answer. Each step
   is a few nanoseconds to about ten on a desktop core when nothing else holds
   the lock.
3. A cold call builds the composition index and fills the table. The saved
   kept tables run put the cold core route at 30.5 us for the ace, 16.4 us for
   the six and 7.54 us for the ten, and at 35 ms, 67.4 us and 1.75 ms for the
   three hands, each with about 4 us of Python checks in it.
4. In the occupancy plan the lookups come in a random order, so a search runs
   along half the kept entries on average and the branch that ends it is hard
   to predict.

## Predicted p50

| Plan | Request | Predicted p50 |
|---|---|---|
| overhead | two counter reads | 15 ns |
| warm | dealer ace up | 55 ns |
| warm | dealer six up | 55 ns |
| warm | dealer ten up | 55 ns |
| warm | hard 5 against 2 | 60 ns |
| warm | hard 16 against ten | 60 ns |
| warm | soft 18 against 9 | 60 ns |
| cold | dealer ace up | 25 us |
| cold | dealer six up | 13 us |
| cold | dealer ten up | 5 us |
| cold | hard 5 against 2 | 32 ms |
| cold | hard 16 against ten | 60 us |
| cold | soft 18 against 9 | 1.6 ms |
| occupancy | 1 kept problem | 55 ns |
| occupancy | 16 kept problems | 65 ns |
| occupancy | 64 kept problems | 80 ns |

No tail is predicted. The p99 and p99.9 of a closed loop on a desktop that is
not isolated depend on interrupts and other work more than on the core.

## The size flag

`BJ_CORE_SIZE_FLAGS=OFF` builds `bj_core` without `/Os` on MSVC and `-Os`
elsewhere. Written before any timed sample of that build. I expect every warm
p50 to be within one clock step, about 10 ns, of the build with the flag, and
every cold p50 to be within 15 percent of it, with the hands that fill the most
states the likeliest to gain.
