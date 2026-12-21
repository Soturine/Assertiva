"""Dogfood of a static web app with a pytest suite and a node:test suite, audited on Windows.

Each defect was observed in a real `audit --execute` run and reproduced on synthetic fixtures here; every test has a
negative control showing the behaviour before the fix (docs/assurance/WINDOWS_NODE_DOGFOOD_INTAKE_2026-12-20.md).
"""

import json
import os
import shutil
import sys
import xml.etree.ElementTree as ET

import pytest

from assertiva.adapters._pytest_evidence_plugin import _tail
from assertiva.adapters.junit import PRODUCED_OUTSIDE, _failure_text, load_junit
from assertiva.adapters.pytest_native import PytestNativeAdapter
from assertiva.failures import INFRASTRUCTURE, PRODUCT, origin
from assertiva.workspace import read_only_guard, ProjectModifiedError, tree_fingerprint

from conftest import git, write

# pytest's own frame, from the machine's site-packages, ends a temporary-directory permission failure (Windows ACL)
LONGREPR = ("tmp_path_factory = TempPathFactory(...)\n" + "    some fixture context line\n" * 40 +
            r"..\..\Programs\Python\Python312\Lib\site-packages\_pytest\pathlib.py:219: in make_numbered_dir" "\n"
            "    p.mkdir(mode=0o700)\n"
            "E   PermissionError: [WinError 5] Access is denied: 'C:\\\\Users\\\\u\\\\AppData\\\\Local\\\\Temp\\\\pytest-of-u'\n"
            r"..\..\Programs\Python\Python312\Lib\site-packages\_pytest\pathlib.py:272: PermissionError")


def _limit_inside_site_packages(text: str) -> int:
    """A tail length whose cut falls inside the word `site-packages` of the first frame (the case observed)."""
    start = text.index("site-packages") + 3  # "sit|e-packages"
    return len(text) - start


def test_a_failure_tail_never_starts_in_the_middle_of_a_frame():
    limit = _limit_inside_site_packages(LONGREPR)
    naive = LONGREPR[-limit:]
    assert naive.startswith("e-packages")  # control: the old cut leaves half a path as the first frame
    assert origin(naive)[0] == PRODUCT  # ... and that half path reads as the project's own code
    kept = _tail(LONGREPR, limit)
    assert not kept.startswith("e-packages") and kept in LONGREPR
    assert origin(kept)[0] == INFRASTRUCTURE


def test_a_short_failure_text_is_kept_whole():
    assert _tail("E   AssertionError\nx.py:1: AssertionError", 1000) == "E   AssertionError\nx.py:1: AssertionError"


NODE_FAILURE = """<testsuites><testsuite name="t"><testcase name="loads the payload" classname="test">
<failure type="testCodeFailure" message="falta app/dados/payload.js: gere o payload antes">Error: falta app/dados/payload.js: gere o payload antes
    at prepare (file:///C:/w/p/tests/js/_harness.mjs:27:13)
    at async file:///C:/w/p/tests/js/payload.test.mjs:9:3</failure></testcase></testsuite></testsuites>"""


def test_a_junit_failure_keeps_the_stack_from_the_element_text(tmp_path):
    node = ET.fromstring(NODE_FAILURE).find(".//failure")
    assert "_harness.mjs:27" not in node.get("message")  # control: the attribute alone has no location
    text = _failure_text(node)
    assert text.startswith("falta app/dados/payload.js") or text.startswith("Error: falta")
    assert "_harness.mjs:27" in text and "payload.test.mjs:9" in text
    report = write(tmp_path / "r.xml", NODE_FAILURE)
    (failing,) = load_junit(report).invocations
    assert "payload.test.mjs:9" in failing.message


def test_a_junit_message_that_the_text_repeats_is_not_doubled():
    node = ET.fromstring('<failure message="boom">boom</failure>')
    assert _failure_text(node) == "boom"


def test_an_imported_junit_report_still_says_it_was_produced_elsewhere(tmp_path):
    report = write(tmp_path / "r.xml", NODE_FAILURE)
    assert PRODUCED_OUTSIDE in load_junit(report).limitations  # control for the node-test case below


needs_node = pytest.mark.skipif(not (os.environ.get("ASSERTIVA_NODE") or shutil.which("node")), reason="needs Node.js")


@pytest.mark.integration
@needs_node
def test_a_node_test_run_does_not_claim_its_results_came_from_outside_and_keeps_locations(tmp_path):
    from assertiva.adapters.node_test import NodeTestAdapter

    root = tmp_path / "p"
    write(root / "package.json", json.dumps({"name": "p", "scripts": {"test": "node --test"}}))
    write(root / "test" / "a.test.js", "const test = require('node:test');\nconst assert = require('node:assert');\n"
                                        "test('one', () => { assert.strictEqual(1, 2); });\n")
    run = NodeTestAdapter().run(root)
    assert run.metadata["provenance"] == "ENGINE_EXECUTED"
    assert PRODUCED_OUTSIDE not in run.limitations
    (failing,) = run.invocations
    assert "a.test.js:3" in failing.message


@pytest.mark.integration
def test_pytest_temporary_paths_never_depend_on_the_machines_shared_directory(tmp_path, monkeypatch):
    """The machine's temporary directory is unusable (a file here; an ACL left by another process on the machine
    observed): every test asking for tmp_path errored and was attributed to the product."""
    root = tmp_path / "proj"
    write(root / "tests" / "test_tmp.py", "def test_writes(tmp_path):\n    (tmp_path / 'f').write_text('x')\n"
                                         "    assert (tmp_path / 'f').read_text() == 'x'\n")
    broken = write(tmp_path / "not-a-directory", "")
    import tempfile

    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))  # this process keeps a usable temporary folder
    for var in ("TMPDIR", "TEMP", "TMP"):
        monkeypatch.setenv(var, str(broken))  # the run's pytest would put pytest-of-<user> under a file
    adapter = PytestNativeAdapter(python=sys.executable)
    run = adapter.run(root)
    outcomes = {inv.invocation_id: inv.outcome.value for inv in run.invocations}
    assert outcomes == {"tests/test_tmp.py::test_writes": "PASSED"}, (outcomes, run.limitations)
    assert any(a.startswith("--basetemp=") for a in run.command)
    # control: with the caller's own (broken) --basetemp, the same test cannot get its temporary path
    control = adapter.run(root, args=[f"--basetemp={broken / 'x'}"])
    assert [inv.outcome.value for inv in control.invocations] != ["PASSED"]
    assert sum(a.startswith("--basetemp=") for a in control.command) == 1


def test_a_basetemp_in_a_declared_command_is_cosmetic():
    assert PytestNativeAdapter(python=sys.executable).equivalent_to_default(["-q", "--basetemp=/tmp/x"])


def _ignored_project(tmp_path):
    root = tmp_path / "web"
    write(root / "app.js", "export const x = 1;\n")
    write(root / ".gitignore", "node_modules/\n")
    write(root / "node_modules" / "lib" / "index.js", "module.exports = 1;\n")
    git(root, "init", "-q")
    git(root, "add", "-A")
    git(root, "-c", "commit.gpgsign=false", "commit", "-q", "-m", "baseline")
    return root


def test_ignored_dependencies_are_fingerprinted_by_metadata_and_project_files_by_content(tmp_path):
    root = _ignored_project(tmp_path)
    fp = tree_fingerprint(root)
    assert fp["node_modules/lib/index.js"].startswith("meta:")
    assert not fp["app.js"].startswith("meta:") and not fp[".gitignore"].startswith("meta:")
    assert tree_fingerprint(root) == fp  # stable while nothing is touched


@pytest.mark.parametrize("change", ["write", "create", "delete"])
def test_the_read_only_guard_still_catches_writes_to_ignored_files(tmp_path, change):
    root = _ignored_project(tmp_path)
    target = root / "node_modules" / "lib" / "index.js"
    with pytest.raises(ProjectModifiedError):
        with read_only_guard(root):
            if change == "write":
                target.write_text("module.exports = 2;\n")  # same size: only the metadata says it changed
            elif change == "create":
                write(root / "node_modules" / ".cache" / "x", "y")
            else:
                target.unlink()


def test_without_git_every_file_is_still_digested_by_content(tmp_path):
    root = tmp_path / "plain"
    write(root / "node_modules" / "a.js", "1\n")
    assert not tree_fingerprint(root)["node_modules/a.js"].startswith("meta:")


# AXF-WN-06: a package script run on one line of a multi-line CI step (`run: |`) is a script CI runs
from assertiva.adapters.package_scripts import script_calls  # noqa: E402
from assertiva.verification import discover_surface, surface_findings  # noqa: E402

SCRIPTS = {"e2e": "node e2e.mjs", "build": "node build.mjs"}


def test_a_script_on_a_later_line_of_a_multiline_step_is_called():
    step = "npx playwright install --with-deps chromium\nnpm run e2e -- --fotos qa/fumaca"
    assert script_calls(step, SCRIPTS) == ["e2e"]
    assert script_calls("npm run build\nnpm run e2e", SCRIPTS) == ["build", "e2e"]


def test_a_continued_line_is_one_command_and_a_comment_line_calls_nothing():
    assert script_calls("npm run \\\n  e2e -- --fotos x", SCRIPTS) == ["e2e"]
    assert script_calls("# npm run e2e\necho ok", SCRIPTS) == []


def _not_observed(tmp_path, run):
    write(tmp_path / "package.json", json.dumps({"name": "x", "scripts": SCRIPTS}))
    write(tmp_path / ".github" / "workflows" / "ci.yml",
          "name: ci\non: push\njobs:\n  t:\n    runs-on: ubuntu-latest\n    steps:\n      - run: " + run)
    found = next((f for f in surface_findings(discover_surface(tmp_path)) if f.code == "LOCAL_CHECK_NOT_OBSERVED_IN_CI"), None)
    return set(found.evidence["checks"]) if found else set()


def test_a_multiline_ci_step_covers_the_script_it_runs(tmp_path):
    run = "|\n          npx playwright install --with-deps chromium\n          npm run e2e -- --fotos qa/fumaca\n"
    assert "package-script:e2e" not in _not_observed(tmp_path, run)


def test_a_single_line_step_still_covers_and_an_unrun_script_is_still_missing(tmp_path):
    assert _not_observed(tmp_path, "npm run e2e\n") == {"package-script:build"}


# AXF-TSM-09: the guard cannot tell who changed the tree; its message says what it knows
def test_a_changed_tree_is_reported_as_changed_during_the_audit_with_its_ignored_share(tmp_path):
    root = _ignored_project(tmp_path)
    with pytest.raises(ProjectModifiedError) as caught:
        with read_only_guard(root):
            write(root / "node_modules" / "lib" / "trace.zip", "x")  # an ignored path, as a concurrent E2E run writes
            write(root / "app.js", "changed\n")
    error = caught.value
    assert sorted(error.paths) == ["app.js", "node_modules/lib/trace.zip"] and error.ignored == ["node_modules/lib/trace.zip"]
    assert "changed during the audit" in str(error) and "1 of 2 ignored by Git" in str(error)


def test_a_static_audit_says_it_ran_no_project_code_when_the_tree_changed(tmp_path, monkeypatch, capsys):
    from assertiva import cli

    root = _ignored_project(tmp_path)

    def changing_audit(*args, **kwargs):
        raise ProjectModifiedError(["node_modules/lib/trace.zip"], ignored=["node_modules/lib/trace.zip"])

    monkeypatch.setattr(cli, "run_audit", changing_audit)
    assert cli.main(["audit", str(root)]) == 3  # still refused: no report on a tree that changed under the audit
    err = capsys.readouterr().err
    assert "ran no project code" in err and "another process" in err
