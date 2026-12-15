#include <doctest/doctest.h>

#include "elevcore/strategies.hpp"
#include "fixtures.hpp"

using namespace elevcore;
using fixtures::hand_car;
using fixtures::idle;

namespace {
const std::vector<CarStatic> kCars = {hand_car(0, "A"), hand_car(1, "B")};
}

TEST_CASE("nearest_car picks the closest car and reports costs in ms") {
    Decision d;
    REQUIRE(allocate("nearest_car", kCars, {idle(0), idle(3)}, 2, 0, 0, d) == Status::kOk);
    CHECK(d.car_idx == 1);
    CHECK(d.costs[0].value() == 3000);
    CHECK(d.costs[1].value() == 2000);
}

TEST_CASE("nearest_car ties go to config order") {
    Decision d;
    REQUIRE(allocate("nearest_car", kCars, {idle(1), idle(3)}, 2, 0, 0, d) == Status::kOk);
    CHECK(d.car_idx == 0);
}

TEST_CASE("out-of-service and non-serving cars are not eligible") {
    std::vector<CarStatic> cars = kCars;
    cars[1].floors = {0, 3};
    Decision d;
    REQUIRE(allocate("nearest_car", cars, {idle(0), idle(3)}, 1, 0, 0, d) == Status::kOk);
    CHECK(d.car_idx == 0);
    CHECK_FALSE(d.costs[1].has_value());
    REQUIRE(allocate("nearest_car", kCars, {idle(0, kModeOut), idle(3)}, 1, 0, 0, d) ==
            Status::kOk);
    CHECK(d.car_idx == 1);
    CHECK(allocate("nearest_car", kCars, {idle(0, kModeOut), idle(3, kModeOut)}, 1, 0, 0, d) ==
          Status::kNoEligibleCar);
}

TEST_CASE("bad calls are reported, never crash") {
    Decision d;
    CHECK(allocate("psychic", kCars, {idle(0), idle(3)}, 1, 2, 0, d) == Status::kUnknownStrategy);
    CHECK(allocate("nearest_car", kCars, {idle(0)}, 1, 2, 0, d) == Status::kBadInput);
    CHECK(allocate("nearest_car", kCars, {idle(9), idle(3)}, 1, 2, 0, d) == Status::kBadInput);
    CHECK(std::string(status_text(Status::kNoEligibleCar)) == "no eligible car");
}
