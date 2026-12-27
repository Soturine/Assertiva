"""What is installed is linked into a disposable copy; the project's own code reached through it is the copy's.

A link kept in an installed folder (a workspace package) or a loader that finds the project from its own address
(Composer's) led the tests of a copy back to the original sources: a fault planted in the copy passed."""

import json
import shutil

import pytest

from assertiva.adapters.node_test import NodeTestAdapter
from assertiva.adapters.phpunit import PhpUnitAdapter
from assertiva.evidence import ControlOutcome, NegativeControl, measure, run_negative_control, runnable_copy
from assertiva.workspace import _make_link, is_link, remove_tree
from conftest import write
from test_jest import _commit_all


def workspace(root, main="index.js"):
    write(root / "package.json", json.dumps({"name": "shop", "private": True, "workspaces": ["packages/*"],
                                             "scripts": {"test": "node --test"}}))
    write(root / "packages/core/package.json", json.dumps({"name": "@acme/core", "version": "1.0.0", "main": main}))
    write(root / "packages/core/index.js", "exports.fee = (t) => (t >= 100 ? 0 : 9);\n")
    write(root / "packages/core/node_modules/inner/index.js", "")
    write(root / "test/fee.test.js", "const test = require('node:test');\nconst assert = require('node:assert');\n"
          "const { fee } = require('@acme/core');\ntest('free', () => { assert.strictEqual(fee(100), 0); });\n")
    write(root / "node_modules/left/index.js", "")
    write(root / ".gitignore", "node_modules/\ndist/\n")
    (root / "node_modules/@acme").mkdir()
    assert _make_link(root / "node_modules/@acme/core", root / "packages/core", True)
    _commit_all(root)
    return root


@pytest.fixture
def copies():
    made = []
    yield lambda *a: made.append(runnable_copy(*a)) or made[-1]
    for copy in made:
        remove_tree(copy)


def test_a_package_of_the_project_is_the_one_in_the_copy(tmp_path, copies):
    root = workspace(tmp_path / "shop")
    copy = copies(root, [NodeTestAdapter()], root)
    assert (copy / "node_modules/@acme/core").resolve() == copy / "packages/core"
    assert (copy / "node_modules/left").resolve() == root / "node_modules/left"  # third-party code stays linked
    assert (copy / "packages/core/node_modules/inner/index.js").is_file()  # and so does what the package installed for itself


def test_a_package_the_state_does_not_have_is_not_borrowed_from_the_project(tmp_path, copies):
    root = workspace(tmp_path / "shop")
    before = tmp_path / "before"
    shutil.copytree(root, before, ignore=shutil.ignore_patterns("packages", "node_modules", ".git"))
    assert not (copies(before, [NodeTestAdapter()], root) / "node_modules/@acme/core").exists()


def test_a_built_package_keeps_its_build_and_says_that_its_sources_are_not_what_runs(tmp_path, copies):
    root = workspace(tmp_path / "shop", main="dist/index.js")
    write(root / "packages/core/dist/index.js", "exports.fee = (t) => (t >= 100 ? 0 : 9);\n")
    built = copies(root, [NodeTestAdapter()], root) / "packages/core/dist"
    assert (built / "index.js").is_file() and not is_link(built)  # copied: a build in the copy never writes to the project


def test_composer_finds_the_project_from_the_copy(tmp_path, copies):
    root = tmp_path / "shop"
    for name in ("autoload.php", "composer/autoload_real.php", "bin/phpunit", "phpunit/phpunit/phpunit", "acme/lib/a.php"):
        write(root / "vendor" / name, "<?php\n")
        write(root / "services/api/vendor" / name, "<?php\n")
    for folder in ("", "services/api/"):
        write(root / folder / "phpunit.xml", "<phpunit/>")
        write(root / folder / "tests/ATest.php", "<?php\n")
    write(root / ".gitignore", "vendor/\n")
    _commit_all(root)
    copy = copies(root, [PhpUnitAdapter()], root)
    for vendor in ("vendor", "services/api/vendor"):
        for own in ("autoload.php", "composer/autoload_real.php", "bin/phpunit", "phpunit/phpunit/phpunit"):
            assert (copy / vendor / own).resolve() == copy / vendor / own, own
        assert (copy / vendor / "acme/lib").resolve() == root / vendor / "acme/lib"


@pytest.mark.integration
@pytest.mark.skipif(not shutil.which("node"), reason="Node is not installed")
def test_a_fault_in_a_workspace_package_is_detected(tmp_path):
    root = workspace(tmp_path / "shop")
    fault = NegativeControl("fee", "packages/core/index.js", ">= 100", "> 100", "free from 100")
    assert run_negative_control(root, fault, [NodeTestAdapter()], root).outcome is ControlOutcome.KILLED

    root = workspace(tmp_path / "built", main="dist/index.js")
    write(root / "packages/core/dist/index.js", "exports.fee = (t) => (t >= 100 ? 0 : 9);\n")
    found = run_negative_control(root, fault, [NodeTestAdapter()], root)
    assert found.outcome is ControlOutcome.INVALID and "packages/core (dist)" in found.detail  # not "the tests missed it"
    assert any("packages/core (dist)" in line for line in measure(root, "BASE", "audit").limitations)
