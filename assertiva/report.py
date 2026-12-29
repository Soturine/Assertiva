"""Assurance Report: one model for audit and improve, rendered as self-contained HTML.

The model never mixes states: CURRENT (audit), BASELINE / CANDIDATE (improve) and
APPLIED (only after approval). Rendering lives in report_html; this module owns the model.
"""

from __future__ import annotations

import difflib
import json
import uuid
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from . import __version__
from .identity import runtime_identity
from .candidate import DeltaState, StageStatus
from .process import MAX_DEPTH, current_depth
from .evidence import StateEvidence, compare_states, mutant_label, state_metrics, to_jsonable
from .models import MutantStatus, Outcome
from .mutation_accounting import accounting
from .report_html import render_html  # noqa: F401  (presentation lives in report_html; re-exported for callers)

REPORT_VERSION = "1"

_SEVERITY = {
    "CI_TEST_EXECUTION_GAP": "high", "LOCAL_CHECK_NOT_OBSERVED_IN_CI": "high", "HIGH_COVERAGE_WEAK_ORACLE": "high",
    "SUITE_SMOKE_DOMINANT": "high", "MUTATION_SURVIVORS": "high", "MUTATION_REPORT_UNREADABLE": "medium", "MUTATION_RUN_NOT_COMPLETED": "medium", "MUTATION_PLAN_REQUIRES_AUTHORIZATION": "medium", "MUTATION_PLAN_ONLY": "info", "LOCAL_CHECK_POSSIBLY_RUN_BY_CI_SCRIPT": "medium",
    "MUTATION_REPORT_SOURCE_MISMATCH": "medium", "MUTATION_REPORT_UNTIED": "info",
    "ARTIFACT_QUALIFICATION_FAILED": "high", "PROJECT_LINK_ESCAPES_ROOT": "high", "BROKEN_PROJECT_LINK": "medium",
    "NESTED_REPOSITORY": "info", "DECLARED_CHECK_FAILED": "high", "GO_DATA_RACE": "high", "GO_FUZZ_FAILURE": "high", "ERROR_CONTRACT_FIELD_NOT_OBSERVED": "medium",
    "STATE_AFTER_REJECTION_NOT_EVIDENCED": "info", "ASYNC_FAILURE_NOT_OBSERVED": "high", "ARTIFACT_QUALIFICATION_INCOMPLETE": "medium", "ARTIFACT_OMITS_SOURCE_FILES": "medium", "NATIVE_COLLECTION_ERRORS": "high", "NATIVE_TESTS_FAILING": "high", "IMPORTED_TEST_RESULTS_FAILING": "high", "SOURCE_IDENTITY_MISMATCH": "high", "NESTED_SCRIPT_REPETITION": "info", "DEPENDENCY_LOCK_OUTSIDE_RANGE": "medium",
    "DEPENDENCY_INSTALLED_DIFFERS_FROM_LOCK": "medium", "DEPENDENCY_USAGE_NOT_REACHED_STATICALLY": "info",
    "WEAK_ORACLE_SIGNAL": "medium", "ERROR_STATUS_ONLY_SIGNAL": "medium",
    "BROAD_ERROR_EXPECTATION_SIGNAL": "medium", "LINE_BRANCH_COVERAGE_DIVERGENCE": "medium", "CI_ONLY_CHECK": "medium",
    "NO_EXECUTABLE_TEST_ADAPTER_RECOGNIZED": "info", "NO_DELIVERY_PIPELINE_OBSERVED": "info",
    "UNCLASSIFIED_VERIFICATION": "info", "NO_TESTS_DISCOVERED": "info", "STATIC_INVENTORY_DIVERGES_FROM_NATIVE": "info",
}
_RECOMMENDATION = {
    "TESTS_WITHOUT_A_RUNNER": "Audit the folder that has their configuration, or run them with the project's own tool on a copy and give the report with --test-results; until then they are neither passing nor failing.",
    "WEAK_ORACLE_SIGNAL": "Strengthen the listed tests to assert values, state or effects rather than existence or success status.",
    "SUITE_SMOKE_DOMINANT": "Prioritize behavioral oracles for the most critical flows before adding more smoke tests.",
    "HIGH_COVERAGE_WEAK_ORACLE": "Do not read the coverage figure as protection; challenge covered code with negative controls or mutation testing.",
    "LINE_BRANCH_COVERAGE_DIVERGENCE": "Add cases for the untaken branches (boundaries, invalid input, error paths).",
    "ERROR_STATUS_ONLY_SIGNAL": "Also assert the structured error (code/field/path) and the state after rejection.",
    "BROAD_ERROR_EXPECTATION_SIGNAL": "Expect the specific error type/code the contract defines instead of a broad base exception.",
    "CI_TEST_EXECUTION_GAP": "Run the unobserved test paths in CI or document why they are excluded from the delivery gate.",
    "LOCAL_CHECK_NOT_OBSERVED_IN_CI": "Run these local checks in CI (or the hook runner) so a green pipeline covers them.",
    "CI_ONLY_CHECK": "Make CI-only validators runnable locally so local green approximates pipeline green.",
    "UNCLASSIFIED_VERIFICATION": "Declare what the unclassified checks verify, or add an adapter; until then they stay UNKNOWN.",
    "NO_EXECUTABLE_TEST_ADAPTER_RECOGNIZED": "Provide portable evidence (standard test-result and coverage reports) or an adapter for this toolchain.",
    "NATIVE_COLLECTION_ERRORS": "Fix collection errors first: tests that cannot be collected provide no evidence.",
    "NATIVE_TESTS_FAILING": "Triage failing tests before trusting any other metric in this report.",
    "IMPORTED_TEST_RESULTS_FAILING": "Check which revision and environment produced the imported results, then triage their failures; reproduce them with --execute where an adapter exists.",
    "DEPENDENCY_LOCK_OUTSIDE_RANGE": "Regenerate the lockfile from the declared ranges (or widen a range on purpose) and rerun the tests on the result.",
    "DEPENDENCY_INSTALLED_DIFFERS_FROM_LOCK": "Install exactly what the lockfile pins before trusting a local run as the locked behavior.",
    "DEPENDENCY_USAGE_NOT_REACHED_STATICALLY": "Check whether a test exercises the code that uses the dependency (a run, coverage of that code); add one before upgrading if none does.",
    "NESTED_SCRIPT_REPETITION": "Run each script once in CI (or call the leaf scripts directly); keep every gate, only drop the repeats.",
    "SOURCE_IDENTITY_MISMATCH": "Run the tests against the source tree (an editable install or the src path first) or qualify the installed package on purpose as an artifact; until then the green run proves another copy of the code.",
    "PROJECT_ENTRIES_UNREADABLE": "Make the listed entries readable (on Windows, enable long paths or move the project to a shorter path) and audit again.",
    "MUTATION_SURVIVORS": "Add or strengthen tests that fail for the listed surviving mutants, or document why a mutant is equivalent.",
    "MUTATION_REPORT_SOURCE_MISMATCH": "Regenerate the mutation report for the audited revision.",
    "MUTATION_REPORT_UNTIED": "Run the mutation tool through the engine (--execute --mutate FILE), or import a report that includes the source it mutated and the tests it ran.",
    "ARTIFACT_QUALIFICATION_FAILED": "Fix packaging (included packages, package data, metadata) so the installed artifact passes the same tests as the source tree.",
    "ERROR_CONTRACT_FIELD_NOT_OBSERVED": "Assert the machine code/field the error contract carries, as the other tests for the same error do.",
    "STATE_AFTER_REJECTION_NOT_EVIDENCED": "After the expected rejection, assert that no partial write or forbidden side effect happened.",
    "ASYNC_FAILURE_NOT_OBSERVED": "Await (or gather) the created task so its failure can fail the test.",
    "PROJECT_LINK_ESCAPES_ROOT": "Replace links that leave the project with project files or declared external dependencies.",
    "MATRIX_GAP": "Add the declared runtime/target to a CI job, or narrow what the project declares it supports.",
    "MATRIX_UNVERIFIED": "State the runtime/target explicitly in CI (matrix or setup version) so coverage of it can be checked.",
    "CI_SINGLE_OS": "If other operating systems are supported, run at least one CI job on each.",
    "PUBLISHED_ARTIFACT_NOT_QUALIFIED": "Test the built artifact (install it and run tests) in the job that publishes it, before publishing.",
    "ARTIFACT_LINEAGE_UNKNOWN": "Record the tested artifact's hash and publish exactly those bytes, or verify the hash before deploying.",
    "TESTED_ARTIFACT_DIFFERS_FROM_DELIVERED": "Rebuild and requalify, or publish the artifact that was actually tested.",
    "GO_DATA_RACE": "Protect the memory with a lock, a channel or an atomic value, and keep a test that runs the two together under -race.",
    "GO_FUZZ_FAILURE": "Decide what the function owes to this input, correct it, and keep the input in testdata/fuzz so that every run tries it.",
    "DECLARED_CHECK_FAILED": "Reproduce the failing check locally and fix the cause before trusting a green from the pipeline that runs it.",
    "ARTIFACT_OMITS_SOURCE_FILES": "Confirm the listed files are intentionally excluded from the artifact, or add them as package data.",
}


# --- model ---------------------------------------------------------------------------

def _outcomes(run) -> dict[str, str]:
    """Each invocation's outcome by its id. When two share one (tests made in a loop with one name), a failure stays."""
    out: dict[str, str] = {}
    for inv in run.invocations:
        if inv.outcome is not None and out.get(inv.invocation_id) not in (Outcome.FAILED.value, Outcome.ERROR.value):
            out[inv.invocation_id] = inv.outcome.value
    return out


def state_summary(state: StateEvidence | None) -> dict | None:
    if state is None:
        return None
    return {
        "label": state.label,
        "observed_in": state.observed_in,
        "metrics": {
            name: {"value": m.value, "direction": m.direction.value, "unit": m.unit, "evidence_tier": m.evidence_tier}
            for name, m in state_metrics(state).items()
        },
        "runs": [
            {
                "adapter": run.adapter_id, "mode": run.mode, "status": run.status.value, "command": run.command,
                # who produced the results: an engine run, or a report read by the engine (revision not verified)
                "provenance": run.metadata.get("provenance") or ("EXTERNAL_UNVERIFIED" if run.mode == "report" else "ENGINE_EXECUTED"),
                "cases_duration_sum_s": run.metadata.get("cases_duration_sum_s"),
                "declaration_identity": run.metadata.get("declaration_identity", "KNOWN"),
                "exit_code": run.exit_code, "invocations": len(run.invocations), "collection_errors": run.collection_errors,
                # per-outcome counts: a run's invocations include skipped and not-run cases, which never count as passed
                "outcomes": dict(Counter(inv.outcome.value for inv in run.invocations if inv.outcome is not None)),
                "limitations": run.limitations,
                # Adapter-defined execution dimensions (e.g. projects or targets) and attachment references.
                "matrix": dict(run.metadata.get("matrix") or {}),
                "attachments": sum(len(v) for v in (run.metadata.get("attachments") or {}).values()),
                # what the run really used: the copy of the code it imported, its temp root, its interpreter, its limits
                "source_identity": run.metadata.get("source_identity"), "temp_root": _named_temp_root(run.metadata.get("temp_root")),
                "interpreter": run.metadata.get("interpreter"), "limits": run.metadata.get("limits"),
                # each invocation's outcome, so one test's evidence can be read back (assertiva explain)
                "outcomes_by_invocation": _outcomes(run),
                # several declared invocations reproduced one by one (AXF-05): each with its status and test count
                "declared_invocations": run.metadata.get("declared_invocations"),
            }
            for run in state.runs
        ],
        "negative_controls": to_jsonable(state.negative_controls),
        "mutation": [_mutation_summary(run) for run in state.mutation],
        "artifacts": to_jsonable(state.artifacts),
        "negative_paths": {k: list(v) for k, v in state.negative_paths.items()},
        "coverage": [_coverage_entry(c, c.origin or origin) for c, origin in
                     ([(c, "INGESTED") for c in state.coverage] or [(run.coverage, "MEASURED") for run in state.runs if run.coverage])],
        "limitations": list(state.limitations),
    }


RAW_NOT_RETAINED = ("the raw coverage report was temporary and is not retained (its sha256 is kept); the per-file numbers are kept in "
                    "this report")


def _coverage_entry(summary, origin: str) -> dict:
    """A coverage record that says whether its raw report still exists and does not carry the local profile (#18): a
    pointer to a deleted temporary file is replaced by its named-root form, and the loss is a stated limitation."""
    from .sanitize import named_path

    entry = {**to_jsonable(summary), "origin": origin}
    if summary.source and summary.error is None:
        sources = [s.strip() for s in str(summary.source).split(",")]  # a merged record names several reports
        retained = all(Path(s).exists() for s in sources)
        entry["source_retained"] = retained if summary.source_retained is None else summary.source_retained and retained
        if not entry["source_retained"] and RAW_NOT_RETAINED not in entry["limitations"]:
            entry["limitations"] = [*entry["limitations"], RAW_NOT_RETAINED]
        entry["source"] = ", ".join(named_path(s) for s in sources)
    elif summary.source:
        entry["source"] = named_path(summary.source)
    entry["per_file"] = {named_path(k) if Path(k).is_absolute() else k: v for k, v in (summary.per_file or {}).items()}
    entry["paths"] = "named-roots"  # redaction state: absolute paths under the temp or home directory are written relative to them
    return entry


def _named_temp_root(record):
    from .sanitize import named_path

    if not isinstance(record, dict) or not record.get("path"):
        return record
    return {**record, "path": named_path(record["path"])}


def survivor_sites(run) -> list[dict]:
    """Every mutant of a run tied to its state that no test detected (survived, or not covered), with its id, where it
    changed the code (the original line as the run saw it) and the change: the material for a witness, not the witness.
    Complete, never cut (AXF-04): a reviewer must be able to see every mutant the counts include."""
    if run.matches_state is not True:
        return []
    out = []
    for m in run.mutants:
        if m.status not in (MutantStatus.SURVIVED, MutantStatus.NO_COVERAGE):
            continue
        lines = (run.sources.get(m.path or "") or "").splitlines()
        original = lines[m.line - 1].strip()[:200] if m.line and 0 < m.line <= len(lines) else None
        out.append({"mutant": mutant_label(m), "mutant_id": m.mutant_id, "status": m.status.value, "path": m.path, "line": m.line,
                    "original": original, "change": m.replacement or m.description or m.operator, "operator": m.operator})
    return out


def _kills_by_test(run) -> dict[str, int]:
    """How many mutants each named test detected (a tool usually names only the first killer: see killers_complete)."""
    kills: dict[str, int] = {}
    for mutant in run.mutants:
        for test in mutant.killed_by:
            kills[test] = kills.get(test, 0) + 1
    return kills


def _mutation_summary(run) -> dict:
    return {
        "tool": run.tool, "tool_version": run.tool_version, "source": run.source, "error": run.error,
        "per_mutant": run.per_mutant, "matches_state": run.matches_state, "counts": dict(run.counts),
        "evaluated": run.evaluated, "survivors": [mutant_label(m) for m in run.survivors()[:50]],
        # the list is bounded; the count is complete and the bound is stated, never silently applied
        "survivors_total": len(run.survivors()), "survivors_truncated": len(run.survivors()) > 50,
        "survivor_sites": survivor_sites(run),
        # where the evidence came from and how much it can decide
        "orchestrated": run.orchestrated, "targets": list(run.targets), "killers_complete": run.killers_complete,
        "provenance": run.provenance or ("ENGINE_EXECUTED" if run.orchestrated else "EXTERNAL_TOOL_REPORT"),
        "kills_by_test": _kills_by_test(run),
        # per detected mutant: which tests the tool named (a lower bound unless killers_complete); lets a claim about one
        # mutant be checked against that mutant, not against any kill (v1.1 addendum)
        "detections": [{"mutant_id": m.mutant_id, "mutant": mutant_label(m), "status": m.status.value, "killed_by": list(m.killed_by)}
                       for m in run.mutants if m.status in (MutantStatus.KILLED, MutantStatus.TIMEOUT)][:500],
        "reused": run.reused, "incremental": run.incremental, "finished": run.finished, "config": dict(run.config), "inputs_digest": run.inputs_digest,
        "limitations": list(run.limitations),
        # populations, mode and the score with its denominator (PR #14 policy); a partial run has bounds, not a score
        "plan": dict(run.plan), "accounting": accounting(run) if run.error is None else None,
    }


def engine_findings(findings: list) -> list[dict]:
    """Engine findings as report records: a stable id within the run (the code, suffixed when it repeats), the engine's
    default severity, and a priority that starts as that severity (an attached assessment may restate it)."""
    out, seen = [], Counter()
    for finding in findings:
        data = to_jsonable(finding)
        data["severity"] = data.get("severity") or _SEVERITY.get(data["code"], "medium")
        seen[data["code"]] += 1
        data["id"] = data["code"] if seen[data["code"]] == 1 else f"{data['code']}-{seen[data['code']]}"
        data["origin"] = "engine"
        data["priority"] = data["severity"]
        out.append(data)
    return out


def recommendations(findings: list[dict]) -> list[dict]:
    return [
        {"finding": f["code"], "finding_id": f.get("id", f["code"]),
         "recommendation": f.get("recommendation") or _RECOMMENDATION[f["code"]], "status": "PROPOSED"}
        for f in findings
        if f.get("recommendation") or f["code"] in _RECOMMENDATION
    ]


def _delta_buckets(deltas) -> dict[str, list[dict]]:
    buckets: dict[str, list[dict]] = {"improved": [], "unchanged": [], "regressed": [], "changed": [], "unknown": []}
    for d in deltas:
        buckets[d.state.value.lower()].append(to_jsonable(d))
    return buckets


def _diff(before: Path, after: Path, path: str, limit: int = 400) -> str:
    def lines(p: Path) -> list[str] | None:
        if not p.is_file():
            return []
        try:
            return p.read_text(encoding="utf-8").splitlines(keepends=True)
        except UnicodeDecodeError:
            return None

    old, new = lines(before), lines(after)
    if old is None or new is None:
        return "(binary file)"
    diff = list(difflib.unified_diff(old, new, f"baseline/{path}", f"candidate/{path}"))
    text = "".join(diff[:limit])
    return text + ("\n... diff truncated ...\n" if len(diff) > limit else "")


def _surface(surface) -> list[dict]:
    return [to_jsonable(check) for check in surface.checks] if surface else []


# What `read_only_verified` covers, so it is never read as more than was measured.
READ_ONLY_SCOPE = {
    "measured": "every entry of the project tree, including ignored files and caches, fingerprinted by content before and after (links by their target, never followed)",
    "not_measured": [
        "files outside the project tree (home directory, temporary directories, Assertiva's own state)",
        "targets of links that leave the project",
        "network effects and external services",
    ],
}


def execution_manifest(root: Path, baseline, current: StateEvidence, started: str, results=(), coverage=(), mutation=(), ci=(),
                       withheld=()) -> dict:
    """Identity of this audit: the code, what ran (who ran it, how, exit status, duration), what was only read."""
    import hashlib
    import platform
    import sys

    from .process import PASSTHROUGH, redact

    def digest(path) -> str | None:
        try:
            return hashlib.sha256(Path(path).read_bytes()).hexdigest()
        except OSError:
            return None

    return {
        "started_at": started,
        "ended_at": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        "code": {"tree_digest": baseline.digest, "files": len(baseline.files), "vcs_revision": baseline.revision,
                 "local_changes": baseline.dirty, "note": None if baseline.revision else "no version control: the tree digest identifies the code"},
        "engine": {"assertiva_version": __version__, "runtime_version": sys.version.split()[0], "platform": platform.platform(terse=True)},
        "runs": [{"adapter": run.adapter_id, "provenance": run.metadata.get("provenance") or ("EXTERNAL_UNVERIFIED" if run.mode == "report" else "ENGINE_EXECUTED"),
                  "command": [redact(str(c)) for c in run.command], "exit_code": run.exit_code, "wall_clock_s": run.wall_clock_s,
                  "status": run.status.value, "invocations": len(run.invocations), "mode": run.mode,
                  "limits": run.metadata.get("limits"),
                  # several declared invocations (AXF-05) run as parts (AXF-DF-01): `command` is only the first part's, so each
                  # part's own argv, exit status and count are kept here; without them the manifest reproduces one part
                  **({"parts": [{"command": [redact(str(c)) for c in part.get("argv") or ()] or None,
                                 "declared": part.get("command"), "declared_in": part.get("declared_in"),
                    "also_declared_in": part.get("also_declared_in") or [],
                                 "status": part.get("status"), "exit_code": part.get("exit_code"),
                                 "invocations": part.get("invocations"), "reason": part.get("reason")}
                                for part in run.metadata["declared_invocations"]]}
                     if run.metadata.get("declared_invocations") else {})} for run in current.runs],
        # each run and each artifact qualification side by side: two outcomes for one revision can differ by limit,
        # selection or environment, and this says which (AG-12)
        "comparison": _run_comparison(current),
        "read": [{"kind": kind, "path": str(path), "sha256": digest(path)} for kind, paths in
                 (("test_results", results), ("coverage", coverage), ("mutation", mutation), ("ci_run", ci)) for path in paths],
        "environment": {"withheld": list(withheld), "passed_through": sorted(PASSTHROUGH)},
    }


def _run_comparison(current: StateEvidence) -> list[dict]:
    rows = [{"what": f"{run.adapter_id} ({run.mode})", "status": run.status.value, "invocations": len(run.invocations),
             "wall_clock_s": run.wall_clock_s, **(run.metadata.get("limits") or {})} for run in current.runs]
    for artifact in current.artifacts:
        tests = next((c for c in artifact.checks if c.name == "tests"), None)
        rows.append({"what": f"{artifact.adapter_id} tests against the installed {artifact.kind}",
                     "status": tests.status.value if tests else "NOT_RUN", "invocations": None,
                     "wall_clock_s": tests.duration_s if tests else None, "detail": tests.detail if tests else None,
                     "timeout_s": artifact.environment.get("timeout_s"), "timeout_source": artifact.environment.get("timeout_source"),
                     "selection": "full suite"})
    return rows


def _technologies(root: Path, files: list[str], runs) -> dict:
    """Languages and frameworks for the report header, each with how it is known (never a measurement)."""
    from .adapters.technologies import project_technologies

    executed = [run.adapter_id for run in runs if run.mode != "report" and run.status is not StageStatus.BLOCKED]
    return project_technologies(root, files, list(dict.fromkeys(executed)))


def _version(root: Path) -> dict | None:
    """The version the project declares for itself (manifest and value), for the report header."""
    from .adapters.technologies import project_version

    return project_version(root)


def audit_model(
    root: Path, baseline, findings: list, current: StateEvidence, surface, limitations: list[str], adapters: list[str], status: str,
) -> dict:
    findings_data = engine_findings(findings)
    observed, not_evidenced = [], []
    for run in current.runs:
        if run.mode == "report":
            observed.append(
                f"results ingested from {run.metadata.get('source')} via {run.adapter_id} (not executed by Assertiva): "
                f"{run.status.value} ({len(run.invocations)} cases)"
            )
        else:
            observed.append(f"native {run.adapter_id} run in an isolated copy: {run.status.value} ({len(run.invocations)} invocations)")
    if not current.runs:
        not_evidenced.append("no tests were executed; test outcomes are UNKNOWN")
    for run in current.runs:
        if run.status in (StageStatus.BLOCKED, StageStatus.UNKNOWN):
            not_evidenced.append(f"test outcomes of {run.adapter_id}: no result to rely on ({run.status.value}), so they are UNKNOWN")
    if current.static:
        observed.append("static oracle signals (E3 heuristics, not execution)")
    if surface and surface.checks:
        observed.append(f"{len(surface.checks)} declared verification checks (configuration, not run evidence)")
        not_evidenced.append("whether declared CI checks actually ran, on which revision, and whether they gate merges")
    if not any(run.coverage for run in current.runs) and not any(c.error is None for c in current.coverage):
        not_evidenced.append("coverage")
    for c in current.coverage:
        if c.error is None:
            observed.append(f"coverage report ingested from {c.source} ({c.tool}): read by Assertiva, not measured; the revision it measured is not verified")
    for run in current.runs:
        for name, value in (run.metadata.get("matrix") or {}).items():
            if value != "EXECUTED":
                not_evidenced.append(f"{run.adapter_id} {name}: {value.lower().replace('_', ' ')}, not executed")
    tied = [run for run in current.mutation if run.error is None and run.matches_state is True]
    untied = [run for run in current.mutation if run.error is None and run.matches_state is None]
    for run in tied:
        how = "executed by Assertiva on a copy of this state" if run.orchestrated else "ingested, tied to this state by its sources and tests"
        observed.append(f"mutation evidence from {run.tool or 'an unknown tool'}: {run.evaluated} mutants evaluated ({how})")
    for run in untied:
        not_evidenced.append(f"mutation report from {run.tool or 'an unknown tool'} that cannot be tied to this state: its {run.evaluated} results are leads, not this state's evidence")
    if not tied:
        not_evidenced.append("mutation / negative-control strength")
    for a in current.artifacts:
        verified = ", ".join(f"{c.name} {c.status.value}" for c in a.checks)
        (observed if a.status is StageStatus.PASS else not_evidenced).append(
            f"{a.kind} {a.artifact or '(not built)'}: {verified}"
        )
    if not current.artifacts:
        not_evidenced.append("build, package and installed-artifact behavior")
    not_evidenced.append("startup, health and deployment behavior")
    return {
        "report_version": REPORT_VERSION,
        "workflow": "audit",
        "run_id": uuid.uuid4().hex[:16],
        "status": status,
        "project": {"name": root.name, "root": str(root), "revision": baseline.revision, "dirty": baseline.dirty, "digest": baseline.digest,
                    "technologies": _technologies(root, list(baseline.files), current.runs), "version": _version(root)},
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "states": {"current": state_summary(current), "baseline": None, "candidate": None, "applied": None},
        "findings": findings_data,
        "recommendations": recommendations(findings_data),
        "verification_surface": _surface(surface),
        "evidence_delta": None,
        "change_set": None,
        "candidate_qualification": None,
        "claim_boundary": {"observed": observed, "not_evidenced": not_evidenced, "limitations": limitations},
        "remaining_unknowns": list(not_evidenced),
        "provenance": {"assertiva_version": __version__, "runtime": runtime_identity(), "adapters": adapters, "read_only_verified": True,
                       "read_only_scope": READ_ONLY_SCOPE},
    }


def improve_report(session, result, applied=None) -> dict:
    from .verification import discover_surface

    q = result.qualification
    changes = [
        {**to_jsonable(c), "diff": _diff(session.baseline_copy / c.path, session.workspace / c.path, c.path)}
        for c in q.changes
    ]
    observed = [f"{c.check.value}: {c.summary}" for c in q.checks if c.status is StageStatus.PASS]
    not_evidenced = [f"{c.check.value} ({c.status.value}): {c.summary}" for c in q.checks if c.status is not StageStatus.PASS]
    not_evidenced.append("preview/deployment behavior: no authorized non-production preview adapter; production is never used to qualify tests")
    limitations = sorted({l for c in q.checks for l in c.limitations})
    if applied is None:
        limitations.insert(0, "Candidate evidence was observed in an isolated copy; the candidate is not applied to the project.")
    else:
        observed.append(f"APPLIED: {len(applied.applied)} approved changes applied; files match candidate: {applied.files_match_candidate}")
    applied_deltas = compare_states(result.baseline_evidence, applied.evidence) if applied else []
    return {
        "report_version": REPORT_VERSION,
        "workflow": "improve",
        "status": "APPLIED" if applied else ("READY_FOR_REVIEW" if q.ready_for_review else "NEEDS_ATTENTION"),
        "project": {
            "name": session.root.name, "root": str(session.root),
            "revision": session.baseline.revision, "dirty": session.baseline.dirty, "baseline_digest": session.baseline.digest,
            "technologies": _technologies(session.root, list(session.baseline.files), result.baseline_evidence.runs),
            "version": _version(session.root),
        },
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "states": {
            "current": None,
            "baseline": state_summary(result.baseline_evidence),
            "candidate": state_summary(result.candidate_evidence),
            "applied": state_summary(applied.evidence) if applied else None,
        },
        "findings": [],
        "recommendations": [],
        "verification_surface": _surface(discover_surface(session.workspace)),
        "evidence_delta": _delta_buckets(q.metric_deltas),
        "applied_delta": _delta_buckets(applied_deltas) if applied else None,
        "change_set": {"changes": changes, "approval_required": True, "applied": [c.change_id for c in applied.applied] if applied else []},
        "candidate_qualification": {
            "ready_for_review": q.ready_for_review,
            "stages": to_jsonable(q.stages),
            "baseline_negative_controls": to_jsonable(result.baseline_controls),
            # breaks the baseline missed and the candidate detects (and the reverse), from evidence executed on both
            "protection": dict(getattr(result, "protection", {}) or {}),
            "stability": to_jsonable(result.stability),
            "timings": list(result.timings),
        },
        "claim_boundary": {"observed": observed, "not_evidenced": not_evidenced, "limitations": limitations},
        "remaining_unknowns": [
            f"{s.check.value} ({s.status.value}): {s.summary}" for s in q.checks
            if s.status in (StageStatus.UNKNOWN, StageStatus.NOT_RUN, StageStatus.BLOCKED)
        ] + [f"metric {d.name}: not measured in both states" for d in q.metric_deltas if d.state is DeltaState.UNKNOWN]
        + ["preview/deployment behavior: no authorized non-production preview adapter"],
        "provenance": {"assertiva_version": __version__, "runtime": runtime_identity(), "interpreter": session.python, "read_only_until_approval": True},
        "execution_budget": execution_budget(
            "qualification", [*result.baseline_evidence.budget, *result.candidate_evidence.budget, *result.budget]
        ),
    }


def execution_budget(level: str, decisions) -> dict:
    """How much was executed, reused or refused, and why (never a quality score)."""
    return {
        "level": level, "depth": current_depth(), "max_depth": MAX_DEPTH,
        "decisions": [to_jsonable(d) for d in decisions],
    }


def write_report(report: dict, directory: Path, name: str) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    for kind, data in list((report.get("exported") or {}).items()):  # e.g. audit.ctrf.json: results other tools read
        if isinstance(data, dict):
            (directory / f"{name}.{kind}.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
            report["exported"][kind] = f"{name}.{kind}.json"
    from .dogfood import write as write_dogfood

    report["dogfood"] = write_dogfood(report, directory, name)  # feedback about Assertiva itself; never blocks the report
    target = directory / f"{name}.html"
    # both texts exist before either file is touched, and each file is swapped whole: a renderer error or an interrupted
    # write leaves the previous report readable and the JSON and the page of the same run (AQ-07)
    texts = {directory / f"{name}.json": json.dumps(report, indent=2), target: render_html(report)}
    for path, text in texts.items():
        _replace_atomically(path, text)
    return target


def _replace_atomically(path: Path, text: str) -> None:
    import os

    temporary = path.with_name(path.name + ".tmp")
    try:
        temporary.write_text(text, encoding="utf-8")
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def selection_summary(selection) -> dict | None:
    if selection is None:
        return None
    data = to_jsonable(selection)
    data["full"] = selection.full
    data["counts"] = {"selected": len(selection.selected), "not_selected": len(selection.not_selected),
                      "mapped": len(selection.selected) + len(selection.not_selected)}
    data["priority"] = list(getattr(selection, "priority", []) or [])
    return data
