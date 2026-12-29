import Shop
import XCTest

final class ShippingTests: XCTestCase {
    func testSmallOrdersPay() throws { XCTAssertEqual(try feeInCents(1), 990) }

    func testNegativeIsRefused() { XCTAssertThrowsError(try feeInCents(-1)) }

    func testOldFee() throws { XCTAssertEqual(try feeInCents(1), 890) }

    func testExpressIsFaster() throws { throw XCTSkip("waiting for the new carrier") }

    func testChecksNothing() throws { _ = try feeInCents(1) }
}
