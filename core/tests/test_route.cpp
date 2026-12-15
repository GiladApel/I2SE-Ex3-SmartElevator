#include <doctest/doctest.h>

#include <vector>

#include "elevcore/route.hpp"
#include "fixtures.hpp"

using namespace elevcore;
using fixtures::hand_car;

namespace {

// v = a = 1 floor/s, doors 1 s, boarding 1 s; floors 0..n: travel(d) = d + 1 s for d >= 1.
CarStatic tall_car(int32_t top) {
    CarStatic c = hand_car(0, "T");
    c.floors.clear();
    c.travel_ms = {0};
    c.brake_ms = {0};
    for (int32_t f = 0; f <= top; ++f) {
        c.floors.push_back(f);
    }
    for (int32_t d = 1; d <= top; ++d) {
        c.travel_ms.push_back(1000 * (d + 1));
        c.brake_ms.push_back(1000 * d);
    }
    return c;
}

CarSnapshot snap(int32_t mode, int32_t floor, int32_t dir, int64_t t_ms, int32_t target,
                 int64_t aux_ms, std::vector<Pair> waiting, std::vector<int32_t> onboard) {
    CarSnapshot s;
    s.mode = mode;
    s.floor = floor;
    s.dir = dir;
    s.t_ms = t_ms;
    s.target = target;
    s.aux_ms = aux_ms;
    s.waiting = std::move(waiting);
    s.onboard = std::move(onboard);
    return s;
}

std::vector<int32_t> floors_of(const Plan& p) {
    std::vector<int32_t> out;
    for (const Stop& s : p.stops) {
        out.push_back(s.floor);
    }
    return out;
}

Plan must_plan(const CarStatic& car, const CarSnapshot& s, int64_t now, const Pair* extra) {
    Plan p;
    REQUIRE(plan(car, s, now, extra, p) == Status::kOk);
    return p;
}

}  // namespace

TEST_CASE("ALGORITHM 6, R1: idle car A at its own floor (contract-style door timing)") {
    const Pair r1{0, 3};
    const Plan p = must_plan(hand_car(0, "A"), snap(kModeIdle, 0, 0, 0, 0, 0, {}, {}), 0, &r1);
    CHECK(floors_of(p) == std::vector<int32_t>{0, 3});
    CHECK(p.pickup_ms[0] == 1000);
    CHECK(p.stops[0].depart_ms == 3000);
    CHECK(p.drop_ms[0] == 8000);
}

TEST_CASE("ALGORITHM 6, R2 in A: moving car retargets to floor 1 before its brake point") {
    // A left floor 0 at t = 3 s for floor 3 with R1 on board; R2 (1 -> 2) calls at t = 3 s.
    const Pair r2{1, 2};
    const CarSnapshot a = snap(kModeMoving, 0, kDirUp, 3000, 3, 0, {}, {3});
    const Plan p = must_plan(hand_car(0, "A"), a, 3000, &r2);
    CHECK(floors_of(p) == std::vector<int32_t>{1, 2, 3});
    CHECK(p.pickup_ms[1] == 6000);
    CHECK(p.drop_ms[1] == 11000);  // R2: own time 8 s
    CHECK(p.drop_ms[0] == 16000);  // R1: 8 s later than without R2
    const Plan base = must_plan(hand_car(0, "A"), a, 3000, nullptr);
    CHECK(base.drop_ms[0] == 8000);
}

TEST_CASE("ALGORITHM 6, R2 in B: idle car turns around below for an up passenger") {
    const Pair r2{1, 2};
    const Plan p = must_plan(hand_car(1, "B"), snap(kModeIdle, 3, 0, 0, 3, 0, {}, {}), 3000, &r2);
    CHECK(floors_of(p) == std::vector<int32_t>{1, 2});
    CHECK(p.pickup_ms[0] == 7000);
    CHECK(p.drop_ms[0] == 12000);  // own time 9 s
    CHECK(p.stops[0].dir_after == kDirUp);
}

TEST_CASE("past the brake point a nearer floor waits for the next sweep (phase C)") {
    // Left 0 at t = 0 for 3; brake for 1 floor starts at 1 s. At 1.5 s floor 1 is unreachable.
    const Pair x{1, 2};
    const Plan p =
        must_plan(hand_car(0, "A"), snap(kModeMoving, 0, kDirUp, 0, 3, 0, {}, {3}), 1500, &x);
    CHECK(floors_of(p) == std::vector<int32_t>{3, 1, 2});
    CHECK(p.drop_ms[0] == 5000);  // arrive 4 s, doors open 5 s
    CHECK(p.stops[1].dir_after == kDirUp);
}

TEST_CASE("committed target is a forced stop even if nobody is served there") {
    // Moving up to 3 for a down passenger at 3; past its brake point a new down passenger
    // appears higher up at 5: the car must still stop at 3 before going on.
    const CarStatic car = tall_car(6);
    const Pair x{5, 4};
    const Plan p = must_plan(car, snap(kModeMoving, 0, kDirUp, 0, 3, 0, {{3, 0}}, {}), 3500, &x);
    CHECK(floors_of(p) == std::vector<int32_t>{3, 5, 4, 3, 0});
    CHECK(p.stops[0].board == 0);
    CHECK(p.stops[0].alight == 0);
}

TEST_CASE("before the brake point the trip extends past the old target") {
    const CarStatic car = tall_car(6);
    const Pair x{5, 4};
    const Plan p = must_plan(car, snap(kModeMoving, 0, kDirUp, 0, 3, 0, {{3, 0}}, {}), 500, &x);
    CHECK(floors_of(p) == std::vector<int32_t>{5, 4, 3, 0});
    CHECK(p.stops[0].arrive_ms == 6000);  // t0 + travel(5): same profile, no stop at 3
}

TEST_CASE("turnaround: down passengers below the far end are collected on the way back") {
    const CarStatic car = tall_car(6);
    // Idle at 0; waiting: 2 -> 0 (down), 5 -> 1 (down), 1 -> 4 (up).
    const Plan p =
        must_plan(car, snap(kModeIdle, 0, 0, 0, 0, 0, {{2, 0}, {5, 1}, {1, 4}}, {}), 0, nullptr);
    // Direction toward the first passenger (up); up-pickup at 1, drop at 4, far end 5,
    // then down: 2, then the drops at 1 and 0.
    CHECK(floors_of(p) == std::vector<int32_t>{1, 4, 5, 2, 1, 0});
    for (size_t i = 0; i < 3; ++i) {
        CHECK(p.pickup_stop[i] < p.drop_stop[i]);
    }
}

TEST_CASE("doors open: a matching passenger boards now and extends the dwell") {
    const CarStatic car = hand_car(0, "A");
    // At floor 2, doors opened at 10 s, estimated dwell end 11 s, going up with a rider to 3.
    const Pair x{2, 3};
    const Plan p = must_plan(car, snap(kModeOpen, 2, kDirUp, 11000, 2, 10000, {}, {3}), 10500, &x);
    CHECK(floors_of(p) == std::vector<int32_t>{2, 3});
    CHECK(p.pickup_ms[1] == 10500);
    CHECK(p.stops[0].depart_ms == 13000);
    CHECK(p.drop_ms[1] == 16000);
}

TEST_CASE("doors closing: a passenger on this floor gets a reopen with zero travel") {
    const Pair x{1, 3};
    const Plan p =
        must_plan(hand_car(0, "A"), snap(kModeClosing, 1, kDirUp, 4000, 1, 0, {}, {}), 3500, &x);
    CHECK(floors_of(p) == std::vector<int32_t>{1, 3});
    CHECK(p.stops[0].open_ms == 5000);
}

TEST_CASE("stops on the same floor merge; loads are tracked") {
    const Plan p = must_plan(
        hand_car(0, "A"), snap(kModeIdle, 0, 0, 0, 0, 0, {{0, 2}, {0, 3}, {2, 3}}, {}), 0, nullptr);
    CHECK(floors_of(p) == std::vector<int32_t>{0, 2, 3});
    CHECK(p.stops[0].board == 2);
    CHECK(p.stops[0].load_after == 2);
    CHECK(p.stops[1].alight == 1);
    CHECK(p.stops[1].board == 1);
    CHECK(p.stops[1].load_after == 2);
    CHECK(p.stops[2].load_after == 0);
}

TEST_CASE("bad input is reported, not looped on") {
    Plan p;
    const Pair self{1, 1};
    CHECK(plan(hand_car(0, "A"), snap(kModeIdle, 0, 0, 0, 0, 0, {}, {}), 0, &self, p) ==
          Status::kBadInput);
    const Pair unserved{1, 9};
    CHECK(plan(hand_car(0, "A"), snap(kModeIdle, 0, 0, 0, 0, 0, {}, {}), 0, &unserved, p) ==
          Status::kBadInput);
    CHECK(plan(hand_car(0, "A"), snap(kModeIdle, 0, 0, 0, 0, 0, {}, {}), 0, nullptr, p) ==
          Status::kOk);
    CHECK(p.stops.empty());
}

TEST_CASE("can_stop follows the brake table") {
    const CarStatic car = hand_car(0, "A");
    CHECK(can_stop(car, 0, 0, 3, 1, 1000));
    CHECK_FALSE(can_stop(car, 0, 0, 3, 1, 1001));
    CHECK(can_stop(car, 0, 0, 3, 3, 3000));
    CHECK_FALSE(can_stop(car, 0, 0, 3, 3, 3001));
    CHECK_FALSE(can_stop(car, 0, 0, 3, 0, 0));
}

TEST_CASE("a full car does not reopen on its own floor for waiting passengers") {
    CarStatic car = hand_car(0, "A");
    car.capacity = 1;
    // Doors just closed at floor 0 with one rider to 3; a passenger waits at 0 going up.
    const Plan p =
        must_plan(car, snap(kModeIdle, 0, kDirUp, 0, 0, 0, {{0, 3}}, {3}), 3000, nullptr);
    CHECK(floors_of(p) == std::vector<int32_t>{3, 0, 3});
}
