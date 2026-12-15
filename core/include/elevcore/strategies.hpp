// Car choice, identical on the PC and the board (ADR-0005).
// C2 ships `nearest_car`; card C5 adds marginal_cost, selfish, no_capacity_filter, look_eta.
#pragma once

#include <cstdint>
#include <optional>
#include <string>
#include <vector>

#include "elevcore/model.hpp"

namespace elevcore {

enum class Status { kOk, kUnknownStrategy, kNoEligibleCar, kBadInput };

const char* status_text(Status s);

struct Decision {
    int32_t car_idx = -1;
    std::vector<std::optional<int64_t>> costs;  // nullopt = not eligible
};

bool eligible(const CarStatic& car, const CarSnapshot& snap, int32_t src, int32_t dst);

Status allocate(const std::string& name, const std::vector<CarStatic>& cars,
                const std::vector<CarSnapshot>& snaps, int32_t src, int32_t dst, int64_t now_ms,
                Decision& out);

}  // namespace elevcore
