#define DOCTEST_CONFIG_IMPLEMENT_WITH_MAIN
#include <doctest/doctest.h>
#include "shipping.h"

TEST_CASE("a refusal of any kind") { CHECK_THROWS(fee_in_cents(-1)); }

TEST_CASE("the fee is there") { CHECK(fee_in_cents(1)); }
