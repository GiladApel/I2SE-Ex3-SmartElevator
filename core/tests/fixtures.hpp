#pragma once

#include <vector>

#include "elevcore/model.hpp"

namespace fixtures {

// configs/buildings/hand_4x2.json: floors 0..3, v = a = 1, doors 1 s, boarding 1 s.
inline elevcore::CarStatic hand_car(int32_t idx, const char* id) {
    elevcore::CarStatic c;
    c.idx = idx;
    c.eid = id;
    c.floors = {0, 1, 2, 3};
    c.capacity = 4;
    c.door_open_ms = 1000;
    c.door_close_ms = 1000;
    c.board_mean_ms = 1000;
    c.travel_ms = {0, 2000, 3000, 4000};
    c.brake_ms = {0, 1000, 2000, 3000};
    return c;
}

inline elevcore::CarSnapshot idle(int32_t floor, int32_t mode = elevcore::kModeIdle) {
    elevcore::CarSnapshot s;
    s.mode = mode;
    s.floor = floor;
    s.target = floor;
    return s;
}

}  // namespace fixtures
