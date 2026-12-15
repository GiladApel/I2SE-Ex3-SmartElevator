#include "elevcore/model.hpp"

#include <algorithm>

namespace elevcore {

bool CarStatic::serves(int32_t floor) const {
    return std::binary_search(floors.begin(), floors.end(), floor);
}

bool CarStatic::serves_both(int32_t src, int32_t dst) const {
    return serves(src) && serves(dst);
}

std::optional<int64_t> CarStatic::travel(int32_t distance) const {
    if (distance < 0 || static_cast<size_t>(distance) >= travel_ms.size()) {
        return std::nullopt;
    }
    return travel_ms[static_cast<size_t>(distance)];
}

}  // namespace elevcore
