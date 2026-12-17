// The requests bj_latency times and the values Python gives for each.
//
// tools/latency_reference.py writes compiled_core/latency/reference.txt from
// bj.dealer and bj.ev. Every value the harness gets from the core is compared
// with the value here, and a difference above kTolerance fails the run.
#pragma once

#include <array>
#include <string>
#include <vector>

#include "dealer.hpp"

namespace bjlatency {

// The agreement tests/test_compiled_core.py asks of the core.
constexpr double kTolerance = 1e-12;

struct Request {
  std::string group;  // "named" or "occupancy"
  std::string name;
  bool dealer;  // a dealer request, or else a hand request
  int up;       // rank index, A, 2 to 9, T
  bool s17;
  int total;  // hand requests only
  bool soft;  // hand requests only
  bjcore::Counts shoe;
  // Seven values for a dealer request, three for a hand.
  std::vector<double> values;
};

// Reads the file, or throws std::runtime_error naming the line it cannot read.
std::vector<Request> read_reference(const std::string& path);

// The largest absolute difference between what the core returned and the
// reference, or infinity when the counts differ or a value is not finite.
double difference(const Request& request, const double* found, std::size_t count);

}  // namespace bjlatency
