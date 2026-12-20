"""Gaps found dogfooding a private TypeScript monorepo (npm workspaces, Vitest 5 at the root, Playwright in a
workspace package) on 20/12/2026. Each test was red before its change."""

from __future__ import annotations

from pathlib import Path

from conftest import write

from assertiva.adapters.test_facts import _javascript_facts, _js_oracle
from assertiva.audit import unexecuted_test_files
from assertiva.candidate import StageStatus
from assertiva.effectiveness import TestFacts as Facts
from assertiva.models import Outcome, RunEvidence, TestInvocation as Invocation


# --- oracle classification ----------------------------------------------------------------------------------------

def test_a_comparison_with_zero_is_existence_only_for_a_size_or_position():
    """`expect(screenX(p)).toBeLessThan(0)` ("left of the screen") and `expect(signedArea(poly)).toBeGreaterThan(0)`
    ("counter-clockwise") are sign contracts; they were all reported as weak EXISTENCE oracles."""
    assert _js_oracle("screenX([300, 120, 0], [0, 0, 0], [0, 0, -100])", "toBeLessThan", "0)") == "VALUE"
    assert _js_oracle("signedArea(fitFourier(cw, 3))", "toBeGreaterThan", "0)") == "VALUE"
    assert _js_oracle("list.length", "toBeLessThan", "0)") == "VALUE"
    # what the rule is for stays weak
    assert _js_oracle("items.length", "toBeGreaterThan", "0)") == "EXISTENCE"
    assert _js_oracle("rows.size", "toBeGreaterThanOrEqual", "1)") == "EXISTENCE"
    assert _js_oracle("names.indexOf(x)", "toBeGreaterThan", "-1)") == "EXISTENCE"
    assert _js_oracle("page.getByRole('row').count()", "toBeGreaterThanOrEqual", "1)") == "EXISTENCE"


def test_status_only_needs_an_http_status_as_the_expected_value():
    """`expect(findGroupSeats(...).status).toBe('region-only')` asserts a domain state with a specific value."""
    assert _js_oracle("findGroupSeats([seg('A', 1, '????')], { size: 2 }).status", "toBe", "'region-only')") == "VALUE"
    assert _js_oracle("job.status", "toEqual", "'done')") == "VALUE"
    assert _js_oracle("res.status", "toBe", "200)") == "STATUS_ONLY"
    assert _js_oracle("response.statusCode", "toEqual", "404)") == "STATUS_ONLY"
    assert _js_oracle("res.status()", "toBe", "StatusCodes.CREATED)") == "STATUS_ONLY"


def test_sign_contract_tests_are_not_weak_oracle_candidates(tmp_path):
    write(tmp_path / "src" / "frame.test.ts", """
import { expect, it } from 'vitest';
it('seen from the east, south is on the left', () => {
  expect(screenX([300, 120, 0], [0, 0, 0], [0, 0, -100])).toBeLessThan(0);
  expect(screenX([300, 120, 0], [0, 0, 0], [0, 0, 100])).toBeGreaterThan(0);
});
it('unknown state gives region only', () => {
  expect(findGroupSeats([seg('A')], { size: 2 }).status).toBe('region-only');
});
it('some rows exist', () => {
  expect(rows.length).toBeGreaterThan(0);
});
""")
    oracles = {f.test_id.split(" \u203a ")[1]: f.oracles for f in _javascript_facts(tmp_path)}
    assert oracles["seen from the east, south is on the left"] == ("VALUE",)
    assert oracles["unknown state gives region only"] == ("VALUE",)
    assert oracles["some rows exist"] == ("EXISTENCE",)


# --- test files read but never run --------------------------------------------------------------------------------

def _run(*files: str) -> RunEvidence:
    invocations = [Invocation(invocation_id=f"{f} \u203a t", declaration_id=f"{f} \u203a t", materialization_id=f"{f} \u203a t",
                                  outcome=Outcome.PASSED, source_paths=(f,)) for f in files]
    return RunEvidence(adapter_id="vitest", mode="execute", status=StageStatus.PASS, invocations=invocations)


def _facts(*files: str, language: str = "javascript") -> list[Facts]:
    return [Facts(test_id=f"{f} \u203a t", path=f, language=language) for f in files]


def test_files_of_another_runner_in_a_workspace_package_are_reported_as_not_executed():
    """Vitest ran the unit tests at the root; the Playwright specs under apps/web/e2e were counted statically (20
    browser tests) and the report never said they had not run."""
    facts = _facts("packages/core/test/a.test.ts", "apps/web/src/b.test.ts", "apps/web/e2e/app.spec.ts", "apps/web/e2e/a11y.spec.ts")
    run = _run("packages/core/test/a.test.ts", "apps/web/src/b.test.ts")
    assert unexecuted_test_files(facts, [run]) == ["apps/web/e2e/a11y.spec.ts", "apps/web/e2e/app.spec.ts"]


def test_nothing_is_claimed_when_the_runs_name_no_file_of_that_language():
    """A JUnit run names classes, not files: no overlap, nothing to compare, nothing claimed."""
    junit = RunEvidence(adapter_id="maven", mode="execute", status=StageStatus.PASS, invocations=[
        Invocation(invocation_id="com.acme.PriceTest.rounds", declaration_id="com.acme.PriceTest.rounds",
                       materialization_id="com.acme.PriceTest.rounds", outcome=Outcome.PASSED)])
    facts = _facts("src/test/java/com/acme/PriceTest.java", language="java")
    assert unexecuted_test_files(facts, [junit]) == []


def test_no_runs_or_only_ingested_results_claim_nothing():
    facts = _facts("a.test.ts")
    assert unexecuted_test_files(facts, []) == []
    ingested = _run("b.test.ts")
    ingested.mode = "report"
    assert unexecuted_test_files(facts, [ingested]) == []


def test_windows_separators_in_reported_paths_are_normalized():
    run = _run("apps\\web\\src\\b.test.ts")
    assert unexecuted_test_files(_facts("apps/web/src/b.test.ts", "apps/web/e2e/x.spec.ts"), [run]) == ["apps/web/e2e/x.spec.ts"]


# --- stale limitation ---------------------------------------------------------------------------------------------

def test_js_runners_no_longer_say_javascript_tests_have_no_static_oracle_analysis():
    """The same report listed JavaScript weak-oracle and false-green candidates next to a run limitation saying no such
    analysis existed for JavaScript."""
    from assertiva.adapters import jest, vitest

    for limits in (vitest.FORMAT_LIMITS, jest.FORMAT_LIMITS):
        assert not any("no static oracle" in item for item in limits)
        assert any("lexical" in item for item in limits)
