"""AXF-FTD-01 / AXF-DV-02: the mutation baseline and every mutant run the tests in the runner context of the audit's
execution run (its declared or inferred invocations, start and top-level directories), not a command rebuilt from
the project root. Failing before (1.1.0 at 8ff4048): a file in a plain ``tests/`` folder whose module imports a
sibling helper failed to import (no mutant ran), and suites declared only in CI (``discover -s scripts/tests``) were
not found from the root (0 tests). Controls: package layouts keep their dotted commands; pytest keeps its command."""

from __future__ import annotations

import os
import subprocess
import sys

import pytest

from assertiva.adapters import cosmic_ray
from assertiva.adapters.mutation import run_mutation_tool
from assertiva.models import MutantStatus as S

from conftest import write

CASE = ("import sys\nimport unittest\nfrom pathlib import Path\n\n"
        "sys.path.insert(0, str(Path(__file__).resolve().parents[{depth}]))\n"
        "from calc import discount  # noqa: E402\n"
        "from helper import make_order  # noqa: E402  (found only with this folder on sys.path, as under discover -s)\n\n"
        "class DiscountTests(unittest.TestCase):\n"
        "    def test_ten_percent(self):\n        self.assertEqual(90.0, discount(make_order(100)['total'], 0.1))\n\n"
        "    def test_rate_above_one_is_refused(self):\n        with self.assertRaises(ValueError):\n            discount(100, 1.5)\n")
CALC = "def discount(total, rate):\n    if rate < 0 or rate > 1:\n        raise ValueError('rate out of range')\n    return round(total * (1 - rate), 2)\n"
HELPER = "def make_order(total):\n    return {'total': total}\n"


def sibling_helper(root):
    """The PR #14 reproducer: a non-package tests/ folder, a module importing its sibling helper by bare name."""
    write(root / "calc.py", CALC)
    write(root / "tests" / "helper.py", HELPER)
    write(root / "tests" / "test_calc.py", CASE.format(depth=1))
    return root


def declared_suites(root):
    """Derivanta's shape: two suites in non-package folders that only CI names (discover -s DIR per suite); the root
    discovery of 1.1.0's mutation command finds none of them."""
    write(root / "calc.py", CALC)
    for suite, depth in (("scripts/tests", 2), ("benchmarks/agent/tests", 3)):
        write(root / suite / "helper.py", HELPER)
        write(root / suite / "test_calc.py", CASE.format(depth=depth))
    write(root / ".github" / "workflows" / "ci.yml",
          "name: ci\non: [push]\njobs:\n  test:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/checkout@v4\n"
          "      - run: python -m unittest discover -s scripts/tests\n"
          "      - run: python -m unittest discover -s benchmarks/agent/tests\n")
    return root


def _run(argv, cwd, pythonpath=()):
    env = dict(os.environ)
    if pythonpath:
        env["PYTHONPATH"] = os.pathsep.join([str(cwd / p) for p in pythonpath] + ([env["PYTHONPATH"]] if env.get("PYTHONPATH") else []))
    return subprocess.run(argv, cwd=cwd, capture_output=True, text=True, env=env)


# --- planning (no mutation tool needed) ------------------------------------------------------------------------------

def test_a_selected_file_in_a_plain_folder_runs_with_that_folder_on_the_import_path(tmp_path):
    root = sibling_helper(tmp_path)
    [part] = cosmic_ray.test_plan(sys.executable, "unittest", ["tests/test_calc.py"], root)
    assert part["argv"][1:] == ["-m", "unittest", "--failfast", "test_calc"] and part["pythonpath"] == ["tests"]
    done = _run(part["argv"], root, part["pythonpath"])
    assert done.returncode == 0 and "Ran 2 tests" in done.stderr


def test_negative_control_the_1_1_0_command_cannot_import_the_sibling_helper(tmp_path):
    root = sibling_helper(tmp_path)
    old = cosmic_ray.test_command_for(sys.executable, "unittest", ["tests/test_calc.py"], root)
    done = _run(old, root)
    assert done.returncode != 0 and "helper" in done.stderr


def test_declared_suites_are_the_plan_and_root_discovery_finds_none_of_them(tmp_path):
    root = declared_suites(tmp_path)
    parts = cosmic_ray.test_plan(sys.executable, "unittest", [], root)
    assert [p["argv"][3:] for p in parts] == [["discover", "--failfast", "-s", "scripts/tests"],
                                              ["discover", "--failfast", "-s", "benchmarks/agent/tests"]]
    assert all("ci.yml" in p["label"] for p in parts)
    assert all("Ran 2 tests" in _run(p["argv"], root).stderr for p in parts)
    root_discovery = _run([sys.executable, "-m", "unittest", "discover", "--failfast"], root)  # 1.1.0's command
    assert "Ran 0 tests" in root_discovery.stderr


def test_a_file_is_named_from_the_suite_that_holds_it(tmp_path):
    root = declared_suites(tmp_path)
    [part] = cosmic_ray.test_plan(sys.executable, "unittest", ["benchmarks/agent/tests/test_calc.py"], root)
    assert part["argv"][-1] == "test_calc" and part["pythonpath"] == ["benchmarks/agent/tests"]
    assert _run(part["argv"], root, part["pythonpath"]).returncode == 0


def test_a_selected_declared_start_directory_keeps_its_declared_arguments(tmp_path):
    root = declared_suites(tmp_path)
    [part] = cosmic_ray.test_plan(sys.executable, "unittest", ["scripts/tests"], root)
    assert part["argv"][3:] == ["discover", "--failfast", "-s", "scripts/tests"] and not part["pythonpath"]


def test_overlapping_selections_run_once(tmp_path):
    root = sibling_helper(tmp_path)
    parts = cosmic_ray.test_plan(sys.executable, "unittest", ["tests", "tests/test_calc.py", "tests/"], root)
    assert len(parts) == 1 and parts[0]["argv"][-2:] == ["-s", "tests"]


def test_package_layouts_keep_their_dotted_commands(tmp_path):
    """AXF-VN-01 control: a package test folder is discovered from the root, so a file stays a dotted module."""
    write(tmp_path / "calc.py", CALC)
    write(tmp_path / "tests" / "__init__.py", "")
    write(tmp_path / "tests" / "test_calc.py", "import unittest\nfrom calc import discount\n\nclass T(unittest.TestCase):\n"
                                                "    def test_x(self):\n        self.assertEqual(discount(10, 0), 10)\n")
    [part] = cosmic_ray.test_plan(sys.executable, "unittest", ["tests/test_calc.py"], tmp_path)
    assert part["argv"] == cosmic_ray.test_command_for(sys.executable, "unittest", ["tests/test_calc.py"], tmp_path)
    assert part["argv"][-1] == "tests.test_calc" and not part["pythonpath"]


def test_pytest_keeps_its_command(tmp_path):
    [part] = cosmic_ray.test_plan("py", "pytest-native", ["tests/test_a.py"], tmp_path)
    assert part["argv"] == cosmic_ray.test_command_for("py", "pytest-native", ["tests/test_a.py"], tmp_path)


def test_django_uses_the_declared_manage_py(tmp_path):
    """Same defect class in another runner: the execution run used the declared ``src/manage.py``; 1.1.0's mutation
    command named ``manage.py`` at the root."""
    write(tmp_path / "src" / "manage.py", "import django\n")
    write(tmp_path / ".github" / "workflows" / "ci.yml", "name: ci\non: [push]\njobs:\n  t:\n    runs-on: ubuntu-latest\n"
          "    steps:\n      - run: python src/manage.py test\n")
    [part] = cosmic_ray.test_plan("py", "django", [], tmp_path)
    assert part["argv"][:3] == ["py", "src/manage.py", "test"] and "--failfast" in part["argv"]


def test_declared_suites_in_another_directory_are_recorded_not_run(tmp_path):
    root = declared_suites(tmp_path)
    write(root / ".github" / "workflows" / "ci.yml",
          "name: ci\non: [push]\njobs:\n  test:\n    runs-on: ubuntu-latest\n    steps:\n"
          "      - run: python -m unittest discover -s scripts/tests\n"
          "      - run: python -m unittest discover -s tests\n        working-directory: benchmarks/agent\n")
    context = cosmic_ray.runner_context(root, sys.executable, "unittest")
    assert len(context["parts"]) == 1 and context["not_reproduced"] and "benchmarks/agent" in context["not_reproduced"][0]


def test_the_plan_runner_stops_at_a_failing_part_and_refuses_an_empty_one(tmp_path):
    write(tmp_path / "ok" / "test_ok.py", "import unittest\nclass T(unittest.TestCase):\n    def test_x(self):\n        pass\n")
    write(tmp_path / "bad" / "test_bad.py", "import unittest\nclass T(unittest.TestCase):\n    def test_x(self):\n        self.fail('no')\n")
    (tmp_path / "empty").mkdir()
    out = tmp_path / "out"
    out.mkdir()

    def plan(*starts):
        parts = [{"argv": [sys.executable, "-m", "unittest", "discover", "-s", s], "pythonpath": [], "label": s, "counts_tests": True}
                 for s in starts]
        return _run(cosmic_ray.plan_command(sys.executable, parts, out), tmp_path)

    passing = plan("ok", "ok")
    assert passing.returncode == 0 and cosmic_ray.part_counts(passing) == [1, 1]
    failing = plan("ok", "bad", "ok")
    assert failing.returncode != 0 and cosmic_ray.part_counts(failing) == [1, 1]  # the third part never ran
    empty = plan("ok", "empty")
    assert empty.returncode == 5 and cosmic_ray.part_counts(empty) == [1, 0]


# --- real runs (Cosmic Ray) --------------------------------------------------------------------------------------------

def _mutation_python():
    python = os.environ.get("ASSERTIVA_MUTATION_PYTHON") or sys.executable
    if subprocess.run([python, "-c", "import cosmic_ray"], capture_output=True).returncode != 0:
        if os.environ.get("ASSERTIVA_REQUIRE_MUTATION"):
            pytest.fail("needs an interpreter with cosmic-ray (this one, or ASSERTIVA_MUTATION_PYTHON)")
        pytest.skip("needs an interpreter with cosmic-ray (this one, or ASSERTIVA_MUTATION_PYTHON)")
    return python


@pytest.mark.integration
def test_the_sibling_helper_file_selection_evaluates_mutants(tmp_path):
    run = run_mutation_tool(sibling_helper(tmp_path), _mutation_python(), ["calc.py"], tests=["tests/test_calc.py"])
    assert run.error is None, run.error
    assert run.config["baseline"]["tests_ran"] == 2 and run.config["runner_context"]["parts"][0]["pythonpath"] == ["tests"]
    assert run.count(S.KILLED) > 0 and run.evaluated == len(run.mutants) and run.finished is True


@pytest.mark.integration
def test_declared_suites_are_the_mutation_baseline(tmp_path):
    run = run_mutation_tool(declared_suites(tmp_path), _mutation_python(), ["calc.py"])
    assert run.error is None, run.error
    assert run.config["baseline"]["tests_ran_by_part"] == [2, 2] and run.config["runner_context"]["basis"] == "DECLARED"
    assert run.count(S.KILLED) > 0


@pytest.mark.integration
def test_a_declared_suite_that_runs_no_test_stops_before_any_mutant(tmp_path):
    root = declared_suites(tmp_path)
    for name in ("test_calc.py", "helper.py"):
        (root / "benchmarks" / "agent" / "tests" / name).unlink()
    write(root / "benchmarks" / "agent" / "tests" / "README.md", "moved\n")
    run = run_mutation_tool(root, _mutation_python(), ["calc.py"])
    assert run.stage == "selection" and "ran no test" in run.error and not run.mutants


@pytest.mark.integration
def test_a_baseline_failing_only_for_the_missing_git_history_says_so(tmp_path):
    """DG-12-06 (Derivanta 7462c09 dogfood): a test that reads the repository's Git state fails in the disposable copy,
    which never carries .git. The run still stops before any mutant; the error now names the cause."""
    root = sibling_helper(tmp_path)
    write(root / "tests" / "test_git.py", "import subprocess, unittest\n\nclass G(unittest.TestCase):\n"
          "    def test_head(self):\n        subprocess.run(['git', 'rev-parse', 'HEAD'], check=True, capture_output=True)\n")
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "add", "-A"], cwd=root, check=True)
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "x"], cwd=root, check=True)
    run = run_mutation_tool(root, _mutation_python(), ["calc.py"], tests=["tests/test_git.py"])
    assert run.stage == "baseline" and "no .git" in run.error and not run.mutants
    passing = run_mutation_tool(root, _mutation_python(), ["calc.py"], tests=["tests/test_calc.py"])
    assert passing.error is None and passing.count(S.KILLED) > 0  # the control: a selection without that test runs
