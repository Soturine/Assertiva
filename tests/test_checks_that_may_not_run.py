"""A check that may not run is not a check on every run (review of PR #54).

PR #54 stopped calling a test conditional when it also has an unconditional expected exception or asserting helper. It
looked for that call anywhere outside an `if`, so an exception context never entered, a loop over nothing or a coroutine
never awaited hid the finding that 1.3.7 gave. The module below is run for real: its `hollow` tests pass without
checking anything, and each must be reported; the `ok` ones check on every run, and none may be."""

import subprocess
import sys

from assertiva.adapters.test_facts import collect

MODULE = """\
import contextlib
import unittest

import pytest

CASES = []

def boom():
    raise ValueError("x")

def check_value(v):
    assert v == 1

async def check_async(v):
    assert v == 1

def check_gen(v):
    assert v == 1
    yield v

def test_hollow_created_never_entered(flag=False):
    pytest.raises(ValueError)
    if flag:
        assert boom()

def test_hollow_empty_loop(flag=False):
    for case in CASES:
        with pytest.raises(ValueError):
            boom()
    if flag:
        assert boom()

def test_hollow_short_circuit(flag=False):
    flag and check_value(2)
    if flag:
        assert boom()

def test_hollow_early_return(flag=False):
    if not flag:
        return
    with pytest.raises(ValueError):
        boom()
    if flag:
        assert False

def test_hollow_async_helper_not_awaited(flag=False):
    check_async(2)
    if flag:
        assert boom()

def test_hollow_generator_helper_not_consumed(flag=False):
    check_gen(2)
    if flag:
        assert boom()

def test_hollow_ternary(flag=False):
    check_value(2) if flag else None
    if flag:
        assert boom()

def test_hollow_while_false(flag=False):
    while flag:
        check_value(2)
    if flag:
        assert boom()

def test_hollow_except_handler(flag=False):
    try:
        pass
    except ValueError:
        check_value(2)
    if flag:
        assert boom()

def test_ok_with(flag=False):
    with pytest.raises(ValueError):
        boom()
    if flag:
        assert boom()

def test_ok_callable(flag=False):
    pytest.raises(ValueError, boom)
    if flag:
        assert boom()

def test_ok_helper(flag=False):
    check_value(1)
    if flag:
        assert boom()

def test_ok_with_alias(flag=False):
    expected = pytest.raises(ValueError)
    with expected:
        boom()
    if flag:
        assert boom()

@pytest.mark.parametrize("value", [1, 2])
def test_ok_param(value):
    with pytest.raises(ValueError):
        boom()
    if value == 2:
        assert value

def test_ok_literal_loop(flag=False):
    for case in (1, 2):
        with pytest.raises(ValueError):
            boom()
    if flag:
        assert boom()

class T(unittest.TestCase):
    def test_u_ok(self, flag=False):
        with self.assertRaises(ValueError):
            boom()
        if flag:
            assert boom()

    def test_u_ok_callable(self, flag=False):
        self.assertRaises(ValueError, boom)
        if flag:
            assert boom()

FILLED = [1, 2]

def test_ok_module_data_loop(flag=False):
    for _, case in enumerate(FILLED):
        with pytest.raises(ValueError):
            boom()
    if flag:
        assert boom()

@contextlib.contextmanager
def refused():
    with pytest.raises(ValueError):
        yield

def test_ok_context_helper(flag=False):
    with refused():
        boom()
    if flag:
        assert boom()

def test_hollow_context_helper_not_entered(flag=False):
    refused()
    if flag:
        assert boom()

def test_hollow_match_case(flag=False):
    match flag:
        case True:
            check_value(2)
    if flag:
        assert boom()

def test_hollow_loop_that_continues_first(flag=False):
    for case in (1, 2):
        if case:
            continue
        check_value(2)
    if flag:
        assert boom()
"""


def _flagged(root, source):
    (root / "tests").mkdir(parents=True)
    (root / "tests" / "test_flow.py").write_text(source, encoding="utf-8")
    facts = {f.test_id.split("::")[-1]: f for f in collect(root)[0]}
    return set(facts), {name for name, f in facts.items() if "CONDITIONAL_ASSERTION" in f.smells}


def test_only_the_tests_that_can_pass_without_checking_are_conditional(tmp_path):
    names, flagged = _flagged(tmp_path, MODULE)
    hollow = {n for n in names if "hollow" in n}
    assert len(hollow) == 12 and len(names - hollow) == 10
    assert flagged == hollow


def test_the_hollow_tests_really_pass(tmp_path):
    _flagged(tmp_path, MODULE)
    run = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-W", "ignore", "--basetemp", str(tmp_path / "b"),
                          "-k", "hollow", str(tmp_path / "tests")], capture_output=True, text=True, cwd=tmp_path)
    assert run.returncode == 0 and "12 passed" in run.stdout, run.stdout


# The only check of each `hollow` test may never run: behind a condition, after an early way out, in a loop over a listing
# that can be empty, or an expected exception nobody enters. All of them pass for real below.
ONLY_CHECK = """\
import unittest
from pathlib import Path

import pytest

CASES = [("bad", True), ("good", False)]

def parse(value):
    if value == "bad":
        raise ValueError(value)
    return value

@pytest.mark.parametrize("value", ["good"])
def test_hollow_raises_under_a_condition(value):
    if value == "bad":
        with pytest.raises(ValueError):
            parse(value)

def test_hollow_after_an_early_return(tmp_path):
    if not (tmp_path / "data").exists():
        return
    assert parse("good") == "good"

def test_hollow_raises_after_an_early_return(tmp_path):
    if not (tmp_path / "data").exists():
        print("no data")
        return
    with pytest.raises(ValueError):
        parse("bad")

def test_hollow_listing(tmp_path):
    for path in tmp_path.glob("*.json"):
        assert parse(path.name) == path.name

def test_hollow_sorted_listing_by_name(tmp_path):
    files = sorted(tmp_path.iterdir())
    for path in files:
        assert parse(path.name) == path.name

def test_hollow_bare_raises():
    pytest.raises(ValueError)
    parse("good")

def test_hollow_raises_kept_and_never_entered():
    expected = pytest.raises(ValueError)
    parse("good")

class T(unittest.TestCase):
    def test_hollow_bare_assert_raises(self):
        self.assertRaises(ValueError)
        parse("good")

    def test_ok_assert_raises(self):
        with self.assertRaises(ValueError):
            parse("bad")

    def test_ok_assert_raises_called(self):
        self.assertRaises(ValueError, parse, "bad")

@pytest.mark.parametrize("value, refused", CASES)
def test_ok_raises_or_accepts(value, refused):
    if refused:
        with pytest.raises(ValueError):
            parse(value)
    else:
        parse(value)

@pytest.mark.parametrize("value, refused", CASES)
def test_ok_accepts_and_leaves_or_raises(value, refused):
    if not refused:
        parse(value)
        return
    with pytest.raises(ValueError):
        parse(value)

def test_ok_skips_with_a_reason(tmp_path):
    if not (tmp_path / "data").exists():
        pytest.skip("no data")
        return
    assert parse("good") == "good"

def test_ok_checked_before_the_return(tmp_path):
    assert parse("good") == "good"
    if not (tmp_path / "data").exists():
        return
    assert parse("other") == "other"

def test_ok_return_of_an_inner_function():
    def pick(value):
        if value:
            return value
    assert pick(1) == 1

def test_ok_listing_known_to_have_files(tmp_path):
    (tmp_path / "a.json").write_text("{}")
    files = list(tmp_path.glob("*.json"))
    assert files
    for path in files:
        assert parse(path.name) == path.name

def test_ok_listing_that_fails_when_empty(tmp_path):
    (tmp_path / "a.json").write_text("{}")
    files = list(tmp_path.glob("*.json"))
    if not files:
        pytest.fail("nothing to check")
    for path in files:
        assert parse(path.name) == path.name

def check(value):
    assert parse(value) == value
    return True

def test_ok_helper_in_the_condition_itself():
    if check("good"):
        print("checked")

def test_ok_explicit_fail():
    if parse("good") != "good":
        pytest.fail("changed")

def test_ok_leaves_when_the_error_is_the_expected_one():
    try:
        parse("bad")
    except ValueError as error:
        if str(error) == "bad":
            return
    pytest.fail("not refused")

def raises():
    raise ValueError("x")

def test_ok_a_function_of_the_same_name():
    try:
        raises()
    except ValueError:
        pass

def test_hollow_explicit_fail_under_a_condition(flag=False):
    if flag:
        if parse("good") != "good":
            pytest.fail("changed")

def test_ok_loop_over_data():
    for value in [v for v, _ in CASES if v != "bad"]:
        assert parse(value) == value
"""


def _hollow(facts) -> set[str]:
    patterns = {"CONDITIONAL_ASSERTION", "FILTERED_LOOP_ASSERTION", "NO_OP_ASSERTION"}
    return {f.test_id.split("::")[-1] for f in facts if patterns & set(f.smells)}


def test_a_test_whose_only_check_may_never_run_is_reported(tmp_path):
    names, _ = _flagged(tmp_path, ONLY_CHECK)
    facts = collect(tmp_path)[0]
    assert len(names) == 23 and _hollow(facts) == {n for n in names if "hollow" in n}
    by_name = {f.test_id.split("::")[-1]: f for f in facts}
    assert "CONDITIONAL_ASSERTION" in by_name["test_hollow_after_an_early_return"].smells
    assert by_name["test_hollow_listing"].smells == ("FILTERED_LOOP_ASSERTION",)
    for name in ("test_hollow_bare_raises", "test_hollow_bare_assert_raises"):  # it never was a check
        assert "SPECIFIC_ERROR" not in by_name[name].oracles
        assert (by_name[name].assertions, by_name[name].smells) == (0, ("NO_OP_ASSERTION",))


def test_the_tests_whose_only_check_never_runs_really_pass(tmp_path):
    _flagged(tmp_path, ONLY_CHECK)
    run = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-W", "ignore", "--basetemp", str(tmp_path / "b"),
                          str(tmp_path / "tests")], capture_output=True, text=True, cwd=tmp_path)
    assert run.returncode == 0 and "24 passed, 1 skipped" in run.stdout, run.stdout
