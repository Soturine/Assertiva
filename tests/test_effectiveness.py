"""Test effectiveness: one model over normalized facts, the same rules in every language.

The matrix fixture writes the same defects in Python, JavaScript and Kotlin; each rule is accepted only when it
fires in every ecosystem, and the strong control test is never nominated anywhere.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from assertiva.adapters.mutation import load_mutation_report
from assertiva.adapters.test_facts import collect
from assertiva.audit import run_audit
from assertiva.candidate import CandidateChangeKind, CandidateTestChange, StageStatus
from assertiva.effectiveness import TestFacts as Facts, candidates, metrics, mutation_contribution, summarize
from assertiva.evidence import StateEvidence
from assertiva.improve import _mutation_stage, _owned_by, _retirement
from assertiva.models import MutantRecord, MutantStatus, MutationRun
from assertiva.report_html import render_html

from conftest import write
from test_report import assert_schema_shape

MATRIX = Path(__file__).parent / "fixtures" / "effectiveness-matrix"

# defect -> the test that carries it, per language (the control test carries none)
EXPECTED = {
    "python": {"control": "test_total_applies_discount", "SWALLOWED_EXCEPTION": "test_total_swallowed",
               "CONDITIONAL_ASSERTION": "test_total_conditional", "TAUTOLOGY": "test_total_tautology",
               "STATUS_ONLY": "test_status_only", "BROAD_ERROR": "test_any_error", "FIDELITY": "test_publishes_total",
               "REDUNDANCY": ("test_sum_copy_one", "test_sum_copy_two"), "DUPLICATE_CASES": "test_rows", "WAIT": "test_waits"},
    "javascript": {"control": "applies discount", "SWALLOWED_EXCEPTION": "swallowed", "CONDITIONAL_ASSERTION": "conditional",
                   "TAUTOLOGY": "tautology", "STATUS_ONLY": "status only", "BROAD_ERROR": "any error", "FIDELITY": "publishes total",
                   "REDUNDANCY": ("sum copy one", "sum copy two"), "DUPLICATE_CASES": "each@", "WAIT": "waits"},
    "jvm": {"control": "appliesDiscount", "SWALLOWED_EXCEPTION": "swallowed", "CONDITIONAL_ASSERTION": "conditional",
            "TAUTOLOGY": "tautology", "STATUS_ONLY": "statusOnly", "BROAD_ERROR": "anyError", "FIDELITY": "publishesTotal",
            "REDUNDANCY": ("sumCopyOne", "sumCopyTwo"), "DUPLICATE_CASES": "rows", "WAIT": "waits"},
}


def _name(test_id: str) -> str:
    return test_id.replace(" › ", "::").rsplit("::", 1)[-1]


@pytest.fixture(scope="module")
def matrix():
    facts, limits = collect(MATRIX)
    return facts, summarize(facts, limits)


@pytest.mark.parametrize("language", sorted(EXPECTED))
def test_the_same_defects_are_found_in_every_language(matrix, language):
    facts, summary = matrix
    expected = EXPECTED[language]
    found = [c for c in summary["candidates"] if c["language"] == language]
    names = lambda kind, key=None, value=None: {_name(t) for c in found if c["kind"] == kind  # noqa: E731
                                                and (key is None or c["detail"].get(key) == value) for t in c["tests"]}
    for smell in ("SWALLOWED_EXCEPTION", "CONDITIONAL_ASSERTION", "TAUTOLOGY"):
        assert names("FALSE_GREEN", "pattern", smell) == {expected[smell]}, smell
    assert names("WEAK_ORACLE") == {expected["STATUS_ONLY"], expected["BROAD_ERROR"]}
    assert names("FIDELITY_MISMATCH") == {expected["FIDELITY"]}
    assert names("REDUNDANCY") == set(expected["REDUNDANCY"])
    duplicates = names("DUPLICATE_CASES")
    assert len(duplicates) == 1 and next(iter(duplicates)).startswith(expected["DUPLICATE_CASES"])
    assert {_name(t) for c in found if c["kind"] == "SMELL" for t in c["tests"]} == {expected["WAIT"]}
    nominated = {_name(t) for c in found for t in c["tests"]}
    assert expected["control"] in {_name(f.test_id) for f in facts if f.language == language}
    assert expected["control"] not in nominated  # a strong, direct test is never a candidate
    assert summary["languages"][language]["limitations"]  # each extractor states what it cannot see


def test_every_candidate_states_its_basis_and_what_would_settle_it(matrix):
    _, summary = matrix
    for c in summary["candidates"]:
        assert c["shows"] and c["why"] and c["resolve_with"] and c["recommendation"]
        assert c["basis"] in ("INFERRED", "CONFIRMED", "UNKNOWN")
    assert "score" not in json.dumps(summary).lower().replace("no score", "")


def _facts(test_id, **kw):
    base = dict(path="t", language="x", oracles=("VALUE",), body_signature="same", component=".")
    return Facts(test_id=test_id, **{**base, **kw})


def test_same_assertions_after_different_setup_are_not_redundant():
    found = candidates([_facts("a", oracle_signature="r == 7", body_signature="r = total([3, 4])"),
                        _facts("b", oracle_signature="r == 7", body_signature="r = total([7])")])
    assert not [c for c in found if c.kind == "REDUNDANCY"]


def test_identical_tests_of_different_components_are_not_redundant():
    found = candidates([_facts("a", component="web"), _facts("b", component="mobile")])
    assert not [c for c in found if c.kind == "REDUNDANCY"]
    assert [c for c in candidates([_facts("a"), _facts("b")]) if c.kind == "REDUNDANCY"]


def test_integration_with_one_real_boundary_is_not_a_fidelity_mismatch():
    honest = _facts("a", declared_level="INTEGRATION", boundaries=("DATABASE", "HTTP"), simulated=("HTTP",))
    fake = _facts("b", declared_level="INTEGRATION", boundaries=("HTTP",), simulated=("HTTP",), body_signature="other")
    found = [c for c in candidates([honest, fake]) if c.kind == "FIDELITY_MISMATCH"]
    assert [c.tests for c in found] == [["b"]]


def test_exception_ignored_in_cleanup_is_not_a_false_green(tmp_path):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_cleanup.py").write_text(
        "def test_reads(tmp_path):\n"
        "    handle = open(tmp_path / 'f', 'w')\n"
        "    try:\n"
        "        assert handle.writable()\n"
        "    finally:\n"
        "        try:\n"
        "            handle.close()\n"
        "        except OSError:\n"
        "            pass\n", encoding="utf-8")
    facts, _ = collect(tmp_path)
    assert facts and "SWALLOWED_EXCEPTION" not in facts[0].smells


def _run(*mutants, locations=None, complete=True, tied=True):
    # tied: the report's source and tests match the state it is attached to (what attach_mutation establishes)
    run = MutationRun(source="m.json", mutants=list(mutants), test_locations=dict(locations or {}), killers_complete=complete,
                      matches_state=True if tied else None)
    run.counts = {MutantStatus.KILLED.value: len(mutants)}
    return run


def _mutant(mid, *killers, status=MutantStatus.KILLED):
    return MutantRecord(mutant_id=mid, status=status, native_status=status.value, path="src/pricing.py", line=int(mid[1:]),
                        operator="op", killed_by=killers)


def test_mutation_contribution_separates_exclusive_from_shared_detection():
    view = mutation_contribution([_run(_mutant("m1", "a"), _mutant("m2", "a", "b"), _mutant("m3", "b"))])
    assert view["available"]
    assert view["tests"] == {"a": {"kills": 2, "exclusive": 1}, "b": {"kills": 2, "exclusive": 1}}
    assert view["exclusive_protection"] == {"a": ["m1"], "b": ["m3"]}
    assert not mutation_contribution([_run(_mutant("m1"))])["available"]  # no killing tests named: no claim


def _retire(path):
    return CandidateTestChange("c1", path, CandidateChangeKind.RETIRE_CANDIDATE, "removed in candidate")


def _state(*runs):
    return StateEvidence(label="baseline", observed_in="copy", mutation=list(runs))


def test_retiring_the_only_detector_of_a_mutant_fails_fault_sensitivity():
    baseline = _state(_run(_mutant("m1", "tests/test_old.py::test_edge"), _mutant("m2", "tests/test_old.py::test_a", "tests/test_new.py::test_a")))
    failures, unknown, passed = _retirement([_retire("tests/test_old.py")], baseline)
    assert failures and "RETIRED_TEST_EXCLUSIVE_DETECTION" in failures[0] and "src/pricing.py:1" in failures[0]
    result = _mutation_stage(StateEvidence(label="candidate", observed_in="copy"), [_retire("tests/test_old.py")], baseline)
    assert result.status is StageStatus.FAIL


def test_retiring_tests_whose_detections_are_shared_passes_that_check():
    baseline = _state(_run(_mutant("m1", "tests/test_old.py::test_a", "tests/test_new.py::test_a")))
    assert _retirement([_retire("tests/test_old.py")], baseline)[0] == []
    result = _mutation_stage(StateEvidence(label="candidate", observed_in="copy"), [_retire("tests/test_old.py")], baseline)
    assert result.status is StageStatus.PASS


def test_retirement_without_per_test_detection_is_not_proven():
    _, unknown, _ = _retirement([_retire("tests/test_old.py")], _state())
    assert unknown and "not proven" in unknown[0]
    result = _mutation_stage(StateEvidence(label="candidate", observed_in="copy"), [_retire("tests/test_old.py")], _state())
    assert result.status is StageStatus.NOT_RUN  # never a pass without evidence


def test_killing_tests_are_matched_to_retired_files_in_each_report_style():
    assert _owned_by("tests/test_old.py::test_a", None, "tests/test_old.py")
    assert _owned_by("17", "src/old.test.js", "src/old.test.js")
    assert _owned_by("demo.OldTest.edge(demo.OldTest)", "demo/OldTest", "src/test/kotlin/demo/OldTest.kt")
    assert not _owned_by("demo.NewTest.edge(demo.NewTest)", "demo/NewTest", "src/test/kotlin/demo/OldTest.kt")
    assert not _owned_by("tests/test_old_extra.py::test_a", None, "tests/test_old.py")


def test_mutation_reports_name_the_file_or_class_of_each_killing_test(tmp_path):
    report = tmp_path / "mutation.json"
    report.write_text(json.dumps({
        "schemaVersion": "2", "thresholds": {"high": 80, "low": 60},
        "files": {"src/pricing.js": {"language": "javascript", "source": "", "mutants": [
            {"id": "1", "mutatorName": "ArithmeticOperator", "status": "Killed", "killedBy": ["0"], "location": {"start": {"line": 2, "column": 1}}}]}},
        "testFiles": {"src/pricing.test.js": {"tests": [{"id": "0", "name": "applies discount"}]}},
    }), encoding="utf-8")
    assert load_mutation_report(report).test_locations == {"0": "src/pricing.test.js"}
    pit = tmp_path / "mutations.xml"
    pit.write_text(
        "<mutations><mutation detected='true' status='KILLED'><sourceFile>Pricing.kt</sourceFile><mutatedClass>demo.Pricing</mutatedClass>"
        "<mutatedMethod>total</mutatedMethod><lineNumber>3</lineNumber><mutator>MATH</mutator>"
        "<killingTest>demo.PricingTest.[engine:junit-jupiter]/[class:demo.PricingTest]/[method:appliesDiscount()]</killingTest>"
        "<description>replaced</description></mutation></mutations>", encoding="utf-8")
    run = load_mutation_report(pit)
    assert set(run.test_locations.values()) == {"demo/PricingTest"}


def test_effectiveness_metrics_compare_states_without_a_score(matrix):
    _, summary = matrix
    values = metrics(summary)
    assert values["false_green_candidates"] == 9 and values["fidelity_mismatches"] == 3 and values["redundancy_candidates"] == 3
    assert values["false_green_tests"] == 9 and values["redundancy_tests"] == 6  # one pattern per matrix test; pairs of copies
    assert set(values) == {"false_green_candidates", "false_green_tests", "fidelity_mismatches", "redundancy_candidates",
                           "redundancy_tests", "distinct_oracle_signatures"}


def test_audit_reports_effectiveness_with_findings_panel_and_schema():
    report = run_audit(MATRIX)
    assert_schema_shape(report)
    assert set(report["test_effectiveness"]["languages"]) == {"python", "javascript", "jvm"}
    codes = {f["code"] for f in report["findings"]}
    assert {"FALSE_GREEN_CANDIDATE", "TEST_FIDELITY_MISMATCH", "REDUNDANCY_CANDIDATE", "WEAK_ORACLE_SIGNAL"} <= codes
    html = render_html(report)
    assert 'id="effectiveness"' in html and "RETIRED" not in html
    assert "Efetividade dos testes" in render_html(report, lang="pt-BR")


# --- calibration: negatives that must not be nominated, from the dogfood and from each ecosystem's idioms ----------

CALIBRATION = {
    "py/tests/test_cases.py": '''
import time
import unittest

import pytest


def assert_total(value, expected):
    assert value == expected


def test_session_expires_after_ttl(cache):
    cache.put("k", 1, ttl=0.01)
    time.sleep(0.02)
    assert cache.get("k") is None


def test_branch_checks_both_paths(flag):
    if flag:
        assert compute() == 1
    else:
        assert compute() == 2


def test_uses_helper():
    assert_total(compute(), 3)


class Base(unittest.TestCase):
    def check(self, value):
        self.assertEqual(value, 3)


class TestInherited(Base):
    def test_inherited_helper(self):
        self.check(compute())


@pytest.mark.asyncio
async def test_async_value(service):
    assert await service.total() == 3
''',
    "js/package.json": '{"name": "calibration"}',
    "js/src/cases.test.ts": '''
import { expect, test } from '@playwright/test'

test('fills the form', async ({ page }) => {
  await page.fill('#qty', '2')
  await expect(page.locator('#total')).toHaveText('6')
})

test('debounce waits before saving', async () => {
  await new Promise((r) => setTimeout(r, 300))
  expect(save).toHaveBeenCalledTimes(1)
})

test('both branches check', () => {
  if (mode === 'a') {
    expect(run()).toBe(1)
  } else {
    expect(run()).toBe(2)
  }
})

test('every item is priced', () => {
  items.forEach((item) => expect(item.price).toBe(3))
})

test('rejects awaited', async () => {
  await expect(load()).rejects.toThrow('not found')
})
''',
    "jvm/build.gradle.kts": "",
    "jvm/src/test/kotlin/demo/CasesTest.kt": '''
package demo

class CasesTest {
    @Test
    fun accepts() = assertTrue(isValid("abc"))

    @Test
    fun requestTimesOut() {
        Thread.sleep(50)
        assertThrows<TimeoutException> { client.await() }
    }

    @Test
    fun bothBranches() {
        if (flag) {
            assertEquals(1, run())
        } else {
            fail("unexpected mode")
        }
    }
}
''',
}


@pytest.fixture(scope="module")
def calibration(tmp_path_factory):
    root = tmp_path_factory.mktemp("calibration")
    for rel, text in CALIBRATION.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text, encoding="utf-8")
    facts, limits = collect(root)
    return {_name(f.test_id): f for f in facts}, summarize(facts, limits)


def test_calibration_negatives_are_not_nominated(calibration):
    facts, summary = calibration
    expected = {"test_session_expires_after_ttl", "test_branch_checks_both_paths", "test_uses_helper", "test_inherited_helper",
                "test_async_value", "fills the form", "debounce waits before saving", "both branches check",
                "every item is priced", "rejects awaited", "accepts", "requestTimesOut", "bothBranches"}
    assert expected <= set(facts), expected - set(facts)
    nominated = {_name(t) for c in summary["candidates"] for t in c["tests"]}
    assert not nominated & expected, nominated & expected


def test_calibration_reads_each_idiom(calibration):
    facts, _ = calibration
    assert facts["fills the form"].oracles == ("VALUE",)  # the `({ page })` parameter is not mistaken for the body
    assert facts["accepts"].oracles == ("VALUE",)  # Kotlin expression body; a predicate checked exactly pins a value
    assert facts["requestTimesOut"].oracles == ("SPECIFIC_ERROR",) and "SLEEP" not in facts["requestTimesOut"].smells
    assert "HELPER" in facts["test_uses_helper"].oracles
    assert facts["rejects awaited"].oracles == ("SPECIFIC_ERROR",) and "UNAWAITED_ASYNC" not in facts["rejects awaited"].smells


def test_a_sleep_inside_a_stub_handed_to_the_code_is_not_a_fixed_wait(tmp_path):
    """A coroutine that never ends, passed to a watchdog, is the stimulus; a helper the test calls still waits."""
    write(tmp_path / "tests" / "test_watch.py",
          "import asyncio\nimport time\n\n\ndef test_handed(watch):\n    async def stuck():\n        await asyncio.sleep(30)\n\n"
          "    assert watch(stuck) == 'stopped'\n\n\ndef test_called(store):\n    def pause():\n        time.sleep(0.2)\n\n"
          "    store.put(1)\n    pause()\n    assert store.get() == 1\n\n\ndef test_lambda(watch):\n"
          "    assert watch(lambda: time.sleep(5)) == 'stopped'\n")
    facts = {f.test_id.rsplit("::", 1)[-1]: f for f in collect(tmp_path)[0]}
    assert "SLEEP" not in facts["test_handed"].smells and "SLEEP" not in facts["test_lambda"].smells
    assert "SLEEP" in facts["test_called"].smells


def test_an_unawaited_rejection_and_a_sleep_without_timing_subject_stay_leads(tmp_path):
    (tmp_path / "a.test.js").write_text(
        "test('loads', () => {\n  expect(load()).rejects.toThrow('x')\n})\n"
        "test('saves', async () => {\n  await new Promise((r) => setTimeout(r, 300))\n  expect(saved()).toBe(true)\n})\n", encoding="utf-8")
    facts = {_name(f.test_id): f for f in collect(tmp_path)[0]}
    assert "UNAWAITED_ASYNC" in facts["loads"].smells and "FIXED_WAIT" in facts["saves"].smells
    found = summarize(list(facts.values()), {})["candidates"]
    assert all(c["basis"] == "INFERRED" for c in found if c["kind"] in ("FALSE_GREEN", "SMELL"))  # leads, never confirmed


def test_the_agent_decides_each_candidate_and_the_engine_fact_stays():
    """Agent-led: a candidate is the engine's lead; the agent's assessment confirms or rejects it per test, with
    evidence, and the engine's finding is kept unchanged beside that decision."""
    from assertiva.assessment import apply_assessment

    report = run_audit(MATRIX)
    green = [f for f in report["findings"] if f["code"] == "FALSE_GREEN_CANDIDATE"]
    assert len({f["id"] for f in green}) == len(green) == 9  # one reviewable finding per language and pattern
    target = next(f for f in green if f["evidence"]["language"] == "python" and f["evidence"]["detail"]["pattern"] == "CONDITIONAL_ASSERTION")
    assert target["evidence"]["basis"] == "INFERRED" and target["evidence"]["count"] == 1
    out = apply_assessment(report, {"run_id": report["run_id"], "summary": "Reviewed the conditional test.", "findings": [],
                                    "dispositions": [{"finding": target["id"], "disposition": "FALSE_POSITIVE",
                                                      "rationale": "The flag is a fixture that is always set in this suite.",
                                                      "evidence": ["py/tests/test_pricing.py:18"], "scope": {"reviewed": 1, "of": 1}}]})
    kept = next(f for f in out["findings"] if f["id"] == target["id"])
    assert kept["evidence"] == target["evidence"] and kept["summary"] == target["summary"]
    assert kept["assessment"]["disposition"] == "FALSE_POSITIVE" and kept["priority"] == "none"


def test_an_expected_exception_in_the_else_branch_is_a_check(tmp_path):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_branch.py").write_text(
        "import pytest\n\n"
        "@pytest.mark.parametrize('bad', [False, True])\n"
        "def test_verify(bad):\n"
        "    if not bad:\n"
        "        assert verify() == 1\n"
        "    else:\n"
        "        with pytest.raises(ValueError):\n"
        "            verify()\n", encoding="utf-8")
    [fact] = collect(tmp_path)[0]
    assert "CONDITIONAL_ASSERTION" not in fact.smells  # found by running the model on Assertiva's own suite


def test_an_expected_exception_on_every_visit_is_a_check(tmp_path):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_extra.py").write_text(
        "from contextlib import contextmanager\n\n"
        "import pytest\n\n"
        "@contextmanager\n"
        "def refused(code):\n"
        "    with pytest.raises(ValueError, match=code):\n"
        "        yield\n\n"
        "@pytest.mark.parametrize('kind', ['a', 'b'])\n"
        "def test_raises(kind):\n"
        "    with pytest.raises(ValueError, match=kind):\n"
        "        load(kind)\n"
        "    if kind == 'a':\n"
        "        assert target() == 1\n\n"
        "@pytest.mark.parametrize('kind', ['a', 'b'])\n"
        "def test_helper(kind):\n"
        "    with refused(kind):\n"
        "        load(kind)\n"
        "    if kind == 'a':\n"
        "        assert target() == 1\n\n"
        "@pytest.mark.parametrize('kind', ['a', 'b'])\n"
        "def test_control_raises_is_conditional_too(kind):\n"
        "    if kind == 'a':\n"
        "        with pytest.raises(ValueError):\n"
        "            load(kind)\n"
        "    if kind == 'b':\n"
        "        assert target() == 1\n\n"
        "@pytest.mark.parametrize('kind', ['a', 'b'])\n"
        "def test_control_nested_check_never_called(kind):\n"
        "    def check():\n"
        "        with pytest.raises(ValueError):\n"
        "            load(kind)\n"
        "    if kind == 'a':\n"
        "        assert target() == 1\n", encoding="utf-8")
    flagged = {f.test_id.split("::")[-1] for f in collect(tmp_path)[0] if "CONDITIONAL_ASSERTION" in f.smells}
    assert flagged == {"test_control_raises_is_conditional_too", "test_control_nested_check_never_called"}


def test_fixture_projects_inside_test_directories_are_inputs_not_tests(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.test.js").write_text("test('own', () => {\n  expect(f()).toBe(1)\n})\n", encoding="utf-8")
    fixture = tmp_path / "tests" / "fixtures" / "bad-project" / "src"
    fixture.mkdir(parents=True)
    (fixture / "b.test.js").write_text("test('seeded defect', () => {\n  expect(true).toBe(true)\n})\n", encoding="utf-8")
    facts, limits = collect(tmp_path)
    assert [_name(f.test_id) for f in facts] == ["own"]  # found by the self-audit: seeded defects were counted
    assert any("fixture projects" in limit for limit in limits["javascript"])
    assert collect(MATRIX)[0]  # a fixture audited as its own project is still read


# --- parameter rows: structural repetition (a fact of the source) apart from inferred redundancy -----------------

def _duplicates(root):
    facts, limits = collect(root)
    return [c for c in summarize(facts, limits)["candidates"] if c["kind"] == "DUPLICATE_CASES"]


def test_stacked_parametrize_tables_multiply_and_are_not_repeated_rows(tmp_path):
    write(tmp_path / "tests" / "test_grid.py",
          "import pytest\n\n"
          "@pytest.mark.parametrize('width', [1, 2])\n"
          "@pytest.mark.parametrize('height', [1, 2])\n"
          "def test_area(width, height):\n    assert width * height > 0\n")
    assert _duplicates(tmp_path) == []  # 0.7.2 joined both tables and reported 1 and 2 as repeated rows


def test_a_repeated_literal_row_is_confirmed_structure_and_inferred_redundancy(tmp_path):
    write(tmp_path / "tests" / "test_rows.py",
          "import pytest\n\n"
          "@pytest.mark.parametrize('price, expected', [(1, 1), (4, 4), (1, 1)])\n"
          "def test_rows(price, expected):\n    assert price == expected\n\n"
          "@pytest.mark.parametrize('user', [make_user(), make_user()])\n"
          "def test_users(user):\n    assert user.active\n")
    found = {_name(c["tests"][0]): c for c in _duplicates(tmp_path)}
    assert found["test_rows"]["basis"] == "CONFIRMED"
    assert found["test_rows"]["detail"]["repetition"] == "IDENTICAL_LITERAL_ROWS" and found["test_rows"]["detail"]["redundancy"] == "INFERRED"
    assert found["test_users"]["basis"] == "INFERRED"  # written alike, computed at run time: values may differ
    assert found["test_users"]["detail"]["repetition"] == "IDENTICAL_ROW_EXPRESSIONS"


def test_each_rows_are_top_level_elements_and_comments_are_not_rows(tmp_path):
    write(tmp_path / "src" / "rows.test.js",
          "test.each([[[1], 1], [[1], 2]])('distinct %j', (p, e) => {\n  expect(f(p)).toBe(e)\n})\n"
          "test.each([\n  [2, 2],\n  // [2, 2],\n  [3, 3],\n])('commented %j', (p, e) => {\n  expect(f(p)).toBe(e)\n})\n"
          "test.each([[{ a: [1] }, 1], [{ a: [1] }, 1]])('repeated %j', (p, e) => {\n  expect(f(p)).toBe(e)\n})\n"
          "test.each([[make(), 1], [make(), 1]])('computed %j', (p, e) => {\n  expect(f(p)).toBe(e)\n})\n")
    found = {c["tests"][0].rsplit("@", 1)[-1]: c for c in _duplicates(tmp_path)}
    assert set(found) == {"11", "14"}  # the lines of the repeated and the computed tables only
    assert found["11"]["basis"] == "CONFIRMED" and found["11"]["detail"]["rows"] == ["[{ a: [1] }, 1]"]
    assert found["14"]["basis"] == "INFERRED"


def test_csv_source_rows_are_its_values_not_comments_or_settings(tmp_path):
    write(tmp_path / "src" / "test" / "kotlin" / "RowsTest.kt",
          "import org.junit.jupiter.params.ParameterizedTest\nimport org.junit.jupiter.params.provider.CsvSource\n\n"
          "class RowsTest {\n"
          "    @ParameterizedTest\n"
          "    @CsvSource(value = [\"f(1), 1\", \"f(2), 2\" /* , \"f(2), 2\" */], nullValues = [\"N/A\", \"N/A\"])\n"
          "    fun distinct(call: String, expected: Int) {\n        assertEquals(expected, run(call))\n    }\n\n"
          "    @ParameterizedTest\n"
          "    @CsvSource(textBlock = \"\"\"\n        1, 1\n        # 1, 1\n        2, 2\n        1, 1\n    \"\"\")\n"
          "    fun repeated(price: Int, expected: Int) {\n        assertEquals(expected, price)\n    }\n}\n")
    facts, _ = collect(tmp_path)
    rows = {_name(f.test_id): f.parameters for f in facts}
    assert rows["distinct"] == ("f(1), 1", "f(2), 2")
    assert rows["repeated"] == ("1, 1", "2, 2", "1, 1")
    assert [(_name(c["tests"][0]), c["basis"]) for c in _duplicates(tmp_path)] == [("repeated", "CONFIRMED")]


def test_metrics_count_signals_and_distinct_tests_apart():
    both = _facts("a", smells=("SWALLOWED_EXCEPTION", "CONDITIONAL_ASSERTION"), body_signature="a")
    one = _facts("b", smells=("TAUTOLOGY",), body_signature="b")
    values = metrics(summarize([both, one], {}))
    assert values["false_green_candidates"] == 3  # (test, pattern) pairs, as in 0.7.2
    assert values["false_green_tests"] == 2  # the tests behind them, each once


# --- characterization of the Kotlin/Java facts simplified in 0.7.3 (same output as 0.7.2) ------------------------

def test_jvm_ui_and_doubles_map_to_the_same_boundaries(tmp_path):
    write(tmp_path / "app" / "src" / "test" / "kotlin" / "ScreenTest.kt",
          "class ScreenTest {\n"
          "    @Test\n    fun showsTotal() {\n        composeTestRule.onNodeWithText(\"Total\").assertIsDisplayed()\n    }\n"
          "    @Test\n    fun loads() {\n        val api = mockk<PriceApi>()\n        val repo = mockk<PriceRepository>()\n"
          "        val c = mockk<Clock>()\n        val s = mockk<PriceService>()\n        assertEquals(3, load(api, repo, c, s))\n    }\n}\n")
    write(tmp_path / "app" / "src" / "androidTest" / "kotlin" / "ScreenDeviceTest.kt",
          "class ScreenDeviceTest {\n    @Test\n    fun showsTotalOnDevice() {\n"
          "        composeTestRule.onNodeWithText(\"Total\").assertIsDisplayed()\n    }\n}\n")
    facts = {_name(f.test_id): f for f in collect(tmp_path)[0]}
    assert facts["showsTotal"].boundaries == ("DEVICE",) and facts["showsTotal"].simulated == ("DEVICE",)
    assert facts["showsTotalOnDevice"].boundaries == ("DEVICE",) and facts["showsTotalOnDevice"].simulated == ()
    assert facts["loads"].simulated == ("DATABASE", "HTTP") and facts["loads"].boundaries == ("DATABASE", "HTTP")
    assert "EXCESSIVE_MOCKING" in facts["loads"].smells


def test_same_body_over_different_parameter_tables_is_not_redundant(tmp_path):
    # found by the confirmation benchmark (tests/fixtures/confirmation/v1/kt-thermostat); reproduced here so that the
    # confirmation set is not used to calibrate the rule
    write(tmp_path / "tests" / "test_tables.py",
          "import pytest\n\n"
          "@pytest.mark.parametrize('n, expected', [(1, 2), (2, 4)])\n"
          "def test_small(n, expected):\n    assert double(n) == expected\n\n"
          "@pytest.mark.parametrize('n, expected', [(100, 200), (-1, -2)])\n"
          "def test_edges(n, expected):\n    assert double(n) == expected\n\n"
          "@pytest.mark.parametrize('n, expected', [(1, 2), (2, 4)])\n"
          "def test_small_again(n, expected):\n    assert double(n) == expected\n")
    found = [c for c in candidates(collect(tmp_path)[0]) if c.kind == "REDUNDANCY"]
    assert [sorted(_name(t) for t in c.tests) for c in found] == [["test_small", "test_small_again"]]


# --- a retirement is decided only on evidence that can decide it (0.7.3) -------------------------------------------

def test_the_only_named_detector_in_an_incomplete_report_is_unknown_not_exclusive():
    # tools stop at the first failing test by default: the named killer may have unrecorded peers
    baseline = _state(_run(_mutant("m1", "tests/test_old.py::test_edge"), complete=False))
    failures, unknown, passed = _retirement([_retire("tests/test_old.py")], baseline)
    assert not failures and not passed and "does not record every detecting test" in unknown[0]
    assert _mutation_stage(StateEvidence(label="candidate", observed_in="copy"), [_retire("tests/test_old.py")], baseline).status is not StageStatus.PASS


def test_detected_mutants_without_named_detectors_block_a_retirement_pass():
    baseline = _state(_run(_mutant("m1", "tests/test_old.py::test_a", "tests/test_new.py::test_a"), _mutant("m2")))
    failures, unknown, passed = _retirement([_retire("tests/test_old.py")], baseline)
    assert not failures and not passed and "name no detecting test" in unknown[0]  # 0.7.2 passed: m2 was skipped


def test_carried_over_mutation_results_do_not_prove_a_retirement():
    run = _run(_mutant("m1", "tests/test_old.py::test_a", "tests/test_new.py::test_a"))
    run.reused = 1
    failures, unknown, passed = _retirement([_retire("tests/test_old.py")], _state(run))
    assert not passed and any("carried over" in u for u in unknown)


def test_contribution_says_when_exclusive_means_only_named():
    view = mutation_contribution([_run(_mutant("m1", "a"), complete=False)])
    assert view["killers_complete"] is False and "lower bound" in view["note"]
    assert mutation_contribution([_run(_mutant("m1", "a"))])["killers_complete"] is True


def test_carried_over_mutation_results_never_pass_the_stage_alone():
    candidate = StateEvidence(label="candidate", observed_in="copy")
    run = _run(_mutant("m1", "tests/test_a.py::test_a"))
    run.reused = 1
    candidate.mutation = [run]
    result = _mutation_stage(candidate)
    assert result.status is StageStatus.UNKNOWN and "carried over" in result.summary
    fresh = StateEvidence(label="candidate", observed_in="copy")
    fresh.mutation = [_run(_mutant("m1", "tests/test_a.py::test_a"))]
    assert _mutation_stage(fresh).status is StageStatus.PASS


def test_an_assert_on_a_tuple_cannot_fail_and_a_parenthesised_compare_can(tmp_path):
    # found by the 0.7.3 research (Python warns "assertion is always true"); 0.7.2 counted it as a value oracle
    write(tmp_path / "tests" / "test_t.py",
          'def test_tuple():\n    assert (total(2) == 4, "doubles")\n\n\n'
          'def test_parenthesised():\n    assert (total(2) == 4)\n\n\n'
          'def test_compares_a_tuple():\n    assert pair() == (1, 2)\n')
    facts = {_name(f.test_id): f for f in collect(tmp_path)[0]}
    assert "TAUTOLOGY" in facts["test_tuple"].smells
    assert "TAUTOLOGY" not in facts["test_parenthesised"].smells and "TAUTOLOGY" not in facts["test_compares_a_tuple"].smells


def test_mock_checks_that_cannot_fail_are_false_greens_and_real_ones_are_not(tmp_path):
    # research wave 1: an uncalled mock assertion and a `called_*` misspelling check nothing
    write(tmp_path / "tests" / "test_m.py",
          "from unittest import mock\n\n"
          "def test_uncalled():\n    m = mock.Mock()\n    run(m)\n    m.assert_called_once\n\n\n"
          "def test_misspelled_statement():\n    m = mock.Mock()\n    run(m)\n    m.called_once_with(1)\n\n\n"
          "def test_misspelled_assert():\n    m = mock.Mock()\n    run(m)\n    assert m.called_once_with(1)\n\n\n"
          "def test_called_flag():\n    m = mock.Mock()\n    run(m)\n    assert m.called\n\n\n"
          "def test_real_check():\n    m = mock.Mock()\n    run(m)\n    m.assert_called_once_with(1)\n")
    facts = {_name(f.test_id): f for f in collect(tmp_path)[0]}
    for name in ("test_uncalled", "test_misspelled_statement", "test_misspelled_assert"):
        assert "NO_OP_ASSERTION" in facts[name].smells, name
    for name in ("test_called_flag", "test_real_check"):
        assert "NO_OP_ASSERTION" not in facts[name].smells, name
    found = [c for c in candidates(list(facts.values())) if c.kind == "FALSE_GREEN" and c.detail["pattern"] == "NO_OP_ASSERTION"]
    assert len(found) == 1 and len(found[0].tests) == 3


def test_an_expected_value_computed_by_the_same_call_is_a_determinism_check(tmp_path):
    write(tmp_path / "tests" / "test_s.py",
          "import unittest\n\n"
          "def test_through_a_name():\n    expected = total([1, 2])\n    assert total([1, 2]) == expected\n\n\n"
          "def test_inline():\n    assert total([1, 2]) == total([1, 2])\n\n\n"
          "def test_contract_value():\n    expected = 3\n    assert total([1, 2]) == expected\n\n\n"
          "def test_other_input():\n    expected = total([2, 1])\n    assert total([1, 2]) == expected\n\n\n"
          "def test_name_reassigned():\n    expected = total([1, 2])\n    expected = 3\n    assert total([1, 2]) == expected\n\n\n"
          # found by running the rule on this repository: the same call before and after an action is a state check
          "def test_state_before_and_after():\n    before = fingerprint(root)\n    run(root)\n    assert fingerprint(root) == before\n\n\n"
          "class T(unittest.TestCase):\n    def test_unittest(self):\n        want = total([1, 2])\n        self.assertEqual(total([1, 2]), want)\n")
    facts = {_name(f.test_id): f for f in collect(tmp_path)[0]}
    # AG-05 / AX-E05 (0.10.0): the same call on both sides runs the code twice: a weak determinism oracle, not a tautology.
    # AXF-03 (0.10.1 candidate): through a name assigned just before, it is the same check, judged the same way (0.10.0
    # called this form a SELF_REFERENTIAL_ORACLE false green while calling the inline form a determinism check)
    for name in ("test_inline", "test_through_a_name", "test_unittest"):
        assert facts[name].oracles == ("DETERMINISM",) and not {"TAUTOLOGY", "SELF_REFERENTIAL_ORACLE"} & set(facts[name].smells), name
    # controls: a contract value, another input, a reassigned name, a state check around an action are not determinism
    for name in ("test_contract_value", "test_other_input", "test_name_reassigned", "test_state_before_and_after"):
        assert facts[name].oracles == ("VALUE",) and "SELF_REFERENTIAL_ORACLE" not in facts[name].smells, name


def test_complete_tied_matrices_show_subsumption_on_known_mutants_never_a_removal():
    view = mutation_contribution([_run(_mutant("m1", "a", "b"), _mutant("m2", "b"), _mutant("m3", "c", "d"), _mutant("m4", "c", "d"))])
    assert view["subsumed"] == {"a": ["b"]} and view["same_detection"] == [["c", "d"]]
    assert "never remove on this alone" in view["subsumption_note"]
    for run in ([_run(_mutant("m1", "a", "b"), _mutant("m2", "b"), complete=False)],
                [_run(_mutant("m1", "a", "b"), _mutant("m2", "b"), tied=False)]):
        view = mutation_contribution(run)
        assert view["subsumed"] == {} and "not computed" in view["subsumption_note"]


def test_numeric_test_ids_of_different_reports_are_different_tests():
    first, second = _run(_mutant("m1", "2")), _run(_mutant("m1", "2"))
    first.tool = second.tool = "StrykerJS"
    second.test_names, second.test_locations = {"2": "applies the rate"}, {"2": "src/rate.test.js"}
    view = mutation_contribution([first, second])
    assert set(view["tests"]) == {"StrykerJS#2", "applies the rate (src/rate.test.js)"}


_JS_CANNOT_FAIL = """
test('matcher never called', () => { expect(spy).toHaveBeenCalled; });
test('no matcher', () => { expect(() => parse('x')); });
test('same both sides', () => { expect(total(cart)).toEqual(total(cart)); });
test('same value both sides', () => { const x = 1; expect(x).toBe(x); });
test('expected from the same call', () => {
  const expected = total(cart);
  expect(total(cart)).toBe(expected);
});
"""
_JS_SOUND = """
test('called', () => { expect(spy).toHaveBeenCalled(); });
test('negated and awaited', async () => { await expect(load()).rejects.not.toThrow(); });
test('chained on the next line', () => {
  expect(total(cart))
    .toBe(1500);
});
test('different strings', () => { expect(f("a")).toBe(f("b")); });
test('state before and after', () => {
  const before = snapshot(store);
  store.clear();
  expect(snapshot(store)).not.toEqual(before);
});
test('assertion counts', () => { expect.assertions(1); expect(add(1, 2)).toBe(3); });
"""


def test_js_assertions_that_cannot_fail_are_false_green_candidates(tmp_path):
    from conftest import write

    write(tmp_path / "src" / "bad.test.js", _JS_CANNOT_FAIL)
    write(tmp_path / "src" / "good.test.js", _JS_SOUND)
    facts, _ = collect(tmp_path)
    smells = {f.test_id.split(" › ")[1]: set(f.smells) for f in facts}
    assert "NO_OP_ASSERTION" in smells["matcher never called"] and "NO_OP_ASSERTION" in smells["no matcher"]
    # DG-0101-09: the same call twice (inline or through a name) is the weak determinism oracle Python reads (AG-05,
    # AXF-03), not a false green; the same value twice still cannot fail
    oracles = {f.test_id.split(" › ")[1]: f.oracles for f in facts}
    for name in ("same both sides", "expected from the same call"):
        assert oracles[name] == ("DETERMINISM",) and not smells[name] & {"TAUTOLOGY", "SELF_REFERENTIAL_ORACLE"}, name
    assert "TAUTOLOGY" in smells["same value both sides"]
    sound = {"called", "negated and awaited", "chained on the next line", "different strings", "state before and after", "assertion counts"}
    assert all(not smells[name] & {"NO_OP_ASSERTION", "TAUTOLOGY", "SELF_REFERENTIAL_ORACLE"} for name in sound), smells


_JVM = """
class PricingTest {
    @Test fun noOp() { assertThat(price(1)) }
    @Test fun sameBothSides() { assertEquals(price(cart), price(cart)) }
    @Test fun junit4Message() { assertEquals("same", price(cart), price(cart)) }
    @Test fun fromTheSameCall() {
        val expected = price(cart)
        assertThat(price(cart)).isEqualTo(expected)
    }
    @Test fun sound() { assertThat(price(cart)).isEqualTo(1500) }
    @Test fun hamcrest() { assertThat(price(cart), equalTo(1500)) }
    @Test fun chainedNextLine() {
        assertThat(price(cart))
            .isEqualTo(1500)
    }
    @Test fun different() { assertEquals(price("a"), price("b")) }
    @Test fun sameValue() { assertEquals(cart, cart) }
}
"""


def test_jvm_assertions_that_cannot_fail_are_false_green_candidates(tmp_path):
    from conftest import write

    write(tmp_path / "src" / "test" / "kotlin" / "PricingTest.kt", _JVM)
    facts, _ = collect(tmp_path)
    smells = {f.test_id.split("::")[1]: set(f.smells) for f in facts}
    assert "NO_OP_ASSERTION" in smells["noOp"]
    # DG-0101-09: the same call twice is a weak determinism oracle in every language; the same value twice is a tautology
    oracles = {f.test_id.split("::")[1]: f.oracles for f in facts}
    for name in ("sameBothSides", "junit4Message", "fromTheSameCall"):
        assert oracles[name] == ("DETERMINISM",) and not smells[name] & {"TAUTOLOGY", "SELF_REFERENTIAL_ORACLE"}, name
    assert "TAUTOLOGY" in smells["sameValue"]
    for name in ("sound", "hamcrest", "chainedNextLine", "different"):
        assert not smells[name] & {"NO_OP_ASSERTION", "TAUTOLOGY", "SELF_REFERENTIAL_ORACLE"}, (name, smells[name])


def test_oracle_basis_separates_stated_contracts_from_recorded_output_and_leaves_literals_undetermined(tmp_path):
    from conftest import write

    from assertiva.effectiveness import oracle_basis

    write(tmp_path / "tests" / "test_rates.py", (
        "from hypothesis import given, strategies as st\n"
        "import jsonschema\n\n"
        "@given(st.integers(min_value=0))\n"
        "def test_discount_never_exceeds_total(total):\n    assert discount(total) <= total\n\n"
        "def test_payload_matches_the_schema():\n    jsonschema.validate(payload(), SCHEMA)\n    assert payload()['id']\n\n"
        "def test_report_matches_snapshot(snapshot):\n    assert render() == snapshot\n\n"
        "def test_report_matches_golden():\n    assert render() == open('tests/data/report.golden.txt').read()\n\n"
        "def test_member_discount():\n    assert discount(15000) == 1500\n\n"
        "def test_state_is_restored():\n    snapshot = store.dump()\n    store.reset()\n    assert store.dump() == snapshot\n"))
    write(tmp_path / "web" / "src" / "view.test.js", (
        "test('renders', () => { expect(render()).toMatchSnapshot(); });\n"
        "test('never negative', () => { fc.assert(fc.property(fc.nat(), (n) => discount(n) >= 0)); });\n"))
    write(tmp_path / "jvm" / "src" / "test" / "kotlin" / "RateTest.kt", (
        "class RateTest {\n"
        "    @Property fun neverNegative(@ForAll n: Int) { assertThat(rate(n)).isGreaterThanOrEqualTo(0) }\n"
        "    @Test fun approved() { Approvals.verify(report()) }\n}\n"))
    facts, _ = collect(tmp_path)
    by_name = {f.test_id.replace(" › ", "::").split("::")[-1]: set(f.basis_signals) for f in facts}
    assert by_name["test_discount_never_exceeds_total"] == {"PROPERTY"} and by_name["test_payload_matches_the_schema"] == {"SCHEMA"}
    assert by_name["test_report_matches_snapshot"] == {"SNAPSHOT"} and by_name["test_report_matches_golden"] == {"GOLDEN_FILE"}
    assert by_name["renders"] == {"SNAPSHOT"} and by_name["never negative"] == {"PROPERTY"}
    assert by_name["neverNegative"] == {"PROPERTY"} and by_name["approved"] == {"APPROVAL"}
    assert by_name["test_member_discount"] == set() and by_name["test_state_is_restored"] == set()  # a variable named snapshot
    view = oracle_basis(facts)
    assert view["contract"] == 4 and view["characterization"] == 4 and view["undetermined"] >= 2
    assert "undetermined" in view["note"]


def test_each_boundary_is_placed_on_the_fidelity_ladder(tmp_path):
    from conftest import write

    from assertiva.effectiveness import fidelity_ladder

    write(tmp_path / "tests" / "test_py.py", (
        "import responses\nfrom unittest import mock\n\n"
        "def test_double():\n    with mock.patch('shop.api_client.get') as get:\n        get.return_value = 1\n        assert pay() == 1\n\n"
        "@responses.activate\ndef test_intercepted():\n    responses.add(responses.GET, 'https://x', json={})\n    assert requests.get('https://x').ok\n\n"
        "def test_in_process(client):\n    assert client.get('/orders').status_code == 200\n\n"
        "def test_disposable():\n    with PostgresContainer('postgres:17') as pg:\n        assert repository.save(1)\n"))
    write(tmp_path / "web" / "src" / "a.test.js", (
        "test('simulated dom', () => { render(App); expect(screen.getByText('Hi')).toBeTruthy(); });\n"
        "test('real browser', async () => { await page.goto('/'); await expect(page.locator('h1')).toHaveText('Hi'); });\n"))
    write(tmp_path / "app" / "src" / "test" / "kotlin" / "ApiTest.kt", (
        "class ApiTest {\n    @Test fun fakeServer() { val server = MockWebServer(); server.enqueue(r); assertEquals(1, call()) }\n}\n"))
    facts, _ = collect(tmp_path)
    rungs = {f.test_id.replace(" › ", "::").split("::")[-1]: set(f.rungs) for f in facts}
    assert "NETWORK:DOUBLE" in rungs["test_double"]
    assert "NETWORK:INTERCEPTED" in rungs["test_intercepted"]
    assert rungs["test_in_process"] == {"HTTP:IN_PROCESS"}
    assert "DATABASE:DISPOSABLE_REAL" in rungs["test_disposable"]
    assert rungs["simulated dom"] == {"BROWSER:SIMULATOR"} and rungs["real browser"] == {"BROWSER:REAL"}
    assert rungs["fakeServer"] == {"HTTP:SIMULATOR"}
    ladder = fidelity_ladder(facts)
    assert ladder["boundaries"]["BROWSER"] == {"SIMULATOR": 1, "REAL": 1} and "not that the run reached it" in ladder["note"]


# --- AXF-DF-02 (Derivanta Framework dogfood): the same patch in successive blocks, and captured output, are not
# collaborators; five Derivanta tests that run the real code with paths redirected and stdout captured were flagged

def test_repeated_patches_and_captured_output_are_not_excessive_mocking(tmp_path):
    write(tmp_path / "tests" / "test_cli.py",
          "from unittest import mock\nimport cli as mod\n\n"
          "def test_exit_codes(tmp_path):\n"
          "    with mock.patch.object(mod, 'CASES', tmp_path), mock.patch('sys.stdout'), mock.patch('sys.stderr'):\n"
          "        assert mod.main([]) == 0\n"
          "    with mock.patch.object(mod, 'CASES', tmp_path), mock.patch('sys.stdout'), mock.patch('sys.stderr'):\n"
          "        assert mod.main(['--bad']) == 2\n"
          "    with mock.patch.object(mod, 'CASES', tmp_path), mock.patch('builtins.print'):\n"
          "        assert mod.main(['--json']) == 0\n")
    facts = {_name(f.test_id): f for f in collect(tmp_path)[0]}
    assert "EXCESSIVE_MOCKING" not in facts["test_exit_codes"].smells


def test_four_distinct_replaced_collaborators_are_still_excessive_mocking(tmp_path):
    # the negative control: distinct attributes of one module are distinct replacements, and output is not counted
    write(tmp_path / "tests" / "test_service.py",
          "from unittest import mock\nimport service as mod\n\n"
          "def test_charge():\n"
          "    with mock.patch.object(mod, 'gateway'), mock.patch.object(mod, 'ledger'), \\\n"
          "            mock.patch.object(mod, 'clock'), mock.patch('service.notify'), mock.patch('sys.stdout'):\n"
          "        assert mod.charge(3) == 3\n"
          "def test_three():\n"
          "    with mock.patch.object(mod, 'gateway'), mock.patch.object(mod, 'ledger'), \\\n"
          "            mock.patch.object(mod, 'clock'), mock.patch('builtins.print'), mock.patch('sys.stderr'):\n"
          "        assert mod.charge(3) == 3\n")
    facts = {_name(f.test_id): f for f in collect(tmp_path)[0]}
    assert "EXCESSIVE_MOCKING" in facts["test_charge"].smells
    assert "EXCESSIVE_MOCKING" not in facts["test_three"].smells
