#include <doctest/doctest.h>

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

TEST_CASE("C ABI version") {
    CHECK(elevcore_abi_version() == ELEVCORE_ABI_VERSION);
}
