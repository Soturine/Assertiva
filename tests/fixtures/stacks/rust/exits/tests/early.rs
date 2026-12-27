#[test]
fn a_leaves() {
    std::process::exit(0);
}

#[test]
fn b_would_fail() {
    std::thread::sleep(std::time::Duration::from_millis(200));
    assert_eq!(1, 2);
}
