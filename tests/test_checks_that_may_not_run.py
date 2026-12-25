"""A check that may not run is not a check on every run (review of PR #54).

PR #54 stopped calling a test conditional when it also has an unconditional expected exception or asserting helper. It
looked for that call anywhere outside an `if`, so an exception context never entered, a loop over nothing or a coroutine
never awaited hid the finding that 1.3.7 gave. The module below is run for real: its `hollow` tests pass without
checking anything, and each must be reported; the `ok` ones check on every run, and none may be.

Not covered: a bare `self.assertRaises(X)` that is never entered counts as an assertion, in 1.3.7 as well."""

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
