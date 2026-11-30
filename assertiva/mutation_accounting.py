"""Mutation population accounting (PR #14 mutation execution policy, section 1): derived from a run, never declared.

Every run, orchestrated or imported, is described by populations that add up exactly:

    universe = excluded + unsampled + executed + reused + not_run

- ``universe``: mutants the tool planned for the named targets (an orchestrated run's planned count; for an imported
  report, the mutants it lists, or its declared total when it gives only counts);
- ``excluded``: removed by a recorded rule, each rule with its count. ``scope`` rules are the auditor's selection
  (lines, functions, a diff); ``tool`` rules are the tool's own ignores (static mutants, ``pragma: no mutate``);
- ``unsampled``: in scope but outside a declared sample (method and seed recorded in the run's plan);
- ``executed``: evaluated in this run; ``reused``: results carried over from an earlier run, never counted as
  executed now;
- ``not_run``: planned in this run but not evaluated (budget, interruption, missing shard, crash), always visible.

The *selection* (COMPLETE, TARGETED, SAMPLED) and the *completion* (COMPLETE, PARTIAL) are independent; the label is
PARTIAL whenever work is missing and keeps the selection it belongs to. Detection rates state their numerator, denominator,
scope and the timeout convention. A partial run gets bounds over its planned work, never one number; a sample gets
an interval only when its design supports one (uniform seeded draw, fully evaluated), otherwise no statistical claim.
"""

from __future__ import annotations

import math
from collections import Counter

from .models import MutantStatus as S

EXCLUDED_PREFIX = "excluded:"  # status_reason of an IGNORED mutant removed by a recorded rule: "excluded:<kind>:<rule>"
UNSAMPLED = "not sampled"  # status_reason of a mutant outside a declared sample
NOT_RUN_PREFIX = "not run:"  # status_reason of a planned mutant left unevaluated: "not run: <why>"
_EVALUATED = {S.KILLED, S.SURVIVED, S.TIMEOUT, S.NO_COVERAGE, S.ERROR, S.EQUIVALENT}
TIMEOUT_CONVENTION = ("a mutant whose tests time out is counted as detected (the tools' convention); killed and timed-out "
                      "counts are shown separately so the share of timeouts is visible")


def _rule(mutant) -> tuple[str, str]:
    reason = mutant.status_reason or ""
    if reason.startswith(EXCLUDED_PREFIX):
        kind, _, rule = reason[len(EXCLUDED_PREFIX):].partition(":")
        return (kind if kind in ("scope", "tool") else "tool"), (rule or "unnamed rule").strip()
    return "tool", (f"tool status {mutant.native_status}" if mutant.native_status else "ignored by the tool")


def wilson(successes: int, n: int, z: float = 1.96) -> tuple[float, float] | None:
    """Wilson score interval for a proportion (95 % by default); None for an empty sample."""
    if n <= 0:
        return None
    p = successes / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return max(0.0, centre - half), min(1.0, centre + half)


def accounting(run) -> dict:
    """Populations, mode and scores of one ``MutationRun``. Pure: reads the run, changes nothing."""
    plan = dict(getattr(run, "plan", None) or {})
    mutants = list(run.mutants) if run.per_mutant else []
    if run.per_mutant:
        statuses = Counter(m.status for m in mutants)
    else:  # aggregate counts only: no per-mutant reasons
        statuses = Counter({S(k): v for k, v in run.counts.items()})
    excluded: Counter = Counter()
    unsampled, not_run_reasons = 0, Counter()
    for m in mutants:
        if m.status is S.IGNORED:
            excluded[_rule(m)] += 1
        elif m.status is S.UNKNOWN and (m.status_reason or "") == UNSAMPLED:
            unsampled += 1
        elif m.status is S.UNKNOWN:
            reason = m.status_reason or ""
            not_run_reasons[reason[len(NOT_RUN_PREFIX):].strip() if reason.startswith(NOT_RUN_PREFIX)
                            else f"no result ({m.native_status or 'pending'})"] += 1
    if not run.per_mutant:
        if statuses.get(S.IGNORED):
            excluded[("tool", "ignored by the tool")] = statuses[S.IGNORED]
        if statuses.get(S.UNKNOWN):
            not_run_reasons["no result (aggregate report)"] = statuses[S.UNKNOWN]
    listed = len(mutants) if run.per_mutant else sum(statuses.values())
    universe = int(plan.get("universe") or listed)
    missing = max(0, universe - listed)  # planned but absent from the results: not run, never dropped
    if missing:
        not_run_reasons["planned but absent from the results"] += missing
    evaluated = {s: statuses.get(s, 0) for s in _EVALUATED}
    reused = min(int(run.reused or 0), sum(evaluated.values()))
    executed = sum(evaluated.values()) - reused
    not_run = sum(not_run_reasons.values())
    total_excluded = sum(excluded.values())
    duplicates = len(mutants) - len({m.stable_id or m.mutant_id for m in mutants}) if run.per_mutant else 0
    conserved = universe == total_excluded + unsampled + executed + reused + not_run and duplicates == 0
    scope_rules = sorted(rule for (kind, rule) in excluded if kind == "scope")
    sample = plan.get("sample") or None
    selection = "SAMPLED" if (sample or unsampled) else "TARGETED" if scope_rules else "COMPLETE"
    completion = "PARTIAL" if not_run else "COMPLETE"
    detected = evaluated[S.KILLED] + evaluated[S.TIMEOUT]
    eligible = sum(evaluated.values()) - evaluated[S.ERROR] - evaluated[S.EQUIVALENT]
    planned_work = eligible + not_run
    out = {
        "universe": universe,
        "excluded": [{"kind": kind, "rule": rule, "count": n} for (kind, rule), n in sorted(excluded.items())],
        "scope": universe - total_excluded,
        "unsampled": unsampled,
        "sample": sample,
        "executed": executed,
        "reused": reused,
        "not_run": not_run,
        "not_run_reasons": dict(sorted(not_run_reasons.items())),
        "outcomes": {s.value: n for s, n in evaluated.items() if n},
        "duplicates": duplicates,
        "conserved": conserved,
        "selection": selection,
        "completion": completion,
        "mode": "PARTIAL" if completion == "PARTIAL" else selection,
        "scope_rules": scope_rules,
        "claims": ("the named targets" if selection == "COMPLETE" else
                   "the declared scope only (" + "; ".join(scope_rules) + ")" if selection == "TARGETED" else
                   "an estimate for the declared scope, from a sample"),
    }
    detection = {"numerator": "killed + timeout", "denominator": "executed + reused - error - equivalent",
             "killed": evaluated[S.KILLED], "timeout": evaluated[S.TIMEOUT], "detected": detected, "eligible": eligible,
             "timeout_convention": TIMEOUT_CONVENTION}
    if completion == "PARTIAL":
        detection["rate"] = None
        detection["bounds"] = ({"lower": detected / planned_work, "upper": (detected + not_run) / planned_work,
                            "over": f"the {planned_work} planned eligible mutants of this run; excluded and unsampled mutants "
                                    "are not covered by these bounds"} if planned_work else None)
        detection["note"] = "work is missing: bounds over the planned work, never one score"
    else:
        detection["rate"] = detected / eligible if eligible else None
    if selection == "SAMPLED":
        design_ok = bool(sample) and sample.get("method") == "uniform_seeded" and completion == "COMPLETE"
        interval = wilson(detected, eligible) if design_ok else None
        detection["estimate"] = ({"interval_95": list(interval), "method": "Wilson score interval over a uniform seeded sample",
                              "of": "the declared scope"} if interval else
                             {"interval_95": None, "why": "no statistical claim: the sample is not a fully evaluated uniform "
                                                          "seeded draw (weighted, partial or undeclared)"})
    out["detection"] = detection
    if not conserved:
        out["conservation_problem"] = (f"universe {universe} != excluded {total_excluded} + unsampled {unsampled} + executed "
                                       f"{executed} + reused {reused} + not_run {not_run}" + (f"; {duplicates} duplicate mutant ids" if duplicates else ""))
    return out


def comparability_key(run) -> dict:
    """What must match for two runs' detection rates to be compared (before/after a change, baseline vs candidate): tool and
    version, operators, runner command, selection and scope rules, sample design. The source digest is not part of
    it: measuring a changed implementation is the point of a comparison."""
    acc = accounting(run)
    config = run.config or {}
    return {"tool": run.tool, "tool_version": run.tool_version, "operators": config.get("operators"),
            "runner": (config.get("runner_context") or {}).get("parts") or config.get("test_command"),
            "selection": acc["selection"], "scope_rules": acc["scope_rules"],
            "sample": {k: (acc["sample"] or {}).get(k) for k in ("method", "seed", "fraction")} if acc["sample"] else None,
            "tests_selected": (config.get("test_selection") or {}).get("tests")}


def not_comparable(a, b) -> list[str]:
    """Why two runs' detection rates cannot be compared (empty when they can). PARTIAL runs never are."""
    reasons = []
    for name, run in (("first", a), ("second", b)):
        if accounting(run)["completion"] == "PARTIAL":
            reasons.append(f"the {name} run is PARTIAL (work missing)")
    ka, kb = comparability_key(a), comparability_key(b)
    reasons += [f"{key} differs ({ka[key]!r} vs {kb[key]!r})" for key in ka if ka[key] != kb[key]]
    return reasons
