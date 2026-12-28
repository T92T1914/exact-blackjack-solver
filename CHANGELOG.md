# Changelog

Notable changes to this project, newest first. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/). Version numbers
follow [Semantic Versioning](https://semver.org/). The version the package
reports is `bj.__version__`.

## [Unreleased]

### Added
* `tools/latency_model.py`, which sets the predictions of
  `docs/latency-model.md` beside a saved run of the level plan, with an interval
  for each measured percentile from a block bootstrap, and checks the file it
  writes. The level plan now saves each cell in 32 consecutive blocks for that.
  The repository holds no recorded level run yet.
* `docs/latency-model.md`, a model of the warm dealer lookup with a predicted
  median and 99th percentile for each memory level at 1, 16 and 64 kept
  problems, written before the level plan timed any lookup. Its three
  calibration runs are saved in `docs/latency-calibration-*.json`.
* A short section on the project site about the C++ core and the native harness,
  with links to `docs/compiled-core.md` and the saved run. A test ties each of
  its timings to `docs/compiled-latency.json`.
* `BJ_CORE_SIZE_FLAGS`, a CMake option that is on by default. Turning it off
  builds `bj_core` without its size flag so `bj_latency` can time the
  difference. The section The size flag of `docs/compiled-core.md` reports two
  warm and two cold runs of each build, saved in
  `docs/compiled-latency-size-*.json`. The directions were mixed and the module
  keeps the flag.
* Three plans in `bj_latency` that time parts of a warm lookup. `cachelat`
  follows pointers in a random order through buffers of 4 KiB to 512 MiB and
  reports one load latency for each level of the memory hierarchy it finds. It
  fails when the curve has no plateau or only one, when it falls from one to the
  next, and when it is still climbing at the largest buffer. `mutex` times one
  lock and unlock of a mutex nothing else holds. `scan` times the core's hash of
  a key and its search along 1 to 64 kept entries. `--quick` runs a short version
  of each. CI runs those on Linux and Windows, along with curves planted to pass
  and to fail. The repository holds no recorded run of these plans yet.
* `bj_latency --plan level` makes the lookups of the occupancy plan with what they
  read pushed down to each level `cachelat` finds, by reading a buffer between an
  untimed lookup and the timed one. A short chase shows where that buffer leaves
  things, and a full run fails where that is not the level, before it times a
  lookup. Every value is checked against the Python reference. With `--quick` the
  plan makes the same calls and does not time a lookup.

## [0.3.0], 2026-12-24

### Added
* A recorded run of the native timing harness, `docs/compiled-latency.json`,
  and a section of `docs/compiled-core.md` that sets each median beside the
  prediction made before it.
* `tools/compiled_benchmark.py --plan dealer-checks` times the three dealer
  requests warm on four routes, so that one comparison has neither side check
  its arguments and two others show what the checks cost. The fourth saved run
  is `docs/compiled-benchmark-dealer-checks.json` (#94).
* Four more saved runs time both checks plans before and after the change
  below, in `docs/compiled-benchmark-plain-int-*.json`, with the section
  Cheaper checks on plain int counts in `docs/compiled-core.md` (#98).
* Four more time both plans before and after `bj.core.normalize` finds `2` to
  `9` at its first lookup, in `docs/compiled-benchmark-digit-rank-*.json`, with
  the section The first lookup for every rank in `docs/compiled-core.md` (#106).
* `bj_latency`, a native timing harness for the compiled core, behind the
  CMake option `BJ_BUILD_LATENCY`. It links the core's new static library
  with no Python or nanobind in the build, checks every value it gets
  against `compiled_core/latency/reference.txt` and fails the run on any
  difference above `1e-12`. `tools/latency_reference.py` writes and checks
  that file. The predicted medians of its timing plans are in
  `docs/compiled-latency-predictions.md`, committed before any timed sample.
  CI builds it on Linux and Windows and runs its smoke plan (#99).
* `tools/compiled_latency.py` turns the plans `bj_latency` saves into one results
  file with the p50, p99, p99.9 and largest sample of every run, and an interval
  for p99 and p99.9 from the order statistics of the samples. `--check` computes
  every one of them again from the saved histograms and fails on any that
  differs, on a run with too few samples and on a value that left the Python
  reference by more than `1e-12`. Plans saved by separate runs of the harness
  may differ by up to one part in 10,000 in the clock rate each one measured,
  and each histogram takes one line of the file.
* A CI job builds `bj_latency` with AddressSanitizer and UndefinedBehaviorSanitizer
  on Linux and runs its smoke plan.

### Changed
* The composition figure no longer prints the source revision inside its images.
  The figure record keeps it. The Clair editions are redrawn with the same
  layout, notes and three Inter faces as the Obscur editions.
* The joint split page of the project site states its comparison in the third
  person.
* Both pages of the project site declare an icon, `site/icon.svg`, so a browser
  no longer asks for a missing `favicon.ico`.
* The engineering section of the project site reads in the third person, as the
  README does.
* The project site's footer links the record behind the saved examples and no
  longer prints its source revision.
* `bj.core.normalize` finds `2` to `9` at its first lookup, as it already found
  the ace and the ten. Every accepted spelling, refusal and message is as
  before (#106).
* The sharing card and the site's sharing metadata open on the sentence "The same
  total can mean a different decision.", and the Obscur composition images in
  `site/index.html` declare the size of their files.
* The legend under the printed chart separates its six entries with periods,
  in the `--table` output and in the README copy of it. No cell changed.
* `bj.core.normalize_shoe` gives a tuple or list of ten counts whose type is
  exactly `int` a shorter path, with every other input refused or converted
  as before. In the saved runs the checks of a warm public call fell from
  about 4 us to under 1 us on the core route and on the Python dealer route
  (#98).
* The compiled core builds as a static library, `bj_core`, that the Python
  module links. The module is built only under scikit-build-core, as before.
  The library keeps the flags `nanobind_add_module` gave those sources, size
  optimization, no stack protector in Release and hidden symbols, so the
  module runs the same code (#99).
* The Obscur editions of the saved example figure, in `docs`, open on the headline
  "The same total can mean a different decision." and keep two notes in place of
  five, one on what the values measure and one on the rules they assume. The renderer, the figure
  record and the two records that name the renderer by hash moved with it.
  Every saved value is as before (#101).
* The project site shows the project name and one sentence first, and its text
  is in plain words (#97).
* The README reads in neutral third person (#102), and it names the saved run
  behind each compiled core ratio (#103).
* The README install command installs the tag of this release.
* `docs/compiled-core.md` cites Nairn 2019 as earlier use of addressing sets of
  removed cards by their place in an enumeration (#96).

## [0.2.0], 2026-12-07

### Added
* `pyproject.toml`: `pip install -e .` installs the package and a `bj-advise`
  command. The pytest and ruff configuration live there too.
* An optional C++ core in `compiled_core/` for the dealer distribution and the
  stand, hit and double values, reached through `bj/compiled_core.py`, with
  tests against the Python route, a CI job on Linux and Windows,
  `tools/compiled_benchmark.py` with one saved run, and
  `docs/compiled-core.md` (#85, #86, #87).
* The compiled core keeps up to 64 dealer problems and 64 hands from one call
  to the next, with `kept_info` and `clear_kept` in `bj/compiled_core.py`,
  `tests/test_compiled_kept_tables.py`, and a second saved run in
  `docs/compiled-benchmark-kept-tables.json` (#92).
* `tools/compiled_benchmark.py --plan checks` times the three hand requests
  again, warm, with the core's own function called past the wrapper's checks
  so that neither route makes them. The third saved run is
  `docs/compiled-benchmark-hand-checks.json`. A new run of either plan is
  saved in schema 2, which names its plan and the two routes of each
  comparison and adds the difference of the means (#93).
* `bj/cli.py`: the command line, with `--table` (the basic strategy chart the
  solver derives, as Markdown), `--decks`, `--h17` and `--no-das`.
* `bj/chart.py`: renders a chart as Markdown and parses one back, so the chart
  in the README is checked cell by cell against `derive_table()` by the tests.
* CI: a `lint` job (`ruff check .`) that can fail, and a test matrix on
  Python 3.11, 3.12 and 3.13.
* `tests/test_chart.py`, `tests/test_cli.py`, and `tests/conftest.py` holding
  the three session scoped exact computations.
* `.gitattributes` pinning LF line endings.
* A browser demo under `site/`, built by `tools/build_site.py` from an explicit
  list of public files. It keeps each saved example's source revision,
  assumptions and limits beside the result (#3). The selected example lives in
  the URL under its visible label, so links survive reordering and Back and
  Forward restore earlier selections (#6). The page offers Auto, Clair and
  Obscur appearances and keeps the original diagram's bytes (#9).
* `.devcontainer/` with a pinned Python environment and a smoke check, and the
  Project access workflow (`.github/workflows/access.yml`) that checks it and
  deploys the site from `main` (#3).
* `bj/joint_split.py`, an independent bounded joint split reference for two
  hands without resplitting, with the retained 48 condition comparison from
  `tools/compare_joint_split.py` and `docs/joint-split.md` (#10).
* Retained composition figures in Clair and Obscur from
  `tools/render_composition_figure.py`, explained in `docs/visual-example.md`
  (#11, #12), and an Obscur sharing card from `tools/render_share_preview.py`
  with its receipt in `docs/sharing-card-receipt.json` (#13).
* `bj/caches.py`: production cache diagnostics and one combined reset (#14),
  described in `docs/caches.md`, with the bounded lifecycle measurements in
  `docs/cache-results-2026-09-30.md` (#15).
* `tests/test_ev_physical_reference.py`: an independent `Fraction` reference
  that deals physical card permutations with a hidden dealer hole for eight
  six card hit, stand and double conditions (#24). Later split references
  follow the same pattern in `tests/resplit_physical_reference.py` (#42) and
  `tests/ace_resplit_physical_reference.py` (#43).
* `tests/rational_reference.py`: an exact `Fraction` reference that works from
  card counts, so it reaches the full six deck shoe. It recomputes the 45
  published cells and every bounded example request, and
  `docs/rational-cross-check.md` records the largest differences (#72).
* `tools/rational_named_shoes.py`: every two card hand that is not a natural
  on five named small shoes against exact fractions, for stand, hit, double
  and the two hand split of a pair, with the saved table in
  `docs/rational-named-shoes-results.json` and its refusals and capped cells
  kept as such (#82).
* `tools/published_resplit_comparison.py`: the one deck split and resplit study
  cells beside the published values of Nairn (arXiv:1909.13710), for dealer up
  cards 2 to 9, explained in `docs/published-resplit-comparison.md` (#83).
* `bj-advise` state options: `--unseen` and `--unseen-counts` for an explicit
  remaining shoe, `--split-hand` and `--hand-count` for a hand inside a split
  round (#25, #32), `--max-hands` (#33), `--no-double` and `--no-split` (#34),
  `--resplit-aces` and `--hit-split-aces` (#36), and `--blackjack-payout` for a
  declared natural payout (#37).
* `bj/record.py` and `bj-advise --json`: a versioned portable record of one
  decision with its normalized state, rules and qualifications (#26).
* `bj/replay.py` and `bj-advise --replay`: replay of a saved record through the
  installed solver without trusting its saved answer, documented in
  `docs/saved-record-replay.md` with `examples/replay_saved_decision.py` (#30).
* The local record inspector in the browser demo, which reads and compares
  saved records without uploading or recomputing them (#31).
* `bj-calculate` (`bj/calculation.py`): captures a request and calculates it in
  one disposable owned worker under a wall policy, with a Job memory limit on
  Windows, and publishes a decision and receipt only after the worker is
  retired (#39). Guide:
  `docs/local-calculation.md`.
* Five separately selected bounded calculation models, each with a request
  schema, a guide under `docs/` and a request under `examples/`:
  `common_shoe_two_hand` in `bj/common_shoe.py` (#40),
  `post_peek_late_surrender` in `bj/late_surrender.py` (#41),
  `common_shoe_bounded_resplit` in `bj/bounded_resplit.py` (#42),
  `common_shoe_bounded_ace_resplit` in `bj/bounded_ace_resplit.py` (#43) and
  `deferred_second_card_all_wagers_sdh` in `bj/deferred_second_card.py` (#45).
* `bj-replay` (`bj/supervised_replay.py`): protected replay of a saved record in
  the same kind of owned worker, documented in `docs/protected-replay.md` (#44).
* Mixed twenty card requests for the common shoe and ace resplit models, and
  the H17 ace request, each completing under the unchanged 100,000 state cap
  through shared dealer states and terminal reuse (#46, #47, #48). The method
  and counters are recorded in `docs/common-shoe-dealer-computation.md`,
  `docs/ace-resplit-dealer-computation.md` and `docs/ace-terminal-reuse.md`.
* Reuse of completed settlement states in bounded resplits, which lets two
  declared sixteen card non ace requests complete under the same cap (#53).
  The README describes them without a latency, memory or universal
  completion claim (#55).
* Tests for a calculation that commits its decision and receipt before the
  stdout report fails (#54).
* Translation help: literal code and identifiers on the project page carry
  `translate="no"` (#61), and the README and page link a translation reading
  guide (#62).
* `tools/split_error_study.py`: the default split value against the two hand
  common shoe value for every pair and upcard on the six deck table, with two
  hands and no resplit. The saved cells are in
  `docs/split-error-study-results.json`, and `docs/split-error-study.md`
  explains the table and its limits (#71). The script takes `--table h17`,
  `--table no-das` and `--table h17-no-das` for the dealer hitting soft 17, for
  no double after split and for both, and `--table decks-1`, `decks-2`,
  `decks-4` and `decks-8` for other deck counts, each with its own saved
  results file.
* `tools/resplit_study.py`: the default split value with resplitting to four
  hands against a lower bound on the shared shoe value, for every pair and
  upcard on the six deck table. The bound is the best of four plays from one
  shared shoe that the script values to rounding. The fourth, the information
  play, lets the second hand use the first hand's cards in rounds where
  neither of the first two hands resplits (#79). The saved cells are in
  `docs/resplit-study-results.json`, and `docs/resplit-study.md` explains the
  bound, the two tables and their limits (#75). The script takes `--table h17`,
  `--table no-das` and `--table h17-no-das` for the dealer hitting soft 17, for
  no double after split and for both, and `--table decks-1`, `decks-2`,
  `decks-4` and `decks-8` for those deck counts, each reading its own two hand
  results and writing its own saved results file.

### Changed
* GitHub Actions moved to the Node 24 releases: `actions/checkout@v5`,
  `actions/setup-python@v6`.
* Docstrings and comments no longer refer to the private project's design
  document, UI, or files that are not in this repository. The phrase "the spec" is
  defined once in `bj/__init__.py`, and the package docstring states the
  problem being solved (a single agent finite horizon MDP, not game theory).
* Type hints use built in generics (PEP 585) and `X | None` (PEP 604).
  `bj/core.py` gains a `CardLike` alias and hints on the shoe helpers.
* `demo.py` is a thin front door over `bj.cli.main`. Its output for a hand is
  unchanged and pinned by `tests/test_cli.py`.
* `bj.cli.table(rules)` labels the returned chart with its modeled peek and no
  surrender scope and adds a note when a caller asks for other flags. The
  default chart is unchanged (#38).
* Reports for an explicit shoe print the supplied rank counts and the split
  round state, and omit the fresh shoe whole game estimate (#25).
* The README, guides and package docstrings describe the calculations as
  enumeration in binary floating point, name the original independent hand
  split approximation, and separate it from the named bounded models (#2, #4,
  #49, #50, #51, #59, #63). The replay guides cover every supported record
  family (#60).
* The browser demo starts in Obscur and leads with the saved examples. Clair
  and Auto remain selectable (#58). README figures stay Obscur in either
  appearance, with Clair editions linked (#64).
* The Obscur figures and the sharing card use the monochrome Obscur values and three
  static Inter faces with no italics. The Clair editions stay as first drawn.
* The Obscur figures and the sharing card hold the 30 pt at 100 dpi type floor, with
  every label wrapped by measured width. The Obscur composition and evidence figures
  draw their labels as outlines in the SVG, and the sharing card is now 1800 by 900
  pixels.
* The demo keeps selectors inside narrow panels and makes wide evidence tables
  keyboard scrollable (#7). At phone width with enlarged text, headings and
  prose wrap instead of widening the page (#19).

### Removed
* `pytest.ini` (moved into `pyproject.toml`).
* The `python -m pyflakes ... || true` CI step, which never ran because
  pyflakes was not installed.

### Fixed
* Simulation sizes are validated before any random state is consumed (#1).
* A fresh shoe rejects an invalid deck count (#5), and malformed custom shoe
  counts are rejected before a cached calculation (#16).
* Finite shoe decisions handle the final drawable card without drawing the
  dealer's hole card (#8).
* Explicit chart availability and the compiled action lookup respect the
  table rules (#17, #22).
* Installed wheels include the `py.typed` marker (#18).
* The joint reference enforces its deadline before returning a value (#20)
  and retires its runner resources when startup fails (#21).
* Advice stops at a completed 21 (#23), and a completed split 21 receives no
  further split actions (#29).
* Impossible dealer holes are rejected before a natural is paid (#27), and
  impossible three card split ace states are rejected (#28).
* The browser test resolves the joint report link from the admitted base, so
  it holds for both a local origin and the published Pages directory (#35).
* Publication requires a complete offered action map (#51), and fresh replies
  keep canonical tied recommendations (#52).
* Receipts from a publication collision no longer reference uncommitted
  artifacts (#56).
* Request capture refuses a final path component replaced by a link (#57).

## [0.1.0], 2026-09-05

### Added
* Initial public extraction: the exact composition dependent solver
  (`bj/ev.py`), the exact dealer model (`bj/dealer.py`), the transcribed
  basic strategy with its fallbacks (`bj/strategy.py`), the Monte Carlo
  verification harness (`bj/simulate.py`), `demo.py`, and 831 tests with six
  multi million hand statistical runs gated behind `BJ_SLOW=1`.
