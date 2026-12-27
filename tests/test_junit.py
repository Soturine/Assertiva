"""Portable JUnit XML evidence: 'I have test results' without 'I understand this framework'."""

import json
from pathlib import Path

import pytest
import sys

from assertiva.adapters.junit import load_junit
from assertiva.candidate import StageStatus
from assertiva.models import Outcome

from conftest import write

NESTED = """<?xml version="1.0" encoding="UTF-8"?>
<testsuites name="all">
  <testsuite name="api" tests="3" timestamp="2026-10-05T10:00:00">
    <properties><property name="browser" value="firefox"/></properties>
    <testcase classname="checkout" name="pays" time="0.25"/>
    <testcase classname="checkout" name="rejects card" time="0.10"><failure message="expected 402" type="AssertionError">trace</failure></testcase>
    <testcase classname="checkout" name="db down" time="0.05"><error message="connection refused"/></testcase>
  </testsuite>
  <testsuite name="ui" tests="2">
    <testcase classname="checkout" name="pays" time="1.5"/>
    <testcase classname="checkout" name="legacy" time="0"><skipped message="not on this platform"/></testcase>
  </testsuite>
</testsuites>
"""


def outcomes(run):
    return {inv.invocation_id: inv.outcome for inv in run.invocations}


def test_nested_suites_with_duplicate_names_stay_distinct(tmp_path):
    run = load_junit(write(tmp_path / "junit.xml", NESTED))
    assert outcomes(run) == {
        "all/api::checkout::pays": Outcome.PASSED,
        "all/api::checkout::rejects card": Outcome.FAILED,
        "all/api::checkout::db down": Outcome.ERROR,
        "all/ui::checkout::pays": Outcome.PASSED,
        "all/ui::checkout::legacy": Outcome.SKIPPED,
    }
    assert run.status is StageStatus.FAIL and run.mode == "report"
    failure = next(i for i in run.invocations if i.outcome is Outcome.FAILED)
    assert failure.message == "expected 402" and failure.duration_s == 0.10


def test_suite_properties_and_timestamps_are_preserved(tmp_path):
    run = load_junit(write(tmp_path / "junit.xml", NESTED))
    api = next(s for s in run.metadata["suites"] if s["name"] == "all/api")
    assert api["properties"] == {"browser": "firefox"} and api["timestamp"] == "2026-10-05T10:00:00"


def test_format_limits_are_declared_not_invented(tmp_path):
    run = load_junit(write(tmp_path / "junit.xml", NESTED))
    assert all(inv.parameters_id is None and not inv.inherited for inv in run.invocations)
    assert run.coverage is None
    text = " ".join(run.limitations)
    for missing in ("parameter", "xfail", "retry", "coverage", "materialization"):
        assert missing in text


def test_single_testsuite_root_and_partial_fields(tmp_path):
    run = load_junit(write(tmp_path / "j.xml", '<testsuite><testcase name="only name"/></testsuite>'))
    [inv] = run.invocations
    assert inv.invocation_id == "only name" and inv.duration_s is None and inv.outcome is Outcome.PASSED
    assert run.status is StageStatus.PASS


def test_empty_report_is_unknown_not_pass(tmp_path):
    run = load_junit(write(tmp_path / "j.xml", '<testsuites/>'))
    assert run.status is StageStatus.UNKNOWN and run.invocations == []


def test_all_skipped_is_unknown_not_pass(tmp_path):
    run = load_junit(write(tmp_path / "j.xml", '<testsuite><testcase name="a"><skipped/></testcase></testsuite>'))
    assert run.status is StageStatus.UNKNOWN


def test_malformed_xml_is_blocked(tmp_path):
    run = load_junit(write(tmp_path / "j.xml", "<testsuite><testcase"))
    assert run.status is StageStatus.BLOCKED and run.invocations == []
    assert run.limitations


def test_huge_output_is_bounded(tmp_path):
    noise = "x" * 500_000
    xml = f'<testsuite><testcase name="a"><failure message="{"m" * 50_000}">{noise}</failure><system-out>{noise}</system-out></testcase></testsuite>'
    run = load_junit(write(tmp_path / "j.xml", xml))
    [inv] = run.invocations
    assert len(inv.message) <= 1000
    assert run.metadata["system_out_chars"] == 500_000
    assert len(json.dumps(run.metadata)) < 5000


def test_summarizer_script_uses_the_same_parser(tmp_path):
    from scripts.summarize_junit import summarize

    summary = summarize(write(tmp_path / "junit.xml", NESTED))
    assert summary["executed"] == 5 and summary["passed"] == 2 and summary["failed"] == 2 and summary["skipped"] == 1
    assert {f["id"] for f in summary["failures"]} == {"all/api::checkout::rejects card", "all/api::checkout::db down"}


def test_audit_of_unknown_toolchain_uses_portable_results(tmp_path, capsys):
    from assertiva import cli

    project = tmp_path / "custom-stack"
    write(project / "build.custom", "verify: proprietary\n")
    junit = write(tmp_path / "results.xml", NESTED)
    cli.main(["audit", str(project), "--junit-xml", str(junit), "--output", "json"])
    report = json.loads(capsys.readouterr().out)
    assert report["status"] != "UNKNOWN"
    assert report["states"]["current"]["metrics"]["imported_invocations"]["value"] == 5  # v1.0: counted as imported
    assert "test_invocations" not in report["states"]["current"]["metrics"]
    assert report["states"]["current"]["runs"][0]["adapter"] == "junit-xml"
    # v1.0 addendum CP-B: the file reports failures; Assertiva's runner did not run them, so they are not native
    assert not any(f["code"] in ("NATIVE_TESTS_FAILING", "NATIVE_COLLECTION_ERRORS") for f in report["findings"])
    imported = next(f for f in report["findings"] if f["code"] == "IMPORTED_TEST_RESULTS_FAILING")
    assert imported["evidence"]["provenance"] == "EXTERNAL_UNVERIFIED" and imported["evidence"]["count"] >= 1
    assert any("junit-xml" in item and "not executed by Assertiva" in item for item in report["claim_boundary"]["observed"])
    assert any(f["code"] == "NO_EXECUTABLE_TEST_ADAPTER_RECOGNIZED" for f in report["findings"])


def test_imported_surefire_reruns_keep_their_failed_attempts(tmp_path):
    # a report imported with --junit-xml (not run by Assertiva's Maven adapter) still says a pass came after failures
    report = tmp_path / "TEST-demo.xml"
    report.write_text(
        '<testsuite name="demo"><testcase classname="demo.PriceTest" name="rounds">'
        '<flakyFailure message="expected 3 but was 2"/></testcase>'
        '<testcase classname="demo.PriceTest" name="totals"><failure message="boom"/>'
        '<rerunFailure message="boom"/><rerunFailure message="boom"/></testcase>'
        '<testcase classname="demo.PriceTest" name="plain"/></testsuite>', encoding="utf-8")
    run = load_junit(report)
    by_name = {inv.invocation_id.rsplit("::", 1)[-1]: inv for inv in run.invocations}
    assert by_name["rounds"].outcome is Outcome.PASSED and by_name["rounds"].attempts == 2
    assert "earlier attempts failed" in by_name["rounds"].message
    assert by_name["totals"].outcome is Outcome.FAILED and by_name["totals"].attempts == 3
    assert by_name["plain"].attempts is None  # JUnit XML alone does not say how many attempts ran
    assert any("passed only after earlier failed attempts" in lim for lim in run.limitations)


def test_imported_cases_never_add_to_executed_counts(tmp_path):
    """Randomizer dogfood (AXR-02): one host test executed natively plus N cases read from a JUnit file are two
    sources; the executed counters stay the host's, and the cases are counted as imported."""
    from assertiva.evidence import StateEvidence, state_metrics
    from assertiva.models import Outcome, RunEvidence, TestInvocation
    from assertiva.candidate import StageStatus

    host = RunEvidence(adapter_id="pytest-native", mode="execute", status=StageStatus.PASS,
                       invocations=[TestInvocation("tests/test_host.py::test_lua", "d", "m", outcome=Outcome.PASSED)])
    imported = load_junit(write(tmp_path / "lua.xml", NESTED))
    metrics = state_metrics(StateEvidence("current", "copy", runs=[host, imported]))
    assert metrics["test_invocations"].value == 1 and metrics["passed"].value == 1
    assert metrics["imported_invocations"].value == len(imported.invocations) == 5
    assert metrics["imported_failed"].value == sum(inv.outcome is Outcome.FAILED for inv in imported.invocations)


# --- v1.0 addendum CP-B: failures read from a file are not the native runner's failures ----------------------------

def _findings(report):
    return {f["code"]: f for f in report["findings"]}


@pytest.mark.integration
def test_imported_failures_next_to_a_passing_native_run_are_named_as_imported(tmp_path, capsys):
    from assertiva import cli

    project = tmp_path / "py"
    write(project / "lib.py", "def two():\n    return 2\n")
    write(project / "conftest.py", "")
    write(project / "tests" / "test_lib.py", "from lib import two\n\ndef test_two():\n    assert two() == 2\n")
    junit = write(tmp_path / "secret-ci-export" / "external.xml", NESTED)
    cli.main(["audit", str(project), "--execute", "--python", sys.executable, "--junit-xml", str(junit), "--output", "json",
              "--report-dir", str(tmp_path / "r")])
    report = json.loads(capsys.readouterr().out)
    codes = _findings(report)
    assert "NATIVE_TESTS_FAILING" not in codes  # the native run passed; Assertiva's runner did not fail
    imported = codes["IMPORTED_TEST_RESULTS_FAILING"]["evidence"]
    assert imported["provenance"] == "EXTERNAL_UNVERIFIED" and imported["count"] >= 1
    assert imported["sources"] == [{"adapter": "junit-xml", "file": "external.xml"}]  # never the absolute path
    assert "secret-ci-export" not in json.dumps(codes["IMPORTED_TEST_RESULTS_FAILING"])
    assert "not verified" in imported["revision"]
    metrics = report["states"]["current"]["metrics"]
    assert metrics["failed"]["value"] == 0 and metrics["imported_failed"]["value"] >= 1


@pytest.mark.integration
def test_control_a_native_run_that_fails_is_still_native(tmp_path, capsys):
    from assertiva import cli

    project = tmp_path / "py"
    write(project / "lib.py", "def two():\n    return 2\n")
    write(project / "conftest.py", "")
    write(project / "tests" / "test_lib.py", "from lib import two\n\ndef test_two():\n    assert two() == 3\n")
    cli.main(["audit", str(project), "--execute", "--python", sys.executable, "--output", "json", "--report-dir", str(tmp_path / "r")])
    codes = _findings(json.loads(capsys.readouterr().out))
    assert "NATIVE_TESTS_FAILING" in codes and "IMPORTED_TEST_RESULTS_FAILING" not in codes


BUSTED = Path(__file__).parent / "fixtures" / "busted-results"


@pytest.mark.parametrize("name, status, errors", [
    ("clean", StageStatus.PASS, []),
    ("failing", StageStatus.FAIL, []),
    ("load-error", StageStatus.FAIL, ["spec/broken_spec.lua:1: unexpected symbol near '='"]),
    ("hook-error", StageStatus.FAIL, ["Run 1 of 1: spec/hook_spec.lua:1: no database",
                                      "Run 1 of 1: spec/hook_spec.lua:2: cleanup failed"]),
])
def test_an_error_outside_any_test_fails_the_run(name, status, errors):
    """Busted writes a file that did not load, or a failed hook, beside the tests. Every test listed passed, and the
    runner exited 1: read as PASS, the run was a false green."""
    run = load_junit(BUSTED / f"{name}.xml")
    assert run.status is status
    assert run.collection_errors == errors


def test_an_error_outside_any_test_does_not_publish_local_paths(tmp_path):
    write(tmp_path / "r.xml", "<testsuites><error message='C:\\Users\\someone\\app\\a_spec.lua: bad'/>"
                              "<testsuite><testcase name='a'/></testsuite></testsuites>")
    run = load_junit(tmp_path / "r.xml")
    assert run.status is StageStatus.FAIL
    assert "someone" not in run.collection_errors[0]


@pytest.mark.parametrize("name, code", [("clean", 0), ("load-error", 1)])
def test_the_gate_on_imported_results_sees_an_error_outside_any_test(tmp_path, capsys, name, code):
    from assertiva import cli

    write(tmp_path / "p" / "src" / "cart.lua", "return {}\n")
    assert cli.main(["audit", str(tmp_path / "p"), "--test-results", str(BUSTED / f"{name}.xml"), "--output", "json",
                     "--fail-on", "imported-failure", "--report-dir", str(tmp_path / "r")]) == code
    assert ("IMPORTED_TEST_RESULTS_FAILING" in _findings(json.loads(capsys.readouterr().out))) is bool(code)


# --- a report whose own counts contradict its cases -------------------------------------------------------------------

def _read(tmp_path, xml):
    (tmp_path / "r.xml").write_text(xml, encoding="utf-8")
    return load_junit(tmp_path / "r.xml")


@pytest.mark.parametrize("xml", [
    '<testsuite name="cart" tests="2" failures="1"><testcase name="successful_test"/></testsuite>',
    '<testsuites><testsuite name="cart" tests="1" errors="1"><testcase name="ok"/></testsuite></testsuites>',
    '<testsuites failures="1"><testsuite name="cart"><testcase name="ok"/></testsuite></testsuites>',
    '<testsuite name="cart" failures="1"><testsuite name="inner" failures="0"><testcase name="ok"/></testsuite></testsuite>',
])
def test_a_failure_that_is_only_counted_is_never_a_pass(tmp_path, xml):
    run = _read(tmp_path, xml)
    assert run.status is StageStatus.FAIL
    assert len(run.collection_errors) == 1 and "counts 1 failure(s) or error(s) that no test case shows" in run.collection_errors[0]


def test_the_contradiction_is_said_once_and_where_it_is(tmp_path):
    run = _read(tmp_path, '<testsuites name="all" failures="2"><testsuite name="a" failures="1"><testcase name="bad"><failure/></testcase></testsuite>'
                          '<testsuite name="b" failures="1"><testcase name="ok"/></testsuite></testsuites>')
    assert [e.split(":")[0] for e in run.collection_errors] == ["all/b"]


@pytest.mark.parametrize("xml", [
    '<testsuite tests="1"><testcase name="ok"/></testsuite>',  # the counters are optional
    '<testsuite tests="1" failures="" errors="n/a"><testcase name="ok"/></testsuite>',
    '<testsuite tests="1" failures="0" flakes="1"><testcase name="ok"><flakyFailure/></testcase></testsuite>',  # Surefire: a retry that passed
    '<testsuite tests="7" failures="0"><testcase name="ok"/></testsuite>',  # Catch2 counts assertions, not cases
])
def test_what_is_not_a_contradiction_stays_a_pass(tmp_path, xml):
    run = _read(tmp_path, xml)
    assert run.status is StageStatus.PASS and run.collection_errors == []


def test_several_failures_in_one_case_explain_the_count(tmp_path):
    run = _read(tmp_path, '<testsuite failures="2"><testcase name="bad"><failure/><failure/></testcase></testsuite>')
    assert run.status is StageStatus.FAIL and run.collection_errors == []


def test_fewer_cases_than_the_report_counts_is_said(tmp_path):
    run = _read(tmp_path, '<testsuite name="cart" tests="3"><testcase name="ok"/></testsuite>')
    assert any("counts 3 tests and lists 1" in li for li in run.limitations)


# --- what a case says in `status` (CTest and GoogleTest) ----------------------------------------------------------------

@pytest.mark.parametrize("case, outcome", [
    ('<testcase name="off" status="disabled"><properties/><system-out>Disabled</system-out></testcase>', Outcome.SKIPPED),
    ('<testcase name="off" status="notrun" result="suppressed"/>', Outcome.SKIPPED),
    ('<testcase name="gone" status="notrun"><skipped message="Unable to find executable"/></testcase>', Outcome.ERROR),
    ('<testcase name="later" status="notrun"><skipped message="SKIP_REGULAR_EXPRESSION_MATCHED"/></testcase>', Outcome.SKIPPED),
    ('<testcase name="ok" status="run"/>', Outcome.PASSED),
])
def test_a_case_that_did_not_run_is_not_a_pass(tmp_path, case, outcome):
    run = _read(tmp_path, f'<testsuite name="s">{case}<testcase name="other"/></testsuite>')
    assert run.invocations[0].outcome is outcome
    assert run.status is (StageStatus.FAIL if outcome is Outcome.ERROR else StageStatus.PASS)


def test_a_test_phpunit_only_calls_risky_did_not_fail(tmp_path):
    """PHPUnit 8 and 9 write a test without assertions as an <error> and still end with code 0."""
    case = '<testcase name="testNothing" class="FeeTest" assertions="0"><error type="PHPUnit\\Framework\\{}">Risky Test</error></testcase>'
    risky = _read(tmp_path, f'<testsuite name="s" tests="1" errors="1">{case.format("RiskyTestError")}</testsuite>')
    assert (risky.invocations[0].outcome, risky.status) == (Outcome.PASSED, StageStatus.PASS)
    assert "1 test(s) are risky for PHPUnit (they made no assertion or broke a strict rule): testNothing" in risky.limitations[-1]
    assert _read(tmp_path, f'<testsuite name="s" tests="1" errors="1">{case.format("Exception")}</testsuite>').status is StageStatus.FAIL
