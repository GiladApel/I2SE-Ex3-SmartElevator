// Car choice, identical on the PC and the board (ADR-0005, ALGORITHM.md section 4).
#pragma once

#include <cstdint>
#include <optional>
#include <string>
#include <vector>

#include "elevcore/model.hpp"
#include "elevcore/status.hpp"

namespace elevcore {

constexpr int32_t kReasonNone = 0;
constexpr int32_t kReasonDoesNotServe = 1;
constexpr int32_t kReasonOutOfService = 2;
constexpr int32_t kReasonCapacity = 3;

const char* reason_text(int32_t reason);

// One row of the decision trace (DESIGN.md section 8). Times are absolute ms; -1 = not computed.
struct Candidate {
    bool eligible = false;
    int32_t reason = kReasonNone;
    int64_t pickup_eta_ms = -1;
    int64_t dropoff_eta_ms = -1;
    int64_t own_ms = -1;
    int64_t delay_ms = -1;
    int64_t cost_ms = -1;
};

struct Decision {
    int32_t car_idx = -1;
    std::vector<std::optional<int64_t>> costs;  // per car; nullopt where no cost was computed
    std::vector<Candidate> candidates;
    bool capacity_relaxed = false;
};

bool eligible(const CarStatic& car, const CarSnapshot& snap, int32_t src, int32_t dst);

// Strategies: marginal_cost, selfish, no_capacity_filter, look_eta, nearest_car.
Status allocate(const std::string& name, const std::vector<CarStatic>& cars,
                const std::vector<CarSnapshot>& snaps, int32_t src, int32_t dst, int64_t now_ms,
                Decision& out);

}  // namespace elevcore
