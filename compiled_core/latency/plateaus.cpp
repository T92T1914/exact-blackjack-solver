#include "plateaus.hpp"

#include <algorithm>
#include <cmath>
#include <fstream>
#include <sstream>
#include <stdexcept>

namespace bjlatency {

namespace {

double median(std::vector<double> values) {
  std::sort(values.begin(), values.end());
  const std::size_t half = values.size() / 2;
  return values.size() % 2 ? values[half] : (values[half - 1] + values[half]) / 2.0;
}

double latency_of(const std::vector<CurvePoint>& curve, std::size_t first, std::size_t last) {
  std::vector<double> values;
  for (std::size_t i = first; i <= last; ++i) {
    values.push_back(curve[i].latency);
  }
  return median(values);
}

// Finds the longest flat stretch among the points nothing has taken, or the longest
// that ends at the last point. Two of one length are settled by the smaller spread.
// Returns false when there is none.
bool longest(const std::vector<CurvePoint>& curve, const std::vector<bool>& taken,
             bool at_the_end, Stretch& best) {
  double best_span = 0.0;    // largest size over smallest
  double best_spread = 0.0;  // largest latency over smallest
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
      // Sizes are whole cache lines, so an octave of small ones can fall one
      // percent short of 2, and stretches of one length can differ by as much.
      if (last - first < 2 || span < kSpan * 0.99 ||
          (at_the_end && last + 1 < curve.size())) {
        continue;
      }
      if (span > best_span * 1.01 || (span > best_span * 0.99 && spread < best_spread)) {
        best = Stretch{first, last, 0.0};
        best_span = span;
        best_spread = spread;
      }
    }
  }
  return best_span > 0.0;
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
  std::vector<Stretch> flat;
  const auto take = [&](Stretch found) {
    found.latency = latency_of(curve, found.first, found.last);
    flat.push_back(found);
    std::fill(taken.begin() + static_cast<std::ptrdiff_t>(found.first),
              taken.begin() + static_cast<std::ptrdiff_t>(found.last) + 1, true);
  };
  Stretch found{};
  if (longest(curve, taken, true, found)) {
    take(found);
  }
  while (longest(curve, taken, false, found)) {
    take(found);
  }
  if (flat.empty()) {
    throw std::runtime_error("the latency curve has no plateau");
  }
  std::sort(flat.begin(), flat.end(),
            [](const Stretch& a, const Stretch& b) { return a.first < b.first; });

  std::vector<Level> levels;
  for (const Stretch& stretch : flat) {
    if (levels.empty() || stretch.latency >= kApart * levels.back().flat.latency) {
      levels.push_back(Level{stretch, {}});
    } else if (stretch.latency * kApart <= levels.back().flat.latency) {
      throw std::runtime_error("the latency curve falls from one plateau to the next");
    } else {
      levels.back().others.push_back(stretch);
    }
  }
  Level& last = levels.back();
  if (!last.others.empty()) {
    const Stretch fastest = last.flat;
    last.flat = last.others.back();
    last.others.pop_back();
    last.others.insert(last.others.begin(), fastest);
  }
  if (levels.size() == 1) {
    throw std::runtime_error("the latency curve has one plateau, so the chase never left a level");
  }
  return levels;
}

bool ends_flat(const std::vector<CurvePoint>& curve, const std::vector<Level>& levels) {
  return levels.back().flat.last + 1 == curve.size();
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
