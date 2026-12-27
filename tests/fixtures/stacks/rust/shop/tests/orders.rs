mod common;

#[test]
fn big_orders_are_free() {
    common::assert_free(20000);
}

#[test]
fn prints_before_it_ends() {
    println!("ok, not a result");
    assert!(shop::fee_in_cents(1) > 0);
}
