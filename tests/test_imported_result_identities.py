"""Q-API-02 finding: Hurl's JUnit report names each test by the absolute path of its file.

Found running Hurl 8.1.0 on examples/api-false-green: the report's identities (and the failing-tests finding) carried
the machine's profile path, and never matched the test file read from the source. The shapes below are Hurl 8.1.0's
own output, only the path substituted.
"""

import os

from assertiva.adapters.portable_results import load_result_paths, relative_identities
from assertiva.audit import run_audit

from conftest import write

HURL_JUNIT = ('<?xml version="1.0" encoding="UTF-8"?><testsuites><testsuite tests="1" errors="0" failures="{failures}">'
              '<testcase id="{path}" name="{path}" time="0.002">{body}</testcase></testsuite></testsuites>')
FAILURE = "<failure>Assert failure\n  --&gt; {path}:10:0\n10 | jsonpath \"$.balance\" == \"70\"</failure>"


def _hurl_report(tmp_path, path, failed):
    report = tmp_path / "junit" / "r.xml"
    body = FAILURE.format(path=path) if failed else ""
    write(report, HURL_JUNIT.format(path=path, failures=int(failed), body=body))
    return report


def test_an_absolute_identity_inside_the_project_becomes_relative(tmp_path):
    root = tmp_path / "proj"
    write(root / "api" / "moves.hurl", "GET http://127.0.0.1/a\nHTTP 200\n[Asserts]\njsonpath \"$.balance\" == \"70\"\n")
    absolute = os.path.join(str(root), "api", "moves.hurl")
    [run] = relative_identities(load_result_paths(_hurl_report(tmp_path, absolute, True)), root)
    [inv] = run.invocations
    assert inv.invocation_id == "api/moves.hurl" and inv.declaration_id == "api/moves.hurl"
    assert inv.source_paths == ("api/moves.hurl",)  # reconciled with the file read from the source


def test_identities_outside_the_project_or_relative_are_kept(tmp_path):
    root = tmp_path / "proj"
    root.mkdir()
    outside = os.path.join(str(tmp_path), "elsewhere", "x.hurl")  # e.g. a CI checkout: not this project
    [run] = relative_identities(load_result_paths(_hurl_report(tmp_path, outside, False)), root)
    assert run.invocations[0].invocation_id == outside
    [run] = relative_identities(load_result_paths(_hurl_report(tmp_path / "b", "api/x.hurl", False)), root)
    assert run.invocations[0].invocation_id == "api/x.hurl"


def test_the_failing_results_finding_names_the_project_file_not_the_machine_path(tmp_path):
    root = tmp_path / "proj"
    write(root / "api" / "moves.hurl", "GET http://127.0.0.1/a\nHTTP 200\n[Asserts]\njsonpath \"$.balance\" == \"70\"\n")
    report = _hurl_report(tmp_path, os.path.join(str(root), "api", "moves.hurl"), True)
    result = run_audit(root, junit_reports=[report])
    [finding] = [f for f in result["findings"] if f["code"] == "IMPORTED_TEST_RESULTS_FAILING"]
    assert finding["evidence"]["tests"] == ["api/moves.hurl"]
    [run] = [r for r in result["states"]["current"]["runs"] if r["mode"] == "report"]
    assert list(run["outcomes_by_invocation"]) == ["api/moves.hurl"]
