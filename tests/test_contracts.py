"""Consumer-driven contracts. The fixtures are real: pact-python 4.1.0 (Pact Rust FFI 0.5.10) wrote the contracts from
consumer tests and verified them against small local providers (tests/fixtures/contracts/generate*.py): one correct,
one answering a string where the consumer expects an integer, an empty contract, and the failing interaction marked
pending. Two of those runs report success without verifying everything; the evidence must say so."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from assertiva import cli
from assertiva.adapters.contracts import findings, load_contract_evidence

FIXTURES = Path(__file__).parent / "fixtures" / "contracts"


def _load(name):
    return load_contract_evidence(FIXTURES / name)


def test_a_verification_that_checked_every_interaction_is_verified():
    item = _load("verification-verified.json")
    assert item["status"] == "VERIFIED" and item["verified"] == item["interactions"] == 2 and findings(item) == []


def test_a_mismatch_fails_with_what_differs():
    item = _load("verification-broken.json")
    [finding] = findings(item)
    assert item["status"] == "FAILED" and finding.code == "CONTRACT_VERIFICATION_FAILED" and finding.severity == "high"
    assert "Expected '1500' (String) to be an integer" in " ".join(finding.evidence["mismatches"])


def test_green_runs_that_verified_nothing_or_only_pending_are_not_verified():
    empty, pending = _load("verification-empty.json"), _load("verification-pending.json")
    assert empty["tool_result"] is True and empty["status"] == "EMPTY"  # the tool says success
    assert pending["tool_result"] is True and pending["status"] == "PENDING_FAILURES" and pending["verified"] == 1
    assert [f.code for f in findings(empty) + findings(pending)] == ["CONTRACT_EMPTY", "CONTRACT_PENDING_FAILURES"]


def test_a_contract_file_alone_proves_nothing_about_the_provider():
    contract, empty = _load("pacts/orders-web-pricing-api.json"), _load("pacts/reports-job-pricing-api.json")
    assert contract["status"] == "NOT_VERIFIED" and contract["interactions"] == 2
    assert contract["provider_states"] == ["a member order of 150.00", "no order 999"] and contract["specification"] == "4.0"
    assert empty["status"] == "EMPTY"


def test_other_json_is_refused_with_a_reason(tmp_path):
    (tmp_path / "x.json").write_text('{"results": {}}', encoding="utf-8")
    assert "neither a Pact contract" in load_contract_evidence(tmp_path / "x.json")["error"]


@pytest.mark.integration
def test_audit_reports_contract_evidence(calc_project, tmp_path, capsys):
    capsys.readouterr()
    cli.main(["audit", str(calc_project), "--report-dir", str(tmp_path / "r"), "--python", sys.executable, "--output", "json",
              *[arg for name in ("verification-verified.json", "verification-empty.json", "verification-pending.json")
                for arg in ("--contract", str(FIXTURES / name))]])
    report = json.loads(capsys.readouterr().out)
    assert [c["status"] for c in report["contracts"]] == ["VERIFIED", "EMPTY", "PENDING_FAILURES"]
    assert {f["code"] for f in report["findings"]} >= {"CONTRACT_EMPTY", "CONTRACT_PENDING_FAILURES"}
    assert 'id="contracts"' in (tmp_path / "r" / "audit.html").read_text(encoding="utf-8")


# AS-API-04: oasdiff 1.46.0's own output for the API false-green example's document against a revision that removes
# GET /transfers/{id} and makes `amount` a number (the compared files given by absolute path, as a CI job may)
OASDIFF = [
    {"id": "request-property-type-changed", "text": "the `amount` request property `type` changed from `string` to `number`",
     "level": 3, "operation": "POST", "path": "/transfers", "section": "paths",
     "baseSource": {"file": "/home/someone/work/base.json", "line": 11, "column": 91},
     "revisionSource": {"file": "/home/someone/work/revision.json", "line": 46, "column": 11}, "fingerprint": "dc43ed0dd944"},
    {"id": "api-path-removed-without-deprecation", "text": "API path removed without deprecation", "level": 3,
     "operation": "GET", "path": "/transfers/{id}", "section": "paths",
     "baseSource": {"file": "/home/someone/work/base.json", "line": 17, "column": 7}, "fingerprint": "6ad271241ef2"},
    {"id": "api-tag-added", "text": "api tag `x` added", "level": 1, "operation": "GET", "path": "/accounts/{id}"},
]
OASDIFF_JUNIT = ('<?xml version="1.0" encoding="UTF-8"?><testsuites><testsuite package="com.oasdiff" time="0" tests="1" '
                 'errors="0" failures="1" name="OASDiff"><testcase name="api-path-removed-without-deprecation" '
                 'classname="OASDiff" time="0"><failure message="Breaking change detected">API path removed without '
                 'deprecation</failure></testcase></testsuite></testsuites>')


def test_an_oasdiff_report_is_a_breaking_contract_change_not_a_test_failure(tmp_path):
    path = tmp_path / "breaking.json"
    path.write_text(json.dumps(OASDIFF), encoding="utf-8")
    item = load_contract_evidence(path)
    [finding] = findings(item)
    assert item["kind"] == "api-diff" and item["changes"] == 3 and item["breaking"] == 2
    assert finding.code == "API_CONTRACT_BREAKING_CHANGE" and finding.severity == "medium"
    assert finding.evidence["breaking_changes"][1] == "GET /transfers/{id} [api-path-removed-without-deprecation] API path removed without deprecation"
    assert "someone" not in json.dumps(item) + json.dumps(finding.evidence)  # the compared files' paths are not kept


def test_an_oasdiff_report_without_a_breaking_change_says_nothing(tmp_path):
    for name, data in (("none.json", []), ("info.json", OASDIFF[2:])):
        (tmp_path / name).write_text(json.dumps(data), encoding="utf-8")
        item = load_contract_evidence(tmp_path / name)
        assert item["status"] == "NO_BREAKING_CHANGE" and findings(item) == []


def test_oasdiff_junit_given_as_test_results_is_read_as_a_contract_change(tmp_path):
    from assertiva.audit import run_audit

    root = tmp_path / "proj"
    (root / "tests").mkdir(parents=True)
    (root / "tests" / "test_x.py").write_text("def test_x():\n    assert 1 + 1 == 2\n", encoding="utf-8")
    (tmp_path / "r").mkdir()
    (tmp_path / "r" / "oasdiff.xml").write_text(OASDIFF_JUNIT, encoding="utf-8")
    result = run_audit(root, junit_reports=[tmp_path / "r" / "oasdiff.xml"])
    codes = [f["code"] for f in result["findings"]]
    assert "API_CONTRACT_BREAKING_CHANGE" in codes and "IMPORTED_TEST_RESULTS_FAILING" not in codes
    [finding] = [f for f in result["findings"] if f["code"] == "API_CONTRACT_BREAKING_CHANGE"]
    assert finding["evidence"]["breaking_changes"] == ["[api-path-removed-without-deprecation] API path removed without deprecation"]
    assert not any(inv for run in result["states"]["current"]["runs"] for inv in run.get("outcomes_by_invocation", {}))


def test_a_test_still_calling_an_operation_the_diff_removes_is_named(tmp_path):
    """Q-API-03: the diff removes GET /transfers/{id} (and, without deprecation, GET /accounts/{id}); a test request
    for /api/accounts/a (the project's document serves under /api) is tied to it; POST /transfers is untouched."""
    from assertiva.audit import run_audit

    root = tmp_path / "proj"
    (root / "tests").mkdir(parents=True)
    (root / "openapi.json").write_text(json.dumps({"openapi": "3.0.3", "info": {"title": "t", "version": "1"},
                                                   "servers": [{"url": "http://localhost/api"}], "paths": {
        "/accounts/{id}": {"get": {"responses": {"200": {"description": "ok"}}}},
        "/transfers": {"post": {"responses": {"201": {"description": "ok"}}}}}}), encoding="utf-8")
    (root / "tests" / "test_api.py").write_text(
        "import requests\n\ndef test_balance():\n    assert requests.get(f'{BASE}/api/accounts/a').json()['balance'] == '70'\n\n"
        "def test_pay():\n    assert requests.post(f'{BASE}/api/transfers', json={}).status_code == 201\n", encoding="utf-8")
    diff = OASDIFF[:2] + [{"id": "api-removed-without-deprecation", "text": "api removed without deprecation", "level": 3,
                           "operation": "GET", "path": "/accounts/{id}"}]
    (tmp_path / "diff.json").write_text(json.dumps(diff), encoding="utf-8")
    result = run_audit(root, contract_reports=[tmp_path / "diff.json"])
    [finding] = [f for f in result["findings"] if f["code"] == "API_REMOVED_OPERATION_STILL_CALLED"]
    assert finding["evidence"]["operations"] == [{"operation": "GET /accounts/{id}", "diff": "diff.json", "count": 1,
                                                  "tests": ["tests/test_api.py"]}]  # GET /transfers/{id}: no caller
    (tmp_path / "junit").mkdir()
    (tmp_path / "junit" / "oasdiff.xml").write_text(OASDIFF_JUNIT, encoding="utf-8")
    result = run_audit(root, junit_reports=[tmp_path / "junit"])  # the JUnit names no operation: nothing to link
    assert "API_REMOVED_OPERATION_STILL_CALLED" not in [f["code"] for f in result["findings"]]
