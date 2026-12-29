#include <catch2/catch_test_macros.hpp>
#include "shipping.h"

TEST_CASE("big orders are free", "[fee]") {
    SECTION("at the limit") { REQUIRE(fee_in_cents(10000) == 0); }
    SECTION("above it") { REQUIRE(fee_in_cents(20000) == 0); }
}

SCENARIO("a negative total") {
    THEN("it is refused") { REQUIRE_THROWS_AS(fee_in_cents(-1), std::invalid_argument); }
}
