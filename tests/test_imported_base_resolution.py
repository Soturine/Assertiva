"""AXF-FTD-03 (FTD v2.6.0 dogfood): a helper double whose plain base is imported from another test module of the same
project, with an API method named ``test_*``, was reported as TEST_CLASS_COLLECTION_UNKNOWN although the native run
did not collect it. Failing before (1.1.0 at 8ff4048): the finding listed ``tests/test_history.py::HistoryTransport``.
Controls: a base imported from a project TestCase is still a test class; a name several files could mean, or a module
outside the project, stays UNKNOWN."""

from __future__ import annotations

import ast

from assertiva.adapters.python_test_classes import ClassKind, classify_classes, project_resolver
from assertiva.pytest_audit import unresolved_test_classes

from conftest import write

TRANSPORT = ("import unittest\n\nclass FakeTransport:\n    def __init__(self):\n        self.sent = []\n\n"
             "    def send(self, item):\n        self.sent.append(item)\n\n"
             "class PublishTests(unittest.TestCase):\n    def test_send(self):\n        FakeTransport().send(1)\n")
HISTORY = ("import unittest\nfrom test_transport import FakeTransport\n\n"
           "class HistoryTransport(FakeTransport):\n    def test_case_history(self, case_id):\n        return []\n\n"
           "class HistoryTests(unittest.TestCase):\n    def test_history(self):\n        HistoryTransport().test_case_history(1)\n")


def test_a_helper_double_with_a_plain_imported_base_is_not_unknown(tmp_path):
    write(tmp_path / "tests" / "test_transport.py", TRANSPORT)
    write(tmp_path / "tests" / "test_history.py", HISTORY)
    assert unresolved_test_classes(tmp_path) == []
    path = tmp_path / "tests" / "test_history.py"
    kinds = classify_classes(ast.parse(path.read_text()), project_resolver(tmp_path, path))
    assert kinds["HistoryTransport"] is ClassKind.NOT_COLLECTED and kinds["HistoryTests"] is ClassKind.TESTCASE


def test_negative_control_without_the_resolver_it_stays_unknown(tmp_path):
    write(tmp_path / "tests" / "test_history.py", HISTORY)
    write(tmp_path / "tests" / "test_transport.py", TRANSPORT)
    tree = ast.parse((tmp_path / "tests" / "test_history.py").read_text())
    assert classify_classes(tree)["HistoryTransport"] is ClassKind.UNRESOLVED


def test_an_imported_testcase_base_is_still_a_test_class(tmp_path):
    write(tmp_path / "tests" / "base_case.py", "import unittest\n\nclass BaseCase(unittest.TestCase):\n    pass\n")
    write(tmp_path / "tests" / "test_child.py", "from base_case import BaseCase\n\n"
                                                 "class Child(BaseCase):\n    def test_x(self):\n        pass\n")
    path = tmp_path / "tests" / "test_child.py"
    assert classify_classes(ast.parse(path.read_text()), project_resolver(tmp_path, path))["Child"] is ClassKind.TESTCASE
    assert unresolved_test_classes(tmp_path) == []


def test_a_chain_through_two_modules_is_followed_and_bounded(tmp_path):
    write(tmp_path / "tests" / "a.py", "import unittest\nclass A(unittest.TestCase):\n    pass\n")
    write(tmp_path / "tests" / "b.py", "from a import A\nclass B(A):\n    pass\n")
    write(tmp_path / "tests" / "test_c.py", "from b import B\nclass C(B):\n    def test_x(self):\n        pass\n")
    path = tmp_path / "tests" / "test_c.py"
    tree = ast.parse(path.read_text())
    assert classify_classes(tree, project_resolver(tmp_path, path))["C"] is ClassKind.TESTCASE
    assert classify_classes(tree, project_resolver(tmp_path, path, depth=1))["C"] is ClassKind.UNRESOLVED


def test_an_ambiguous_or_external_module_stays_unknown(tmp_path):
    write(tmp_path / "helpers.py", "class Base:\n    pass\n")
    write(tmp_path / "tests" / "helpers.py", "class Base:\n    pass\n")  # the same name next to the test and at the root
    write(tmp_path / "tests" / "test_amb.py", "from helpers import Base\nclass Amb(Base):\n    def test_x(self):\n        pass\n")
    write(tmp_path / "tests" / "test_ext.py", "from somelib import Base\nclass Ext(Base):\n    def test_x(self):\n        pass\n")
    assert sorted(unresolved_test_classes(tmp_path)) == ["tests/test_amb.py::Amb", "tests/test_ext.py::Ext"]


def test_an_import_cycle_stays_unknown(tmp_path):
    write(tmp_path / "tests" / "x.py", "from test_y import Y\nclass X(Y):\n    pass\n")
    write(tmp_path / "tests" / "test_y.py", "from x import X\nclass Y(X):\n    def test_y(self):\n        pass\n")
    assert unresolved_test_classes(tmp_path) == ["tests/test_y.py::Y"]
