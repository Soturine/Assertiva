"""DG12-05: a directory of test results is read file by file; nothing in it is lost silently.

Before: any directory was read as Allure results, so a folder of JUnit XML files (a failure among them) gave an empty
UNKNOWN run with no diagnostic."""

import json

from assertiva.adapters.portable_results import load_result_paths, load_results
from assertiva.candidate import StageStatus
from assertiva.models import Outcome

from conftest import write

SUITE_A = '<testsuite name="a" tests="2"><testcase classname="t" name="ok"/><testcase classname="t" name="bad"><failure message="boom"/></testcase></testsuite>'
SUITE_B = '<testsuites><testsuite name="b" tests="1"><testcase classname="u" name="ok2"/></testsuite></testsuites>'
CTRF = {"results": {"tool": {"name": "x"}, "summary": {}, "tests": [{"name": "c1", "status": "passed", "duration": 1}]}}


def _mixed(tmp_path):
    d = tmp_path / "results"
    write(d / "a.xml", SUITE_A)
    write(d / "nested" / "b.xml", SUITE_B)
    write(d / "broken.xml", "<testsuite><testcase")
    write(d / "c.ctrf.json", json.dumps(CTRF))
    write(d / "notes.txt", "not a result")
    return d


def test_a_directory_of_junit_and_ctrf_keeps_every_result_and_the_failure(tmp_path):
    runs = load_result_paths(_mixed(tmp_path))
    by_file = {r.metadata["ingested_from"]["file"]: r for r in runs}
    assert set(by_file) == {"a.xml", "nested/b.xml", "broken.xml", "c.ctrf.json"}
    assert by_file["a.xml"].status is StageStatus.FAIL
    assert {inv.outcome for inv in by_file["a.xml"].invocations} == {Outcome.PASSED, Outcome.FAILED}
    assert by_file["broken.xml"].status is StageStatus.BLOCKED  # rejected, and said so
    assert by_file["c.ctrf.json"].status is StageStatus.PASS
    summary = runs[0].metadata["ingested_from"]["directory_summary"]
    assert summary == {"discovered": 5, "parsed": 3, "rejected": ["broken.xml"], "unrecognized": ["notes.txt"]}


def test_an_empty_directory_is_not_a_silent_success(tmp_path):
    (tmp_path / "empty").mkdir()
    [run] = load_result_paths(tmp_path / "empty")
    assert run.status is StageStatus.UNKNOWN and not run.invocations
    assert any("no test result file" in lim for lim in run.limitations)


def test_an_allure_directory_is_still_read_as_allure(tmp_path):
    d = tmp_path / "allure"
    write(d / "1-result.json", json.dumps({"name": "t", "fullName": "m.t", "status": "passed", "historyId": "h"}))
    [run] = load_result_paths(d)
    assert run.adapter_id == "allure" and run.status is StageStatus.PASS
    assert load_results(d).adapter_id == "allure"  # the single-path reader keeps its behavior for Allure


def test_a_single_file_is_one_run_as_before(tmp_path):
    [run] = load_result_paths(write(tmp_path / "a.xml", SUITE_A))
    assert run.adapter_id == "junit-xml" and run.status is StageStatus.FAIL


def test_audit_ingests_a_result_directory_file_by_file(tmp_path):
    from assertiva.audit import run_audit

    write(tmp_path / "p" / "app.py", "X = 1\n")
    report = run_audit(tmp_path / "p", junit_reports=[_mixed(tmp_path)])
    runs = [r for r in report["states"]["current"]["runs"] if r["mode"] == "report"]
    assert sum(r["invocations"] for r in runs) == 4 and any(r["status"] == "FAIL" for r in runs)
