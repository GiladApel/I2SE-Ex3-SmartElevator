// Car model shared by the PC and the ESP32 (ADR-0003). Integer-only: times are ms.
#pragma once

#include <array>
#include <cstdint>
#include <optional>
#include <string>
#include <vector>

namespace elevcore {

constexpr int32_t kModeIdle = 0;
constexpr int32_t kModeMoving = 1;
constexpr int32_t kModeOpen = 2;
constexpr int32_t kModeClosing = 3;
constexpr int32_t kModeOut = 4;

constexpr int32_t kDirDown = -1;
constexpr int32_t kDirNone = 0;
constexpr int32_t kDirUp = 1;

// Static description of one car, as sent in `configure` (DESIGN.md section 3).
struct CarStatic {
    int32_t idx = 0;
    std::string eid;
    std::vector<int32_t> floors;  // sorted
    int32_t capacity = 0;
    int64_t door_open_ms = 0;
    int64_t door_close_ms = 0;
    int64_t board_mean_ms = 0;
    std::vector<int64_t> travel_ms;  // indexed by floor distance
    std::vector<int64_t> brake_ms;

    bool serves(int32_t floor) const;
    bool serves_both(int32_t src, int32_t dst) const;
    // Travel time over `distance` floors, or nullopt if outside the table.
    std::optional<int64_t> travel(int32_t distance) const;
};

using Pair = std::array<int32_t, 2>;  // [src, dst]

// Dynamic state of one car as seen by an allocator. Wire form:
// [mode, floor, dir, t_ms, target, aux_ms, waiting[[src, dst]...], onboard[dst...]]
struct CarSnapshot {
    int32_t mode = kModeIdle;
    int32_t floor = 0;
    int32_t dir = kDirNone;
    int64_t t_ms = 0;
    int32_t target = 0;
    int64_t aux_ms = 0;
    std::vector<Pair> waiting;
    std::vector<int32_t> onboard;
};

}  // namespace elevcore
