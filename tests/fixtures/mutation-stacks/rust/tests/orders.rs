#[test]
fn big_orders_are_free() {
    assert_eq!(shop::fee(20000), 0);
}
