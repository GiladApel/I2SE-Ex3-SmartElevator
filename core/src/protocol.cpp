#include "elevcore/protocol.hpp"

#include <algorithm>
#include <string>

#include "elevcore/strategies.hpp"

#ifndef ELEVCORE_CORE_HASH
#define ELEVCORE_CORE_HASH "0000000000000000000000000000000000000000000000000000000000000000"
#endif

namespace elevcore {

namespace {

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

JsonObject start(JsonDocument& reply, const char* type, int64_t seq) {
    reply.clear();
    JsonObject r = reply.to<JsonObject>();
    r["v"] = kProto;
    r["type"] = type;
    r["seq"] = seq;
    return r;
}

void error(JsonDocument& reply, int64_t seq, const char* code, const std::string& detail) {
    JsonObject r = start(reply, "error", seq);
    r["code"] = code;
    r["detail"] = detail;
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

void on_configure(Session& session, JsonVariantConst msg, int64_t seq, JsonDocument& reply) {
    JsonVariantConst raw = msg["cars"];
    if (!msg["config_id"].is<const char*>() || !raw.is<JsonArrayConst>() || raw.size() == 0) {
        error(reply, seq, "bad_message", "configure needs config_id and a non-empty cars list");
        return;
    }
    std::vector<CarStatic> cars;
    int32_t idx = 0;
    for (JsonVariantConst c : raw.as<JsonArrayConst>()) {
        CarStatic car;
        if (!decode_car(c, idx, car)) {
            error(reply, seq, "bad_message", "car " + std::to_string(idx) + " is malformed");
            return;
        }
        cars.push_back(car);
        ++idx;
    }
    session.cars = cars;
    session.config_id = msg["config_id"].as<const char*>();
    JsonObject r = start(reply, "configure_ok", seq);
    r["config_id"] = session.config_id;
}

void on_allocate(Session& session, JsonVariantConst msg, int64_t seq, JsonDocument& reply,
                 int64_t compute_us) {
    if (!msg["config_id"].is<const char*>() || session.cars.empty() ||
        session.config_id != msg["config_id"].as<const char*>()) {
        error(reply, seq, "unknown_config", "configure first");
        return;
    }
    JsonVariantConst req = msg["request"];
    JsonVariantConst raw = msg["cars"];
    int32_t src = 0;
    int32_t dst = 0;
    int64_t now_ms = 0;
    if (!req.is<JsonObjectConst>() || !req["request_id"].is<const char*>() ||
        !get_i32(req["src"], src) || !get_i32(req["dst"], dst) || !get_i64(msg["now_ms"], now_ms) ||
        !msg["strategy"].is<const char*>() || !raw.is<JsonArrayConst>()) {
        error(reply, seq, "bad_message", "allocate needs request, now_ms, strategy and cars");
        return;
    }
    if (raw.size() != session.cars.size()) {
        error(reply, seq, "bad_message", "snapshot count differs from configured cars");
        return;
    }
    std::vector<CarSnapshot> snaps(session.cars.size());
    size_t i = 0;
    for (JsonVariantConst a : raw.as<JsonArrayConst>()) {
        if (!decode_snapshot(a, snaps[i])) {
            error(reply, seq, "bad_message", "snapshot " + std::to_string(i) + " is malformed");
            return;
        }
        ++i;
    }
    Decision d;
    const Status st =
        allocate(msg["strategy"].as<const char*>(), session.cars, snaps, src, dst, now_ms, d);
    if (st != Status::kOk) {
        error(reply, seq, "bad_message", status_text(st));
        return;
    }
    JsonObject r = start(reply, "allocation", seq);
    JsonObject response = r["response"].to<JsonObject>();
    response["request_id"] = req["request_id"].as<const char*>();
    response["elevator_id"] = session.cars[static_cast<size_t>(d.car_idx)].eid;
    JsonArray costs = r["costs_ms"].to<JsonArray>();
    for (const std::optional<int64_t>& c : d.costs) {
        if (c) {
            costs.add(*c);
        } else {
            costs.add<JsonVariant>();
        }
    }
    r["compute_us"] = compute_us;
}

void dispatch(Session& session, JsonVariantConst msg, JsonDocument& reply, int64_t compute_us) {
    if (!msg.is<JsonObjectConst>()) {
        error(reply, 0, "bad_message", "message must be a JSON object");
        return;
    }
    int64_t seq = 0;
    if (!get_i64(msg["seq"], seq)) {
        seq = 0;
    }
    int32_t v = 0;
    if (!get_i32(msg["v"], v) || v != kProto) {
        error(reply, seq, "bad_message", "unsupported protocol version");
        return;
    }
    const char* type = msg["type"].is<const char*>() ? msg["type"].as<const char*>() : "";
    const std::string kind(type);
    if (kind == "hello") {
        JsonObject r = start(reply, "hello_ok", seq);
        r["proto"] = kProto;
        r["core_hash"] = session.core_hash;
    } else if (kind == "configure") {
        on_configure(session, msg, seq, reply);
    } else if (kind == "allocate") {
        on_allocate(session, msg, seq, reply, compute_us);
    } else {
        error(reply, seq, "bad_message", "unknown message type");
    }
}

}  // namespace

const char* core_hash() {
    return ELEVCORE_CORE_HASH;
}

void handle(Session& session, JsonVariantConst msg, JsonDocument& reply) {
    dispatch(session, msg, reply, 0);
}

void handle_text(Session& session, const char* data, size_t len, std::string& out,
                 int64_t compute_us) {
    JsonDocument reply;
    if (len > kMaxLine) {
        error(reply, 0, "too_large", "message exceeds 32 KiB");
    } else {
        JsonDocument msg;
        const DeserializationError err = deserializeJson(msg, data, len);
        if (err) {
            error(reply, 0, "bad_message", std::string("invalid JSON: ") + err.c_str());
        } else {
            dispatch(session, msg.as<JsonVariantConst>(), reply, compute_us);
        }
    }
    out.clear();
    serializeJson(reply, out);
}

}  // namespace elevcore
