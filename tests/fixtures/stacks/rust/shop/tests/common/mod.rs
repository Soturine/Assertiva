pub fn assert_free(total: i64) {
    assert_eq!(shop::fee_in_cents(total), 0);
}
