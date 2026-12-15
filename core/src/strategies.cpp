#include "elevcore/strategies.hpp"

namespace elevcore {

namespace {

// Smallest bare travel time from the car's floor to src; ties go to config order.
Status nearest_car(const std::vector<CarStatic>& cars, const std::vector<CarSnapshot>& snaps,
                   int32_t src, int32_t dst, Decision& out) {
    out.car_idx = -1;
    out.costs.assign(cars.size(), std::nullopt);
    int64_t best_cost = 0;
    for (size_t i = 0; i < cars.size(); ++i) {
        if (!eligible(cars[i], snaps[i], src, dst)) {
            continue;
        }
        const int32_t distance = snaps[i].floor > src ? snaps[i].floor - src : src - snaps[i].floor;
        const std::optional<int64_t> cost = cars[i].travel(distance);
        if (!cost) {
            return Status::kBadInput;
        }
        out.costs[i] = *cost;
        if (out.car_idx < 0 || *cost < best_cost) {
            out.car_idx = static_cast<int32_t>(i);
            best_cost = *cost;
        }
    }
    return out.car_idx < 0 ? Status::kNoEligibleCar : Status::kOk;
}

}  // namespace

const char* status_text(Status s) {
    switch (s) {
        case Status::kOk:
            return "ok";
        case Status::kUnknownStrategy:
            return "unknown strategy";
        case Status::kNoEligibleCar:
            return "no eligible car";
        case Status::kBadInput:
            return "snapshot outside the car's tables";
    }
    return "?";
}

bool eligible(const CarStatic& car, const CarSnapshot& snap, int32_t src, int32_t dst) {
    return car.serves_both(src, dst) && snap.mode != kModeOut;
}

Status allocate(const std::string& name, const std::vector<CarStatic>& cars,
                const std::vector<CarSnapshot>& snaps, int32_t src, int32_t dst, int64_t now_ms,
                Decision& out) {
    (void)now_ms;  // used by the time-based strategies of card C5
    if (cars.size() != snaps.size()) {
        return Status::kBadInput;
    }
    if (name == "nearest_car") {
        return nearest_car(cars, snaps, src, dst, out);
    }
    return Status::kUnknownStrategy;
}

}  // namespace elevcore
