#include "elevcore/strategies.hpp"

#include "elevcore/route.hpp"

namespace elevcore {

namespace {

int32_t abs32(int32_t x) {
    return x < 0 ? -x : x;
}

struct Rule {
    bool route_based = true;  // price with route::plan
    bool count_others = true;
    bool capacity_filter = true;
    bool pickup_only = false;  // look_eta: cost = predicted pickup time
};

// Price one car with the route plan: the new passenger's times and the delay to everyone else.
Status price(const CarStatic& car, const CarSnapshot& snap, int32_t src, int32_t dst,
             int64_t now_ms, const Rule& rule, Candidate& c, bool& over_capacity) {
    Plan base;
    Plan with;
    const Pair extra{src, dst};
    if (plan(car, snap, now_ms, nullptr, base) != Status::kOk ||
        plan(car, snap, now_ms, &extra, with) != Status::kOk) {
        return Status::kBadInput;
    }
    const size_t me = with.pickup_ms.size() - 1;
    c.pickup_eta_ms = with.pickup_ms[me];
    c.dropoff_eta_ms = with.drop_ms[me];
    c.own_ms = c.dropoff_eta_ms - now_ms;
    c.delay_ms = 0;
    for (size_t i = 0; i < me; ++i) {
        c.delay_ms += with.drop_ms[i] - base.drop_ms[i];
    }
    if (rule.pickup_only) {
        c.cost_ms = c.pickup_eta_ms - now_ms;
    } else {
        c.cost_ms = c.own_ms + (rule.count_others ? c.delay_ms : 0);
    }
    over_capacity = false;
    const int32_t from = with.pickup_stop[me];
    const int32_t to = with.drop_stop[me];
    for (int32_t k = from; k >= 0 && k < to; ++k) {
        over_capacity =
            over_capacity || with.stops[static_cast<size_t>(k)].load_after > car.capacity;
    }
    return Status::kOk;
}

// Lexicographic (cost, pickup ETA, config order).
bool better(const Candidate& a, int32_t ia, const Candidate& b, int32_t ib) {
    if (a.cost_ms != b.cost_ms) {
        return a.cost_ms < b.cost_ms;
    }
    if (a.pickup_eta_ms != b.pickup_eta_ms) {
        return a.pickup_eta_ms < b.pickup_eta_ms;
    }
    return ia < ib;
}

Status choose(const std::vector<CarStatic>& cars, const std::vector<CarSnapshot>& snaps,
              int32_t src, int32_t dst, int64_t now_ms, const Rule& rule, Decision& out) {
    out = Decision();
    out.costs.assign(cars.size(), std::nullopt);
    out.candidates.assign(cars.size(), Candidate());
    int32_t best = -1;
    int32_t best_relaxed = -1;
    int32_t best_out = -1;
    for (size_t u = 0; u < cars.size(); ++u) {
        const auto i = static_cast<int32_t>(u);
        Candidate& c = out.candidates[u];
        if (!cars[u].serves_both(src, dst)) {
            c.reason = kReasonDoesNotServe;
            continue;
        }
        if (snaps[u].mode == kModeOut) {
            c.reason = kReasonOutOfService;
            if (best_out < 0 || snaps[u].t_ms < snaps[static_cast<size_t>(best_out)].t_ms) {
                best_out = i;  // ADR-0010: the car whose outage ends first
            }
            continue;
        }
        bool over = false;
        if (rule.route_based) {
            if (price(cars[u], snaps[u], src, dst, now_ms, rule, c, over) != Status::kOk) {
                return Status::kBadInput;
            }
        } else {
            const std::optional<int64_t> t = cars[u].travel(abs32(snaps[u].floor - src));
            if (!t) {
                return Status::kBadInput;
            }
            c.cost_ms = *t;
        }
        out.costs[u] = c.cost_ms;
        if (rule.capacity_filter && over) {
            c.reason = kReasonCapacity;
            if (best_relaxed < 0 ||
                better(c, i, out.candidates[static_cast<size_t>(best_relaxed)], best_relaxed)) {
                best_relaxed = i;
            }
            continue;
        }
        c.eligible = true;
        if (best < 0 || better(c, i, out.candidates[static_cast<size_t>(best)], best)) {
            best = i;
        }
    }
    // A predicted overflow costs about one wasted stop, so avoiding it is worth no more
    // (ALGORITHM 5); unbounded, the filter sent callers to far cars under overload.
    if (best >= 0 && best_relaxed >= 0) {
        const CarStatic& over = cars[static_cast<size_t>(best_relaxed)];
        const int64_t stop_ms = over.door_open_ms + over.door_close_ms + over.board_mean_ms;
        if (out.candidates[static_cast<size_t>(best)].cost_ms >
            out.candidates[static_cast<size_t>(best_relaxed)].cost_ms + stop_ms) {
            best = -1;
        }
    }
    if (best < 0 && best_relaxed >= 0) {
        best = best_relaxed;
        out.capacity_relaxed = true;
    }
    if (best < 0) {
        best = best_out;
    }
    out.car_idx = best;
    return best < 0 ? Status::kNoEligibleCar : Status::kOk;
}

}  // namespace

const char* reason_text(int32_t reason) {
    switch (reason) {
        case kReasonDoesNotServe:
            return "does_not_serve";
        case kReasonOutOfService:
            return "out_of_service";
        case kReasonCapacity:
            return "capacity";
        default:
            return "";
    }
}

bool eligible(const CarStatic& car, const CarSnapshot& snap, int32_t src, int32_t dst) {
    return car.serves_both(src, dst) && snap.mode != kModeOut;
}

Status allocate(const std::string& name, const std::vector<CarStatic>& cars,
                const std::vector<CarSnapshot>& snaps, int32_t src, int32_t dst, int64_t now_ms,
                Decision& out) {
    if (cars.size() != snaps.size()) {
        return Status::kBadInput;
    }
    Rule rule;
    if (name == "selfish") {
        rule.count_others = false;
    } else if (name == "no_capacity_filter") {
        rule.capacity_filter = false;
    } else if (name == "look_eta") {
        rule.pickup_only = true;
        rule.capacity_filter = false;
    } else if (name == "nearest_car") {
        rule.route_based = false;
        rule.capacity_filter = false;
    } else if (name != "marginal_cost") {
        return Status::kUnknownStrategy;
    }
    return choose(cars, snaps, src, dst, now_ms, rule, out);
}

}  // namespace elevcore
