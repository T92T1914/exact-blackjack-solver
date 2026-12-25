// Finds the levels of a memory latency curve.
//
// A curve gives the time of one load for buffers of growing size. While the
// buffer fits in one level of the memory hierarchy the time hardly changes, and
// it climbs where the buffer outgrows that level. A level shows as a flat
// stretch, and the harness reports one latency for each.
//
// A stretch is flat when its largest latency is at most kFlat times its
// smallest, it covers at least a factor of kSpan in size and it holds at least
// three points. The longest flat stretch is taken first, then the next longest
// that shares no point with it, and so on. Its latency is the median over its
// points.
//
// From the smallest buffer up, a stretch less than kApart times as slow as the
// level before it belongs to that level. The address translation of a large
// buffer makes a level climb like that. The level keeps the latency of its first
// stretch, since the core's tables are small, and lists the others.
//
// The three limits were chosen by hand. They fit processors whose levels lie at
// least a factor of two apart.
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
  Stretch flat;               // the one that speaks for the level
  std::vector<Stretch> more;  // the slower ones after it
};

// The levels from the smallest buffer up. Throws std::runtime_error when no
// stretch is flat, when there is only one level, or when a level is at most half
// as slow as the one before it.
std::vector<Level> find_levels(const std::vector<CurvePoint>& curve);

// True when the last level is still flat at the largest buffer. Where it is not,
// the curve was still climbing there and the largest buffer was too small to show
// what a load from memory costs.
bool ends_flat(const std::vector<CurvePoint>& curve, const std::vector<Level>& levels);

// Reads a curve from a text file of `bytes latency` lines, where # starts a
// comment line. Throws std::runtime_error naming the line it cannot read.
std::vector<CurvePoint> read_curve(const std::string& path);

}  // namespace bjlatency
