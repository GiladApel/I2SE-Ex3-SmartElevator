#include "elevcore_c.h"

#include <cstring>
#include <string>
#include <vector>

#include "elevcore/codec.hpp"
#include "elevcore/protocol.hpp"
#include "elevcore/route.hpp"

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

void* elevcore_car_new(const char* car_json, int32_t len) {
    JsonDocument doc;
    if (deserializeJson(doc, car_json, static_cast<size_t>(len < 0 ? 0 : len))) {
        return nullptr;
    }
    auto* car = new elevcore::CarStatic();
    if (!elevcore::decode_car(doc.as<JsonVariantConst>(), 0, *car)) {
        delete car;
        return nullptr;
    }
    return car;
}

void elevcore_car_free(void* car) {
    delete static_cast<elevcore::CarStatic*>(car);
}

int32_t elevcore_car_plan(void* car, const int64_t* head, const int32_t* waiting, int32_t n_waiting,
                          const int32_t* onboard, int32_t n_onboard, int64_t now_ms,
                          const int32_t* extra, int64_t* stops, int32_t cap_stops, int64_t* pax,
                          int32_t cap_pax) {
    if (car == nullptr || head == nullptr || n_waiting < 0 || n_onboard < 0) {
        return -1;
    }
    elevcore::CarSnapshot snap;
    snap.mode = static_cast<int32_t>(head[0]);
    snap.floor = static_cast<int32_t>(head[1]);
    snap.dir = static_cast<int32_t>(head[2]);
    snap.t_ms = head[3];
    snap.target = static_cast<int32_t>(head[4]);
    snap.aux_ms = head[5];
    for (int32_t i = 0; i < n_waiting; ++i) {
        snap.waiting.push_back({waiting[2 * i], waiting[2 * i + 1]});
    }
    snap.onboard.assign(onboard, onboard + n_onboard);
    elevcore::Pair x{};
    if (extra != nullptr) {
        x = {extra[0], extra[1]};
    }
    elevcore::Plan plan;
    if (elevcore::plan(*static_cast<elevcore::CarStatic*>(car), snap, now_ms,
                       extra != nullptr ? &x : nullptr, plan) != elevcore::Status::kOk) {
        return -1;
    }
    const auto n_stops = static_cast<int32_t>(plan.stops.size());
    const auto n_pax = static_cast<int32_t>(plan.pickup_ms.size());
    if (n_stops > cap_stops || n_pax > cap_pax) {
        return -2;
    }
    for (int32_t k = 0; k < n_stops; ++k) {
        const elevcore::Stop& s = plan.stops[static_cast<size_t>(k)];
        int64_t* o = stops + 8 * k;
        o[0] = s.floor;
        o[1] = s.arrive_ms;
        o[2] = s.open_ms;
        o[3] = s.depart_ms;
        o[4] = s.alight;
        o[5] = s.board;
        o[6] = s.load_after;
        o[7] = s.dir_after;
    }
    for (int32_t i = 0; i < n_pax; ++i) {
        const auto u = static_cast<size_t>(i);
        int64_t* o = pax + 4 * i;
        o[0] = plan.pickup_ms[u];
        o[1] = plan.drop_ms[u];
        o[2] = plan.pickup_stop[u];
        o[3] = plan.drop_stop[u];
    }
    return n_stops;
}

}  // extern "C"
