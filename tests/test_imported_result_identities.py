"""Q-API-02 finding: Hurl's JUnit report names each test by the absolute path of its file.

Found running Hurl 8.1.0 on examples/api-false-green: the report's identities (and the failing-tests finding) carried
the machine's profile path, and never matched the test file read from the source. The shapes below are Hurl 8.1.0's
own output, only the path substituted.
"""

import json
import os
from pathlib import Path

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


# Bruno 4.4.0 and Newman 6.2.3 JUnit shapes, as written on examples/api-false-green (hostname and ids shortened)
BRUNO_JUNIT = """<?xml version="1.0"?><testsuites>
  <testsuite name="moves (read back)" file="{file}" errors="0" failures="1" skipped="0" tests="2" hostname="H" time="0.3">
    <testcase name="res.status eq 201" status="pass" classname="moves" time="0.1"/>
    <testcase name="the target is credited" status="fail" classname="moves" time="0.1">
      <failure type="failure" message="expected '0' to equal '30'"/></testcase></testsuite></testsuites>"""
NEWMAN_JUNIT = """<?xml version="1.0" encoding="UTF-8"?><testsuites name="{collection}" tests="1" time="0.03">
  <testsuite name="account b is credited (read back)" id="f3" tests="1" failures="1" errors="0" time="0.004">
    <testcase name="credited" time="0.004" classname="AccountBIsCreditedReadBack">
      <failure type="AssertionFailure" message="expected '0' to deeply equal '30'"><![CDATA[Failed 1 times.]]></failure>
    </testcase></testsuite></testsuites>"""
POSTMAN = ('{{"info": {{"name": "{name}", "schema": "https://schema.getpostman.com/json/collection/v2.1.0/collection.json"}}, '
           '"item": [{{"name": "account b is credited (read back)", "request": {{"method": "GET", "url": "{{{{base}}}}/accounts/b"}}}}]}}')


def test_a_bruno_suite_file_relative_to_its_collection_is_resolved_to_the_project_file(tmp_path):
    root = tmp_path / "proj"
    write(root / "api" / "bruno" / "moves.bru", "get {\n  url: {{base}}/a\n}\n")
    write(tmp_path / "r" / "bruno.xml", BRUNO_JUNIT.format(file="moves.bru"))
    [run] = relative_identities(load_result_paths(tmp_path / "r" / "bruno.xml"), root)
    assert {inv.source_paths for inv in run.invocations} == {("api/bruno/moves.bru",)}  # both cases of the suite


def test_an_ambiguous_or_unknown_reported_file_is_dropped_not_guessed(tmp_path):
    root = tmp_path / "proj"
    write(root / "a" / "moves.bru", "x")
    write(root / "b" / "moves.bru", "x")  # two candidates
    write(tmp_path / "r" / "ambiguous.xml", BRUNO_JUNIT.format(file="moves.bru"))
    write(tmp_path / "r2" / "unknown.xml", BRUNO_JUNIT.format(file="gone.bru"))
    for report in (tmp_path / "r" / "ambiguous.xml", tmp_path / "r2" / "unknown.xml"):
        [run] = relative_identities(load_result_paths(report), root)
        assert all(inv.source_paths == () for inv in run.invocations)


def test_a_newman_suite_is_tied_to_the_collection_that_declares_its_request(tmp_path):
    from assertiva.adapters.api_collections import postman_names

    root = tmp_path / "proj"
    write(root / "api" / "transfers.postman_collection.json", POSTMAN.format(name="transfers"))
    write(tmp_path / "r" / "newman.xml", NEWMAN_JUNIT.format(collection="transfers"))
    result = run_audit(root, junit_reports=[tmp_path / "r" / "newman.xml"])
    [finding] = [f for f in result["findings"] if f["code"] == "IMPORTED_TEST_RESULTS_FAILING"]
    assert finding["evidence"]["files"] == ["api/transfers.postman_collection.json"]
    write(root / "copy" / "other.postman_collection.json", POSTMAN.format(name="transfers"))  # same name twice
    assert postman_names(root) == {}  # ambiguous: no link rather than a wrong one


# Schemathesis 4.36.5's JUnit shape: one case per operation, named `METHOD /path`, no file (the machine's name and the
# loopback port are in the report; neither may reach the audit's output)
SCHEMATHESIS_JUNIT = ('<?xml version="1.0" encoding="utf-8"?><testsuites errors="0" failures="1" skipped="0" tests="2">'
                      '<testsuite name="schemathesis" hostname="BUILD-HOST-7" errors="0" failures="1" tests="2">'
                      '<testcase name="POST /transfers" time="0.6"><failure type="failure" message="ST101">- ST101 Server error'
                      '\n\ncurl -X POST http://127.0.0.1:51234/transfers</failure></testcase>'
                      '<testcase name="GET /accounts/{id}" time="0.3"/></testsuite></testsuites>')
SPEC = ('{"openapi": "3.0.3", "info": {"title": "t", "version": "1"}, "paths": {"/transfers": {"post": {"responses": {"201": '
        '{"description": "ok"}}}}, "/accounts/{id}": {"get": {"responses": {"200": {"description": "ok"}}}}}}')


def test_a_schemathesis_case_is_tied_to_the_api_document_that_declares_its_operation(tmp_path):
    from assertiva.api_surface import operation_names

    root = tmp_path / "proj"
    write(root / "openapi.json", SPEC)
    write(tmp_path / "r" / "schemathesis.xml", SCHEMATHESIS_JUNIT)
    result = run_audit(root, junit_reports=[tmp_path / "r" / "schemathesis.xml"])
    [finding] = [f for f in result["findings"] if f["code"] == "IMPORTED_TEST_RESULTS_FAILING"]
    assert finding["evidence"]["files"] == ["openapi.json"] and finding["evidence"]["tests"] == ["schemathesis::POST /transfers"]
    text = str(result)
    assert "BUILD-HOST-7" not in text
    write(root / "v2" / "openapi.yaml", "openapi: 3.0.3\ninfo: {title: t, version: '2'}\npaths:\n  /transfers:\n    post:\n"
                                        "      responses: {'201': {description: ok}}\n")
    assert operation_names(root) == {"GET /accounts/{id}": "openapi.json"}  # POST declared twice: no link, not a guess


# An Inso run report (`inso run collection --output FILE`), in the shape Inso's RunCollectionResultReport writes
# (Kong/insomnia, packages/insomnia-inso/src/commands/run-collection/result-report.ts): the default (safe) data, and
# the full data with a request header and a response body that must not reach the audit
def _inso_report(credited="passed", full=False, error=None, iterations=1):
    def request(rid, name):
        base = {"_id": rid, "type": "Request", "parentId": "wrk_1", "created": 1, "modified": 1, "name": name, "description": ""}
        return {**base, "url": "http://127.0.0.1:8000/x", "headers": [{"name": "Authorization", "value": "Bearer s3cr3t-token"}]} if full else base

    executions = []
    for iteration in range(iterations):
        executions += [
            {"request": request("req_1", "transfer accepted (status only)"), "iteration": iteration,
             "response": {"status": "Created", "code": 201, "responseTime": 3, **({"data": "{\"id\": 1}"} if full else {})},
             "tests": [{"testCase": "accepted", "status": "passed", "executionTime": 1}]},
            {"request": request("req_2", "account b is credited (read back)"), "iteration": iteration,
             "response": {"status": "OK", "code": 200, "responseTime": 2},
             "tests": [{"testCase": "credited", "status": credited, "executionTime": 1,
                        **({"errorMessage": "expected '0' to deeply equal '30'"} if credited == "failed" else {})}]},
            {"request": request("req_3", "health"), "iteration": iteration, "response": {"code": 200, "responseTime": 1}, "tests": []},
        ]
    return json.dumps({"collection": {"_id": "wrk_1", "type": "Workspace", "parentId": None, "created": 1, "modified": 1, "name": "transfers"},
                       "environment": None, "proxy": None, "executions": executions,
                       "timing": {"started": 1, "completed": 2, "responseAverage": 2, "responseMin": 1, "responseMax": 3},
                       "stats": {"iterations": {"total": iterations, "failed": 0}, "requests": {"total": len(executions), "failed": 0},
                                 "tests": {"total": 2 * iterations, "failed": 0}}, "error": error})


INSOMNIA_FILE = Path(__file__).resolve().parents[1] / "examples" / "api-false-green" / "api" / "insomnia" / "transfers.insomnia.yaml"


def test_an_inso_run_report_is_read_and_tied_to_the_insomnia_file(tmp_path):
    root = tmp_path / "proj"
    write(root / "api" / "transfers.insomnia.yaml", INSOMNIA_FILE.read_text(encoding="utf-8"))
    write(tmp_path / "r" / "inso.json", _inso_report(credited="failed", full=True))
    [run] = load_result_paths(tmp_path / "r" / "inso.json")
    assert run.adapter_id == "inso" and {inv.invocation_id: inv.outcome.value for inv in run.invocations} == {
        "transfers/transfer accepted (status only)::accepted": "PASSED",
        "transfers/account b is credited (read back)::credited": "FAILED"}
    assert any("1 request execution(s) ran no script test" in limit for limit in run.limitations)
    result = run_audit(root, junit_reports=[tmp_path / "r" / "inso.json"])
    [finding] = [f for f in result["findings"] if f["code"] == "IMPORTED_TEST_RESULTS_FAILING"]
    assert finding["evidence"]["files"] == ["api/transfers.insomnia.yaml"]
    assert finding["evidence"]["sources"] == [{"adapter": "inso", "file": "inso.json"}]
    assert "s3cr3t" not in str(result) and "127.0.0.1:8000" not in str(result)  # full data is never copied


def test_an_inso_report_with_iterations_or_a_run_error_says_so(tmp_path):
    write(tmp_path / "r1.json", _inso_report(iterations=2))
    [run] = load_result_paths(tmp_path / "r1.json")
    assert len(run.invocations) == 4 and {inv.parameters_id for inv in run.invocations} == {"iteration=0", "iteration=1"}
    assert run.status.value == "PASS"
    write(tmp_path / "r2.json", _inso_report(error="Collection not found in C:\\Users\\someone\\work"))
    [run] = load_result_paths(tmp_path / "r2.json")
    assert run.collection_errors and "someone" not in run.collection_errors[0]


def test_a_postman_collection_mirroring_the_insomnia_one_does_not_hide_either_link(tmp_path):
    """Found running Inso 13.5.0 on examples/api-false-green: its Postman and Insomnia collections share their names,
    so one merged name table dropped both. An Inso result can only come from an Insomnia file, and a Newman one from a
    Postman collection."""
    root = tmp_path / "proj"
    write(root / "api" / "transfers.insomnia.yaml", INSOMNIA_FILE.read_text(encoding="utf-8"))
    write(root / "api" / "transfers.postman_collection.json",
          (INSOMNIA_FILE.parents[1] / "postman" / "transfers.postman_collection.json").read_text(encoding="utf-8"))
    write(tmp_path / "r" / "inso.json", _inso_report(credited="failed"))
    result = run_audit(root, junit_reports=[tmp_path / "r" / "inso.json"])
    [finding] = [f for f in result["findings"] if f["code"] == "IMPORTED_TEST_RESULTS_FAILING"]
    assert finding["evidence"]["files"] == ["api/transfers.insomnia.yaml"]


def test_an_inso_run_that_stopped_with_an_error_fails_the_imported_failure_gate(tmp_path):
    """Audit finding on PR #44: a report whose run stopped with an error, after some tests passed, was read as PASS, so
    `--fail-on imported-failure` let it through. An error makes the run FAIL whether tests passed before it or none ran;
    a clean report, and one whose only gap is a request without tests, still pass."""
    from assertiva import cli

    root = tmp_path / "proj"
    write(root / "api" / "transfers.insomnia.yaml", INSOMNIA_FILE.read_text(encoding="utf-8"))
    early = json.loads(_inso_report())
    early["executions"], early["error"] = [], "Collection not found"
    cases = {"clean": (_inso_report(), 0), "stopped": (_inso_report(error="Request timed out after the first request"), 1),
             "early": (json.dumps(early), 1)}
    for name, (report, expected) in cases.items():
        write(tmp_path / name / "inso.json", report)
        [run] = load_result_paths(tmp_path / name / "inso.json")
        assert run.status.value == ("PASS" if expected == 0 else "FAIL"), name
        args = ["audit", str(root), "--test-results", str(tmp_path / name / "inso.json"), "--report-dir", str(tmp_path / f"out-{name}"),
                "--fail-on", "imported-failure"]
        assert cli.main(args) == expected, name


def test_two_insomnia_files_declaring_the_same_request_link_nothing(tmp_path):
    from assertiva.adapters.api_collections import insomnia_names

    root = tmp_path / "proj"
    for copy in ("a", "b"):
        write(root / copy / "transfers.insomnia.yaml", INSOMNIA_FILE.read_text(encoding="utf-8"))
    assert insomnia_names(root) == {}
    write(tmp_path / "r" / "inso.json", _inso_report(credited="failed"))
    result = run_audit(root, junit_reports=[tmp_path / "r" / "inso.json"])
    [finding] = [f for f in result["findings"] if f["code"] == "IMPORTED_TEST_RESULTS_FAILING"]
    assert finding["evidence"]["files"] == []  # no link rather than a guessed one
