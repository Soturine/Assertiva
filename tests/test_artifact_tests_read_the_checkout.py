"""A test that reads a file of the checkout is not a packaging failure (issue #114).

The tests run against the wheel in a copy without the packaged folders, so that imports come from the wheel. A test
that opens a file of those folders then fails, and the wheel, which never claimed to ship that file, looked broken with
no cause. A package that forgets its own data must keep failing as before: there the missing path is installed.
"""

import sys

import pytest
from conftest import write

from assertiva.adapters.python_package import PythonPackageAdapter, checkout_file_read
from assertiva.audit import _artifact_findings
from assertiva.candidate import StageStatus
from assertiva.evidence import StateEvidence

PYPROJECT = """[build-system]
requires = ["setuptools>=61"]
build-backend = "setuptools.build_meta"

[project]
name = "pageapp"
version = "0.1.0"

[tool.setuptools]
packages = ["pageapp"]
"""
READS_CHECKOUT = """from pathlib import Path

from pageapp import TITLE


def test_the_page_shows_the_title():
    page = Path(__file__).parents[1] / "pageapp" / "web" / "page.txt"
    assert TITLE in page.read_text(encoding="utf-8")
"""
READS_CHECKOUT_ON_IMPORT = """from pathlib import Path

from pageapp import TITLE

PAGE = (Path(__file__).parents[1] / "pageapp" / "web" / "page.txt").read_text(encoding="utf-8")


def test_the_page_shows_the_title():
    assert TITLE in PAGE
"""
READS_ITS_OWN_DATA = """from pageapp import footer


def test_footer():
    assert footer() == "bye"
"""


def make(root, **tests):
    write(root / "pyproject.toml", PYPROJECT)
    write(root / "pageapp" / "__init__.py", "from pathlib import Path\n\nTITLE = 'Hello'\n\n\ndef footer():\n"
          "    return (Path(__file__).parent / 'web' / 'footer.txt').read_text(encoding='utf-8')\n")
    write(root / "pageapp" / "web" / "page.txt", "Hello")
    write(root / "pageapp" / "web" / "footer.txt", "bye")
    for name, body in tests.items():
        write(root / "tests" / f"test_{name}.py", body)
    return root


def finding(root):
    evidence = PythonPackageAdapter(python=sys.executable).qualify(root)
    assert evidence.status is StageStatus.FAIL, evidence  # naming a cause never turns the red into a pass
    state = StateEvidence("original", str(root))
    state.artifacts.append(evidence)
    return next(f for f in _artifact_findings(state, root) if f.code == "ARTIFACT_QUALIFICATION_FAILED")


@pytest.mark.artifact
def test_a_test_that_reads_the_checkout_is_named_as_the_cause(tmp_path):
    found = finding(make(tmp_path / "p", page=READS_CHECKOUT))
    cause = found.evidence["dominant_cause"]
    assert cause["origin"] == "TESTS_READ_THE_CHECKOUT"
    assert cause["files"] == ["pageapp/web/page.txt"] and cause["failing_tests"] == 1
    assert "pageapp/web/page.txt" in found.recommendation


@pytest.mark.artifact
def test_a_checkout_file_read_while_the_test_module_is_imported_is_named_too(tmp_path):
    """The read stops the collection, so no test has a failure of its own to look at."""
    found = finding(make(tmp_path / "p", page=READS_CHECKOUT_ON_IMPORT))
    cause = found.evidence["dominant_cause"]
    assert cause["origin"] == "TESTS_READ_THE_CHECKOUT" and cause["files"] == ["pageapp/web/page.txt"]
    assert (cause["failing_tests"], cause["uncollected"]) == (0, 1)


@pytest.mark.artifact
def test_control_a_test_module_that_cannot_be_imported_for_another_reason(tmp_path):
    found = finding(make(tmp_path / "p", page=READS_CHECKOUT_ON_IMPORT, other="import pageapp.gone\n"))
    assert "dominant_cause" not in found.evidence and found.recommendation is None


@pytest.mark.artifact
def test_control_a_package_that_forgets_its_data_keeps_the_packaging_failure(tmp_path):
    found = finding(make(tmp_path / "p", footer=READS_ITS_OWN_DATA))
    assert "dominant_cause" not in found.evidence and found.recommendation is None


@pytest.mark.artifact
def test_control_one_real_failure_among_them_leaves_the_cause_undecided(tmp_path):
    found = finding(make(tmp_path / "p", page=READS_CHECKOUT, footer=READS_ITS_OWN_DATA))
    assert "dominant_cause" not in found.evidence and found.recommendation is None


@pytest.mark.parametrize("quoted", ["'{}'", '"{}"'])
@pytest.mark.parametrize("escaped", [False, True])
def test_the_missing_path_is_read_from_the_error(tmp_path, quoted, escaped):
    source, copy = tmp_path / "work", tmp_path / "tests-copy"
    write(source / "app" / "web" / "page.txt", "x")
    copy.mkdir()

    def error(path):
        text = str(path).replace("\\", "\\\\") if escaped else str(path)
        return f"E   FileNotFoundError: [Errno 2] No such file or directory: {quoted.format(text)}\n\ntests/t.py:3: FileNotFoundError"

    assert checkout_file_read(error(copy / "app" / "web" / "page.txt"), copy, source) == "app/web/page.txt"
    assert checkout_file_read(error(copy / "app" / "web" / "gone.txt"), copy, source) is None  # not in the project either
    assert checkout_file_read(error(tmp_path / "venv" / "app" / "web" / "page.txt"), copy, source) is None
    assert checkout_file_read(f"AssertionError: {copy / 'app' / 'web' / 'page.txt'}", copy, source) is None
    assert checkout_file_read(None, copy, source) is None
