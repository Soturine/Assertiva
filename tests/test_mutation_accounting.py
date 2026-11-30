"""PR #14 mutation execution policy, section 1: population accounting. Populations add up exactly, the mode is derived
(never declared), scores carry their denominator and timeout convention, partial work gets bounds not a score, a
sample gets an interval only when its design supports one, and filters/samples/reuse cannot make runs comparable."""

from __future__ import annotations

import json

import pytest

from assertiva.adapters.mutation import cosmic_ray_dump, load_mutation_report
from assertiva.models import MutantRecord, MutantStatus as S, MutationRun
from assertiva.mutation_accounting import accounting, not_comparable, wilson


def m(i, status, reason=None, line=None):
    return MutantRecord(f"m{i}", status, status.value, path="calc.py", line=line or i, stable_id=f"calc.py:{i}", status_reason=reason)


def run_of(*mutants, **kw):
    return MutationRun(source="x", tool="Cosmic Ray", tool_version="8.7.0", mutants=list(mutants), **kw)


def test_a_complete_run_conserves_and_scores_with_its_denominator():
    acc = accounting(run_of(m(1, S.KILLED), m(2, S.TIMEOUT), m(3, S.SURVIVED), m(4, S.ERROR)))
    assert acc["universe"] == 4 and acc["executed"] == 4 and acc["not_run"] == 0 and acc["conserved"]
    assert acc["mode"] == acc["selection"] == "COMPLETE"
    score = acc["detection"]
    assert (score["killed"], score["timeout"], score["detected"], score["eligible"]) == (1, 1, 2, 3)
    assert score["rate"] == pytest.approx(2 / 3)  # the invalid mutant is not in the denominator, nor a detection
    assert "timeout" in score["timeout_convention"]


def test_partial_work_gets_bounds_and_keeps_its_selection():
    targeted = m(9, S.IGNORED, "excluded:scope:lines 1-5")
    acc = accounting(run_of(m(1, S.KILLED), m(2, S.SURVIVED), m(3, S.UNKNOWN, "not run: time budget"), m(4, S.UNKNOWN), targeted))
    assert acc["mode"] == "PARTIAL" and acc["selection"] == "TARGETED" and acc["completion"] == "PARTIAL"
    assert acc["not_run"] == 2 and acc["not_run_reasons"] == {"time budget": 1, "no result (UNKNOWN)": 1}
    assert acc["detection"]["rate"] is None
    assert acc["detection"]["bounds"]["lower"] == pytest.approx(1 / 4) and acc["detection"]["bounds"]["upper"] == pytest.approx(3 / 4)
    assert acc["conserved"]


def test_planned_mutants_missing_from_the_results_are_not_run_never_dropped():
    acc = accounting(run_of(m(1, S.KILLED), plan={"universe": 5}))
    assert acc["universe"] == 5 and acc["not_run"] == 4 and acc["mode"] == "PARTIAL" and acc["conserved"]
    assert acc["not_run_reasons"] == {"planned but absent from the results": 4}


def test_a_scope_rule_targets_without_shrinking_the_universe_but_tool_ignores_do_not():
    acc = accounting(run_of(m(1, S.KILLED), m(2, S.IGNORED, "excluded:scope:Cosmic Ray line-filter filter"), m(3, S.IGNORED)))
    assert acc["universe"] == 3 and acc["scope"] == 1 and acc["selection"] == "TARGETED"
    assert {e["kind"] for e in acc["excluded"]} == {"scope", "tool"}
    tool_only = accounting(run_of(m(1, S.KILLED), m(2, S.IGNORED, "excluded:tool:static mutant")))
    assert tool_only["selection"] == "COMPLETE" and tool_only["scope"] == 1


def test_a_uniform_seeded_sample_gets_an_interval_and_others_get_no_statistical_claim():
    sample = {"method": "uniform_seeded", "seed": 7, "fraction": 0.5}
    mutants = [m(i, S.KILLED) for i in range(8)] + [m(8, S.SURVIVED), m(9, S.UNKNOWN, "not sampled"), m(10, S.UNKNOWN, "not sampled")]
    acc = accounting(run_of(*mutants, plan={"sample": sample}))
    assert acc["mode"] == "SAMPLED" and acc["unsampled"] == 2 and acc["not_run"] == 0 and acc["conserved"]
    assert acc["detection"]["estimate"]["interval_95"] == list(wilson(8, 9))
    weighted = accounting(run_of(*mutants, plan={"sample": {**sample, "method": "risk_weighted"}}))
    assert weighted["detection"]["estimate"]["interval_95"] is None and "no statistical claim" in weighted["detection"]["estimate"]["why"]
    partial = accounting(run_of(*mutants, m(11, S.UNKNOWN, "not run: interrupted"), plan={"sample": sample}))
    assert partial["mode"] == "PARTIAL" and partial["detection"]["estimate"]["interval_95"] is None


def test_reused_results_are_not_executed_now():
    acc = accounting(run_of(m(1, S.KILLED), m(2, S.SURVIVED), m(3, S.KILLED), reused=2))
    assert acc["reused"] == 2 and acc["executed"] == 1 and acc["conserved"]


def test_duplicate_mutant_ids_break_conservation():
    acc = accounting(run_of(m(1, S.KILLED), m(1, S.KILLED)))
    assert not acc["conserved"] and "duplicate" in acc["conservation_problem"]


def test_q10_a_filter_keeping_only_killed_lines_is_never_comparable_with_the_complete_run():
    complete = run_of(m(1, S.KILLED), m(2, S.SURVIVED), m(3, S.SURVIVED))
    gamed = run_of(m(1, S.KILLED), m(2, S.IGNORED, "excluded:scope:lines 1-1"), m(3, S.IGNORED, "excluded:scope:lines 1-1"))
    assert accounting(gamed)["detection"]["rate"] == 1.0 and accounting(gamed)["mode"] == "TARGETED"
    reasons = not_comparable(complete, gamed)
    assert any("selection" in r for r in reasons) and any("scope_rules" in r for r in reasons)
    assert not_comparable(complete, run_of(m(1, S.KILLED), m(2, S.KILLED), m(3, S.SURVIVED))) == []  # same plan, changed code


def test_a_partial_run_is_never_comparable():
    a, b = run_of(m(1, S.KILLED)), run_of(m(1, S.KILLED), m(2, S.UNKNOWN))
    assert any("PARTIAL" in r for r in not_comparable(a, b))


def test_aggregate_reports_are_accounted_from_their_counts(tmp_path):
    path = tmp_path / "mutmut-cicd-stats.json"
    path.write_text(json.dumps({"killed": 5, "survived": 2, "total": 9, "timeout": 1, "skipped": 1}))
    acc = accounting(load_mutation_report(path))
    assert acc["universe"] == 9 and acc["executed"] == 8 and acc["excluded"][0]["count"] == 1 and acc["conserved"]


def _dump(*results):
    lines = []
    for i, result in enumerate(results):
        item = {"job_id": f"j{i}", "mutations": [{"module_path": "calc.py", "operator_name": "op", "occurrence": i, "start_pos": [1, 0]}]}
        lines.append(json.dumps([item, result]))
    return "\n".join(lines)


def test_cosmic_ray_skips_keep_who_skipped_them():
    skipped = lambda output: {"worker_outcome": "skipped", "output": output, "test_outcome": None}  # noqa: E731
    mutants = cosmic_ray_dump(_dump(skipped("Filtered line-filter"), skipped(None), skipped("assertiva:unsampled"),
                                    skipped("assertiva:not_run:time budget"), skipped("assertiva:excluded:function add"), None,
                                    {"worker_outcome": "normal", "test_outcome": "killed", "output": "F"}))
    acc = accounting(run_of(*mutants))
    assert acc["excluded"] == [{"kind": "scope", "rule": "Cosmic Ray line-filter filter", "count": 1},
                               {"kind": "scope", "rule": "function add", "count": 1},
                               {"kind": "tool", "rule": "skipped by Cosmic Ray (pragma: no mutate or another filter)", "count": 1}]
    assert acc["unsampled"] == 1 and acc["not_run_reasons"] == {"time budget": 1, "no result (pending)": 1}
    assert acc["executed"] == 1 and acc["conserved"] and acc["mode"] == "PARTIAL" and acc["selection"] == "SAMPLED"


def test_an_older_record_without_a_plan_still_loads_and_is_accounted():
    from assertiva.evidence import StateEvidence, to_jsonable

    run = run_of(m(1, S.KILLED))
    data = to_jsonable(run)
    data.pop("plan")  # written by 1.1.0
    restored = MutationRun(**{**data, "mutants": [MutantRecord(**{**r, "status": S(r["status"]), "killed_by": tuple(r["killed_by"])})
                                                   for r in data["mutants"]]})
    assert restored.plan == {} and accounting(restored)["mode"] == "COMPLETE"
    assert StateEvidence  # the evidence module keeps loading MutationRun records this way
