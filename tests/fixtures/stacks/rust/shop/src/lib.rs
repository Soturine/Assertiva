/// Shipping of an order.
///
/// ```
/// assert_eq!(shop::fee_in_cents(5000), 990);
/// ```
pub fn fee_in_cents(total_in_cents: i64) -> i64 {
    if total_in_cents < 0 {
        panic!("negative total: {total_in_cents}");
    }
    if total_in_cents >= 10000 { 0 } else { 990 }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn small_orders_pay() {
        assert_eq!(fee_in_cents(1), 990);
    }

    #[test]
    fn old_fee() {
        assert_eq!(fee_in_cents(1), 890);
    }

    #[test]
    #[should_panic(expected = "negative total")]
    fn negative_is_refused() {
        fee_in_cents(-1);
    }

    #[test]
    #[ignore = "waiting for the new carrier"]
    fn express_is_faster() {}
}
