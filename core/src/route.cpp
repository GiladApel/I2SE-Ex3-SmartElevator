#include "elevcore/route.hpp"

namespace elevcore {

int32_t next_stop_fifo(const std::vector<int32_t>& onboard, const std::vector<Pair>& waiting) {
    if (!onboard.empty()) {
        return onboard.front();
    }
    if (!waiting.empty()) {
        return waiting.front()[0];
    }
    return kNoStop;
}

}  // namespace elevcore
