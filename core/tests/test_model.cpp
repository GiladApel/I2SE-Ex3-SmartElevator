#include <doctest/doctest.h>

#include "elevcore/route.hpp"
#include "elevcore_c.h"
#include "fixtures.hpp"

using namespace elevcore;

TEST_CASE("serves uses the sorted floor list") {
    CarStatic c = fixtures::hand_car(0, "A");
    c.floors = {0, 10, 11};
    CHECK(c.serves(10));
    CHECK_FALSE(c.serves(5));
    CHECK(c.serves_both(0, 11));
    CHECK_FALSE(c.serves_both(0, 5));
}

TEST_CASE("travel lookup is bounds-checked") {
    const CarStatic c = fixtures::hand_car(0, "A");
    CHECK(c.travel(3).value() == 4000);
    CHECK_FALSE(c.travel(4).has_value());
    CHECK_FALSE(c.travel(-1).has_value());
}

TEST_CASE("next_stop_fifo: rider first, then first waiting source") {
    CHECK(next_stop_fifo({5}, {{1, 2}}) == 5);
    CHECK(next_stop_fifo({}, {{1, 2}, {0, 3}}) == 1);
    CHECK(next_stop_fifo({}, {}) == kNoStop);
}

TEST_CASE("C ABI next_stop_fifo matches the core") {
    const int32_t onboard[] = {3};
    const int32_t waiting[] = {1, 0};
    CHECK(elevcore_next_stop_fifo(onboard, 1, waiting, 2) == 3);
    CHECK(elevcore_next_stop_fifo(nullptr, 0, waiting, 2) == 1);
    CHECK(elevcore_next_stop_fifo(nullptr, 0, nullptr, 0) == ELEVCORE_NO_STOP);
    CHECK(elevcore_abi_version() == ELEVCORE_ABI_VERSION);
}
