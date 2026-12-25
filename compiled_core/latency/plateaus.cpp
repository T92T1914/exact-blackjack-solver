#include "plateaus.hpp"

#include <algorithm>
#include <cmath>
#include <fstream>
#include <sstream>
#include <stdexcept>

namespace bjlatency {

namespace {

struct Stretch {
  std::size_t first;
  std::size_t last;
  double span;    // largest size over smallest
  double spread;  // largest latency over smallest
};

double median(std::vector<double> values) {
  std::sort(values.begin(), values.end());
  const std::size_t half = values.size() / 2;
  return values.size() % 2 ? values[half] : (values[half - 1] + values[half]) / 2.0;
}

double latency_of(const std::vector<CurvePoint>& curve, const Stretch& stretch) {
  std::vector<double> values;
  for (std::size_t i = stretch.first; i <= stretch.last; ++i) {
    values.push_back(curve[i].latency);
  }
  return median(values);
}

// The longest flat stretch among the points nothing has taken, or one with a
// span of zero. Two of one length are settled by the smaller spread.
Stretch longest(const std::vector<CurvePoint>& curve, const std::vector<bool>& taken) {
  Stretch best{0, 0, 0.0, 0.0};
  for (std::size_t first = 0; first < curve.size(); ++first) {
    double low = curve[first].latency;
    double high = low;
    for (std::size_t last = first; last < curve.size() && !taken[last]; ++last) {
      low = std::min(low, curve[last].latency);
      high = std::max(high, curve[last].latency);
      if (high > kFlat * low) {
        break;
      }
      const double span =
          static_cast<double>(curve[last].bytes) / static_cast<double>(curve[first].bytes);
      const double spread = high / low;
      // Sizes are whole cache lines, so one octave can fall a hair short of 2.
      if (last - first < 2 || span < kSpan * 0.999) {
        continue;
      }
      if (span > best.span * 1.001 || (span > best.span * 0.999 && spread < best.spread)) {
        best = Stretch{first, last, span, spread};
      }
    }
  }
  return best;
}

}  // namespace

std::vector<Level> find_levels(const std::vector<CurvePoint>& curve) {
  for (std::size_t i = 0; i < curve.size(); ++i) {
    if (!std::isfinite(curve[i].latency) || curve[i].latency <= 0.0 || curve[i].bytes == 0) {
      throw std::runtime_error("the latency curve holds a point that is not above zero");
    }
    if (i && curve[i].bytes <= curve[i - 1].bytes) {
      throw std::runtime_error("the latency curve's sizes do not increase");
    }
  }

  std::vector<bool> taken(curve.size(), false);
  std::vector<Level> levels;
  for (;;) {
    const Stretch found = longest(curve, taken);
    if (found.span == 0.0) {
      break;
    }
    const double latency = latency_of(curve, found);
    const bool own = std::all_of(levels.begin(), levels.end(), [&](const Level& level) {
      return latency >= kApart * level.latency || level.latency >= kApart * latency;
    });
    if (own) {
      levels.push_back(Level{found.first, found.last, latency});
    }
    std::fill(taken.begin() + static_cast<std::ptrdiff_t>(found.first),
              taken.begin() + static_cast<std::ptrdiff_t>(found.last) + 1, true);
  }

  if (levels.empty()) {
    throw std::runtime_error("the latency curve has no plateau");
  }
  std::sort(levels.begin(), levels.end(),
            [](const Level& a, const Level& b) { return a.first < b.first; });
  for (std::size_t i = 1; i < levels.size(); ++i) {
    if (levels[i].latency < levels[i - 1].latency) {
      throw std::runtime_error("the latency curve falls from one plateau to the next");
    }
  }
  if (levels.size() == 1) {
    throw std::runtime_error("the latency curve has one plateau, so the chase never left a level");
  }
  return levels;
}

std::vector<CurvePoint> read_curve(const std::string& path) {
  std::ifstream in(path);
  if (!in) {
    throw std::runtime_error("cannot read " + path);
  }
  std::vector<CurvePoint> curve;
  std::string line;
  for (std::size_t number = 1; std::getline(in, line); ++number) {
    if (!line.empty() && line.back() == '\r') {
      line.pop_back();
    }
    if (line.empty() || line[0] == '#') {
      continue;
    }
    std::istringstream fields(line);
    CurvePoint point{};
    std::string rest;
    if (!(fields >> point.bytes >> point.latency) || fields >> rest) {
      throw std::runtime_error(path + " line " + std::to_string(number) +
                               " is not a size and a latency");
    }
    curve.push_back(point);
  }
  return curve;
}

}  // namespace bjlatency
