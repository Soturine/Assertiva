"""AQ-01 / DG12-06: what a mutation run selects in a Django project reaches `manage.py test` as labels Django accepts.

Django's runner refuses a path to a file ("One of the test labels is a path to a file ... not supported"), so a
selection by file gave a failing baseline and no mutant was evaluated. Files become dotted modules named from
manage.py's directory, pytest-style node ids become dotted names, directories stay directories, dotted labels are
kept, and a selection outside the project or not found is refused before anything runs."""

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from assertiva.adapters.cosmic_ray import test_plan as plan_tests

FIXTURE = Path(__file__).parent / "fixtures" / "django-site"
CONTEXT = {"parts": [{"args": [], "manage": "manage.py", "from": "manage.py test"}], "not_reproduced": [], "basis": "DEFAULT"}


def _labels(root, selection, context=CONTEXT):
    [part] = plan_tests(sys.executable, "django", selection, root, context)
    return part["argv"][part["argv"].index("--failfast") + 1:]


@pytest.mark.parametrize("selection,expected", [
    (["orders/tests/test_models.py"], ["orders.tests.test_models"]),
    (["orders\\tests\\test_models.py"], ["orders.tests.test_models"]),  # a Windows selection
    (["orders/tests/test_models.py::OrderTests"], ["orders.tests.test_models.OrderTests"]),
    (["orders/tests/test_models.py::OrderTests::test_x"], ["orders.tests.test_models.OrderTests.test_x"]),
    (["orders/tests"], ["orders/tests"]),  # Django discovers a directory itself
    (["orders.tests.test_views"], ["orders.tests.test_views"]),  # already a label
])
def test_selections_become_labels_django_accepts(selection, expected):
    assert _labels(FIXTURE, selection) == expected


@pytest.mark.parametrize("selection,message", [
    (["../elsewhere/test_x.py"], "outside the project"),
    (["orders/tests/test_missing.py"], "not found"),
    (["orders/tests/data-file.py"], "not found"),
])
def test_selections_that_cannot_be_named_are_refused_before_anything_runs(selection, message):
    with pytest.raises(ValueError, match=message):
        _labels(FIXTURE, selection)


def test_a_manage_py_in_a_subdirectory_names_modules_from_its_directory(tmp_path):
    root = tmp_path / "repo"
    shutil.copytree(FIXTURE, root / "site")
    context = {**CONTEXT, "parts": [{**CONTEXT["parts"][0], "manage": "site/manage.py"}]}
    assert _labels(root, ["site/orders/tests/test_models.py"], context) == ["orders.tests.test_models"]


@pytest.mark.integration
def test_the_planned_baseline_really_runs_under_django(tmp_path):
    root = tmp_path / "site"
    shutil.copytree(FIXTURE, root)
    [part] = plan_tests(sys.executable, "django", ["orders/tests/test_models.py"], root, CONTEXT)
    done = subprocess.run(part["argv"], cwd=root, capture_output=True, text=True, timeout=300)
    assert done.returncode == 0, done.stderr[-800:]
    assert "Ran " in done.stderr and "path to a file" not in done.stderr
