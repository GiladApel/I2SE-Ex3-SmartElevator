// JSON <-> model codec shared by the protocol handler and the PC-only C ABI (DESIGN.md section 3).
#pragma once

#include <ArduinoJson.h>

#include <cstdint>

#include "elevcore/model.hpp"

namespace elevcore {

bool get_i32(JsonVariantConst v, int32_t& out);
bool get_i64(JsonVariantConst v, int64_t& out);

// {"id", "floors", "capacity", "door_open_ms", "door_close_ms", "board_mean_ms", "travel_ms",
//  "brake_ms"}; floors are sorted on decode.
bool decode_car(JsonVariantConst c, int32_t idx, CarStatic& car);

// [mode, floor, dir, t_ms, target, aux_ms, [[src, dst]...], [dst...]]
bool decode_snapshot(JsonVariantConst a, CarSnapshot& s);

}  // namespace elevcore
