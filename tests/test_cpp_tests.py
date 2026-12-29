"""What a C++ test checks: GoogleTest, Catch2, doctest and Boost.Test."""

import pytest

from assertiva.adapters.cpp_tests import cpp_facts, parse


def facts(tmp_path, code, name="tests/cart_test.cpp", **others):
    for path, text in {name: code, **{k.replace("__", "/") + ".h": v for k, v in others.items()}}.items():
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text(text, encoding="utf-8")
    return {f.test_id.partition("::")[2]: f for f in cpp_facts(tmp_path)}


def google(tmp_path, body):
    return facts(tmp_path, f"TEST(Cart, Pays) {{\n  {body}\n}}\n")["Cart.Pays"]


def catch(tmp_path, body):
    return facts(tmp_path, f'TEST_CASE("pays") {{\n  {body}\n}}\n')["pays"]


# --- names -----------------------------------------------------------------------------------------------------------

def test_the_names_are_those_the_framework_shows(tmp_path):
    found = facts(tmp_path, """
#include <gtest/gtest.h>
TEST(Cart, Pays) { EXPECT_EQ(fee(), 3); }
TEST_F(CartTest, IsFree) { EXPECT_EQ(fee(), 0); }
TEST_P(Fees, ByTotal)
{
  EXPECT_EQ(fee(GetParam()), 0);
}
INSTANTIATE_TEST_SUITE_P(All, Fees, testing::Values(1, 20000));
TYPED_TEST(Numbers, Adds) { EXPECT_EQ(fee(), 0); }
// TEST(Cart, Old) { }
const char* text = "TEST(Cart, InText) {}";
const char* raw = R"x(TEST(Cart, InRaw) { ")x";
char quote = '"'; int big = 1'000'000;
#define TEST_MACRO(name) TEST(Cart, name) {
TEST(Cart, Last) { EXPECT_EQ(quote, 'x'); }
""")
    assert list(found) == ["Cart.Pays", "CartTest.IsFree", "Fees.ByTotal", "Numbers.Adds", "Cart.Last"]
    assert found["Fees.ByTotal"].parameters == ("1", "20000") and all(f.oracles == ("VALUE",) for f in found.values())


def test_the_names_of_catch_doctest_and_boost(tmp_path):
    found = facts(tmp_path, """
TEST_CASE("a cart \\"pays\\"", "[cart]") { REQUIRE(fee() == 3); }
TEST_CASE( "joined "
           "name" ) { CHECK(1 == fee()); }
SCENARIO("it is free") { GIVEN("a cart") { THEN("free") { REQUIRE(fee() == 0); } } }
TEST_CASE_METHOD(Fixture, "with a fixture", "[x]") { REQUIRE(fee() == 0); }
TEMPLATE_TEST_CASE("for types", "[x]", int, float) { REQUIRE(fee<TestType>() == 0); }
TEST_CASE_FIXTURE(Fixture, "doctest fixture") { CHECK_EQ(fee(), 0); }
TEST_CASE_TEMPLATE("doctest types", T, int, float) { CHECK(fee<T>() == 0); }
TEST_CASE_TEMPLATE_DEFINE("defined", T, test_id) { CHECK(fee<T>() == 0); }
TEST_CASE_TEMPLATE_INVOKE(test_id, int, float);
TEST_CASE_PERSISTENT_FIXTURE(Fixture, "kept") { REQUIRE(fee() == 0); }
BOOST_AUTO_TEST_SUITE(shop)
BOOST_AUTO_TEST_SUITE(cart)
BOOST_AUTO_TEST_CASE(pays) { BOOST_CHECK_EQUAL(fee(), 3); }
BOOST_AUTO_TEST_SUITE_END()
BOOST_FIXTURE_TEST_CASE(is_free, Fixture) { BOOST_TEST(fee() == 0); }
BOOST_AUTO_TEST_SUITE_END()
BOOST_AUTO_TEST_CASE(alone, * boost::unit_test::timeout(2)) { BOOST_TEST(fee() == 0); }
""")
    assert list(found) == ['a cart "pays"', "joined name", "Scenario: it is free", "with a fixture", "for types", "doctest fixture", "doctest types", "defined", "kept", "shop/cart/pays", "shop/is_free", "alone"]
    assert all(f.oracles == ("VALUE",) for f in found.values())


# --- GoogleTest ------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("code, oracle", [
    ("EXPECT_EQ(fee(), 3);", "VALUE"), ("ASSERT_EQ(3, fee()) << \"fee\";", "VALUE"), ("EXPECT_NE(cart, nullptr);", "EXISTENCE"), ("EXPECT_NE(NULL, cart);", "EXISTENCE"), ("EXPECT_EQ(nullptr, cart);", "VALUE"),
    ("EXPECT_NE(fee(), 3);", "VALUE"), ("EXPECT_STREQ(\"a\", name());", "VALUE"), ("EXPECT_NEAR(fee(), 1.0, 0.1);", "VALUE"), ("EXPECT_TRUE(cart.paid());", "VALUE"), ("EXPECT_FALSE(cart.paid());", "VALUE"),
    ("EXPECT_TRUE(cart != nullptr);", "EXISTENCE"), ("EXPECT_TRUE(cart == nullptr);", "VALUE"), ("EXPECT_FALSE(cart == nullptr);", "EXISTENCE"), ("EXPECT_TRUE(fee.has_value());", "EXISTENCE"), ("EXPECT_FALSE(fee.has_value());", "VALUE"),
    ("Cart* cart = open();\nEXPECT_TRUE(cart);", "EXISTENCE"), ("auto cart = std::make_unique<Cart>();\nASSERT_TRUE(cart);", "EXISTENCE"), ("bool paid = pay();\nEXPECT_TRUE(paid);", "VALUE"), ("ASSERT_TRUE(cart.get());", "EXISTENCE"),
    ("EXPECT_THROW(pay(), Refused);", "SPECIFIC_ERROR"), ("EXPECT_THROW(pay(), std::invalid_argument);", "SPECIFIC_ERROR"), ("EXPECT_THROW(pay(), std::exception);", "BROAD_ERROR"), ("EXPECT_THROW({ pay(1, 2); }, std::runtime_error);", "BROAD_ERROR"),
    ("EXPECT_ANY_THROW(pay());", "BROAD_ERROR"), ("EXPECT_NO_THROW(pay());", "NO_ERROR"), ("EXPECT_DEATH(pay(), \"no money\");", "SPECIFIC_ERROR"), ("EXPECT_DEATH(pay(), \"\");", "BROAD_ERROR"),
    ("EXPECT_THAT(fees(), ElementsAre(1, 2));", "VALUE"), ("EXPECT_THAT(cart, NotNull());", "EXISTENCE"), ("EXPECT_THAT(cart, testing::NotNull());", "EXISTENCE"), ("EXPECT_THAT(pay(), IsOk());", "NO_ERROR"), ("EXPECT_THAT(pay(), StatusIs(kNotFound));", "SPECIFIC_ERROR"),
    ("EXPECT_CALL(mail, Send(_)).Times(1);", "INTERACTION"), ("ON_CALL(mail, Send(_));", None), ("EXPECT_TRUE(pay().ok());", "NO_ERROR"), ("ASSERT_FALSE(status.ok());", "BROAD_ERROR"), ("ASSERT_OK(pay());", "NO_ERROR"),
    ("EXPECT_EQ(200, response->status);", "STATUS_ONLY"), ("EXPECT_EQ(res.status_code, 404);", "STATUS_ONLY"), ("FAIL() << \"no\";", "GUARD"), ("ADD_FAILURE();", "GUARD"), ("SUCCEED();", "NO_ERROR"), ("GTEST_SKIP() << \"later\";", "GUARD"),
    ("static_assert(fee() == 3);", "VALUE"), ("static_assert(std::is_same_v<A, B>, \"same\");", "VALUE"), ("EXPECT_CART(cart);", "HELPER"), ("pay();", None), ("EXPECT_PRED2(Same, a, b);", "VALUE"), ("assert(fee() == 3);", "VALUE"),
])
def test_what_googletest_checks(tmp_path, code, oracle):
    assert google(tmp_path, code).oracles == ((oracle,) if oracle else ())


@pytest.mark.parametrize("code, smells", [
    ("EXPECT_TRUE(true);", ("TAUTOLOGY",)), ("EXPECT_EQ(1, 1);", ("TAUTOLOGY",)), ("std::this_thread::sleep_for(1s);\nEXPECT_EQ(fee(), 3);", ("SLEEP",)), ("if (ready()) { EXPECT_EQ(fee(), 3); }", ("CONDITIONAL_ASSERTION",)),
    ("if (ready()) EXPECT_EQ(fee(), 3);", ("CONDITIONAL_ASSERTION",)), ("if (ready()) { EXPECT_EQ(fee(), 3); } else { EXPECT_EQ(fee(), 4); }", ()), ("if (ready()) EXPECT_EQ(fee(), 3);\nelse EXPECT_EQ(fee(), 4);", ()),
    ("try { pay(); } catch (const Refused& e) { EXPECT_EQ(e.fee, 3); }", ("CONDITIONAL_ASSERTION",)), ("try { pay(); FAIL(); } catch (const Refused& e) { EXPECT_EQ(e.fee, 3); }", ()),
    ("try { pay(); } catch (...) {}", ("SWALLOWED_EXCEPTION",)), ("if (GetParam() == 3) { EXPECT_EQ(fee(), 3); }", ()), ("auto [n, free] = GetParam();\nif (free) { EXPECT_EQ(fee(n), 0); }", ()),
    ("if (!SHOP_WINDOWS) EXPECT_EQ(fee(), 3);", ()), ("if (std::is_same<TypeParam, int>::value) { EXPECT_EQ(fee(), 3); }", ()),
    ("for (const auto& test : cases) { if (test.free) { EXPECT_EQ(fee(test.n), 0); } }", ()), ("for (int i = 0; i < 3; i++) { EXPECT_EQ(fee(i), 0); }", ()),
])
def test_how_a_check_may_say_nothing(tmp_path, code, smells):
    assert google(tmp_path, code).smells == smells


def test_the_same_call_twice_is_determinism(tmp_path):
    assert google(tmp_path, "EXPECT_EQ(fee(1), fee(1));").oracles == ("DETERMINISM",)


# --- Catch2, doctest, Boost.Test -------------------------------------------------------------------------------------

@pytest.mark.parametrize("code, oracle", [
    ("REQUIRE(fee() == 3);", "VALUE"), ("CHECK(cart.paid());", "VALUE"), ("CHECK_FALSE(cart.paid());", "VALUE"), ("REQUIRE(cart != nullptr);", "EXISTENCE"), ("REQUIRE_FALSE(cart == nullptr);", "EXISTENCE"), ("CHECK(!cart.has_value());", "VALUE"),
    ("Cart *cart = open();\nREQUIRE(cart);", "EXISTENCE"), ("REQUIRE_THROWS(pay());", "BROAD_ERROR"), ("REQUIRE_THROWS_AS(pay(), Refused);", "SPECIFIC_ERROR"), ("REQUIRE_THROWS_AS(pay(), std::exception);", "BROAD_ERROR"), ("REQUIRE_THROWS_AS(pay(), const std::exception&);", "BROAD_ERROR"),
    ("CHECK_THROWS_WITH(pay(), \"no\");", "SPECIFIC_ERROR"), ("CHECK_THROWS_WITH_AS(pay(), \"no\", std::exception);", "SPECIFIC_ERROR"), ("CHECK_NOTHROW(pay());", "NO_ERROR"), ("CHECK_THAT(name(), Equals(\"a\"));", "VALUE"), ("STATIC_REQUIRE(fee() == 3);", "VALUE"),
    ("CHECK_EQ(fee(), 3);", "VALUE"), ("CHECK_NE(cart, nullptr);", "EXISTENCE"), ("CHECK_UNARY(cart.paid());", "VALUE"), ("CHECK_UNARY_FALSE(cart.paid());", "VALUE"), ("CHECK_MESSAGE(fee() == 3, \"fee\");", "VALUE"), ("WARN(fee() == 3);", None), ("INFO(\"x\");", None),
    ("SECTION(\"a\") { REQUIRE(fee() == 3); }", "VALUE"), ("BOOST_CHECK(fee() == 3);", "VALUE"), ("BOOST_CHECK_EQUAL(fee(), 3);", "VALUE"), ("BOOST_REQUIRE(cart != nullptr);", "EXISTENCE"), ("BOOST_TEST(fee() == 3);", "VALUE"),
    ("BOOST_CHECK_THROW(pay(), Refused);", "SPECIFIC_ERROR"), ("BOOST_REQUIRE_NO_THROW(pay());", "NO_ERROR"), ("BOOST_CHECK_CLOSE(fee(), 1.0, 0.1);", "VALUE"), ("BOOST_FAIL(\"no\");", "GUARD"), ("BOOST_REQUIRE_MESSAGE(fee() == 3, \"x\");", "VALUE"),
    ("BOOST_CHECK_EQUAL_COLLECTIONS(a.begin(), a.end(), b.begin(), b.end());", "VALUE"), ("REQUIRE(200 == response.status);", "STATUS_ONLY"), ("SKIP(\"later\");", "GUARD"),
])
def test_what_the_others_check(tmp_path, code, oracle):
    assert catch(tmp_path, code).oracles == ((oracle,) if oracle else ())


# --- helpers ---------------------------------------------------------------------------------------------------------

def test_functions_lambdas_and_macros_that_check_count(tmp_path):
    support = "#define CHECK_CART(c) \\\n  do { EXPECT_EQ((c).fee(), 3); } while (0)\n#define OPEN(c) (c).open()\ninline void VerifyFee(int n) { EXPECT_EQ(fee(), n); }\nint Total() { return 1; }\n"
    code = """
static void Twice(int n) { VerifyFee(n); }
class CartTest : public ::testing::Test {
 protected:
  void Expect(int n) const { ASSERT_EQ(n, 1); }
};
TEST_F(CartTest, A) { CHECK_CART(cart); }
TEST_F(CartTest, B) { Twice(3); }
TEST_F(CartTest, C) { Expect(3); }
TEST_F(CartTest, D) { auto same = [&](int n) { EXPECT_EQ(n, 1); }; same(1); }
TEST_F(CartTest, E) { OPEN(cart); Total(); }
TEST_F(CartTest, F) { cart.Expect(1); VerifyFee<int>(1); }
"""
    found = facts(tmp_path, code, tests__support=support)
    assert {n[-1]: f.oracles for n, f in found.items()} == {"A": ("HELPER",), "B": ("HELPER",), "C": ("HELPER",), "D": ("VALUE",), "E": (), "F": ("HELPER",)}


def test_doubles_and_boundaries(tmp_path):
    found = google(tmp_path, "NiceMock<MockMailApi> mail;\nstd::ofstream out(path);\nEXPECT_EQ(1, fee());")
    assert found.doubles == ("MockMailApi",) and found.boundaries == ("FILESYSTEM", "HTTP") and found.simulated == ("HTTP",)


def test_only_the_tests_of_the_project_are_read(tmp_path):
    for folder in ("third_party/googletest/test", "build/_deps/x/tests", "extern/x/tests", "vendor/x/test"):
        assert facts(tmp_path, "TEST(A, B) { EXPECT_EQ(1, fee()); }\n", f"{folder}/a_test.cc") == {}, folder
    assert facts(tmp_path, "TEST(A, B) { EXPECT_EQ(1, fee()); }\n", "src/a_test.cc") and facts(tmp_path / "b", "TEST(A, B) { EXPECT_EQ(1, fee()); }\n", "src/a_unittest.cpp")


def test_a_broken_file_does_not_stop_the_reading():
    for code in ("TEST(A", "TEST(A, B) {", "TEST(A, B) { EXPECT_EQ(", 'R"x(', "#define X(", "TEST()", "TEST_CASE() { CHECK(); }", "BOOST_AUTO_TEST_SUITE_END()", "}}}}", '"', "EXPECT_EQ()", "TEST(A, B) { EXPECT_THROW(); if }"):
        parse(code, "a_test.cc")


# --- found in public projects ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("code, oracle", [
    ("EXPECT_DEBUG_DEATH(pay(), \"\");", "BROAD_ERROR"), ("testing::StaticAssertTypeEq<int, Fee>();", "VALUE"), ("SHOP_INTERNAL_EXPECT_FAIL(pay(), Refused);", "HELPER"), ("SHOP_ASSERT(cart);", None),
    ("struct Seen { bool* paid; };\nbool paid = false;\npay(&paid);\nEXPECT_TRUE(paid);", "VALUE"), ("int fee = *cart;\nEXPECT_TRUE(cart);", "VALUE"), ("std::optional<int> fee = pay();\nEXPECT_TRUE(fee);", "EXISTENCE"),
    ("EXPECT_THAT(cart, WhenDynamicCastTo<Cart*>(Field(3)));", "VALUE"),
])
def test_other_ways_to_check(tmp_path, code, oracle):
    assert google(tmp_path, code).oracles == ((oracle,) if oracle else ())


def test_an_attribute_macro_before_the_body_and_helpers_of_a_testing_folder(tmp_path):
    helper = "inline void Exhaustive(int n) noexcept(true) { EXPECT_EQ(n, 1); }\n"
    found = facts(tmp_path, "TEST(Cart, Locks) NO_THREAD_ANALYSIS {\n  Exhaustive(1);\n}\n", "shop/testing/cart_test.cc", shop__testing__exhaustive_tester=helper)
    assert found["Cart.Locks"].oracles == ("HELPER",)
