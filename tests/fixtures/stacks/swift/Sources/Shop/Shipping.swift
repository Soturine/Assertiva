public struct NegativeTotal: Error {}

public func feeInCents(_ total: Int) throws -> Int {
    guard total >= 0 else { throw NegativeTotal() }
    return total >= 10000 ? 0 : 990
}
