// bj_latency: single calls into the compiled core, timed one at a time.
//
// The harness links the core's static library and nothing from Python or
// nanobind, so a sample holds the core's own call and the clock reads around
// it. It calls the entry points the Python module calls,
// kept_dealer_distribution and kept_action_values, with the arguments the
// wrapper would pass after its checks.
//
// Plans:
//   smoke      reports no time. Every request in the reference file, cold, warm and
//              through an object nothing keeps, then all 64 occupancy keys kept
//              at once and asked in a seeded order, then lookups of those keys
//              after reads of 4 KiB and 1 MiB. Every value is compared with
//              Python's.
//   overhead   the clock alone: two reads with nothing between them.
//   warm       each named request, made once untimed, then timed on repeat.
//   cold       each named request with everything kept cleared before each
//              sample. The clearing is not timed. It stops at --cold-samples,
//              or once --cold-seconds have passed and it holds at least
//              --cold-min-samples. The default 4,000 is enough for a 95 percent
//              interval on p99.9 whose upper end is the largest sample.
//   occupancy  the dealer cache filled with 1, 16 and 64 occupancy keys, then a
//              lookup of one of them in a seeded random order.
//
// Three more plans time parts of a warm lookup and ask the core for no value.
// machine.hpp says how.
//   cachelat   one load from each level of the memory hierarchy, from a chase
//              through buffers of 4 KiB to 512 MiB. It fails when the curve has
//              no plateau or only one, when it falls from one to the next, and
//              when it is still climbing at the largest buffer.
//   mutex      one lock and unlock of a mutex nothing else holds.
//   scan       the core's hash of a key and its search along 1 to 64 kept
//              entries, and what each further kept problem adds.
// --quick takes fewer sizes and samples of these three, prints what it found and
// needs no --output. It shows that a plan works, on a machine too busy for a
// record. A curve still climbing at its end is then only reported.
//   plateaus   no timing. The levels of the curve in a --curve file, found and
//              refused the way cachelat does.
//   level      the lookup of the occupancy plan with what it reads left in each
//              level of the memory hierarchy. It finds the levels as cachelat
//              does. Before each sample it makes the same lookup untimed, then
//              reads a buffer, which pushes what the lookup read down to that
//              level. The buffer is 4 KiB for the first level. For any other it
//              has the size cachelat times single loads from. A short chase of
//              its own shows where each buffer really leaves things, and a full
//              run fails where that is not the level, before it times a lookup.
//              With --quick it does not time a lookup and only checks the
//              values. machine.hpp says what else the buffer pushes out.
//
// Each sample of the core's plans is one call: read the clock, call, pass the
// result's address to a sink the compiler cannot see through, read the clock
// again. The result is then compared with the reference outside the timed
// region, and any difference above 1e-12 ends the run with exit code 1 and no
// results file. So the compiler cannot drop the call, and a fast wrong answer
// fails.
//
// The timing plans refuse a build without NDEBUG, since an unoptimized build
// times something else, and a counter that is not invariant, since its ticks
// do not convert to seconds. A quick run only warns about the counter, because
// some virtual machines hide that it is invariant. The smoke plan runs on any
// build. It also walks a few chases and searches, to check that each does what
// the machine plans say it does, and reports no time for them.
#include <algorithm>
#include <array>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <exception>
#include <fstream>
#include <functional>
#include <iomanip>
#include <iostream>
#include <limits>
#include <map>
#include <sstream>
#include <stdexcept>
#include <string>
#include <vector>

#include "bj_latency_build.hpp"
#include "build_info.hpp"
#include "clock.hpp"
#include "dealer.hpp"
#include "kept.hpp"
#include "machine.hpp"
#include "plateaus.hpp"
#include "player.hpp"
#include "reference.hpp"
#include "sink.hpp"

namespace bjlatency {

namespace {

// --- options --------------------------------------------------------------------

struct Options {
  std::string plan;
  std::string reference = BJ_LATENCY_REFERENCE;
  std::string output;
  std::string raw;
  std::string curve;
  bool quick = false;
  std::size_t samples = 1000000;
  std::size_t cold_samples = 20000;
  std::size_t cold_min_samples = 4000;
  double cold_seconds = 10.0;
  std::uint64_t seed = 20261217;
};

const char* const kUsage =
    "usage: bj_latency --plan smoke|overhead|warm|cold|occupancy [--reference PATH]\n"
    "                  [--output PATH] [--raw DIR] [--samples N] [--cold-samples N]\n"
    "                  [--cold-min-samples N] [--cold-seconds S] [--seed N]\n"
    "       bj_latency --plan cachelat|mutex|scan|level [--quick] [--reference PATH]\n"
    "                  [--output PATH] [--seed N]\n"
    "       bj_latency --plan plateaus --curve PATH\n";

// A command line the harness cannot read. It exits 2 and prints the usage.
struct Usage : std::runtime_error {
  using std::runtime_error::runtime_error;
};

// A build or machine the timing plans will not time. It exits 2.
struct Refusal : std::runtime_error {
  using std::runtime_error::runtime_error;
};

// Digits only, since std::stoull would wrap a leading minus sign around.
std::uint64_t whole(const std::string& flag, const std::string& value) {
  if (!value.empty() && value.find_first_not_of("0123456789") == std::string::npos) {
    try {
      return std::stoull(value);
    } catch (const std::exception&) {
    }
  }
  throw Usage(flag + " needs a whole number, not " + value);
}

// A finite number above zero, with nothing after it.
double positive(const std::string& flag, const std::string& value) {
  try {
    std::size_t used = 0;
    const double number = std::stod(value, &used);
    if (used == value.size() && std::isfinite(number) && number > 0.0) {
      return number;
    }
  } catch (const std::exception&) {
  }
  throw Usage(flag + " needs a number above zero, not " + value);
}

bool is_machine_plan(const std::string& plan) {
  return plan == "cachelat" || plan == "mutex" || plan == "scan" || plan == "level";
}

Options parse(int argc, char** argv) {
  Options options;
  std::vector<std::string> given;
  for (int i = 1; i < argc; ++i) {
    const std::string flag = argv[i];
    given.push_back(flag);
    if (flag == "--quick") {
      options.quick = true;
      continue;
    }
    if (i + 1 >= argc) {
      throw Usage("missing a value after " + flag);
    }
    const std::string value = argv[++i];
    if (flag == "--plan") {
      options.plan = value;
    } else if (flag == "--reference") {
      options.reference = value;
    } else if (flag == "--output") {
      options.output = value;
    } else if (flag == "--raw") {
      options.raw = value;
    } else if (flag == "--curve") {
      options.curve = value;
    } else if (flag == "--samples") {
      options.samples = whole(flag, value);
    } else if (flag == "--cold-samples") {
      options.cold_samples = whole(flag, value);
    } else if (flag == "--cold-min-samples") {
      options.cold_min_samples = whole(flag, value);
    } else if (flag == "--cold-seconds") {
      options.cold_seconds = positive(flag, value);
    } else if (flag == "--seed") {
      options.seed = whole(flag, value);
    } else {
      throw Usage("unknown option " + flag);
    }
  }
  const std::vector<std::string> plans = {"smoke",    "overhead", "warm", "cold",    "occupancy",
                                          "cachelat", "mutex",    "scan", "level",   "plateaus"};
  if (std::find(plans.begin(), plans.end(), options.plan) == plans.end()) {
    throw Usage(
        "--plan must be one of smoke, overhead, warm, cold, occupancy, cachelat, mutex, scan, "
        "level, plateaus");
  }
  if (options.quick && !is_machine_plan(options.plan)) {
    throw Usage("--quick applies to cachelat, mutex, scan and level");
  }
  if (is_machine_plan(options.plan)) {
    // Their counts are fixed, so a flag that would change one is refused.
    for (const std::string& flag : given) {
      if (flag != "--plan" && flag != "--quick" && flag != "--reference" && flag != "--output" &&
          flag != "--seed") {
        throw Usage(flag + " does not apply to " + options.plan);
      }
    }
  }
  if ((options.plan == "plateaus") == options.curve.empty()) {
    throw Usage("--plan plateaus needs --curve, and no other plan takes one");
  }
  const bool timed = options.plan != "smoke" && options.plan != "plateaus";
  if (timed && options.output.empty() && !options.quick) {
    throw Usage("a timing plan needs --output");
  }
  if (options.samples == 0 || options.cold_samples == 0) {
    throw Usage("sample counts must be positive");
  }
  if (options.cold_min_samples > options.cold_samples) {
    throw Usage("--cold-min-samples cannot exceed --cold-samples");
  }
  return options;
}

// --- requests -------------------------------------------------------------------

using HandResult = std::array<double, 3>;

// The two calls a sample times, as lambdas so each loop calls the core directly
// and not through a function pointer.
const auto kept_dealer = [](const Request& r) {
  return bjcore::kept_dealer_distribution(r.up, r.shoe, r.s17, true);
};

const auto kept_hand = [](const Request& r) {
  return bjcore::kept_action_values(r.up, r.shoe, r.s17, r.total, r.soft);
};

// --- one run of samples ---------------------------------------------------------

struct Run {
  std::string request;
  std::string kind;
  std::string state;
  std::size_t kept = 0;
  // The level plan only: which level, and how many bytes were read to force it.
  std::size_t level = 0;
  std::uint64_t walk_bytes = 0;
  std::vector<std::uint64_t> ticks;
  std::size_t values_checked = 0;
  double largest_difference = 0.0;
};

struct Failure : std::runtime_error {
  using std::runtime_error::runtime_error;
};

template <std::size_t N>
void check(Run& run, const Request& request, const std::array<double, N>& found) {
  const double gap = difference(request, found.data(), N);
  run.values_checked += N;
  if (gap > run.largest_difference) {
    run.largest_difference = gap;
  }
  if (!(gap <= kTolerance)) {
    std::ostringstream message;
    message << std::setprecision(17) << request.name << ": the core differs from Python by "
            << gap;
    throw Failure(message.str());
  }
}

// `prepare(i)` runs before sample i and is not timed. It returns the request
// to call. `call(request)` is timed. With `seconds` above zero the run also
// stops once that much time has passed and it holds `least` samples.
template <typename Prepare, typename Call>
void sample(Run& run, std::size_t count, Prepare prepare, Call call, double seconds = 0.0,
            std::size_t least = 0) {
  run.ticks.assign(count, 0);
  const auto started = std::chrono::steady_clock::now();
  std::size_t taken = 0;
  for (std::size_t i = 0; i < count; ++i) {
    const Request& request = prepare(i);
    barrier();
    const std::uint64_t start = now();
    auto result = call(request);
    escape(&result);
    const std::uint64_t stop = now();
    barrier();
    run.ticks[i] = stop - start;
    ++taken;
    check(run, request, result);
    if (seconds > 0.0 && taken >= least &&
        std::chrono::duration<double>(std::chrono::steady_clock::now() - started).count() >
            seconds) {
      break;
    }
  }
  run.ticks.resize(taken);
}

Run overhead(std::size_t count) {
  Run run;
  run.request = "clock";
  run.kind = "none";
  run.state = "overhead";
  run.ticks.assign(count, 0);
  for (std::size_t i = 0; i < count; ++i) {
    barrier();
    const std::uint64_t start = now();
    barrier();
    const std::uint64_t stop = now();
    barrier();
    run.ticks[i] = stop - start;
  }
  return run;
}

// --- plans ----------------------------------------------------------------------

std::vector<const Request*> group_of(const std::vector<Request>& all, const std::string& group) {
  std::vector<const Request*> out;
  for (const Request& r : all) {
    if (r.group == group) {
      out.push_back(&r);
    }
  }
  return out;
}

std::vector<Run> warm(const std::vector<Request>& all, const Options& options) {
  std::vector<Run> runs;
  for (const Request* r : group_of(all, "named")) {
    Run run;
    run.request = r->name;
    run.kind = r->dealer ? "dealer" : "hand";
    run.state = "warm";
    run.kept = 1;
    bjcore::clear_kept();
    auto prepare = [r](std::size_t) -> const Request& { return *r; };
    if (r->dealer) {
      check(run, *r, kept_dealer(*r));
      sample(run, options.samples, prepare, kept_dealer);
    } else {
      check(run, *r, kept_hand(*r));
      sample(run, options.samples, prepare, kept_hand);
    }
    runs.push_back(std::move(run));
  }
  return runs;
}

std::vector<Run> cold(const std::vector<Request>& all, const Options& options) {
  std::vector<Run> runs;
  for (const Request* r : group_of(all, "named")) {
    Run run;
    run.request = r->name;
    run.kind = r->dealer ? "dealer" : "hand";
    run.state = "cold";
    auto prepare = [r](std::size_t) -> const Request& {
      bjcore::clear_kept();
      return *r;
    };
    if (r->dealer) {
      sample(run, options.cold_samples, prepare, kept_dealer, options.cold_seconds,
             options.cold_min_samples);
    } else {
      sample(run, options.cold_samples, prepare, kept_hand, options.cold_seconds,
             options.cold_min_samples);
    }
    runs.push_back(std::move(run));
  }
  return runs;
}

constexpr std::array<std::size_t, 3> kKeptCounts{1, 16, 64};

// Clears the dealer cache and fills it with the first `kept` keys, untimed and
// checked.
void fill_dealer_cache(Run& run, const std::vector<const Request*>& keys, std::size_t kept) {
  if (keys.size() < kept || kept > bjcore::kKeptEntries) {
    throw std::runtime_error("the reference file holds too few occupancy keys");
  }
  bjcore::clear_kept();
  for (std::size_t k = 0; k < kept; ++k) {
    check(run, *keys[k], kept_dealer(*keys[k]));
  }
}

// Throws unless every lookup since fill_dealer_cache was answered from the cache.
void expect_kept(std::size_t kept) {
  const bjcore::KeptStats stats = bjcore::kept_dealer_stats();
  if (stats.entries != kept || stats.misses != kept) {
    throw Failure("the dealer cache dropped a key during a run");
  }
}

std::vector<Run> occupancy(const std::vector<Request>& all, const Options& options) {
  const std::vector<const Request*> keys = group_of(all, "occupancy");
  std::vector<Run> runs;
  for (const std::size_t kept : kKeptCounts) {
    Run run;
    run.request = "occupancy";
    run.kind = "dealer";
    run.state = "occupancy";
    run.kept = kept;
    fill_dealer_cache(run, keys, kept);
    // The order of lookups, drawn before any sample.
    SplitMix draw{options.seed + kept};
    std::vector<std::uint32_t> order(options.samples);
    for (std::uint32_t& k : order) {
      k = static_cast<std::uint32_t>(draw.next() % kept);
    }
    auto prepare = [&](std::size_t i) -> const Request& { return *keys[order[i]]; };
    sample(run, options.samples, prepare, kept_dealer);
    expect_kept(kept);
    runs.push_back(std::move(run));
  }
  return runs;
}

// Reads the caller's own key, which a caller has at hand.
void touch(const Request& r) {
  std::int64_t sum = r.up + (r.s17 ? 1 : 0);
  for (const std::int64_t count : r.shoe) {
    sum += count;
  }
  escape(&sum);
}

// Lookups of random kept keys, each made just after `eviction` pushed what the same
// lookup reads down to its level. The untimed lookup before the walk reads exactly
// the lines the timed one will. A quick run makes the same calls and checks the same
// values with no clock around them.
Run placed_lookups(const std::vector<const Request*>& keys, std::size_t kept, std::size_t level,
                   const EvictionBuffer& eviction, const Effort& effort, bool timed,
                   std::uint64_t seed) {
  Run run;
  run.request = "level";
  run.kind = "dealer";
  run.state = "level";
  run.kept = kept;
  run.level = level;
  run.walk_bytes = eviction.bytes();
  fill_dealer_cache(run, keys, kept);
  SplitMix draw{seed + 64 * level + kept};
  auto prepare = [&](std::size_t) -> const Request& {
    const Request& r = *keys[draw.next() % kept];
    check(run, r, kept_dealer(r));
    eviction.walk();
    touch(r);
    return r;
  };
  if (timed) {
    sample(run, effort.placed, prepare, kept_dealer, effort.placed_seconds, effort.placed_least);
  } else {
    for (std::size_t i = 0; i < effort.placed_least; ++i) {
      const Request& r = prepare(i);
      check(run, r, kept_dealer(r));
    }
  }
  expect_kept(kept);
  return run;
}

// Every request cold, warm and through an object nothing keeps, then every
// occupancy key kept at once and asked in a seeded order, then lookups after walks
// of a few sizes, as the level plan makes them.
std::size_t smoke(const std::vector<Request>& all, const Options& options, double& largest) {
  Run run;
  run.request = "smoke";
  for (const Request& r : all) {
    bjcore::clear_kept();
    if (r.dealer) {
      check(run, r, kept_dealer(r));
      check(run, r, kept_dealer(r));
      check(run, r, bjcore::dealer_distribution(r.up, r.shoe, r.s17, true));
      double total = 0.0;
      for (const double p : kept_dealer(r)) {
        total += p;
      }
      if (!(std::fabs(total - 1.0) <= kTolerance)) {
        throw Failure(r.name + ": the dealer distribution does not sum to 1");
      }
    } else {
      check(run, r, kept_hand(r));
      check(run, r, kept_hand(r));
      bjcore::PlayerValues fresh(r.up, r.shoe, r.s17, r.total, r.soft);
      check(run, r, HandResult{fresh.stand(), fresh.hit(), fresh.double_down()});
    }
  }
  const std::vector<const Request*> keys = group_of(all, "occupancy");
  bjcore::clear_kept();
  SplitMix draw{options.seed};
  for (std::size_t i = 0; i < 4 * keys.size(); ++i) {
    const Request& r = *keys[i < keys.size() ? i : draw.next() % keys.size()];
    check(run, r, kept_dealer(r));
  }
  for (const std::uint64_t bytes : {kSmallestChase, std::uint64_t{1} << 20}) {
    const EvictionBuffer eviction(bytes);
    for (const std::size_t kept : kKeptCounts) {
      const Run placed = placed_lookups(keys, kept, 1, eviction, kQuick, false, options.seed);
      run.values_checked += placed.values_checked;
      run.largest_difference = std::max(run.largest_difference, placed.largest_difference);
    }
  }
  largest = run.largest_difference;
  return run.values_checked;
}

// --- output ---------------------------------------------------------------------

std::map<std::uint64_t, std::uint64_t> histogram(const std::vector<std::uint64_t>& ticks) {
  std::map<std::uint64_t, std::uint64_t> counts;
  for (const std::uint64_t t : ticks) {
    ++counts[t];
  }
  return counts;
}

// The nearest rank percentile, for the summary printed to the terminal only.
std::uint64_t percentile(std::vector<std::uint64_t> sorted, double q) {
  std::sort(sorted.begin(), sorted.end());
  const std::size_t rank = static_cast<std::size_t>(std::ceil(q * sorted.size()));
  return sorted[rank == 0 ? 0 : rank - 1];
}

std::string quoted(const std::string& text) {
  std::string out = "\"";
  for (const char c : text) {
    if (c == '"' || c == '\\') {
      out += '\\';
      out += c;
    } else if (static_cast<unsigned char>(c) < 0x20) {
      char buffer[8];
      std::snprintf(buffer, sizeof buffer, "\\u%04x", c);
      out += buffer;
    } else {
      out += c;
    }
  }
  return out + "\"";
}

void write_histogram(std::ostream& out, const std::vector<std::uint64_t>& ticks) {
  out << "[";
  bool first = true;
  for (const auto& [t, n] : histogram(ticks)) {
    out << (first ? "" : ", ") << "[" << t << ", " << n << "]";
    first = false;
  }
  out << "]";
}

std::string cpu_name() {
#if defined(BJ_LATENCY_TSC)
  std::array<unsigned, 12> words{};
  for (unsigned leaf = 0; leaf < 3; ++leaf) {
#if defined(_MSC_VER)
    int regs[4];
    __cpuid(regs, static_cast<int>(0x80000002u + leaf));
    for (int k = 0; k < 4; ++k) {
      words[leaf * 4 + k] = static_cast<unsigned>(regs[k]);
    }
#else
    __get_cpuid(0x80000002u + leaf, &words[leaf * 4], &words[leaf * 4 + 1],
                &words[leaf * 4 + 2], &words[leaf * 4 + 3]);
#endif
  }
  char text[49] = {};
  std::memcpy(text, words.data(), 48);
  std::string name(text);
  name.erase(0, name.find_first_not_of(' '));
  name.erase(name.find_last_not_of(' ') + 1);
  return name;
#else
  return "not reported";
#endif
}

// The part every results file starts with, up to and with the overhead run.
void write_header(std::ostream& out, const Options& options, double rate, std::uint64_t step,
                  const Run& clock_run) {
  out << std::setprecision(17);
  out << "{\n \"schema\": 1,\n \"plan\": " << quoted(options.plan) << ",\n";
  out << " \"build\": {\"compiler\": " << quoted(BJ_COMPILER)
      << ", \"config\": " << quoted(BJ_BUILD_CONFIG) << ", \"flags\": " << quoted(BJ_CXX_FLAGS)
      << ", \"core_options\": " << quoted(BJ_CORE_OPTIONS) << "},\n";
  out << " \"machine\": {\"cpu\": " << quoted(cpu_name()) << "},\n";
  out << " \"clock\": {\"name\": " << quoted(clock_name())
      << ", \"invariant\": " << (invariant_counter() ? "true" : "false")
      << ", \"ticks_per_second\": " << rate << ", \"smallest_advance_ticks\": " << step
      << "},\n";
  out << " \"tolerance\": " << kTolerance << ",\n \"seed\": " << options.seed << ",\n";
  out << " \"overhead\": {\"samples\": " << clock_run.ticks.size() << ", \"histogram\": ";
  write_histogram(out, clock_run.ticks);
  out << "}";
}

// Opens `options.output`, lets `write` fill it and checks that it was written.
template <typename Write>
void write_file(const Options& options, Write write) {
  std::ofstream out(options.output, std::ios::binary);
  if (!out) {
    throw std::runtime_error("cannot write " + options.output);
  }
  write(out);
  if (!out) {
    throw std::runtime_error("writing " + options.output + " failed");
  }
}

// How many consecutive blocks a level run is also saved in. A histogram of all the
// samples loses their order, and neighbouring lookups are not independent, so the
// intervals of tools/latency_model.py resample whole blocks.
constexpr std::size_t kBlocks = 32;

void write_blocks(std::ostream& out, const std::vector<std::uint64_t>& ticks) {
  out << "[";
  for (std::size_t b = 0; b < kBlocks && !ticks.empty(); ++b) {
    const auto at = [&](std::size_t i) {
      return ticks.begin() + static_cast<std::ptrdiff_t>(i * ticks.size() / kBlocks);
    };
    out << (b ? ", " : "");
    write_histogram(out, std::vector<std::uint64_t>(at(b), at(b + 1)));
  }
  out << "]";
}

void write_runs(std::ostream& out, const std::vector<Run>& runs) {
  out << ",\n \"runs\": [";
  for (std::size_t i = 0; i < runs.size(); ++i) {
    const Run& run = runs[i];
    out << (i ? ",\n" : "\n") << "  {\"request\": " << quoted(run.request)
        << ", \"kind\": " << quoted(run.kind) << ", \"state\": " << quoted(run.state)
        << ", \"kept\": " << run.kept;
    if (run.level) {
      out << ", \"level\": " << run.level << ", \"walk_bytes\": " << run.walk_bytes;
    }
    out << ", \"samples\": " << run.ticks.size()
        << ", \"values_checked\": " << run.values_checked
        << ", \"largest_difference\": " << run.largest_difference << ", \"histogram\": ";
    write_histogram(out, run.ticks);
    if (run.level) {
      out << ", \"blocks\": ";
      write_blocks(out, run.ticks);
    }
    out << "}";
  }
  out << "\n ]\n}\n";
}

void write_raw(const Options& options, const Run& run) {
  const std::string path = options.raw + "/" + options.plan + "-" + run.request + "-" +
                           std::to_string(run.kept) + ".txt";
  std::ofstream out(path, std::ios::binary);
  for (const std::uint64_t t : run.ticks) {
    out << t << "\n";
  }
  if (!out) {
    throw std::runtime_error("writing " + path + " failed");
  }
}

void summarize(const Run& run, double rate) {
  const double ns = 1e9 / rate;
  std::cout << std::fixed << std::setprecision(1) << run.state << " "
            << (run.level ? std::to_string(run.level) : run.request);
  if (run.state == "occupancy" || run.level) {
    std::cout << " kept " << run.kept;
  }
  std::cout << ": n " << run.ticks.size() << ", p50 " << percentile(run.ticks, 0.5) * ns
            << " ns, p99 " << percentile(run.ticks, 0.99) * ns << " ns, p99.9 "
            << percentile(run.ticks, 0.999) * ns << " ns, max "
            << *std::max_element(run.ticks.begin(), run.ticks.end()) * ns << " ns\n";
}

// --- the machine plans ------------------------------------------------------------

void write_ticks(std::ostream& out, const std::vector<std::uint64_t>& ticks) {
  out << "[";
  for (std::size_t i = 0; i < ticks.size(); ++i) {
    out << (i ? ", " : "") << ticks[i];
  }
  out << "]";
}

void print_levels(const std::vector<CurvePoint>& curve, const std::vector<Level>& levels) {
  std::cout << std::defaultfloat << std::setprecision(6);
  const auto line = [&](const Stretch& stretch) {
    std::cout << curve[stretch.first].bytes << " to " << curve[stretch.last].bytes << " bytes, "
              << stretch.latency << " ns a load\n";
  };
  for (std::size_t i = 0; i < levels.size(); ++i) {
    std::cout << "level " << i + 1 << ": ";
    line(levels[i].flat);
    for (const Stretch& stretch : levels[i].others) {
      std::cout << "  also in level " << i + 1 << ": ";
      line(stretch);
    }
  }
}

const char* const kStillClimbing =
    "the latency curve is still climbing at its largest buffer, so its last level is no "
    "load from memory";

void print_singles(const std::string& what, const std::vector<std::uint64_t>& ticks, double rate) {
  const double ns = 1e9 / rate;
  std::cout << std::fixed << std::setprecision(1) << what << ", one at a time: n " << ticks.size()
            << ", p50 " << percentile(ticks, 0.5) * ns << " ns, p99 "
            << percentile(ticks, 0.99) * ns << " ns, clock reads included\n";
}

// The memory hierarchy as the chase found it.
struct Hierarchy {
  std::uint64_t loads = 0;  // timed at each size in each pass
  std::vector<ChaseSize> sizes;
  std::vector<CurvePoint> curve;
  std::vector<ChaseLevel> levels;
};

// Chases, finds the levels and prints both.
Hierarchy find_hierarchy(const Options& options, const Effort& effort, double rate) {
  Hierarchy found;
  found.loads = effort.loads;
  found.sizes = chase_curve(effort, options.seed);
  found.curve = curve_of(found.sizes, effort.loads, rate);
  // Printed before the levels are looked for, so a curve that fails can be read.
  for (const CurvePoint& point : found.curve) {
    std::cout << std::fixed << std::setprecision(2) << point.bytes << " bytes: " << point.latency
              << " ns a load\n";
  }
  const std::vector<Level> levels = find_levels(found.curve);
  if (!ends_flat(found.curve, levels)) {
    if (!options.quick) {
      throw Failure(kStillClimbing);
    }
    std::cout << kStillClimbing << "\n";
  }
  found.levels = chase_levels(found.curve, levels, effort, options.seed);
  print_levels(found.curve, levels);
  for (const ChaseLevel& level : found.levels) {
    print_singles("loads from " + std::to_string(level.single_bytes) + " bytes", level.singles,
                  rate);
  }
  return found;
}

void write_hierarchy(std::ostream& out, const Hierarchy& found) {
  out << ",\n \"line_bytes\": 64,\n \"pages\": " << quoted(page_policy())
      << ",\n \"loads\": " << found.loads << ",\n \"curve\": [";
  for (std::size_t i = 0; i < found.sizes.size(); ++i) {
    out << (i ? ",\n" : "\n") << "  {\"bytes\": " << found.sizes[i].bytes << ", \"ticks\": ";
    write_ticks(out, found.sizes[i].ticks);
    out << ", \"ns_per_load\": " << found.curve[i].latency << "}";
  }
  out << "\n ],\n \"levels\": [";
  const auto stretch = [&](const Stretch& s) {
    out << "\"from_bytes\": " << found.curve[s.first].bytes
        << ", \"to_bytes\": " << found.curve[s.last].bytes << ", \"ns_per_load\": " << s.latency;
  };
  for (std::size_t i = 0; i < found.levels.size(); ++i) {
    const ChaseLevel& level = found.levels[i];
    out << (i ? ",\n" : "\n") << "  {";
    stretch(level.level.flat);
    out << ", \"others\": [";
    for (std::size_t k = 0; k < level.level.others.size(); ++k) {
      out << (k ? ", {" : "{");
      stretch(level.level.others[k]);
      out << "}";
    }
    out << "], \"single_bytes\": " << level.single_bytes
        << ", \"samples\": " << level.singles.size() << ", \"histogram\": ";
    write_histogram(out, level.singles);
    out << "}";
  }
  out << "\n ]";
}

// One level of the level plan: the walk that forces it and where that leaves things.
struct Placement {
  EvictionBuffer eviction;
  std::vector<std::uint64_t> ticks;  // one probe to a sample
  double latency;                    // nanoseconds for one load of the probe
  bool fits;                         // whether that is the level's own latency
};

// The lookups of the level plan, after the probe has shown where each walk leaves a
// line. Every level is probed before any lookup is timed, so a walk that misses its
// level ends a full run while no lookup has a time yet.
void level_plan(const Options& options, const std::vector<Request>& requests,
                const Effort& effort, double rate, const Run& clock_run,
                const std::function<void(std::ostream&)>& header) {
  const std::vector<const Request*> keys = group_of(requests, "occupancy");
  const Hierarchy found = find_hierarchy(options, effort, rate);
  const double clock_ticks = static_cast<double>(percentile(clock_run.ticks, 0.5));
  std::vector<Placement> placements;
  std::string missed;
  for (std::size_t i = 0; i < found.levels.size(); ++i) {
    // The smallest walk leaves what was read in the first level. It is there so
    // every level is reached the same way.
    const std::uint64_t bytes = i ? found.levels[i].single_bytes : kSmallestChase;
    EvictionBuffer eviction(bytes);
    std::vector<std::uint64_t> ticks = time_probe(eviction, effort, options.seed);
    const double latency = (static_cast<double>(percentile(ticks, 0.5)) - clock_ticks) * 1e9 /
                           rate / static_cast<double>(kProbeLoads);
    const bool fits = fits_level(found.levels, i, latency);
    std::cout << std::fixed << std::setprecision(2) << "after a walk of " << bytes << " bytes: "
              << latency << " ns a load, and level " << i + 1 << " takes "
              << found.levels[i].level.flat.latency << "\n";
    if (!fits) {
      missed += (missed.empty() ? "" : "\n") + std::string("the walk for level ") +
                std::to_string(i + 1) + " does not leave its lines there";
    }
    placements.push_back(Placement{std::move(eviction), std::move(ticks), latency, fits});
  }
  if (!missed.empty()) {
    if (!options.quick) {
      throw Failure(missed);
    }
    std::cout << missed << "\n";
  }

  std::vector<Run> runs;
  for (std::size_t i = 0; i < placements.size(); ++i) {
    const EvictionBuffer& eviction = placements[i].eviction;
    for (const std::size_t kept : kKeptCounts) {
      runs.push_back(
          placed_lookups(keys, kept, i + 1, eviction, effort, !options.quick, options.seed));
      const Run& run = runs.back();
      if (options.quick) {
        std::cout << "level " << run.level << " kept " << run.kept << ": " << run.values_checked
                  << " values agree, lookups not timed\n";
      } else {
        summarize(run, rate);
      }
    }
  }
  if (!options.output.empty()) {
    write_file(options, [&](std::ostream& out) {
      header(out);
      write_hierarchy(out, found);
      out << ",\n \"probes\": [";
      for (std::size_t i = 0; i < placements.size(); ++i) {
        const Placement& placed = placements[i];
        out << (i ? ",\n" : "\n") << "  {\"level\": " << i + 1
            << ", \"walk_bytes\": " << placed.eviction.bytes() << ", \"loads\": " << kProbeLoads
            << ", \"ns_per_load\": " << placed.latency
            << ", \"fits\": " << (placed.fits ? "true" : "false")
            << ", \"samples\": " << placed.ticks.size() << ", \"histogram\": ";
        write_histogram(out, placed.ticks);
        out << "}";
      }
      out << "\n ]";
      write_runs(out, runs);
    });
  }
}

// Runs one machine plan, prints what it found and saves it where --output says.
void machine_plan(const Options& options, const std::vector<Request>& requests, double rate,
                  std::uint64_t step, const Run& clock_run) {
  const Effort& effort = options.quick ? kQuick : kFull;
  const auto header = [&](std::ostream& out) {
    write_header(out, options, rate, step, clock_run);
    out << ",\n \"quick\": " << (options.quick ? "true" : "false")
        << ",\n \"fence\": " << quoted(fence_name());
  };

  if (options.plan == "level") {
    level_plan(options, requests, effort, rate, clock_run, header);
    return;
  }
  if (options.plan == "cachelat") {
    const Hierarchy found = find_hierarchy(options, effort, rate);
    if (!options.output.empty()) {
      write_file(options, [&](std::ostream& out) {
        header(out);
        write_hierarchy(out, found);
        out << "\n}\n";
      });
    }
    return;
  }

  const bool scan = options.plan == "scan";
  const std::vector<Step> steps =
      scan ? scan_steps(group_of(requests, "occupancy"), effort, options.seed)
           : mutex_steps(effort);
  for (const Step& s : steps) {
    std::string what = s.name;
    if (s.kept) {
      what += " kept " + std::to_string(s.kept) + " " + s.position;
    }
    std::cout << std::fixed << std::setprecision(2) << what << ": " << ns_per_step(s, rate)
              << " ns a step, fence included\n";
    if (!s.singles.empty()) {
      print_singles(what, s.singles, rate);
    }
  }
  const double slope = scan ? ns_per_kept(steps, rate) : 0.0;
  const double random_slope = scan ? ns_per_kept_random(steps, rate) : 0.0;
  if (scan) {
    std::cout << std::fixed << std::setprecision(3) << "each further kept problem: " << slope
              << " ns, or " << random_slope << " ns from the random searches\n";
    if (!(slope > 0.0)) {
      throw Failure("a longer search did not take longer");
    }
  }
  if (!options.output.empty()) {
    write_file(options, [&](std::ostream& out) {
      header(out);
      if (scan) {
        out << ",\n \"entry_bytes\": " << kSearchEntryBytes
            << ",\n \"ns_per_kept\": " << slope
            << ",\n \"ns_per_kept_random\": " << random_slope;
      }
      out << ",\n \"steps\": [";
      for (std::size_t i = 0; i < steps.size(); ++i) {
        const Step& s = steps[i];
        out << (i ? ",\n" : "\n") << "  {\"name\": " << quoted(s.name) << ", \"kept\": " << s.kept
            << ", \"position\": " << quoted(s.position) << ", \"steps\": " << s.steps
            << ", \"ns_per_step\": " << ns_per_step(s, rate) << ", \"batches\": ";
        write_ticks(out, s.batches);
        out << ", \"samples\": " << s.singles.size() << ", \"histogram\": ";
        write_histogram(out, s.singles);
        out << "}";
      }
      out << "\n ]\n}\n";
    });
  }
}

int main_plan(const Options& options) {
  if (options.plan == "plateaus") {
    const std::vector<CurvePoint> curve = read_curve(options.curve);
    const std::vector<Level> levels = find_levels(curve);
    print_levels(curve, levels);
    if (!ends_flat(curve, levels)) {
      throw Failure(kStillClimbing);
    }
    return 0;
  }
  const std::vector<Request> requests = read_reference(options.reference);

  if (options.plan == "smoke") {
    double largest = 0.0;
    const std::size_t checked = smoke(requests, options, largest);
    std::cout << std::setprecision(3) << "smoke: " << requests.size() << " requests, "
              << checked << " values agree with Python within 1e-12, largest difference "
              << largest << "\n";
    const std::size_t steps = check_machine_plans(group_of(requests, "occupancy"), options.seed);
    std::cout << "smoke: " << steps << " chase lines and searches are where they should be\n";
    return 0;
  }

#if !defined(NDEBUG)
  throw Refusal("this build has assertions on, so it is not timed. "
                "Build with --config Release or CMAKE_BUILD_TYPE=Release");
#endif
  if (!invariant_counter()) {
    if (!options.quick) {
      throw Refusal("the counter is not invariant, so its ticks are not timed");
    }
    std::cout << "the counter does not say it is invariant, so these times are rough\n";
  }

  const double rate = ticks_per_second();
  const std::uint64_t step = smallest_advance();
  const Run clock_run = overhead(std::max<std::size_t>(options.samples, 1000000));
  if (is_machine_plan(options.plan)) {
    std::cout << std::fixed << std::setprecision(1) << "clock: " << rate / 1e6
              << " MHz, smallest advance " << step << " ticks, " << step * 1e9 / rate << " ns\n";
    summarize(clock_run, rate);
    machine_plan(options, requests, rate, step, clock_run);
    if (!options.output.empty()) {
      std::cout << "saved " << options.output << "\n";
    }
    return 0;
  }
  std::vector<Run> runs;
  if (options.plan == "warm") {
    runs = warm(requests, options);
  } else if (options.plan == "cold") {
    runs = cold(requests, options);
  } else if (options.plan == "occupancy") {
    runs = occupancy(requests, options);
  }
  std::cout << std::fixed << std::setprecision(1) << "clock: " << rate / 1e6
            << " MHz, smallest advance " << step << " ticks, " << step * 1e9 / rate << " ns\n";
  summarize(clock_run, rate);
  for (const Run& run : runs) {
    summarize(run, rate);
  }
  write_file(options, [&](std::ostream& out) {
    write_header(out, options, rate, step, clock_run);
    write_runs(out, runs);
  });
  if (!options.raw.empty()) {
    write_raw(options, clock_run);
    for (const Run& run : runs) {
      write_raw(options, run);
    }
  }
  std::cout << "saved " << options.output << "\n";
  return 0;
}

}  // namespace

std::uint64_t smallest_advance(int rounds) {
  std::uint64_t smallest = std::numeric_limits<std::uint64_t>::max();
  for (int i = 0; i < rounds; ++i) {
    const std::uint64_t first = now();
    std::uint64_t next = now();
    while (next == first) {
      next = now();
    }
    smallest = std::min(smallest, next - first);
  }
  return smallest;
}

double ticks_per_second(int rounds, std::chrono::milliseconds window) {
#if defined(BJ_LATENCY_TSC)
  std::vector<double> rates;
  for (int i = 0; i < rounds; ++i) {
    const auto begin = std::chrono::steady_clock::now();
    const std::uint64_t first = now();
    auto end = begin;
    while (end - begin < window) {
      end = std::chrono::steady_clock::now();
    }
    const std::uint64_t last = now();
    rates.push_back(static_cast<double>(last - first) /
                    std::chrono::duration<double>(end - begin).count());
  }
  std::sort(rates.begin(), rates.end());
  return rates[rates.size() / 2];
#else
  (void)rounds;
  (void)window;
  using period = std::chrono::steady_clock::period;
  return static_cast<double>(period::den) / static_cast<double>(period::num);
#endif
}

}  // namespace bjlatency

int main(int argc, char** argv) {
  try {
    return bjlatency::main_plan(bjlatency::parse(argc, argv));
  } catch (const bjlatency::Usage& usage) {
    std::cerr << "bj_latency: " << usage.what() << "\n" << bjlatency::kUsage;
    return 2;
  } catch (const bjlatency::Refusal& refusal) {
    std::cerr << "bj_latency: " << refusal.what() << "\n";
    return 2;
  } catch (const std::exception& error) {
    // A Failure, or anything else that stops a run: the reference file, the
    // core refusing a request, a results file that cannot be written.
    std::cerr << "bj_latency: FAILED: " << error.what() << "\n";
    return 1;
  }
}
