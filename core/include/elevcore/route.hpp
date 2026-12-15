// Stop ordering and time prediction (ADR-0004, ALGORITHM.md section 3). The simulator executes
// these plans and the strategies predict with them, so predicted order equals actual order.
#pragma once

#include <cstdint>
#include <vector>

#include "elevcore/model.hpp"
#include "elevcore/status.hpp"

namespace elevcore {

constexpr int32_t kNoStop = -1000000;

// v0 routing of the walking skeleton (still used by the engine until card C4).
int32_t next_stop_fifo(const std::vector<int32_t>& onboard, const std::vector<Pair>& waiting);

struct Stop {
    int32_t floor = 0;
    int64_t arrive_ms = 0;
    int64_t open_ms = 0;    // PICKUP/DROPOFF time of everyone served here
    int64_t depart_ms = 0;  // doors closed, car may move
    int32_t alight = 0;
    int32_t board = 0;
    int32_t load_after = 0;  // persons on board when leaving this stop
    int32_t dir_after = 0;   // departure direction (0 = idle afterwards)
};

// Passengers are indexed onboard first (snapshot order), then waiting (snapshot order), then
// the optional extra passenger. Times are -1 where not applicable (onboard pickups).
struct Plan {
    std::vector<Stop> stops;
    std::vector<int64_t> pickup_ms;
    std::vector<int64_t> drop_ms;
    std::vector<int32_t> pickup_stop;
    std::vector<int32_t> drop_stop;
};

// Plan every remaining stop of one car from its snapshot at `now_ms`; `extra` (may be null) adds
// a hypothetical waiting passenger, as the allocator does when it prices a candidate car.
Status plan(const CarStatic& car, const CarSnapshot& snap, int64_t now_ms, const Pair* extra,
            Plan& out);

// Whether a car that left floor a at t0 toward target can still stop at floor f (ADR-0004).
bool can_stop(const CarStatic& car, int32_t a, int64_t t0, int32_t target, int32_t f,
              int64_t now_ms);

}  // namespace elevcore
