#include <doctest/doctest.h>

#include <string>
#include <vector>

#include "elevcore/strategies.hpp"
#include "fixtures.hpp"

using namespace elevcore;
using fixtures::hand_car;
using fixtures::idle;

namespace {

const std::vector<CarStatic> kCars = {hand_car(0, "A"), hand_car(1, "B")};

// ALGORITHM 6 at t = 3 s: A left floor 0 for 3 with R1 on board; B idle at 3. R2 = 1 -> 2.
CarSnapshot a_moving() {
    CarSnapshot s = idle(0);
    s.mode = kModeMoving;
    s.dir = kDirUp;
    s.t_ms = 3000;
    s.target = 3;
    s.onboard = {3};
    return s;
}

int32_t pick(const std::string& name, const std::vector<CarStatic>& cars) {
    Decision d;
    REQUIRE(allocate(name, cars, {a_moving(), idle(3)}, 1, 2, 3000, d) == Status::kOk);
    return d.car_idx;
}

}  // namespace

TEST_CASE("ALGORITHM 6: marginal_cost prices the delay to R1; the others do not") {
    Decision d;
    REQUIRE(allocate("marginal_cost", kCars, {a_moving(), idle(3)}, 1, 2, 3000, d) == Status::kOk);
    CHECK(d.car_idx == 1);
    const Candidate& a = d.candidates[0];
    const Candidate& b = d.candidates[1];
    CHECK(a.pickup_eta_ms == 6000);
    CHECK(a.dropoff_eta_ms == 11000);
    CHECK(a.own_ms == 8000);
    CHECK(a.delay_ms == 8000);
    CHECK(a.cost_ms == 16000);
    CHECK(b.own_ms == 9000);
    CHECK(b.delay_ms == 0);
    CHECK(b.cost_ms == 9000);
    CHECK(d.costs[0].value() == 16000);
    CHECK_FALSE(d.capacity_relaxed);

    CHECK(pick("selfish", kCars) == 0);
    CHECK(pick("nearest_car", kCars) == 0);
    CHECK(pick("look_eta", kCars) == 0);
    CHECK(pick("no_capacity_filter", kCars) == 1);
}

TEST_CASE("capacity filter: A full for R2's ride is skipped, B is chosen") {
    std::vector<CarStatic> cars = kCars;
    cars[0].capacity = 1;
    Decision d;
    REQUIRE(allocate("selfish", cars, {a_moving(), idle(3)}, 1, 2, 3000, d) == Status::kOk);
    CHECK(d.car_idx == 1);
    CHECK(d.candidates[0].reason == kReasonCapacity);
    CHECK_FALSE(d.candidates[0].eligible);
    CHECK(std::string(reason_text(kReasonCapacity)) == "capacity");
    CHECK(pick("no_capacity_filter", cars) == 1);  // B is cheaper anyway
}

TEST_CASE("look_eta and nearest_car ignore the capacity filter") {
    std::vector<CarStatic> cars = kCars;
    cars[0].capacity = 1;  // A would overflow for R2, yet arrives first
    Decision d;
    REQUIRE(allocate("look_eta", cars, {a_moving(), idle(3)}, 1, 2, 3000, d) == Status::kOk);
    CHECK(d.car_idx == 0);
    CHECK(d.candidates[0].eligible);
    CHECK_FALSE(d.capacity_relaxed);
}

TEST_CASE("eligible: serves both floors and is in service") {
    const CarStatic a = hand_car(0, "A");
    CarSnapshot s = idle(0);
    CHECK(eligible(a, s, 1, 2));
    s.mode = kModeOut;
    CHECK_FALSE(eligible(a, s, 1, 2));
    CarStatic low = a;
    low.floors = {0, 1};
    CHECK_FALSE(eligible(low, idle(0), 1, 2));
}

TEST_CASE("capacity filter relaxes when every car is too full") {
    std::vector<CarStatic> cars = {hand_car(0, "A")};
    cars[0].capacity = 1;
    Decision d;
    REQUIRE(allocate("marginal_cost", cars, {a_moving()}, 1, 2, 3000, d) == Status::kOk);
    CHECK(d.car_idx == 0);
    CHECK(d.capacity_relaxed);
}

TEST_CASE("capacity filter is bounded by one wasted stop (door open + close + boarding)") {
    // A (capacity 1) would overflow for R2 and costs 8000 under selfish; one stop of A = 3000.
    std::vector<CarStatic> cars = kCars;
    cars[0].capacity = 1;
    Decision d;
    cars[1].travel_ms = {0, 3000, 4000, 5000};  // B: 4000 + 3000 + 4000 = 11000 = 8000 + 3000
    REQUIRE(allocate("selfish", cars, {a_moving(), idle(3)}, 1, 2, 3000, d) == Status::kOk);
    CHECK(d.candidates[1].own_ms == 11000);
    CHECK(d.car_idx == 1);
    CHECK_FALSE(d.capacity_relaxed);

    cars[1].travel_ms = {0, 3000, 4001, 5000};  // one ms more: the overflow is the cheaper risk
    REQUIRE(allocate("selfish", cars, {a_moving(), idle(3)}, 1, 2, 3000, d) == Status::kOk);
    CHECK(d.candidates[1].own_ms == 11001);
    CHECK(d.car_idx == 0);
    CHECK(d.capacity_relaxed);
    CHECK(d.candidates[0].reason == kReasonCapacity);
    CHECK(d.candidates[1].eligible);
}

TEST_CASE("ties: cost, then earlier pickup, then config order") {
    Decision d;
    REQUIRE(allocate("marginal_cost", kCars, {idle(1), idle(1)}, 1, 2, 0, d) == Status::kOk);
    CHECK(d.car_idx == 0);
    REQUIRE(allocate("nearest_car", kCars, {idle(1), idle(3)}, 2, 0, 0, d) == Status::kOk);
    CHECK(d.car_idx == 0);
}

TEST_CASE("nearest_car picks the closest car and reports costs in ms") {
    Decision d;
    REQUIRE(allocate("nearest_car", kCars, {idle(0), idle(3)}, 2, 0, 0, d) == Status::kOk);
    CHECK(d.car_idx == 1);
    CHECK(d.costs[0].value() == 3000);
    CHECK(d.costs[1].value() == 2000);
}

TEST_CASE("non-serving cars are skipped; all out of service -> earliest return (ADR-0010)") {
    std::vector<CarStatic> cars = kCars;
    cars[1].floors = {0, 3};
    Decision d;
    REQUIRE(allocate("marginal_cost", cars, {idle(0), idle(3)}, 1, 0, 0, d) == Status::kOk);
    CHECK(d.car_idx == 0);
    CHECK(d.candidates[1].reason == kReasonDoesNotServe);
    CHECK_FALSE(d.costs[1].has_value());

    CarSnapshot out_late = idle(0, kModeOut);
    out_late.t_ms = 9000;
    CarSnapshot out_soon = idle(3, kModeOut);
    out_soon.t_ms = 5000;
    REQUIRE(allocate("marginal_cost", kCars, {out_late, out_soon}, 1, 0, 0, d) == Status::kOk);
    CHECK(d.car_idx == 1);
    CHECK(d.candidates[1].reason == kReasonOutOfService);
    cars[0].floors = {0, 3};
    CHECK(allocate("marginal_cost", cars, {idle(0), idle(3)}, 1, 2, 0, d) ==
          Status::kNoEligibleCar);
}

TEST_CASE("bad calls are reported, never crash") {
    Decision d;
    CHECK(allocate("psychic", kCars, {idle(0), idle(3)}, 1, 2, 0, d) == Status::kUnknownStrategy);
    CHECK(allocate("nearest_car", kCars, {idle(0)}, 1, 2, 0, d) == Status::kBadInput);
    CHECK(allocate("nearest_car", kCars, {idle(9), idle(3)}, 1, 2, 0, d) == Status::kBadInput);
    CHECK(allocate("marginal_cost", kCars, {idle(9), idle(3)}, 1, 2, 0, d) == Status::kBadInput);
    CHECK(std::string(status_text(Status::kNoEligibleCar)) == "no eligible car");
    CHECK(std::string(reason_text(kReasonNone)).empty());
}
