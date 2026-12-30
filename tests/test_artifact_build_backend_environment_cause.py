"""An artifact build that could not import its build backend is attributed to the environment.

Found in the VozNativa v0.10 dogfood (2026-11-18): with build isolation disabled in the environment
(``PIP_NO_BUILD_ISOLATION``, which pip reads as *disable*), ``pip wheel`` ran in the project interpreter, which had no
``setuptools``. The audit reported ARTIFACT_QUALIFICATION_FAILED (high) with "fix packaging" for a project whose own
package gate builds the same wheel: a false red with a misleading recommendation.
"""

from types import SimpleNamespace

from assertiva.adapters.python_package import PythonPackageAdapter, _build_failure
from assertiva.audit import _artifact_findings, environment_build_cause
from assertiva.models import ArtifactEvidence, StageStatus
from assertiva.process import CommandResult

BACKEND = 'exit 2 in 2.186s:   File "<frozen importlib._bootstrap>" | ModuleNotFoundError: No module named \'setuptools\''


def _check(detail: str):
    return SimpleNamespace(name="build wheel", status=StageStatus.FAIL, detail=detail)


def _current(*checks):
    artifact = SimpleNamespace(artifact=None, status=StageStatus.FAIL, checks=list(checks), omitted_files=[])
    return SimpleNamespace(artifacts=[artifact])


def test_missing_build_backend_is_the_environment(tmp_path):
    cause = environment_build_cause([_check(BACKEND)], tmp_path)
    assert cause is not None
    assert cause["origin"] == "ENVIRONMENT"
    assert cause["missing_build_backends"] == ["setuptools"]


def test_a_missing_project_module_is_not_decided(tmp_path):
    detail = "ModuleNotFoundError: No module named 'mypkg'"
    assert environment_build_cause([_check(detail)], tmp_path) is None


def test_a_backend_that_is_the_project_itself_is_not_decided(tmp_path):
    (tmp_path / "setuptools").mkdir()  # the project under audit is setuptools: its own import failed
    assert environment_build_cause([_check(BACKEND)], tmp_path) is None


def test_any_other_failure_leaves_it_undecided(tmp_path):
    other = "error: package directory 'src/mypkg' does not exist"
    assert environment_build_cause([_check(BACKEND), _check(other)], tmp_path) is None


def test_the_finding_carries_the_cause_and_a_matching_recommendation(tmp_path):
    finding = _artifact_findings(_current(_check(BACKEND)), tmp_path)[0]
    assert finding.code == "ARTIFACT_QUALIFICATION_FAILED"
    assert finding.evidence["dominant_cause"]["missing_build_backends"] == ["setuptools"]
    assert "build backend" in finding.recommendation and "PIP_NO_BUILD_ISOLATION" in finding.recommendation


def test_a_real_packaging_failure_keeps_the_packaging_recommendation(tmp_path):
    finding = _artifact_findings(_current(_check("error: package directory 'src/mypkg' does not exist")), tmp_path)[0]
    assert "dominant_cause" not in finding.evidence
    assert finding.recommendation is None  # the code's default (fix packaging) applies


# PR #11 review (VozNativa v0.10.5): a backend the project does not declare is not the environment's fault.

def _project(tmp_path, requires):
    (tmp_path / "pyproject.toml").write_text(
        "[build-system]\nrequires = [" + ", ".join(f'"{r}"' for r in requires) + "]\n"
        'build-backend = "setuptools.build_meta"\n', encoding="utf-8")
    return tmp_path


def test_declared_backend_missing_is_the_environment(tmp_path):
    cause = environment_build_cause([_check(BACKEND)], _project(tmp_path, ["setuptools>=77"]))
    assert cause["origin"] == "ENVIRONMENT"


def test_undeclared_backend_is_the_project_configuration(tmp_path):
    cause = environment_build_cause([_check(BACKEND)], _project(tmp_path, ["hatchling"]))
    assert cause["origin"] == "PROJECT_CONFIGURATION"
    assert cause["undeclared_build_backends"] == ["setuptools"]
    finding = _artifact_findings(_current(_check(BACKEND)), tmp_path)[0]
    assert "build-system.requires does not declare" in finding.recommendation


def test_legacy_project_without_build_system_implies_setuptools(tmp_path):
    (tmp_path / "setup.py").write_text("from setuptools import setup\nsetup()\n", encoding="utf-8")
    assert environment_build_cause([_check(BACKEND)], tmp_path)["origin"] == "ENVIRONMENT"


def test_lineage_says_when_the_environment_overrode_isolation():
    # VozNativa v0.10.5 replay: the lineage said "isolated build by Assertiva" while PIP_NO_BUILD_ISOLATION=0 had
    # made pip build in the project interpreter (the very failure the cause above explains).
    from assertiva.verification import _build_label

    overridden = SimpleNamespace(environment={"build_isolation": True, "build_isolation_env": "PIP_NO_BUILD_ISOLATION=0"})
    assert "overridden by the environment" in _build_label(overridden)
    assert "PIP_NO_BUILD_ISOLATION=0" in _build_label(overridden)
    assert _build_label(SimpleNamespace(environment={"build_isolation": True})) == "isolated build by Assertiva"
    assert "without isolation" in _build_label(SimpleNamespace(environment={"build_isolation": False}))


def test_only_a_value_pip_reads_as_disabling_isolation_is_an_override():
    # pip turns the value into build_isolation itself: "0"/"false" disable isolation, "1"/"true" keep it (pip 25.0.1).
    from assertiva.adapters.python_package import pip_reads_isolation_disabled

    assert pip_reads_isolation_disabled("0") is True and pip_reads_isolation_disabled("False") is True
    assert pip_reads_isolation_disabled("1") is False and pip_reads_isolation_disabled("yes") is False
    assert pip_reads_isolation_disabled("maybe") is None


# SotuHire dogfood (2026-12-30): pip 26 ends with its own notes, so the last lines no longer had the missing module and
# the environment was reported as a packaging failure again.
PIP_26 = """\
error: backend-unavailable

× Cannot import build backend 'setuptools.build_meta'.
╰─> ModuleNotFoundError: No module named 'setuptools'

note: This is likely not a problem with pip.
error: metadata-generation-failed

× Encountered error while generating package metadata.
╰─> from file:///work/demo

note: This is an issue with the package mentioned above, not pip.
hint: See above for details.
"""


def _ended(output: str) -> CommandResult:
    return CommandResult(["pip", "wheel"], ".", "2026-12-30T00:00:00Z", 1.0, 60.0, returncode=1, stderr=output)


def _failed_build(output: str) -> ArtifactEvidence:
    evidence = ArtifactEvidence("python-package", "wheel", StageStatus.PASS)
    result = _ended(output)
    PythonPackageAdapter("python")._check(evidence, "build", result, _build_failure(result))
    return evidence


def test_the_missing_backend_is_kept_when_pip_ends_with_its_own_notes(tmp_path):
    checks = _failed_build(PIP_26).checks
    assert "No module named" not in _ended(PIP_26).summary()
    assert environment_build_cause(checks, _project(tmp_path, ["setuptools>=77"]))["origin"] == "ENVIRONMENT"


def test_a_packaging_failure_with_the_same_notes_stays_the_projects(tmp_path):
    output = PIP_26.replace("ModuleNotFoundError: No module named 'setuptools'", "error: package directory 'src/demo' does not exist")
    assert environment_build_cause(_failed_build(output).checks, _project(tmp_path, ["setuptools>=77"])) is None


def test_a_module_the_project_itself_imports_is_not_the_environment(tmp_path):
    output = PIP_26.replace("named 'setuptools'", "named 'demo_plugin'")
    checks = _failed_build(output).checks
    assert "demo_plugin" in checks[0].detail
    assert environment_build_cause(checks, _project(tmp_path, ["setuptools>=77"])) is None
