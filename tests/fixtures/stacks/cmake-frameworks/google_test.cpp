#include <gtest/gtest.h>
#include <iostream>
#include "shipping.h"

TEST(Shipping, SmallOrdersPay) { EXPECT_EQ(fee_in_cents(1), 990); }

class Fees : public ::testing::TestWithParam<int> {};
TEST_P(Fees, AreNotNegative) { EXPECT_GE(fee_in_cents(GetParam()), 0); }
INSTANTIATE_TEST_SUITE_P(Totals, Fees, ::testing::Values(1, 20000));

TEST(Shipping, NegativeIsRefused) { EXPECT_THROW(fee_in_cents(-1), std::invalid_argument); }

TEST(Shipping, OldFee) { EXPECT_EQ(fee_in_cents(1), 890); }

TEST(Shipping, ExpressIsFaster) { GTEST_SKIP() << "waiting for the new carrier"; }

TEST(Shipping, ChecksNothing) { std::cout << fee_in_cents(1); }
