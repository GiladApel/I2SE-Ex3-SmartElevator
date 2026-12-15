#include "elevcore/codec.hpp"

#include <algorithm>
#include <vector>

namespace elevcore {

namespace {

template <typename T>
bool get_int_list(JsonVariantConst v, std::vector<T>& out) {
    if (!v.is<JsonArrayConst>()) {
        return false;
    }
    out.clear();
    for (JsonVariantConst x : v.as<JsonArrayConst>()) {
        if (!x.is<T>()) {
            return false;
        }
        out.push_back(x.as<T>());
    }
    return true;
}

}  // namespace

bool get_i32(JsonVariantConst v, int32_t& out) {
    if (!v.is<int32_t>()) {
        return false;
    }
    out = v.as<int32_t>();
    return true;
}

bool get_i64(JsonVariantConst v, int64_t& out) {
    if (!v.is<int64_t>()) {
        return false;
    }
    out = v.as<int64_t>();
    return true;
}

bool decode_car(JsonVariantConst c, int32_t idx, CarStatic& car) {
    if (!c.is<JsonObjectConst>() || !c["id"].is<const char*>()) {
        return false;
    }
    car.idx = idx;
    car.eid = c["id"].as<const char*>();
    if (!get_int_list(c["floors"], car.floors) || car.floors.empty() ||
        !get_i32(c["capacity"], car.capacity) || !get_i64(c["door_open_ms"], car.door_open_ms) ||
        !get_i64(c["door_close_ms"], car.door_close_ms) ||
        !get_i64(c["board_mean_ms"], car.board_mean_ms) ||
        !get_int_list(c["travel_ms"], car.travel_ms) ||
        !get_int_list(c["brake_ms"], car.brake_ms)) {
        return false;
    }
    std::stable_sort(car.floors.begin(), car.floors.end());
    return true;
}

bool decode_snapshot(JsonVariantConst a, CarSnapshot& s) {
    if (!a.is<JsonArrayConst>() || a.size() != 8) {
        return false;
    }
    if (!get_i32(a[0], s.mode) || !get_i32(a[1], s.floor) || !get_i32(a[2], s.dir) ||
        !get_i64(a[3], s.t_ms) || !get_i32(a[4], s.target) || !get_i64(a[5], s.aux_ms) ||
        !get_int_list(a[7], s.onboard) || !a[6].is<JsonArrayConst>()) {
        return false;
    }
    s.waiting.clear();
    for (JsonVariantConst p : a[6].as<JsonArrayConst>()) {
        Pair pair{};
        if (!p.is<JsonArrayConst>() || p.size() != 2 || !get_i32(p[0], pair[0]) ||
            !get_i32(p[1], pair[1])) {
            return false;
        }
        s.waiting.push_back(pair);
    }
    return true;
}

}  // namespace elevcore
