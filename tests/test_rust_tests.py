"""What a Rust test proves, read without Cargo. Expectations written from the language reference and the crates' documentation."""

import pytest

from assertiva.adapters.rust_tests import rust_facts
from conftest import write


def facts(tmp_path, code, path="src/lib.rs"):
    write(tmp_path / "Cargo.toml", '[package]\nname = "shop"\nversion = "0.1.0"\nedition = "2021"\n')
    write(tmp_path / path, code)
    return {f.test_id: f for f in rust_facts(tmp_path)}


def one(tmp_path, statement, attribute="#[test]", kind="fn"):
    [found] = facts(tmp_path, f"#[cfg(test)]\nmod tests {{\n    {attribute}\n    {kind} case() {{\n        {statement}\n    }}\n}}\n").values()
    return found


def test_the_id_is_the_file_the_modules_and_the_name(tmp_path):
    found = facts(tmp_path, "pub fn add() {}\n#[cfg(test)]\nmod tests {\n    mod deep {\n        #[test]\n        fn adds() { assert_eq!(1, 1 + 0); }\n    }\n    fn helper() {}\n}\n")
    assert list(found) == ["src/lib.rs::tests::deep::adds"] and found["src/lib.rs::tests::deep::adds"].language == "rust"


@pytest.mark.parametrize("statement, oracle", [
    ("assert_eq!(fee(1), 990);", "VALUE"),
    ("assert_ne!(fee(1), 0);", "VALUE"),
    ("assert!(fee(1) > 3);", "VALUE"),
    ("assert!(names.contains(&3));", "VALUE"),
    ("assert!(cart.ready());", "TRUTHY"),
    ("assert!(cart.find(1).is_some());", "EXISTENCE"),
    ("assert!(!cart.items().is_empty());", "EXISTENCE"),
    ("assert!(cart.pay().is_ok());", "NO_ERROR"),
    ("assert!(cart.pay().is_err());", "BROAD_ERROR"),
    ("assert!(matches!(cart.pay(), Err(PayError::Refused)));", "SPECIFIC_ERROR"),
    ("assert!(matches!(cart.pay(), Err(_)));", "BROAD_ERROR"),
    ("assert_matches!(cart.pay(), Err(PayError::Refused));", "SPECIFIC_ERROR"),
    ("assert_eq!(response.status(), StatusCode::OK);", "STATUS_ONLY"),
    ("assert_eq!(cart.total(), cart.total());", "DETERMINISM"),
    ("insta::assert_snapshot!(cart.to_string());", "SNAPSHOT"),
    ("expect![[\"3\"]].assert_eq(&cart.to_string());", "SNAPSHOT"),
    ("cmd.arg(\"x\").assert().success();", "STATUS_ONLY"),
    ("cmd.arg(\"x\").assert().success().stdout(\"3\");", "VALUE"),
    ("cart.pay().unwrap();", "NO_ERROR"),
    ("prop_assert_eq!(fee(a), 990);", "VALUE"),
])
def test_what_a_check_proves(tmp_path, statement, oracle):
    assert one(tmp_path, statement).oracles == (oracle,)


@pytest.mark.parametrize("attribute, oracle", [("#[test]\n#[should_panic]", "BROAD_ERROR"), ('#[test]\n#[should_panic(expected = "negative")]', "SPECIFIC_ERROR")])
def test_an_expected_panic_is_a_check(tmp_path, attribute, oracle):
    assert one(tmp_path, "cart.add(-1);", attribute).oracles == (oracle,)


def test_an_error_returned_by_the_test_is_a_check_of_no_error(tmp_path):
    assert one(tmp_path, "cart.pay()?; Ok(())", kind="fn").oracles == ("NO_ERROR",)


def test_a_test_without_a_check_has_no_oracle(tmp_path):
    assert one(tmp_path, "cart.add(1);").oracles == ()


def test_text_comments_and_lifetimes_do_not_confuse_the_reading(tmp_path):
    found = one(tmp_path, "let s: &'static str = \"assert!(true)\"; /* assert!(true) */ let c = '\"'; let r = r#\" assert_eq!(1, 1) \"#; // assert!(true)\n let b = '{';")
    assert found.oracles == ()


@pytest.mark.parametrize("statement, smells", [
    ("assert!(true);", ("TAUTOLOGY",)),
    ("assert_eq!(total, total);", ("TAUTOLOGY",)),
    ("if let Some(item) = cart.find(1) { assert_eq!(item.id, 1); }", ("CONDITIONAL_ASSERTION",)),
    ("if let Some(item) = cart.find(1) { assert_eq!(item.id, 1); } else { panic!(\"none\"); }", ()),
    ("tokio::spawn(async move { assert_eq!(cart.total(), 3); });", ("UNAWAITED_ASYNC",)),
    ("tokio::spawn(async move { assert_eq!(cart.total(), 3); }).await.unwrap();", ()),
    ("let h = thread::spawn(move || { assert_eq!(cart.total(), 3); }); h.join().unwrap();", ()),
    ("thread::sleep(Duration::from_millis(50)); assert_eq!(cart.total(), 3);", ("SLEEP",)),
    ("if cart.total() != 3 { panic!(\"wrong\"); }", ()),
])
def test_a_check_that_may_prove_nothing_is_said(tmp_path, statement, smells):
    assert one(tmp_path, statement).smells == smells


def test_helpers_and_macros_of_the_crate_are_followed(tmp_path):
    write(tmp_path / "tests/common/mod.rs", "pub fn same(a: i32) { inner(a) }\nfn inner(a: i32) { assert_eq!(a, 3); }\npub fn load() -> i32 { 3 }\n")
    found = facts(tmp_path, "mod common;\nmacro_rules! fee_is { ($a:expr) => { assert_eq!($a, 990); }; }\n#[test]\nfn a() { common::same(3); }\n#[test]\nfn b() { fee_is!(fee(1)); }\n"
                            "#[tokio::test(flavor = \"multi_thread\")]\nasync fn c() { common::load(); }\n", "tests/api.rs")
    assert {k: f.oracles for k, f in found.items()} == {"tests/api.rs::a": ("HELPER",), "tests/api.rs::b": ("HELPER",), "tests/api.rs::c": ()}


def test_an_assertion_of_the_product_is_not_the_check_of_a_test(tmp_path):
    [found] = facts(tmp_path, "pub fn fee(a: i32) -> i32 { assert!(a > 0); 990 }\n#[test]\nfn runs() { fee(1); }\n").values()
    assert found.oracles == ()


def test_the_cases_of_a_table_are_its_parameters(tmp_path):
    found = one(tmp_path, "assert_eq!(fee(a), b);", '#[rstest]\n#[case(1, 990)]\n#[case::big(20000, 0)]')
    assert found.parameters == ("1, 990", "20000, 0")


def test_a_test_a_macro_makes_is_not_invented(tmp_path):
    assert facts(tmp_path, "macro_rules! t { ($n:ident) => { #[test] fn $n() { assert!(true); } #[test] fn fixed() {} } }\nt!(a);\n") == {}


@pytest.mark.parametrize("statement, oracle", [
    ("cart.pay(); assert!(false);", "GUARD"),  # it fails when it is reached
    ("snapshots::assert_matches(\"a\", cart);", "HELPER"),
    ("let t = trybuild::TestCases::new(); t.compile_fail(\"tests/ui/*.rs\");", "HELPER"),
])
def test_checks_of_other_crates(tmp_path, statement, oracle):
    found = one(tmp_path, statement)
    assert found.oracles == (oracle,) and found.smells == ()


def test_the_methods_of_a_test_utility_are_followed(tmp_path):
    write(tmp_path / "src/testutil.rs", "pub struct Tester;\nimpl Tester {\n    pub fn run(&self) { assert_eq!(1, self.x()); }\n    fn x(&self) -> i32 { 1 }\n}\n")
    [found] = facts(tmp_path, "#[cfg(test)]\nmod testutil;\n#[test]\nfn a() { Tester.run(); }\n").values()
    assert found.oracles == ("HELPER",)
