"""Built/installed artifact qualification: a green source tree is not a working package."""

import re
import sys
from pathlib import Path

import pytest

from assertiva.adapters.python_package import PythonPackageAdapter
from assertiva.candidate import DeltaState, QualificationCheck, StageStatus
from assertiva.improve import discard_session, qualify_candidate, start_improve

from conftest import write

pytestmark = pytest.mark.artifact

ADAPTER = PythonPackageAdapter(python=sys.executable)
PYPROJECT = """[build-system]
requires = ["setuptools>=61"]
build-backend = "setuptools.build_meta"

[project]
name = "greet"
version = "0.1.0"
{extra_project}
[tool.setuptools]
packages = {packages}
{package_data}
[tool.pytest.ini_options]
testpaths = ["tests"]
"""
WITH_DATA = '[tool.setuptools.package-data]\ngreet = ["templates/*.txt"]\n'


def make_package(root, *, package_data=True, packages='["greet"]', extra_project="", subpackage=False):
    write(root / "pyproject.toml", PYPROJECT.format(packages=packages, package_data=WITH_DATA if package_data else "", extra_project=extra_project))
    init = "from importlib import resources\n"
    if subpackage:
        init += "from greet.text import shout\n"
        write(root / "greet" / "text" / "__init__.py", "def shout(s):\n    return s.upper()\n")
    init += "\ndef hello():\n    return resources.files('greet').joinpath('templates/hello.txt').read_text().strip()\n"
    write(root / "greet" / "__init__.py", init)
    write(root / "greet" / "templates" / "hello.txt", "hi\n")
    write(root / "tests" / "test_greet.py", "from greet import hello\n\ndef test_hello():\n    assert hello() == 'hi'\n")
    return root


def check(evidence, name):
    return next(c for c in evidence.checks if c.name == name)


def test_complete_package_is_qualified_from_the_installed_artifact(tmp_path):
    evidence = ADAPTER.qualify(make_package(tmp_path / "ok"))
    assert evidence.status is StageStatus.PASS, evidence
    assert evidence.artifact.endswith(".whl") and re.fullmatch(r"[0-9a-f]{64}", evidence.sha256)
    assert [c.name for c in evidence.checks] == ["build", "install", "import", "tests", "dependency_closure"]
    assert all(c.status is StageStatus.PASS for c in evidence.checks)
    assert "site-packages" in check(evidence, "import").detail
    assert any("sdist" in item for item in evidence.limitations)  # only the wheel was verified


def test_source_tree_green_but_wheel_missing_package_data_fails(tmp_path):
    from assertiva.adapters.pytest_native import PytestNativeAdapter

    root = make_package(tmp_path / "nodata", package_data=False)
    assert PytestNativeAdapter(python=sys.executable).run(root).status is StageStatus.PASS  # SOURCE_TREE_PASS
    evidence = ADAPTER.qualify(root)
    assert evidence.status is StageStatus.FAIL  # INSTALLED_ARTIFACT_FAIL
    assert check(evidence, "tests").status is StageStatus.FAIL
    assert "greet/templates/hello.txt" in evidence.omitted_files


def test_installed_import_failure_is_detected(tmp_path):
    evidence = ADAPTER.qualify(make_package(tmp_path / "sub", subpackage=True))  # greet.text not packaged
    assert evidence.status is StageStatus.FAIL
    assert check(evidence, "import").status is StageStatus.FAIL


def test_build_failure_is_fail(tmp_path):
    root = make_package(tmp_path / "badbuild")
    (root / "pyproject.toml").write_text("[build-system]\nrequires = ['setuptools']\nbuild-backend = 'setuptools.build_meta'\n[project]\nname = 'greet'\nversion = 'not a version'\n", encoding="utf-8")
    evidence = ADAPTER.qualify(root)
    assert evidence.status is StageStatus.FAIL
    assert [c.name for c in evidence.checks] == ["build"]


def test_install_failure_is_fail(tmp_path):
    evidence = ADAPTER.qualify(make_package(tmp_path / "noinstall", extra_project='requires-python = ">=99"\n'))
    assert evidence.status is StageStatus.FAIL
    assert check(evidence, "install").status is StageStatus.FAIL


def test_missing_interpreter_is_blocked(tmp_path):
    evidence = PythonPackageAdapter(python=str(tmp_path / "missing-python")).qualify(make_package(tmp_path / "x"))
    assert evidence.status is StageStatus.BLOCKED


def test_project_without_packaging_is_not_supported(tmp_path, calc_project):
    from assertiva.verification import SupportLevel

    assert ADAPTER.supports(calc_project) is SupportLevel.UNSUPPORTED


def test_unsupported_project_leaves_stage_not_run(calc_project):
    session = start_improve(calc_project, python=sys.executable)
    try:
        q = qualify_candidate(session).qualification
    finally:
        discard_session(session)
    stage = next(s for s in q.checks if s.check is QualificationCheck.BUILD_AND_ARTIFACT)
    assert stage.status is StageStatus.NOT_RUN


def test_candidate_fixing_the_artifact_is_an_improvement(tmp_path):
    root = make_package(tmp_path / "proj", package_data=False)
    session = start_improve(root, python=sys.executable)
    try:
        (session.workspace / "pyproject.toml").write_text(
            (session.workspace / "pyproject.toml").read_text(encoding="utf-8") + WITH_DATA, encoding="utf-8"
        )
        q = qualify_candidate(session).qualification
    finally:
        discard_session(session)
    stage = next(s for s in q.checks if s.check is QualificationCheck.BUILD_AND_ARTIFACT)
    assert stage.status is StageStatus.PASS
    assert "greet-0.1.0" in stage.summary and ".whl" in stage.summary
    assert next(d for d in q.metric_deltas if d.name == "artifact_qualified").state is DeltaState.IMPROVED


def test_candidate_breaking_the_artifact_fails_the_stage(tmp_path):
    root = make_package(tmp_path / "proj2")
    session = start_improve(root, python=sys.executable)
    try:
        text = (session.workspace / "pyproject.toml").read_text(encoding="utf-8").replace(WITH_DATA, "")
        (session.workspace / "pyproject.toml").write_text(text, encoding="utf-8")
        q = qualify_candidate(session).qualification
    finally:
        discard_session(session)
    stage = next(s for s in q.checks if s.check is QualificationCheck.BUILD_AND_ARTIFACT)
    assert stage.status is StageStatus.FAIL
    assert next(d for d in q.metric_deltas if d.name == "artifact_qualified").state is DeltaState.REGRESSED
    assert not q.ready_for_review


def test_audit_execute_reports_source_green_artifact_red(tmp_path, capsys):
    import json

    from assertiva import cli
    from assertiva.workspace import tree_fingerprint

    root = make_package(tmp_path / "audited", package_data=False)
    before = tree_fingerprint(root)
    cli.main(["audit", str(root), "--execute", "--python", sys.executable, "--output", "json"])
    report = json.loads(capsys.readouterr().out)
    assert tree_fingerprint(root) == before
    assert report["states"]["current"]["runs"][0]["status"] == "PASS"  # source tree green
    codes = {f["code"] for f in report["findings"]}
    assert {"ARTIFACT_QUALIFICATION_FAILED", "ARTIFACT_OMITS_SOURCE_FILES"} <= codes
    assert any("greet-0.1.0" in item for item in report["claim_boundary"]["not_evidenced"])
    assert 'id="artifact-evidence"' in open(report["report_path"], encoding="utf-8").read()


def test_target_interpreter_with_inherited_site_dirs_keeps_its_dependencies(tmp_path):
    """Found by dogfooding: deps visible to the target only via an extra site dir were lost."""
    import subprocess

    import pytest
    import setuptools

    venv = tmp_path / "target-env"
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(venv)], check=True)
    target = venv / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    site = subprocess.run([str(target), "-c", "import sysconfig; print(sysconfig.get_paths()['purelib'])"], capture_output=True, text=True).stdout.strip()
    # pytest/setuptools reach this interpreter only through extra site directories
    # (wherever they are installed for the interpreter running this test).
    inherited = dict.fromkeys(str(Path(m.__file__).resolve().parents[1]) for m in (pytest, setuptools))
    (Path(site) / "inherited.pth").write_text("\n".join(inherited) + "\n")
    evidence = PythonPackageAdapter(python=str(target)).qualify(make_package(tmp_path / "pkg"))
    assert check(evidence, "tests").status is StageStatus.PASS, evidence


def _traced_commands(tmp_path, action):
    import json

    from assertiva import process

    process.TRACE_PATH = tmp_path / "trace.jsonl"
    try:
        action()
    finally:
        process.TRACE_PATH = None
    return [
        json.loads(line)["command"] for line in (tmp_path / "trace.jsonl").read_text(encoding="utf-8").splitlines()
        if json.loads(line)["event"] == "command_start"
    ]


def test_artifact_environment_is_created_without_bootstrapping_pip(tmp_path):
    """Cost guard: the install still happens (other tests prove it); pip is not re-bootstrapped per venv."""
    commands = _traced_commands(tmp_path, lambda: ADAPTER.qualify(make_package(tmp_path / "fast")))
    venvs = [c for c in commands if c[1:3] == ["-m", "venv"]]
    assert venvs and all("--without-pip" in c for c in venvs)
    assert any(c[1:3] == ["-m", "pip"] and "--python" in c and "install" in c for c in commands)


def test_interpreter_capability_probes_are_cached(tmp_path):
    from assertiva import process

    root = make_package(tmp_path / "twice")

    def one_run_qualifying_twice():
        with process.run_scope():  # a fresh run: probes really happen here, once each
            ADAPTER.qualify(root)
            ADAPTER.qualify(root)

    commands = _traced_commands(tmp_path, one_run_qualifying_twice)
    probes = [c for c in commands if c[1] == "-c" and c[2].startswith("import ") and "\n" not in c[2]]
    assert probes  # capabilities were probed...
    assert len(probes) == len({(c[0], c[2]) for c in probes})  # ...once per interpreter


# --- dependency closure: target-env compatibility is not a declared-dependency proof ----

def closure_package(root, imports, declared=(), submodule=False):
    deps = "dependencies = [" + ", ".join(f'"{d}"' for d in declared) + "]\n"
    make_package(root, extra_project=deps)
    body = "".join(f"import {m}\n" for m in imports)
    if submodule:
        write(root / "greet" / "extras.py", body)  # only a submodule imports it
    else:
        init = (root / "greet" / "__init__.py").read_text(encoding="utf-8")
        write(root / "greet" / "__init__.py", body + init)
    return root


def test_undeclared_host_dependency_is_a_closure_failure(tmp_path):
    evidence = ADAPTER.qualify(closure_package(tmp_path / "undeclared", ["yaml"]))
    assert check(evidence, "tests").status is StageStatus.PASS  # works in the target environment...
    closure = check(evidence, "dependency_closure")
    assert closure.status is StageStatus.FAIL and "yaml" in closure.detail  # ...but not for someone installing the wheel
    assert evidence.fidelity["ARTIFACT_TARGET_ENV_COMPATIBILITY"] == "PASS"
    assert evidence.fidelity["DECLARED_DEPENDENCY_CLOSURE"] == "FAIL"
    assert evidence.status is StageStatus.FAIL


def test_undeclared_import_in_a_submodule_is_found(tmp_path):
    evidence = ADAPTER.qualify(closure_package(tmp_path / "lazy", ["yaml"], submodule=True))
    assert check(evidence, "dependency_closure").status is StageStatus.FAIL


def test_declared_dependency_closes(tmp_path):
    evidence = ADAPTER.qualify(closure_package(tmp_path / "declared", ["yaml"], declared=["PyYAML>=6"]))
    assert check(evidence, "dependency_closure").status is StageStatus.PASS, evidence
    assert evidence.status is StageStatus.PASS


def test_a_dependency_declared_in_an_optional_extra_is_not_missing(tmp_path):
    """DG-ENG-M4-04: a module only an extra provides was reported as provided by no declared dependency."""
    root = closure_package(tmp_path / "extra", ["yaml"], submodule=True)
    text = (root / "pyproject.toml").read_text(encoding="utf-8")
    write(root / "pyproject.toml", text.replace("dependencies = []\n", 'dependencies = []\n[project.optional-dependencies]\nyamlx = ["PyYAML>=6"]\n'))
    closure = check(ADAPTER.qualify(root), "dependency_closure")
    assert closure.status is StageStatus.PASS, closure
    assert "yaml only with the optional extra(s) yamlx" in closure.detail


def with_extras(root, **extras):
    text = (root / "pyproject.toml").read_text(encoding="utf-8")
    listed = "".join(f'{name} = ["{requirement}"]\n' for name, requirement in extras.items())
    write(root / "pyproject.toml", text.replace("dependencies = []\n", "dependencies = []\n[project.optional-dependencies]\n" + listed))
    return root


def test_an_extra_that_is_not_installed_does_not_hide_the_one_that_provides_the_module(tmp_path):
    """One optional dependency absent from the target environment made every other extra count as declaring nothing."""
    root = closure_package(tmp_path / "extra-absent", ["yaml"], submodule=True)
    closure = check(ADAPTER.qualify(with_extras(root, yamlx="PyYAML>=6", cloud="assertiva-absent-xyz>=1")), "dependency_closure")
    assert closure.status is StageStatus.PASS, closure
    assert "yaml only with the optional extra(s)" in closure.detail


def test_control_an_absent_extra_does_not_excuse_an_undeclared_module(tmp_path):
    root = closure_package(tmp_path / "extra-absent-only", ["yaml"], submodule=True)
    closure = check(ADAPTER.qualify(with_extras(root, cloud="assertiva-absent-xyz>=1")), "dependency_closure")
    assert closure.status is StageStatus.FAIL and "yaml" in closure.detail
    assert "assertiva-absent-xyz" in closure.detail  # what could not be looked into is said


def test_a_module_neither_a_dependency_nor_an_extra_provides_still_fails(tmp_path):
    root = closure_package(tmp_path / "extra-other", ["yaml"], submodule=True)
    text = (root / "pyproject.toml").read_text(encoding="utf-8")
    write(root / "pyproject.toml", text.replace("dependencies = []\n", 'dependencies = []\n[project.optional-dependencies]\nnone = []\n'))
    closure = check(ADAPTER.qualify(root), "dependency_closure")
    assert closure.status is StageStatus.FAIL and "yaml" in closure.detail


def test_visible_sites_run_their_own_path_files(tmp_path):
    """DG-ENG-M4-05: a module importable only through a .pth inside a visible site (pywin32's pywintypes) was missing."""
    import subprocess
    from assertiva.adapters.python_package import visible_sites_pth

    site, hidden = tmp_path / "site", tmp_path / "hidden"
    write(hidden / "pth_only_module.py", "VALUE = 7\n")
    write(site / "provider.pth", f"{hidden}\n")
    venv = tmp_path / "venv"
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(venv)], check=True)
    python = venv / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    purelib = subprocess.run([str(python), "-c", "import sysconfig; print(sysconfig.get_paths()['purelib'])"],
                             capture_output=True, text=True, check=True).stdout.strip()
    Path(purelib, "visible.pth").write_text(visible_sites_pth([str(site)]), encoding="utf-8")
    done = subprocess.run([str(python), "-c", "import pth_only_module; print(pth_only_module.VALUE)"], capture_output=True, text=True)
    assert (done.returncode, done.stdout.strip()) == (0, "7"), done.stderr


def test_declared_dependency_unavailable_offline_is_unknown_not_pass(tmp_path):
    evidence = ADAPTER.qualify(closure_package(tmp_path / "missing", [], declared=["definitely-not-installed-pkg>=1"]))
    closure = check(evidence, "dependency_closure")
    assert closure.status is StageStatus.UNKNOWN and "definitely-not-installed-pkg" in closure.detail
    assert evidence.status is StageStatus.UNKNOWN


def effectful_package(root, marker):
    """A package whose `__main__` (unguarded) and one submodule act when imported: they write ``marker``."""
    closure_package(root, [])
    act = f"from pathlib import Path\nPath({str(marker)!r}).write_text('ran', encoding='utf-8')\n"
    write(root / "greet" / "__main__.py", act + "raise SystemExit(0)\n")
    write(root / "greet" / "effect.py", act)
    return root


def test_closure_check_reads_modules_without_importing_them(tmp_path):
    # AX-E01: importing a module runs it; the closure check must not invoke the program or any module's top level
    marker = tmp_path / "ran.txt"
    evidence = ADAPTER.qualify(effectful_package(tmp_path / "effectful", marker))
    closure = check(evidence, "dependency_closure")
    assert not marker.exists(), "the closure check executed package code"
    assert closure.status is StageStatus.PASS, closure
    assert "without importing" in closure.detail


def test_closure_check_still_finds_an_undeclared_import_in_an_entry_point(tmp_path):
    root = closure_package(tmp_path / "main-dep", [])
    write(root / "greet" / "__main__.py", "import yaml\nraise SystemExit(0)\n")
    closure = check(ADAPTER.qualify(root), "dependency_closure")
    assert closure.status is StageStatus.FAIL and "yaml" in closure.detail


def test_optional_and_type_checking_imports_are_not_closure_failures(tmp_path):
    root = closure_package(tmp_path / "optional", [])
    write(root / "greet" / "fast.py", "try:\n    import definitely_absent_accelerator\nexcept ImportError:\n"
                                       "    definitely_absent_accelerator = None\n"
                                       "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    import definitely_absent_types\n"
                                       "def lazy():\n    import definitely_absent_lazy\n")
    closure = check(ADAPTER.qualify(root), "dependency_closure")
    assert closure.status is StageStatus.PASS, closure


def test_version_guarded_import_follows_the_target_interpreter(tmp_path):
    root = closure_package(tmp_path / "guarded", [])
    write(root / "greet" / "compat.py", "import sys\nif sys.version_info >= (3, 0):\n    import json\nelse:\n"
                                         "    import definitely_absent_backport\n")
    closure = check(ADAPTER.qualify(root), "dependency_closure")
    assert closure.status is StageStatus.PASS, closure


def test_undecidable_conditional_import_is_unknown_not_pass(tmp_path):
    root = closure_package(tmp_path / "undecidable", [])
    write(root / "greet" / "plugin.py", "import os\nif os.environ.get('GREET_PLUGIN'):\n    import definitely_absent_plugin\n")
    closure = check(ADAPTER.qualify(root), "dependency_closure")
    assert closure.status is StageStatus.UNKNOWN and "definitely_absent_plugin" in closure.detail


def test_fidelity_states_what_was_and_was_not_verified(tmp_path):
    evidence = ADAPTER.qualify(make_package(tmp_path / "fid"))
    assert evidence.fidelity == {
        "ARTIFACT_SOURCE_ISOLATION": "PASS",
        "ARTIFACT_TARGET_ENV_COMPATIBILITY": "PASS",
        "DECLARED_DEPENDENCY_CLOSURE": "PASS",
        "CLEAN_INSTALL": "NOT_RUN",
        "SDIST": "NOT_RUN",
    }


def test_report_states_artifact_fidelity_dimensions(tmp_path, capsys):
    import json

    from assertiva import cli

    root = closure_package(tmp_path / "rep", ["yaml"])
    cli.main(["audit", str(root), "--execute", "--python", sys.executable, "--output", "json"])
    report = json.loads(capsys.readouterr().out)
    [artifact] = report["states"]["current"]["artifacts"]
    assert artifact["fidelity"]["DECLARED_DEPENDENCY_CLOSURE"] == "FAIL"
    html = open(report["report_path"], encoding="utf-8").read()
    assert "declared dependency closure FAIL" in html and "sdist NOT_RUN" in html


# --- AXF-VN-04: a unittest project's tests run against the installed wheel by its own runner -----------------------

UNITTEST_PYPROJECT = """[build-system]
requires = ["setuptools>=61"]
build-backend = "setuptools.build_meta"

[project]
name = "tally"
version = "0.1.0"

[tool.setuptools]
packages = {packages}
"""


def _unittest_package(root, packages='["tally", "tally.parts"]', test_imports_package=True):
    write(root / "pyproject.toml", UNITTEST_PYPROJECT.format(packages=packages))
    write(root / "tally" / "__init__.py", "from tally.parts import total\n")
    write(root / "tally" / "parts" / "__init__.py", "def total(xs):\n    return sum(xs)\n")
    write(root / "tests" / "__init__.py", "")
    body = ("import unittest\nfrom tally import total\n\nclass T(unittest.TestCase):\n    def test_total(self):\n"
            "        self.assertEqual(total([1, 2]), 3)\n") if test_imports_package else (
            "import unittest\n\nclass T(unittest.TestCase):\n    def test_nothing(self):\n        self.assertTrue(True)\n")
    write(root / "tests" / "test_tally.py", body)
    write(root / ".github" / "workflows" / "ci.yml",
          "on: push\njobs:\n  t:\n    runs-on: ubuntu-latest\n    steps:\n      - run: python -m unittest discover -s tests -t .\n")
    return root


def test_unittest_tests_run_against_the_installed_wheel_and_prove_it(tmp_path):
    evidence = ADAPTER.qualify(_unittest_package(tmp_path / "p"))
    tests = next(c for c in evidence.checks if c.name == "tests")
    assert tests.status is StageStatus.PASS, tests.detail
    assert "runner unittest" in tests.detail and "code identity INSTALLED_ARTIFACT" in tests.detail
    assert "assertiva_unittest_evidence" in tests.command


def test_negative_control_a_wheel_missing_a_subpackage_fails_while_the_tree_passes(tmp_path):
    from assertiva.adapters.unittest_native import UnittestAdapter

    root = _unittest_package(tmp_path / "p", packages='["tally"]')  # tally.parts is left out of the wheel
    assert UnittestAdapter(python=sys.executable).run(root).status is StageStatus.PASS  # the source tree is green
    evidence = ADAPTER.qualify(root)
    assert evidence.status is StageStatus.FAIL
    failed = [c.name for c in evidence.checks if c.status is StageStatus.FAIL]
    assert failed == ["import"]  # the broken wheel is caught before its tests could pass from the source tree


def test_green_tests_that_never_import_the_wheel_do_not_qualify_it(tmp_path):
    evidence = ADAPTER.qualify(_unittest_package(tmp_path / "p", test_imports_package=False))
    tests = next(c for c in evidence.checks if c.name == "tests")
    assert tests.status is StageStatus.UNKNOWN and "code identity UNKNOWN" in tests.detail
    assert any("did not provably import the installed artifact" in lim for lim in evidence.limitations)
    assert evidence.status is not StageStatus.PASS


def test_pytest_runs_against_the_wheel_are_now_tied_to_it(tmp_path):
    """Before v1.0 the installed run's identity was always UNKNOWN (the observer could not know the wheel's names)."""
    make_package(tmp_path / "p")
    evidence = ADAPTER.qualify(tmp_path / "p")
    tests = next(c for c in evidence.checks if c.name == "tests")
    assert "runner pytest-native" in tests.detail and "code identity INSTALLED_ARTIFACT" in tests.detail, tests.detail


def test_negative_control_only_the_tests_against_the_wheel_see_a_lazy_import_break(tmp_path):
    """The import probe passes (the top level imports); the tests run by unittest against the wheel fail."""
    from assertiva.adapters.unittest_native import UnittestAdapter

    root = _unittest_package(tmp_path / "p", packages='["tally"]')
    write(root / "tally" / "__init__.py", "def total(xs):\n    from tally.parts import total as inner\n    return inner(xs)\n")
    assert UnittestAdapter(python=sys.executable).run(root).status is StageStatus.PASS  # the source tree is green
    evidence = ADAPTER.qualify(root)
    checks = {c.name: c.status for c in evidence.checks}
    assert checks["import"] is StageStatus.PASS and checks["tests"] is StageStatus.FAIL
    assert evidence.status is StageStatus.FAIL


def test_the_artifact_environment_is_the_venv_directory_not_its_interpreters_target(tmp_path):
    """Found by the VozNativa dogfood on Linux: a venv's python is a symlink to the base interpreter, so resolving it
    named the base installation and every module installed in the venv looked foreign (identity MISMATCH)."""
    import os

    from assertiva.adapters.python_package import venv_root_of

    base = tmp_path / "usr" / "bin"
    base.mkdir(parents=True)
    (base / "python3").write_text("", encoding="utf-8")
    venv_bin = tmp_path / "venv" / "bin"
    venv_bin.mkdir(parents=True)
    try:
        os.symlink(base / "python3", venv_bin / "python")
    except OSError:
        pytest.skip("this machine cannot create symbolic links")
    assert Path(venv_root_of(venv_bin / "python")) == (tmp_path / "venv").resolve()
