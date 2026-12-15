#include "elevcore_c.h"

#include <cstring>
#include <string>
#include <vector>

#include "elevcore/codec.hpp"
#include "elevcore/protocol.hpp"
#include "elevcore/route.hpp"

static_assert(ELEVCORE_NO_STOP == elevcore::kNoStop, "C ABI sentinel must match the core");

extern "C" {

int32_t elevcore_abi_version(void) {
    return ELEVCORE_ABI_VERSION;
}

const char* elevcore_core_hash(void) {
    return elevcore::core_hash();
}

void* elevcore_session_new(void) {
    auto* s = new elevcore::Session();
    s->core_hash = elevcore::core_hash();
    return s;
}

void elevcore_session_free(void* session) {
    delete static_cast<elevcore::Session*>(session);
}

int32_t elevcore_handle(void* session, const char* msg, int32_t msg_len, char* reply, int32_t cap) {
    std::string out;
    elevcore::handle_text(*static_cast<elevcore::Session*>(session), msg,
                          static_cast<size_t>(msg_len < 0 ? 0 : msg_len), out);
    const auto n = static_cast<int32_t>(out.size());
    if (n > cap) {
        return -n;
    }
    std::memcpy(reply, out.data(), out.size());
    return n;
}

int32_t elevcore_next_stop_fifo(const int32_t* onboard, int32_t n_onboard,
                                const int32_t* waiting_src, int32_t n_waiting) {
    std::vector<int32_t> on(onboard, onboard + (n_onboard > 0 ? n_onboard : 0));
    std::vector<elevcore::Pair> waiting;
    for (int32_t i = 0; i < n_waiting; ++i) {
        waiting.push_back({waiting_src[i], 0});
    }
    return elevcore::next_stop_fifo(on, waiting);
}

int32_t elevcore_plan_json(const char* msg, int32_t msg_len, char* reply, int32_t cap) {
    JsonDocument in;
    JsonDocument doc;
    JsonObject r = doc.to<JsonObject>();
    elevcore::CarStatic car;
    elevcore::CarSnapshot snap;
    int64_t now_ms = 0;
    elevcore::Pair extra{};
    const bool parsed = !deserializeJson(in, msg, static_cast<size_t>(msg_len < 0 ? 0 : msg_len));
    const bool has_extra = parsed && in["extra"].is<JsonArrayConst>();
    if (!parsed || !elevcore::decode_car(in["car"], 0, car) ||
        !elevcore::decode_snapshot(in["snap"], snap) || !elevcore::get_i64(in["now_ms"], now_ms) ||
        (has_extra && (in["extra"].size() != 2 || !elevcore::get_i32(in["extra"][0], extra[0]) ||
                       !elevcore::get_i32(in["extra"][1], extra[1])))) {
        r["status"] = "bad_message";
    } else {
        elevcore::Plan plan;
        const elevcore::Status st =
            elevcore::plan(car, snap, now_ms, has_extra ? &extra : nullptr, plan);
        r["status"] = st == elevcore::Status::kOk ? "ok" : elevcore::status_text(st);
        JsonArray stops = r["stops"].to<JsonArray>();
        for (const elevcore::Stop& s : plan.stops) {
            JsonArray a = stops.add<JsonArray>();
            a.add(s.floor);
            a.add(s.arrive_ms);
            a.add(s.open_ms);
            a.add(s.depart_ms);
            a.add(s.alight);
            a.add(s.board);
            a.add(s.load_after);
            a.add(s.dir_after);
        }
        JsonArray pickup_ms = r["pickup_ms"].to<JsonArray>();
        JsonArray drop_ms = r["drop_ms"].to<JsonArray>();
        JsonArray pickup_stop = r["pickup_stop"].to<JsonArray>();
        JsonArray drop_stop = r["drop_stop"].to<JsonArray>();
        for (size_t i = 0; i < plan.pickup_ms.size(); ++i) {
            pickup_ms.add(plan.pickup_ms[i]);
            drop_ms.add(plan.drop_ms[i]);
            pickup_stop.add(plan.pickup_stop[i]);
            drop_stop.add(plan.drop_stop[i]);
        }
    }
    std::string out;
    serializeJson(doc, out);
    const auto n = static_cast<int32_t>(out.size());
    if (n > cap) {
        return -n;
    }
    std::memcpy(reply, out.data(), out.size());
    return n;
}

}  // extern "C"
