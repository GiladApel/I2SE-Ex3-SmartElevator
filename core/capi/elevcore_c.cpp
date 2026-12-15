#include "elevcore_c.h"

#include <cstring>
#include <string>
#include <vector>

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

}  // extern "C"
