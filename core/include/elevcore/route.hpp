// Stop ordering. v0 (walking skeleton): one passenger at a time, first come first served.
// Card C3 replaces this with the directional sweep of ADR-0004.
#pragma once

#include <cstdint>
#include <vector>

#include "elevcore/model.hpp"

namespace elevcore {

constexpr int32_t kNoStop = -1000000;

// Next floor to serve: the rider's destination, else the first waiting passenger's source.
int32_t next_stop_fifo(const std::vector<int32_t>& onboard, const std::vector<Pair>& waiting);

}  // namespace elevcore
