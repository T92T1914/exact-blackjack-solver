#include "reference.hpp"

#include <cerrno>
#include <cmath>
#include <cstdlib>
#include <fstream>
#include <limits>
#include <sstream>
#include <stdexcept>

namespace bjlatency {

namespace {

[[noreturn]] void refuse(const std::string& path, int line, const std::string& why) {
  throw std::runtime_error(path + ":" + std::to_string(line) + ": " + why);
}

long long whole(const std::string& token, const std::string& path, int line) {
  char* end = nullptr;
  errno = 0;
  const long long value = std::strtoll(token.c_str(), &end, 10);
  if (errno != 0 || end == token.c_str() || *end != '\0') {
    refuse(path, line, "not an integer: " + token);
  }
  return value;
}

// strtod reads the hexadecimal floats tools/latency_reference.py writes exactly.
double real(const std::string& token, const std::string& path, int line) {
  char* end = nullptr;
  errno = 0;
  const double value = std::strtod(token.c_str(), &end);
  if (errno != 0 || end == token.c_str() || *end != '\0' || !std::isfinite(value)) {
    refuse(path, line, "not a finite float: " + token);
  }
  return value;
}

}  // namespace

std::vector<Request> read_reference(const std::string& path) {
  std::ifstream in(path);
  if (!in) {
    throw std::runtime_error("cannot open the reference file " + path);
  }
  std::vector<Request> requests;
  std::string text;
  int line = 0;
  while (std::getline(in, text)) {
    ++line;
    if (!text.empty() && text.back() == '\r') {
      text.pop_back();
    }
    if (text.empty() || text[0] == '#') {
      continue;
    }
    std::istringstream fields(text);
    std::vector<std::string> tokens;
    for (std::string token; fields >> token;) {
      tokens.push_back(token);
    }
    // group name kind up s17 total soft, ten counts, then the values.
    if (tokens.size() < 7 + bjcore::kRanks) {
      refuse(path, line, "too few fields");
    }
    Request request;
    request.group = tokens[0];
    request.name = tokens[1];
    if (request.group != "named" && request.group != "occupancy") {
      refuse(path, line, "unknown group " + request.group);
    }
    if (tokens[2] != "dealer" && tokens[2] != "hand") {
      refuse(path, line, "unknown kind " + tokens[2]);
    }
    request.dealer = tokens[2] == "dealer";
    request.up = static_cast<int>(whole(tokens[3], path, line));
    request.s17 = whole(tokens[4], path, line) != 0;
    request.total = static_cast<int>(whole(tokens[5], path, line));
    request.soft = whole(tokens[6], path, line) != 0;
    for (int rank = 0; rank < bjcore::kRanks; ++rank) {
      request.shoe[rank] = whole(tokens[7 + rank], path, line);
    }
    const std::size_t expected = request.dealer ? bjcore::kOutcomes : 3;
    if (tokens.size() != 7 + bjcore::kRanks + expected) {
      refuse(path, line, "expected " + std::to_string(expected) + " values");
    }
    for (std::size_t i = 7 + bjcore::kRanks; i < tokens.size(); ++i) {
      request.values.push_back(real(tokens[i], path, line));
    }
    requests.push_back(std::move(request));
  }
  if (requests.empty()) {
    throw std::runtime_error("the reference file " + path + " holds no requests");
  }
  return requests;
}

double difference(const Request& request, const double* found, std::size_t count) {
  if (count != request.values.size()) {
    return std::numeric_limits<double>::infinity();
  }
  double largest = 0.0;
  for (std::size_t i = 0; i < count; ++i) {
    if (!std::isfinite(found[i])) {
      return std::numeric_limits<double>::infinity();
    }
    const double gap = std::fabs(found[i] - request.values[i]);
    if (gap > largest) {
      largest = gap;
    }
  }
  return largest;
}

}  // namespace bjlatency
