"""FTD v2.6.0 dogfood: AXF-FTD-04 (duplicate derived entries, unlinked agent/derived entries, a dry run planning CREATE
twice), AXF-FTD-05 (external runs on a stack the engine executed derived as UNSUPPORTED capability gaps) and the
Portfolio half of AXF-FTD-06 (no state to withdraw a disproved entry). Failing before (1.1.0 at 8ff4048): the same
shape of run wrote 2 entries with one signature, 3 UNSUPPORTED entries, no links, and the dry run planned CREATE twice."""

from __future__ import annotations

import json

import pytest

from assertiva import dogfood, portfolio


def _finding(code, fid, disposition=None):
    out = {"code": code, "id": fid, "origin": "engine"}
    if disposition:
        out["assessment"] = {"disposition": disposition, "rationale": "the native run did not collect it",
                             "evidence": ["native run: 2 invocations"], "scope": {"reviewed": 1}}
    return out


def _receipt(rid, purpose, tool):
    return {"id": rid, "purpose": purpose, "ecosystem": "python", "tool": tool, "tool_version": "1", "status": "PASS", "link": "UNVERIFIED"}


AGENT_ENTRY = {"kind": "FALSE_POSITIVE", "component": "engine", "observation_kind": "defect_candidate", "status": "OBSERVED",
               "title": "helper double reported as a possibly uncollected test class", "rule": "TEST_CLASS_COLLECTION_UNKNOWN",
               "signature": "unresolved-base fake with a test-prefixed method", "expected": "no finding for a plain double",
               "observed": "info finding", "scope": "1 class", "evidence": ["finding TEST_CLASS_COLLECTION_UNKNOWN"]}


def ftd_like_report(engine_ran=True, adapter=True):
    """The shape of the FTD run: the engine executed the Python suite, its mutation run stopped, the agent disposed two
    findings of one code as false positives, wrote its own entry about that code, and recorded external pytest (twice)
    and Cosmic Ray runs."""
    findings = [_finding("TEST_CLASS_COLLECTION_UNKNOWN", "TEST_CLASS_COLLECTION_UNKNOWN", "FALSE_POSITIVE"),
                _finding("TEST_CLASS_COLLECTION_UNKNOWN", "TEST_CLASS_COLLECTION_UNKNOWN-2", "FALSE_POSITIVE"),
                _finding("MUTATION_RUN_NOT_COMPLETED", "MUTATION_RUN_NOT_COMPLETED")]
    if not adapter:
        findings.append(_finding("NO_EXECUTABLE_TEST_ADAPTER_RECOGNIZED", "NO_EXECUTABLE_TEST_ADAPTER_RECOGNIZED"))
    return {"run_id": "run-ftd", "generated_at": "2026-11-27T00:00:00Z", "workflow": "audit", "project": {"name": "proj"},
            "findings": findings,
            "states": {"current": {"runs": [{"adapter": "unittest", "status": "PASS" if engine_ran else "BLOCKED", "limitations": ["x"]}]}},
            "external_executions": [_receipt("ext-1", "tests", "pytest"), _receipt("ext-2", "tests", "pytest"),
                                    _receipt("ext-3", "mutation", "cosmic-ray")],
            "assessment": {"dogfood": dogfood.validate_agent_section({"review_status": "PARTIAL", "feedback": [AGENT_ENTRY]})}}


def test_a_run_writes_one_entry_per_issue_with_both_sources_linked():
    doc = dogfood.build(ftd_like_report())
    ids = [e["feedback_id"] for e in doc["feedback"]]
    assert len(ids) == len(set(ids)) == 2  # the agent's entry and one derived false-positive entry (two findings merged)
    agent = next(e for e in doc["feedback"] if e["provenance"] == "AGENT_REPORTED")
    derived = next(e for e in doc["feedback"] if e["provenance"] != "AGENT_REPORTED")
    assert derived["occurrences_in_run"] == 2 and derived["relates_to"] == [agent["feedback_id"]]
    assert agent["relates_to"] == [derived["feedback_id"]]
    assert dogfood.validate_document(json.loads(json.dumps(doc)))["feedback"][1]["relates_to"]  # links survive a reload


def test_external_runs_on_an_executed_stack_are_complements_not_capability_gaps():
    doc = dogfood.build(ftd_like_report())
    assert not [e for e in doc["feedback"] if e["kind"] == "UNSUPPORTED"]
    complements = [o for o in doc["mechanical_observations"] if o["observation_kind"] == "external_complement"]
    assert len(complements) == 3
    assert [o.get("relates_to") for o in complements] == [None, None, "MUTATION_RUN_NOT_COMPLETED"]


def test_control_without_an_adapter_the_external_run_is_still_a_capability_gap():
    doc = dogfood.build(ftd_like_report(engine_ran=False, adapter=False))
    unsupported = [e for e in doc["feedback"] if e["kind"] == "UNSUPPORTED"]
    assert {e["rule"] for e in unsupported} == {"external-execution", "NO_EXECUTABLE_TEST_ADAPTER_RECOGNIZED"}
    external = [e for e in unsupported if e["rule"] == "external-execution"]
    assert len(external) == 2 and next(e for e in external if "pytest" in e["signature"])["occurrences_in_run"] == 2


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("ASSERTIVA_HOME", str(tmp_path / "home"))
    return tmp_path


def _write(tmp_path, doc, name="d.json"):
    path = tmp_path / name
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path


def test_the_dry_run_and_the_import_plan_the_same_once_per_id(home):
    doc = dogfood.build(ftd_like_report(engine_ran=False, adapter=False))
    doc["feedback"].append(dict(doc["feedback"][0]))  # a file written by an older engine may still repeat an id
    path = _write(home, doc)
    dry = [(e["feedback_id"], e["action"]) for e in portfolio.import_feedback(path, dry_run=True)["entries"]]
    real = [(e["feedback_id"], e["action"]) for e in portfolio.import_feedback(path)["entries"]]
    assert dry == real and [a for _, a in real].count("CREATE") == len({fid for fid, _ in real})
    assert real[-1][1] == "SKIP_DUPLICATE_IN_REPORT"
    again = portfolio.import_feedback(path)["entries"]
    assert {e["action"] for e in again} <= {"SKIP_ALREADY_IMPORTED", "SKIP_DUPLICATE_IN_REPORT"}


def test_a_disproved_entry_is_withdrawn_and_a_duplicate_points_to_the_open_one(home):
    doc = dogfood.build(ftd_like_report())
    portfolio.import_feedback(_write(home, doc))
    agent, derived = (e["feedback_id"] for e in sorted(doc["feedback"], key=lambda e: e["provenance"] != "AGENT_REPORTED"))
    assert portfolio.feedback_overview()["open"] == 2
    with pytest.raises(portfolio.PortfolioError, match="--duplicate-of"):
        portfolio.move_feedback(derived, "DUPLICATE_OF", "same finding, reported twice")
    with pytest.raises(portfolio.PortfolioError, match="not another feedback entry"):
        portfolio.move_feedback(derived, "DUPLICATE_OF", "x", duplicate_of=derived)
    moved = portfolio.move_feedback(derived, "DUPLICATE_OF", "the agent's entry covers it", duplicate_of=agent)
    assert moved["state"] == "DUPLICATE_OF" and moved["history"][-1]["duplicate_of"] == agent and moved["sightings"]
    withdrawn = portfolio.move_feedback(agent, "WITHDRAWN", "reporter error: CRLF line endings, files identical ignoring CR")
    assert withdrawn["state"] == "WITHDRAWN" and portfolio.feedback_overview()["open"] == 0
    with pytest.raises(portfolio.PortfolioError, match="itself WITHDRAWN"):
        portfolio.move_feedback(derived, "DUPLICATE_OF", "x", duplicate_of=agent)
    with pytest.raises(portfolio.PortfolioError, match="needs its evidence|needs evidence|evidence"):
        portfolio.move_feedback(agent, "WITHDRAWN", "  ")
