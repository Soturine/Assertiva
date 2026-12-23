"""Projects with no CI, and projects that keep snapshots inside the tree, could not tell Assertiva what they do.

Found by dogfooding (the scenario here is synthetic): an offline Windows project with no Git and no CI by policy.

* `CI_PYTEST_NOT_OBSERVED` recommends "record where it is enforced", but there was no place to record it: the local
  verification script that replaces CI (`python tools/verify.py`) was invisible, so the finding stayed `medium`.
* Its second suite (a hyphenated folder, not an importable package) was in no run (`TEST_FILES_NOT_EXECUTED`): only CI,
  hooks and package scripts declare runner invocations.
* Snapshots kept under `BACKUPS/` (the only rollback without Git) were inventoried as tests: every copy counted again
  and reported as a `REDUNDANCY_CANDIDATE` of its original.

`.assertiva.toml` now declares a local gate (`[[checks]]`, origin LOCAL, the project's claim: never consent, and its
own command is never executed) and paths the static inventory does not read (`[scan] exclude`).
"""

import sys

import pytest

from assertiva.adapters.python_discovery import declared_invocations, test_files as inventoried_test_files
from assertiva.config import load_config
from assertiva.pytest_audit import audit_pytest_project
from assertiva.verification import VerificationKind, VerificationOrigin, discover_surface
from conftest import write

_CASE = ("import unittest\n\nfrom calc import add\n\n\nclass AddTests(unittest.TestCase):\n"
         "    def test_add(self):\n        self.assertEqual(add(2, 2), 4)\n\n"
         "    def test_add_negative(self):\n        self.assertEqual(add(-1, 1), 0)\n")
_SKILL = "import unittest\n\n\nclass SkillTests(unittest.TestCase):\n    def test_skill(self):\n        self.assertTrue(True)\n"
_GATE = ('[[checks]]\nid = "verify"\ncommand = "python tools/verify.py"\n'
         'runs = ["python -m unittest discover -s tests", "python -m unittest discover -s skills/my-skill/tests"]\n'
         'enforced = "local: before each delivery (no Git/CI on this machine)"\n')


def _project(root, config: str | None = _GATE):
    write(root / "calc.py", "def add(a, b):\n    return a + b\n")
    write(root / "tests" / "__init__.py", "")
    write(root / "tests" / "test_calc.py", _CASE)
    write(root / "skills" / "my-skill" / "tests" / "test_skill.py", _SKILL)
    write(root / "tools" / "verify.py", "import subprocess, sys\n")
    if config is not None:
        write(root / ".assertiva.toml", config)
    return root


def _codes(root):
    return {f.code: f for f in audit_pytest_project(root).findings}


# --- configuration ---------------------------------------------------------------------------------------------------

def test_a_declared_gate_and_scan_exclusions_are_read(tmp_path):
    write(tmp_path / ".assertiva.toml", _GATE + '\n[scan]\nexclude = ["BACKUPS", "_archive/**"]\n')
    config = load_config(tmp_path)
    assert not config.problems
    [gate] = config.checks
    assert (gate.check_id, gate.command, gate.enforced) == ("verify", "python tools/verify.py",
                                                            "local: before each delivery (no Git/CI on this machine)")
    assert gate.runs == ("python -m unittest discover -s tests", "python -m unittest discover -s skills/my-skill/tests")
    assert config.exclude == ("BACKUPS", "_archive/**")


def test_malformed_gates_and_exclusions_are_reported_never_guessed(tmp_path):
    write(tmp_path / ".assertiva.toml",
          '[[checks]]\ncommand = "make test"\n\n[[checks]]\nid = "x y"\ncommand = "a"\n\n[[checks]]\nid = "ok"\n'
          'command = "make gate"\nruns = "pytest"\ncolor = 1\n\n[[checks]]\nid = "ok"\ncommand = "b"\n\n'
          '[scan]\nexclude = ["../outside", "/abs", ""]\ndepth = 2\n')
    config = load_config(tmp_path)
    assert [c.check_id for c in config.checks] == ["ok"] and config.checks[0].runs == ()
    assert config.exclude == ()
    assert set(config.problems) == {
        "checks[0] needs an id (letters, digits, '.', '_', '-') and a command; ignored",
        "checks[1] needs an id (letters, digits, '.', '_', '-') and a command; ignored",
        "checks[2].runs must be a list of strings; ignored",
        "unknown key checks[2].color ignored",
        "checks[3]: duplicate id 'ok'; ignored",
        "scan.exclude: '../outside' is not a path inside the project; ignored",
        "scan.exclude: '/abs' is not a path inside the project; ignored",
        "unknown key scan.depth ignored",
    }


# --- the gate on the verification surface ----------------------------------------------------------------------------

def test_a_declared_gate_is_a_local_check_whose_runs_are_declared_invocations(tmp_path):
    root = _project(tmp_path)
    check, *runs = discover_surface(root).checks
    assert check.check_id == "declared:verify" and check.origin is VerificationOrigin.LOCAL
    assert check.kind is not VerificationKind.TEST and check.source == ".assertiva.toml"  # the script's own kind
    assert [(r.check_id, r.kind, r.command) for r in runs] == [
        ("declared:verify:run1", VerificationKind.TEST, "python -m unittest discover -s tests"),
        ("declared:verify:run2", VerificationKind.TEST, "python -m unittest discover -s skills/my-skill/tests")]
    assert check.metadata["enforced"].startswith("local:")
    assert any("not observable" in limitation for limitation in check.limitations)
    assert [inv["command"] for inv in declared_invocations(root)["unittest"]] == [
        "python -m unittest discover -s tests", "python -m unittest discover -s skills/my-skill/tests"]


def test_tests_enforced_only_by_a_declared_local_gate_are_not_reported_as_unenforced(tmp_path):
    codes = _codes(_project(tmp_path))
    assert "CI_PYTEST_NOT_OBSERVED" not in codes  # 1.3.0: medium, with no way to record where the suite is enforced
    found = codes["TESTS_ENFORCED_BY_LOCAL_GATE_ONLY"]
    assert found.severity == "info" and found.evidence["basis"].startswith("DECLARED")
    assert found.evidence["gates"] == [{"check": "declared:verify", "command": "python tools/verify.py",
                                        "runs": ["python -m unittest discover -s tests",
                                                 "python -m unittest discover -s skills/my-skill/tests"],
                                        "enforced": "local: before each delivery (no Git/CI on this machine)"}]


@pytest.mark.parametrize("config", [None, '[[checks]]\nid = "lint"\ncommand = "ruff check ."\n'], ids=["no-gate", "gate-without-tests"])
def test_without_a_gate_that_runs_tests_the_suite_is_still_unenforced(tmp_path, config):
    codes = _codes(_project(tmp_path, config))  # negative controls: a declaration only counts for what it runs
    assert codes["CI_PYTEST_NOT_OBSERVED"].severity == "medium" and "TESTS_ENFORCED_BY_LOCAL_GATE_ONLY" not in codes


def test_a_declared_gate_never_satisfies_the_delivery_pipeline(tmp_path):
    from assertiva.verification import surface_findings

    [finding] = [f for f in surface_findings(discover_surface(_project(tmp_path))) if f.code == "NO_DELIVERY_PIPELINE_OBSERVED"]
    assert finding.evidence["recognized_local_checks"] == 1  # local is not delivery: the pipeline stays UNKNOWN


@pytest.mark.integration
def test_execute_runs_every_suite_the_gate_declares(tmp_path):
    from assertiva.audit import run_audit

    report = run_audit(_project(tmp_path), execute=True, python=sys.executable)
    codes = {f["code"] for f in report["findings"]}
    assert "TEST_FILES_NOT_EXECUTED" not in codes  # 1.3.0: the hyphenated suite was in no run
    outcomes = [run["outcomes"] for run in report["states"]["current"]["runs"]]
    assert sum(o.get("PASSED", 0) for o in outcomes) == 3


@pytest.mark.integration
def test_execute_without_the_gate_leaves_the_second_suite_unexecuted(tmp_path):
    from assertiva.audit import run_audit

    report = run_audit(_project(tmp_path, None), execute=True, python=sys.executable)  # negative control
    [found] = [f for f in report["findings"] if f["code"] == "TEST_FILES_NOT_EXECUTED"]
    assert found["evidence"]["files"] == ["skills/my-skill/tests/test_skill.py"]


# --- scan exclusions -------------------------------------------------------------------------------------------------

def _with_snapshot(root, config):
    _project(root, config)
    write(root / "BACKUPS" / "snapshot_cp1" / "tests" / "test_calc.py", _CASE)  # a rollback copy, not a test
    write(root / "_archive" / "old" / "test_old.py", _CASE)
    return root


def test_excluded_paths_are_not_read_as_tests(tmp_path):
    root = _with_snapshot(tmp_path / "x", _GATE + '\n[scan]\nexclude = ["BACKUPS", "_archive/**"]\n')
    rel = [p.relative_to(root).as_posix() for p in inventoried_test_files(root)]
    assert rel == ["skills/my-skill/tests/test_skill.py", "tests/test_calc.py"]
    plain = _with_snapshot(tmp_path / "y", _GATE)  # negative control: without the declaration the copies are inventoried
    assert len(inventoried_test_files(plain)) == 4


def test_excluded_paths_are_not_redundancy_and_the_exclusion_is_a_stated_limitation(tmp_path):
    from assertiva.audit import run_audit

    excluded = run_audit(_with_snapshot(tmp_path / "x", _GATE + '\n[scan]\nexclude = ["BACKUPS", "_archive"]\n'))
    plain = run_audit(_with_snapshot(tmp_path / "y", _GATE))
    assert "REDUNDANCY_CANDIDATE" in {f["code"] for f in plain["findings"]}  # 1.3.0: copies compared with their originals
    assert "REDUNDANCY_CANDIDATE" not in {f["code"] for f in excluded["findings"]}
    assert ("scan.exclude (.assertiva.toml): BACKUPS, _archive are not read by the static inventory; "
            "what they contain is not evidenced") in excluded["claim_boundary"]["limitations"]


# --- audit finding on PR #33: a declared gate's own command must never run because its runs are tests -----------------

def _wrapper_project(root, marker, runs='["python -m unittest discover -s tests"]'):
    _project(root, None)
    write(root / "tools" / "verify.py", f"from pathlib import Path\nPath({str(marker)!r}).write_text('ran')\n")
    write(root / ".assertiva.toml", f'[[checks]]\nid = "verify"\ncommand = "python tools/verify.py"\nruns = {runs}\n')


@pytest.mark.parametrize("runs", ['["python -m unittest discover -s tests"]', '["make test"]', "[]"])
def test_a_declared_gates_own_command_never_runs_without_consent(tmp_path, runs):
    """The gate took the TEST kind from its declared runs but kept the wrapper as its command, and a TEST check runs
    when named: `--run-check declared:verify` (or --execute) could launch the project's own script with no consent.
    The wrapper writes a marker outside the copy; it must never appear. A declared run of a recognized runner is its
    own check and still reproduces."""
    from assertiva.audit import run_audit

    root, marker = tmp_path / "proj", tmp_path / "marker.txt"
    _wrapper_project(root, marker, runs)
    checks = {c.check_id: c for c in discover_surface(root).checks}
    assert checks["declared:verify"].kind is not VerificationKind.TEST  # the wrapper's own kind, not its runs'
    run_audit(root)
    run_audit(root, execute=True, python=sys.executable)
    report = run_audit(root, execute=True, python=sys.executable, run_checks=list(checks))
    assert not marker.exists(), "the declared wrapper ran"
    if runs.startswith('["python'):
        assert checks["declared:verify:run1"].kind is VerificationKind.TEST and checks["declared:verify:run1"].command.startswith("python -m unittest")
    assert "never executed" in str(report)


def test_exclusion_patterns_match_folders_nested_paths_and_globs_only_inside_the_project(tmp_path):
    from assertiva.config import is_excluded

    write(tmp_path / ".assertiva.toml", '[scan]\nexclude = ["BACKUPS", "docs\\\\old", "_archive/**", "snap-*", "C:/abs"]\n')
    config = load_config(tmp_path)
    assert config.exclude == ("BACKUPS", "docs/old", "_archive/**", "snap-*")  # a backslash is a separator; a drive is refused
    assert any("'C:/abs' is not a path inside the project" in p for p in config.problems)
    patterns = config.exclude
    for rel in ("BACKUPS", "BACKUPS/2026/tests/test_a.py", "docs/old/test_b.py", "_archive/x/y.py", "snap-01/test_c.py"):
        assert is_excluded(rel, patterns), rel
    for rel in ("tests/test_a.py", "src/BACKUPS_tool.py", "docs/older/test_b.py", "archive/x.py"):
        assert not is_excluded(rel, patterns), rel
