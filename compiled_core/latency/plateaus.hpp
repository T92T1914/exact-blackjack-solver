// Finds the levels of a memory latency curve.
//
// A curve gives the time of one load for buffers of growing size. While the
// buffer fits in one level of the memory hierarchy the time hardly changes, and
// it climbs where the buffer outgrows that level. A level shows as a flat
// stretch, and the harness reports one latency for each.
//
// A stretch is flat when its largest latency is at most kFlat times its
// smallest, it covers at least a factor of kSpan in size and it holds at least
// three points. The longest one that reaches the largest buffer is taken first.
// Memory climbs a little too, and a longer stretch that stopped just short of the
// end would make a flat end look like a climbing one. Then comes the longest
// stretch among the points left over, and so on. A stretch's latency is the median
// over its points.
//
// From the smallest buffer up, a stretch less than kApart times as slow as the
// level before it belongs to that level. The address translation of a large
// buffer can make a level climb like that. A level takes the latency of its first
// stretch, since the core's tables are small. The last level takes that of its last
// stretch, since a load from memory should find nothing in a cache. A level lists
// its other stretches beside the one that speaks for it.
//
// The three limits were chosen by hand. They fit processors whose levels lie at
// least a factor of two apart. In a virtual machine a level can climb by more than
// that, and the slower part then counts as a level of its own.
#pragma once

#include <cstddef>
#include <cstdint>
#include <string>
#include <vector>

namespace bjlatency {

constexpr double kFlat = 1.25;
constexpr double kSpan = 2.0;
constexpr double kApart = 2.0;

struct CurvePoint {
  std::uint64_t bytes;
  double latency;
};

struct Stretch {
  std::size_t first;  // index of its first point in the curve
  std::size_t last;   // index of its last point
  double latency;
};

struct Level {
  Stretch flat;                 // the one that speaks for the level
  std::vector<Stretch> others;  // the rest, from the smallest buffer up
};

// The levels from the smallest buffer up. Throws std::runtime_error when no
// stretch is flat, when there is only one level, or when a stretch has at most half
// the latency of the level before it.
std::vector<Level> find_levels(const std::vector<CurvePoint>& curve);

// True when the last level is still flat at the largest buffer. Where it is not,
// the curve was still climbing there and the largest buffer was too small to show
// what a load from memory costs.
bool ends_flat(const std::vector<CurvePoint>& curve, const std::vector<Level>& levels);

// Reads a curve from a text file of `bytes latency` lines, where # starts a
// comment line. Throws std::runtime_error naming the line it cannot read.
std::vector<CurvePoint> read_curve(const std::string& path);

}  // namespace bjlatency
