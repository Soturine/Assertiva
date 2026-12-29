package shop

class ShippingSuite extends munit.FunSuite:
  test("small orders pay") { assertEquals(feeInCents(1), 990) }

  test("a negative total is refused") { intercept[IllegalArgumentException](feeInCents(-1)) }

  test("old fee") { assertEquals(feeInCents(1), 890) }

  test("is faster by express".ignore) { assert(false) }

  test("checks nothing") { feeInCents(1) }
