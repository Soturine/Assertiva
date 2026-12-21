"""Collection errors that only say the unprepared environment lacks third-party modules are attributed to it.

Found in the SotuHire dogfood (2026-11-14): with the Python environment not prepared (no provision consent), 47 test
files failed to import `fastapi`, `streamlit` or `docx`, all declared by the project. The audit reported
ENVIRONMENT_NOT_PREPARED (info) next to NATIVE_COLLECTION_ERRORS (high) without connecting them, so the
collection errors read as a test or product failure.
"""

from types import SimpleNamespace

from assertiva.audit import environment_collection_cause
from assertiva.report_narrative import NARRATIVE


def _run(causes: dict[str, str]):
    details = {node: {"cause": cause, "kind": "IMPORT_FAILURE" if "Module" in cause or "Import" in cause else "SYNTAX_ERROR"}
               for node, cause in causes.items()}
    return SimpleNamespace(collection_errors=list(causes), metadata={"collection_error_details": details})


BLOCKED_ENV = [SimpleNamespace(step_id="python-env", status="BLOCKED")]
MISSING = {
    "tests/test_api.py": "ModuleNotFoundError: No module named 'fastapi'",
    "tests/test_ui.py": "ModuleNotFoundError: No module named 'streamlit'",
    "tests/test_export.py": "ModuleNotFoundError: No module named 'docx'",
    "tests/test_api_two.py": "ModuleNotFoundError: No module named 'fastapi.testclient'",
}


def test_missing_third_party_modules_with_an_unprepared_environment_are_the_environment(tmp_path):
    cause = environment_collection_cause([_run(MISSING)], BLOCKED_ENV, tmp_path)
    assert cause is not None
    assert cause["origin"] == "ENVIRONMENT"
    assert cause["count"] == 4 and cause["of"] == 4
    assert cause["missing_modules"] == {"fastapi": 2, "docx": 1, "streamlit": 1}
    assert cause["unprepared_steps"] == ["python-env"]


def test_a_prepared_environment_leaves_the_errors_undecided(tmp_path):
    assert environment_collection_cause([_run(MISSING)], [], tmp_path) is None


def test_a_missing_module_that_is_the_projects_own_package_is_not_the_environment(tmp_path):
    (tmp_path / "fastapi").mkdir()  # the project ships a package with that name: a path or product problem
    assert environment_collection_cause([_run(MISSING)], BLOCKED_ENV, tmp_path) is None
    (tmp_path / "fastapi").rmdir()
    (tmp_path / "src" / "docx").mkdir(parents=True)
    assert environment_collection_cause([_run(MISSING)], BLOCKED_ENV, tmp_path) is None


def test_another_kind_of_collection_error_keeps_the_errors_undecided(tmp_path):
    mixed = {**MISSING, "tests/test_broken.py": "SyntaxError: invalid syntax"}
    assert environment_collection_cause([_run(mixed)], BLOCKED_ENV, tmp_path) is None


def test_the_recommendation_has_a_localized_template():
    english = {en for en, _ in NARRATIVE}
    assert any(text.startswith("all {n} collection errors are third-party modules missing") for text in english)


def test_the_audit_attributes_them_end_to_end(tmp_path, capsys):
    # Through the CLI, as the SotuHire run did: Finding is frozen, so the wiring must replace it (the first version
    # of this fix assigned to it and crashed the whole audit; only the helper above was tested then).
    import json
    import sys

    import pytest

    from assertiva import cli

    root = tmp_path / "p"
    (root / "tests").mkdir(parents=True)
    (root / "requirements.txt").write_text("assertiva-missing-thirdparty-xyz==1.0\n", encoding="utf-8")
    (root / "pyproject.toml").write_text("[tool.pytest.ini_options]\ntestpaths = ['tests']\n", encoding="utf-8")
    (root / "tests" / "test_uses_dependency.py").write_text(
        "import assertiva_missing_thirdparty_xyz\n\n\ndef test_dependency():\n    assert assertiva_missing_thirdparty_xyz\n",
        encoding="utf-8")
    code = cli.main(["audit", str(root), "--execute", "--python", sys.executable, "--output", "json"])
    report = json.loads(capsys.readouterr().out)
    codes = {f["code"]: f for f in report["findings"]}
    if "NATIVE_COLLECTION_ERRORS" not in codes:
        pytest.skip("the pytest runner did not run in this environment; nothing to attribute")
    assert code == 0 and "ENVIRONMENT_NOT_PREPARED" in codes
    collection = codes["NATIVE_COLLECTION_ERRORS"]
    assert collection["evidence"]["dominant_cause"]["origin"] == "ENVIRONMENT"
    assert collection["evidence"]["dominant_cause"]["missing_modules"] == {"assertiva_missing_thirdparty_xyz": 1}
    assert collection["recommendation"].startswith("all 1 collection errors are third-party modules missing")


def test_a_unittest_project_gets_the_same_attribution(tmp_path):
    """Found in the VozNativa dogfood (2026-12-20): a unittest project whose interpreter lacks a declared dependency
    (PyYAML) had 61 load errors and no cause. The unittest adapter kept the loader's message under ``load_errors``
    only, so the attribution, which reads ``collection_error_details``, never saw it."""
    import sys

    from assertiva.adapters.unittest_native import UnittestAdapter

    project = tmp_path / "p"
    (project / "tests").mkdir(parents=True)
    (project / "tests" / "test_config.py").write_text(
        "import unittest\nimport missing_dependency_xyz\n\nclass T(unittest.TestCase):\n    def test_x(self):\n"
        "        self.assertTrue(True)\n", encoding="utf-8")
    run = UnittestAdapter(python=sys.executable).run(project, args=["discover", "-s", "tests"])
    assert run.collection_errors == ["test_config"]
    cause = environment_collection_cause([run], BLOCKED_ENV, project)
    assert cause is not None and cause["missing_modules"] == {"missing_dependency_xyz": 1}


def test_a_long_import_traceback_keeps_the_exception_that_ended_it():
    """VozNativa dogfood: 21 of 61 unittest load errors had the missing-module line beyond the first 1000 characters
    of the loader's traceback (a deep import chain), so it was cut and the attribution saw another line."""
    from assertiva.adapters._unittest_evidence import _message

    frames = "".join(f'  File "pkg/module_{i}.py", line {i}, in <module>\n    from pkg import module_{i + 1}\n'
                     for i in range(30))
    err = ImportError("Failed to import test module: test_deep\nTraceback (most recent call last):\n" + frames
                      + "ModuleNotFoundError: No module named 'missing_dependency_xyz'\n")
    message = _message((ImportError, err, None))
    assert len(message) <= 1000
    assert message.startswith("ImportError: Failed to import test module: test_deep")
    assert message.rstrip().endswith("No module named 'missing_dependency_xyz'")


def test_failing_tests_most_of_which_lack_a_third_party_module_are_attributed_with_their_count(tmp_path):
    """VozNativa dogfood: 404 of 482 failing invocations (setUpClass and imports inside tests) said
    "No module named 'yaml'" with no file and line, so grouping by raise site never named the cause."""
    from assertiva.audit import environment_failure_cause
    from assertiva.models import Outcome

    def inv(message, outcome=Outcome.ERROR):
        return SimpleNamespace(outcome=outcome, message=message)

    missing = [inv("ModuleNotFoundError: No module named 'yaml'") for _ in range(3)]
    other = [inv("AssertionError: 3 != 4", Outcome.FAILED)]
    run = SimpleNamespace(invocations=[*missing, *other, inv(None, Outcome.PASSED)], mode="execute")
    cause = environment_failure_cause([run], BLOCKED_ENV, tmp_path)
    assert cause["origin"] == "ENVIRONMENT" and cause["count"] == 3 and cause["of"] == 4
    assert cause["missing_modules"] == {"yaml": 3}
    # a prepared environment, a minority, or the project's own package decide nothing
    assert environment_failure_cause([run], [], tmp_path) is None
    minority = SimpleNamespace(invocations=[missing[0], *other * 2], mode="execute")
    assert environment_failure_cause([minority], BLOCKED_ENV, tmp_path) is None
    (tmp_path / "yaml").mkdir()
    assert environment_failure_cause([run], BLOCKED_ENV, tmp_path) is None
