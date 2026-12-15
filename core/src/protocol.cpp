#include "elevcore/protocol.hpp"

#include <algorithm>
#include <string>

#include "elevcore/codec.hpp"
#include "elevcore/strategies.hpp"

#ifndef ELEVCORE_CORE_HASH
#define ELEVCORE_CORE_HASH "0000000000000000000000000000000000000000000000000000000000000000"
#endif

namespace elevcore {

namespace {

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
    if (msg["explain"].is<bool>() && msg["explain"].as<bool>()) {
        // PC-side decision trace (DESIGN.md section 8); the board leaves this off.
        r["capacity_relaxed"] = d.capacity_relaxed;
        JsonArray rows = r["candidates"].to<JsonArray>();
        for (size_t k = 0; k < d.candidates.size(); ++k) {
            const Candidate& c = d.candidates[k];
            JsonObject o = rows.add<JsonObject>();
            o["elevator_id"] = session.cars[k].eid;
            o["eligible"] = c.eligible;
            if (c.reason != kReasonNone) {
                o["filtered_reason"] = reason_text(c.reason);
            }
            if (c.pickup_eta_ms >= 0) {
                o["pickup_eta_ms"] = c.pickup_eta_ms;
                o["dropoff_eta_ms"] = c.dropoff_eta_ms;
                o["own_time_ms"] = c.own_ms;
                o["delay_others_ms"] = c.delay_ms;
            }
            if (c.cost_ms >= 0) {
                o["cost_ms"] = c.cost_ms;
            }
        }
    }
    r["compute_us"] = compute_us;  // last: the NDJSON host patches it in place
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
