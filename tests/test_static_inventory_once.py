"""One static audit builds the Python test inventory once. It was built twice, a third of the time on a large suite."""

from assertiva import pytest_audit
from assertiva.audit import run_audit
from assertiva.adapters.python_static import PythonStatic

from conftest import write


def _project(root):
    write(root / "tests" / "test_a.py", "import pytest\n\ndef test_a():\n    assert 1 + 1 == 2\n\n"
                                        "def test_weak():\n    assert object()\n\n"
                                        "def test_bad():\n    with pytest.raises(ValueError):\n        int('x')\n")
    return root


def test_a_static_audit_builds_the_inventory_once(tmp_path, monkeypatch):
    built = []
    original = pytest_audit.discover_pytest_definitions
    monkeypatch.setattr(pytest_audit, "discover_pytest_definitions", lambda root: built.append(root) or original(root))
    report = run_audit(_project(tmp_path))
    assert len(built) == 1
    assert report["states"]["current"]["metrics"]["negative_path_tests"]["value"] == 1


def test_signals_are_the_same_with_and_without_the_inventory(tmp_path):
    adapter, root = PythonStatic(), _project(tmp_path)
    tests = pytest_audit.discover_pytest_definitions(root)
    assert adapter.static_signals(root, tests) == adapter.static_signals(root)
    assert adapter.static_signals(root)["negative_path_tests"] == 1
    assert adapter.static_negative_paths(root, tests) == adapter.static_negative_paths(root) != {}
