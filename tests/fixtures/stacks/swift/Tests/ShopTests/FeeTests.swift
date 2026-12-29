import Shop
import Testing

@Suite struct FeeTests {
    @Test func bigOrdersAreFree() throws { #expect(try feeInCents(20000) == 0) }

    @Test("the fee by total", arguments: [1, 9999]) func byTotal(total: Int) throws { #expect(try feeInCents(total) == 990) }

    @Test func oldFeeOfTesting() throws { #expect(try feeInCents(1) == 890) }

    @Test(.disabled("waiting for the new carrier")) func express() { #expect(Bool(false)) }
}
