"""Two user-facing commands: `assertiva audit` and `assertiva improve`.

Isolation, qualification, application and post-apply verification are internal phases
of `improve`, not separate modes.
"""

from __future__ import annotations

import argparse
import getpass
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import __version__, process
from .adapters import timeout_override
from .assessment import apply_assessment, load_assessment
from .audit import run_audit
from .config import load_config
from .evidence import NegativeControl
from .improve import (
    SessionExistsError,
    apply_approved,
    discard_session,
    load_qualified_changes,
    load_session,
    qualify_candidate,
    start_improve,
)
from .report import improve_report, write_report
from .workspace import (
    Approval, ApplyFailedError, ApprovalRequiredError, ProjectModifiedError, StaleBaselineError, capture_baseline, read_only_guard,
    state_dir,
)


class UsageError(Exception):
    pass


def _report_dir(root: Path, requested: str | None) -> Path:
    if not requested:
        return state_dir(root, "reports")
    directory = Path(requested).resolve()
    if directory == root.resolve() or directory.is_relative_to(root.resolve()):
        raise UsageError("the report directory must be outside the project so audit stays read-only")
    return directory


def _emit(payload: dict, output: str, lines: list[str]) -> None:
    if output == "json":
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        print("\n".join(lines))


_MEASUREMENT = ("execute", "changed_since", "coverage_report", "mutation_report", "junit_xml", "run_check", "accessibility_report", "contract", "race", "fuzz")


def _identity(args: argparse.Namespace) -> int:
    from .identity import runtime_identity, skill_identity

    payload = {"engine": runtime_identity()}
    lines = [f"engine: assertiva {payload['engine']['version']} ({payload['engine']['install']}"
             + (f", revision {payload['engine']['revision'][:12]}" if payload["engine"].get("revision") else "")
             + (", local changes" if payload["engine"].get("dirty") else "") + ")"]
    if args.skill:
        skill = payload["skill"] = skill_identity(args.skill)
        lines.append("skill: no SKILL.md in that directory" if not skill["directory_has_skill"] else
                     f"skill: declares {skill['declared_version'] or 'no version'} ({skill['status']} with the engine); "
                     f"instructions sha256 {skill['instructions_sha256'][:16]} over {len(skill['files'])} files, line endings normalized")
    _emit(payload, args.output, lines)
    return 0 if not args.skill or payload["skill"].get("status") in ("MATCH",) else 1


def _attach(root: Path, directory: Path, args: argparse.Namespace) -> int:
    """Join the agent's assessment to the latest audit of this project and re-render that run's page."""
    if any(getattr(args, name) for name in _MEASUREMENT):
        raise UsageError("--assessment attaches to the last audit run; it cannot be combined with options that measure")
    stored = directory / "audit.json"
    if not stored.is_file():
        raise UsageError(f"no audit report for this project in {directory}; run `assertiva audit` first")
    report = json.loads(stored.read_text(encoding="utf-8"))
    digest = (report.get("project") or {}).get("digest")
    if not digest:
        raise UsageError("the last audit report predates assessments (no project digest); run `assertiva audit` again")
    with read_only_guard(root):
        current = capture_baseline(root).digest
    if current != digest:
        raise UsageError("the project changed since the audited run; run `assertiva audit` again and assess that run")
    previous = report
    report = apply_assessment(report, load_assessment(args.assessment), root)  # validated before anything is written (AQ-07)
    if previous.get("assessment"):  # the replaced assessment stays as history, never silently lost
        from .assessment import archive_assessment

        archive_assessment(previous, directory)
    report["report_path"] = str(write_report(report, directory, "audit"))
    a = report["assessment"]
    _emit(report, args.output, [
        f"Assessment attached to audit run {report['run_id']}: {a['dispositions']} dispositions, {a['findings']} agent findings"
        + (f", {len(report['context']['behaviors'])} behaviors from {len(report['context']['sources'])} sources" if report.get("context") else "")
        + (f", {len(report['external_executions'])} external executions" if report.get("external_executions") else ""),
        *[f"  external {r['id']} ({r['purpose']}, {r['tool']}): link {r['link']}"
          + (f" - {'; '.join(r.get('link_reasons') or [])}" if r.get("link_reasons") else "")
          for r in report.get("external_executions") or []],
        f"Feedback about Assertiva: {(report.get('dogfood') or {}).get('export')} "
        f"({(report.get('dogfood') or {}).get('review_mode', '-')}, {(report.get('dogfood') or {}).get('feedback', 0)} entries)",
        f"Report: {report['report_path']}",
    ])
    return 0


def _audit(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve()
    if args.mutate_tests and not args.mutate:
        raise UsageError("--mutate-tests selects the tests for --mutate; name the files to mutate with --mutate")
    from .mutation_policy import Policy, PolicyError

    try:
        mutation_policy = Policy.from_options(args.mutation_scope or (), args.mutation_sample, args.mutation_seed, args.mutation_budget,
                                              args.mutation_authorize, args.mutation_plan_only, args.mutation_session)
    except PolicyError as exc:
        raise UsageError(str(exc)) from exc
    if not mutation_policy.is_default() and not args.mutate:
        raise UsageError("the mutation execution options shape a --mutate run; name the files to mutate with --mutate")
    if (args.race or args.fuzz) and not args.execute:
        raise UsageError("--race and --fuzz run the project's tests; add --execute")
    if args.fuzz:
        from .adapters.go_deep import fuzz_seconds

        try:
            fuzz_seconds(args.fuzz)
        except ValueError as exc:
            raise UsageError(str(exc)) from exc
    directory = _report_dir(root, args.report_dir)
    if args.assessment:
        if args.fail_on:
            raise UsageError("--fail-on gates a new audit; it cannot be combined with --assessment")
        return _attach(root, directory, args)
    report = run_audit(root, execute=args.execute, python=args.python, mutation_reports=args.mutation_report or [],
                       junit_reports=args.junit_xml or [], coverage_reports=args.coverage_report or [], changed_since=args.changed_since,
                       accessibility_reports=args.accessibility_report or [], contract_reports=args.contract or [],
                       export_ctrf=args.ctrf,
                       ci_runs=args.ci_run or [], provision=args.provision,
                       run_checks=args.run_check or [], mutation_targets=args.mutate or [],
                       mutation_tool=args.mutation_tool, mutation_tests=args.mutate_tests or [],
                       dependencies=args.dependencies, mutation_policy=mutation_policy, race=args.race, fuzz=args.fuzz)
    report["provenance"]["trace"] = str(process.TRACE_PATH) if process.TRACE_PATH else None
    previous = directory / "audit.json"
    if previous.is_file():  # selective invalidation: which earlier traceability still rests on the same bytes
        from .context import carry_over

        try:
            carried = carry_over(json.loads(previous.read_text(encoding="utf-8")), root)
        except (OSError, ValueError):
            carried = None
        if carried:
            report["previous_traceability"] = carried
    if args.fail_on:  # opt-in: without it the exit status keeps meaning "the audit completed"
        from .gate import evaluate

        report["gate"] = evaluate(report, args.fail_on)
    report["report_path"] = str(write_report(report, directory, "audit"))
    lines = [f"Assertiva audit: {report['status']} ({root})"]
    silent = [run for run in report["states"]["current"]["runs"] if run["status"] in ("BLOCKED", "UNKNOWN")]
    if silent:  # first: every line below reads differently when the tests gave no result
        lines += ["Tests without a result:"] + [f"  - {run['adapter']} ({run['status']}): {(run['limitations'] or ['no reason given'])[-1]}" for run in silent]
    lines += [f"[{f['severity'].upper()}] {f['code']}: {f['summary']}" for f in report["findings"]]
    lines += ["Not evidenced:"] + [f"  - {item}" for item in report["claim_boundary"]["not_evidenced"]]
    lines.append(f"Report: {report['report_path']}")
    gate = report.get("gate")
    if gate:
        lines.append(f"Gate (--fail-on {' '.join(c['condition'] for c in gate['conditions'])}): {gate['result']}")
        lines += [f"  - {c['condition']}: {', '.join(c['because'])}" for c in gate["conditions"] if c["result"] == "FAIL"]
    _emit(report, args.output, lines)
    return gate["exit_code_on_fail"] if gate and gate["result"] == "FAIL" else 0


def _controls(path: str | None) -> list[NegativeControl]:
    if not path:
        return []
    return [
        NegativeControl(**{**item, "tests": tuple(item.get("tests", ()))})
        for item in json.loads(Path(path).read_text(encoding="utf-8"))
    ]


def _state_reports(values: list[str] | None) -> dict[str, str]:
    reports = {}
    for value in values or []:
        state, sep, path = value.partition("=")
        if not sep or state not in {"baseline", "candidate"}:
            raise UsageError("improve reports expect baseline=PATH or candidate=PATH")
        reports[state] = path
    return reports


def _approver(name: str | None) -> str:
    """Who approves. An approval is never recorded without a name, so an account that has none must give it."""
    if name:
        return name
    try:
        return getpass.getuser()
    except (ImportError, KeyError, OSError) as exc:  # no USERNAME, or a uid with no account (varies by Python version)
        raise UsageError("the current user has no name in this environment: pass --approved-by NAME. "
                         "Nothing was applied.") from exc


def _improve(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve()
    with process.passthrough(load_config(root).env):
        return _improve_in(args, root)


def _improve_in(args: argparse.Namespace, root: Path) -> int:
    session = load_session(root)

    if args.discard:
        if session:
            discard_session(session)
        _emit({"status": "DISCARDED"}, args.output, ["Improve session discarded; the project was not changed."])
        return 0

    if session is None:
        if args.approve:
            raise UsageError("nothing to approve: no improve session has been qualified for this project")
        session = start_improve(root, python=args.python)
        payload = {
            "status": "CANDIDATE_WORKSPACE_READY",
            "candidate_workspace": str(session.workspace),
            "baseline": {"revision": session.baseline.revision, "dirty": session.baseline.dirty, "digest": session.baseline.digest},
        }
        _emit(payload, args.output, [
            "Baseline measured in isolation. The project was not changed.",
            f"Write candidate changes in: {session.workspace}",
            "Then run `assertiva improve` again to qualify them.",
        ])
        return 0

    directory = _report_dir(root, args.report_dir)
    if args.approve:
        changes = load_qualified_changes(session)
        if not changes:
            raise UsageError("approve after qualification: run `assertiva improve` to qualify the candidate first")
        approval = Approval(frozenset(args.approve), _approver(args.approved_by))
        qualified = json.loads((session.directory / "qualification.json").read_text(encoding="utf-8"))
        applied = apply_approved(session, changes, approval)
        result = _result_from(qualified)
        report = improve_report(session, result, applied)
        report["provenance"]["trace"] = str(process.TRACE_PATH) if process.TRACE_PATH else None
        report["report_path"] = str(write_report(report, directory, "improve"))
        discard_session(session)
        _emit(report, args.output, [
            f"Applied {len(applied.applied)} approved changes; post-apply files match candidate: {applied.files_match_candidate}",
            *[f"  {run.adapter_id}: {run.status.value}" for run in applied.evidence.runs],
            f"Report: {report['report_path']}",
        ])
        return 0

    result = qualify_candidate(
        session, _controls(args.negative_controls), _state_reports(args.mutation_report), set(args.run_check or ()),
        coverage_reports=_state_reports(args.coverage_report), mutation_targets=args.mutate or None,
        mutation_tool=args.mutation_tool,
    )
    report = improve_report(session, result)
    report["provenance"]["trace"] = str(process.TRACE_PATH) if process.TRACE_PATH else None
    report["report_path"] = str(write_report(report, directory, "improve"))
    q = result.qualification
    lines = [f"Candidate qualification: {report['status']} (not applied)"]
    for s in q.stages:
        lines.append(f"  {s.stage.value:<32} {s.status.value}")
        lines += [f"    {c.check.value:<30} {c.status.value:<8} {c.summary}" for c in s.checks]
    lines += [f"  change {c.kind.value:<17} {c.change_id}" for c in q.changes]
    lines += [f"Report: {report['report_path']}"]
    if q.changes:
        lines.append("Apply only with explicit approval: assertiva improve --approve <change_id> [...]")
    _emit(report, args.output, lines)
    return 0


def _result_from(data: dict):
    """Rebuild the qualification result persisted at qualification time."""
    from .candidate import (
        CandidateChangeKind, CandidateQualification, CandidateTestChange, DeltaState, MetricDelta,
        CheckResult, QualificationCheck, QualificationStage, QualificationStageResult, StageStatus,
    )
    from .evidence import ControlOutcome, NegativeControlResult, state_from_dict
    from .improve import QualificationResult
    from .models import BudgetDecision, Outcome, StabilityEvidence, StabilityRecord

    q = data["qualification"]
    return QualificationResult(
        qualification=CandidateQualification(
            changes=[CandidateTestChange(**{**c, "kind": CandidateChangeKind(c["kind"])}) for c in q["changes"]],
            metric_deltas=[MetricDelta(**{**d, "state": DeltaState(d["state"])}) for d in q["metric_deltas"]],
            stages=[
                QualificationStageResult(
                    QualificationStage(s["stage"]), StageStatus(s["status"]), s["summary"],
                    tuple(CheckResult(QualificationCheck(c["check"]), StageStatus(c["status"]), c["summary"],
                                      tuple(c["evidence_refs"]), tuple(c["limitations"]))
                          for c in s["checks"] if c["check"] in QualificationCheck.__members__),  # checks merged since older sessions
                )
                for s in q["stages"]
            ],
        ),
        baseline_evidence=state_from_dict(data["baseline_evidence"]),
        candidate_evidence=state_from_dict(data["candidate_evidence"]),
        baseline_controls=[NegativeControlResult(**{**r, "outcome": ControlOutcome(r["outcome"])}) for r in data["baseline_controls"]],
        stability=StabilityEvidence(**{
            **data["stability"],
            "records": [
                StabilityRecord(r["invocation_id"], tuple(Outcome(o) if o else None for o in r["outcomes"]), tuple(r["durations_s"]), r["verdict"])
                for r in data["stability"]["records"]
            ],
        }),
        timings=list(data["timings"]),
        budget=[BudgetDecision(**d) for d in data.get("budget", [])],
        history=data.get("history"),
    )


def _seconds(value: str) -> float:
    try:
        seconds = float(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{value!r} is not a number of seconds") from None
    if not 0 < seconds <= 7 * 24 * 3600:
        raise argparse.ArgumentTypeError("the limit must be more than 0 and at most a week of seconds")
    return seconds


def _interpreter(value: str) -> str:
    """--python as an absolute path, resolved against the directory Assertiva was started from (AXF-01)."""
    try:
        return process.resolve_interpreter(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from None


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="assertiva", description="Adaptive Test Intelligence & Assurance")
    parser.add_argument("--version", action="version", version=f"assertiva {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    def common(p: argparse.ArgumentParser) -> None:
        p.add_argument("root", nargs="?", default=".")
        p.add_argument("--python", type=_interpreter, help="interpreter of the project environment (default: this interpreter)")
        p.add_argument("--report-dir", help="where to write the report (must be outside the project)")
        p.add_argument("--output", choices=("text", "json"), default="text")
        p.add_argument("--timeout-s", type=_seconds, metavar="SECONDS",
                       help="per-run limit for test runs and artifact qualification (wins over the project's [tests] "
                            "timeout_s and the adapter defaults; recorded in the run's manifest; never written to the project)")

    audit = sub.add_parser("audit", help="read-only assurance audit; never changes project files")
    common(audit)
    audit.add_argument("--coverage-report", "--coverage-json", dest="coverage_report", action="append",
                       help="existing coverage report to ingest: coverage.py JSON, istanbul summary, LCOV, Cobertura or JaCoCo XML")
    audit.add_argument("--execute", action="store_true", help="also run the tests natively, in an isolated copy")
    audit.add_argument("--changed-since", metavar="REV", help="select tests impacted by changes since REV (widened when impact is not proven); "
                                                              "with --execute, only the selected set runs")
    audit.add_argument("--race", action="store_true", help="with --execute, run the Go tests once more with the race detector (it needs cgo and a C compiler)")
    audit.add_argument("--fuzz", nargs="?", const="10s", metavar="TIME",
                       help="with --execute, fuzz each Go fuzz target for TIME (10s by default; 1m30s, or 1000x for a number of runs)")
    audit.add_argument("--mutation-report", action="append", help="existing mutation-tool report to ingest (repeatable)")
    audit.add_argument("--mutate", action="append", metavar="FILE",
                       help="with --execute: run the project's native mutation tool on FILE in a disposable copy (repeatable; "
                            "Cosmic Ray for Python tests under pytest, unittest or Django; StrykerJS for Jest or Vitest; "
                            "PIT for a Maven build that declares it; each installed in the project, never by Assertiva)")
    audit.add_argument("--dependencies", action="store_true",
                       help="add the dependency inventory: declared range, locked, installed, static usage and migration "
                            "readiness (offline; nothing installed or upgraded; vulnerabilities are not looked up)")
    audit.add_argument("--mutate-tests", action="append", metavar="PATH",
                       help="with --mutate: run only these tests (files or folders) for the baseline and each mutant; the "
                            "run records the selection and never claims the whole suite (repeatable; Cosmic Ray)")
    audit.add_argument("--mutation-tool", choices=["cosmic-ray", "stryker", "pit", "gremlins", "stryker-net", "cargo-mutants", "infection"],
                       help="with --mutate: the mutation tool to use when several apply to the project")
    policy = audit.add_argument_group("mutation execution policy (with --mutate; no fixed mutant ceiling: the planned work "
                                      "is estimated, then run when authorized, or shaped by a declared scope, sample or budget)")
    policy.add_argument("--mutation-plan-only", action="store_true",
                        help="plan, count and estimate the mutants, then stop; nothing is run")
    policy.add_argument("--mutation-authorize", choices=["full"],
                        help="run the whole planned scope whatever its estimate (no numeric limit)")
    policy.add_argument("--mutation-budget", metavar="time=2h,mutants=N,workers=N,memory=2GiB",
                        help="optional stop conditions and parallel workers; what a budget leaves undone is reported not run "
                             "(memory is recorded, not enforced, by the current adapters)")
    policy.add_argument("--mutation-scope", action="append", metavar="lines=FILE:A-B | function=FILE:NAME | changed-since=REV",
                        help="measure a declared region only (repeatable); the run is TARGETED and never shown as the module's score")
    policy.add_argument("--mutation-sample", metavar="N|P%%",
                        help="a uniform seeded sample of the scope (needs --mutation-seed); the run is SAMPLED, an estimate")
    policy.add_argument("--mutation-seed", type=int, metavar="S", help="seed of --mutation-sample")
    policy.add_argument("--mutation-session", metavar="NAME",
                        help="keep the tool's session under ASSERTIVA_HOME/mutation-sessions/NAME and resume it when the "
                             "state, plan and environment are unchanged (a changed one is refused as stale)")
    audit.add_argument("--ctrf", action="store_true",
                       help="also write the executed runs as CTRF JSON beside the report (audit.ctrf.json)")
    audit.add_argument("--contract", action="append", metavar="PATH",
                       help="a Pact contract file, a provider verification result, an oasdiff breaking/changelog report "
                            "(JSON) or a previous OpenAPI document (JSON or YAML) to compare with the project's own (repeatable); an empty or pending-only verification is never counted as "
                            "verified, and a breaking API change is reported as a contract change, not a test failure")
    audit.add_argument("--accessibility-report", action="append", metavar="PATH",
                       help="existing axe-core JSON results to ingest (repeatable); no violation is never proof of accessibility")
    audit.add_argument("--junit-xml", "--test-results", dest="junit_xml", action="append", metavar="PATH",
                       help="existing test results to ingest as portable evidence: JUnit XML, TRX (.NET), CTRF JSON, an Allure "
                            "results directory or an Inso run report (JSON), recognized by shape (repeatable)")
    audit.add_argument("--provision", action="store_true",
                       help="with --execute: prepare what the tests need in isolation (interpreter environment, dependencies, JDK, "
                            "build tool, a disposable local database); downloads and runs installers outside the project")
    audit.add_argument("--ci-run", action="append", metavar="FILE",
                       help="a CI provider run exported as JSON (gh run view --json headSha,conclusion,jobs,url; a GitLab pipeline), compared with the audited revision")
    audit.add_argument("--run-check", action="append", metavar="CHECK_ID",
                       help="reproduce a discovered verification check (see verification_surface) in a disposable copy; "
                            "deploy/publish checks never run")
    audit.add_argument("--fail-on", action="append", metavar="CONDITION",
                       choices=["test-failure", "not-passing", "imported-failure", "artifact", "high-findings", "findings"],
                       help="opt-in CI gate (repeatable): exit 1 when the report meets CONDITION (test-failure, not-passing, "
                            "imported-failure, artifact, high-findings, findings); the decision is written to the report's "
                            "'gate'. Without it, exit 0 only means the audit completed")
    audit.add_argument("--assessment", metavar="FILE", help="attach the auditing agent's assessment (JSON) to the last audit run "
                                                            "and re-render its report; executes nothing")
    audit.set_defaults(handler=_audit)

    improve = sub.add_parser("improve", help="build and qualify candidate test improvements; apply only with approval")
    common(improve)
    improve.add_argument("--approve", nargs="+", metavar="CHANGE_ID", help="explicitly approve qualified changes to apply")
    improve.add_argument("--approved-by", help="name recorded with the approval (default: current user)")
    improve.add_argument("--negative-controls", help="JSON list of deliberate behavior-breaking edits to challenge the tests")
    improve.add_argument("--mutation-report", action="append", metavar="STATE=PATH", help="mutation-tool report for baseline or candidate")
    improve.add_argument("--mutate", action="append", metavar="FILE",
                         help="run the project's native mutation tool on FILE for the baseline and the candidate, each in a "
                              "disposable copy, and report the protection the candidate gains or loses (repeatable)")
    improve.add_argument("--mutation-tool", choices=["cosmic-ray", "stryker", "pit", "gremlins", "stryker-net", "cargo-mutants", "infection"],
                         help="with --mutate: the mutation tool to use when several apply to the project")
    improve.add_argument("--coverage-report", action="append", metavar="STATE=PATH", help="coverage report for baseline or candidate")
    improve.add_argument("--run-check", action="append", metavar="CHECK_ID", help="authorize running a discovered delivery check in the candidate copy")
    improve.add_argument("--discard", action="store_true", help="drop the candidate session without touching the project")
    improve.set_defaults(handler=_improve)
    exp = sub.add_parser("explain", help="one test's chain of evidence from the last audit (never re-runs anything)")
    exp.add_argument("root", nargs="?", default=".")
    exp.add_argument("--test", required=True, help="the test's id or its unique ending (file::name or name)")
    exp.add_argument("--report-dir", help="where the audit report was written (default: ASSERTIVA_HOME)")
    exp.add_argument("--output", choices=("text", "json"), default="text")
    exp.set_defaults(handler=_explain)
    ident = sub.add_parser("identity", help="this engine's version and revision, and a Skill directory's declared version "
                                            "and instructions digest (line endings normalized)")
    ident.add_argument("--skill", metavar="DIR", help="the Skill directory the agent was given (where its SKILL.md is)")
    ident.add_argument("--output", choices=("text", "json"), default="text")
    ident.set_defaults(handler=_identity, root=".")
    port = sub.add_parser("portfolio", help="registry of audited projects, their audits over time, and feedback about Assertiva")
    port.add_argument("--output", choices=("text", "json"), default="text")
    acts = port.add_subparsers(dest="action", required=True)
    p_add = acts.add_parser("add", help="register a local checkout (read-only; nothing is changed in it)")
    p_add.add_argument("path")
    p_add.add_argument("--name")
    p_add.add_argument("--phase", default="unknown", choices=("active", "maintenance", "archived", "legacy", "unknown"))
    p_add.add_argument("--criticality", default="unknown")
    p_add.add_argument("--need", action="append", metavar="TEXT", help="what the project needs to run (JDK 11, a device…)")
    p_list = acts.add_parser("list", help="each project's status: CURRENT, STALE, BLOCKED or UNKNOWN")
    p_list.add_argument("--paths", action="store_true", help="include local paths (left out by default)")
    p_audit = acts.add_parser("audit", help="run `assertiva audit` on a registered project and record its summary")
    p_audit.add_argument("project")
    p_audit.add_argument("--execute", action="store_true")
    p_audit.add_argument("--python", type=_interpreter)
    p_audit.add_argument("--timeout-s", type=_seconds, metavar="SECONDS")
    p_report = acts.add_parser("report", help="the portfolio view (JSON, and an offline HTML page with --html)")
    p_report.add_argument("--html", metavar="FILE", help="write a static page (no paths, no project code)")
    p_fb = acts.add_parser("feedback", help="record feedback about Assertiva itself (kept apart from project findings)")
    p_fb.add_argument("project")
    p_fb.add_argument("--kind", required=True, choices=("FALSE_POSITIVE", "FALSE_NEGATIVE", "MISSING_ANALYSIS", "ADAPTER_ERROR",
                                                        "SECURITY", "COST", "EVIDENCE_INCONSISTENCY", "UNSUPPORTED"))
    p_fb.add_argument("--rule", required=True, help="the finding code or engine rule concerned")
    p_fb.add_argument("--signature", required=True, help="sanitized signature of the issue (dedup key)")
    p_fb.add_argument("--reproducer", required=True, help="synthetic fixture path or description; never the project's code or data")
    p_fb.add_argument("--engine-version")
    p_fb.add_argument("--run-id")
    p_fb.add_argument("--note")
    p_mv = acts.add_parser("move", help="move feedback to a new state with its evidence")
    p_mv.add_argument("feedback_id")
    p_mv.add_argument("state", choices=("OBSERVED", "REPRODUCED", "FIXED_IN_ASSERTIVA_BRANCH", "RETESTED_WITH_ASSERTIVA",
                                        "VERIFIED_AT_SHA", "BLOCKED", "NOT_SUPPORTED", "REOPENED", "REGRESSION", "WITHDRAWN",
                                        "DUPLICATE_OF"))
    p_mv.add_argument("--duplicate-of", metavar="AFB-ID", help="with DUPLICATE_OF: the open entry this one duplicates")
    p_mv.add_argument("--evidence", required=True)
    p_mv.add_argument("--repo", metavar="PATH", help="a local Assertiva checkout where the evidence's commit must resolve "
                                                     "(required for VERIFIED_AT_SHA; otherwise the reference stays CLAIMED)")
    p_mv.add_argument("--fixed-in", metavar="VERSION", help="the first Assertiva release that contains the fix")
    p_mv.add_argument("--retest-results", metavar="FILE", help="the retest's results (JUnit XML, CTRF, Allure): recorded "
                                                               "with their digest when every test passed")
    p_imp = acts.add_parser("import-feedback", help="import a portable dogfood file (audit.dogfood.json) from any installation; "
                                                    "no project registration needed, nothing executed or fetched")
    p_imp.add_argument("file")
    p_imp.add_argument("--origin", help="alias for where the file came from (default: external:<report id>)")
    p_imp.add_argument("--dry-run", action="store_true", help="show what would be created or added, write nothing")
    p_disc = acts.add_parser("discover", help="list an owner's GitHub repositories (metadata only; clones and adds nothing)")
    p_disc.add_argument("--owner", required=True)
    port.set_defaults(handler=_portfolio, root=".")
    return parser


def _explain(args: argparse.Namespace) -> int:
    from .explain import explain

    root = Path(args.root).resolve()
    chain = explain(root, args.test, _report_dir(root, args.report_dir) if args.report_dir else None)
    lines = [f"{chain['test']}",
             *([f"  scope: {chain['scope']}"] if chain.get("scope") else []),
             *([f"  oracle: {', '.join(chain['oracle']['kinds']) or 'none'}; smells: {', '.join(chain['oracle']['smells']) or 'none'}"]
               if chain.get("oracle") else []),
             *[f"  ran: {e['adapter']} ({e['provenance']}, code {e['code_identity']}): {', '.join(sorted(set(e['outcomes'].values())))}"
               for e in chain["executed"]],
             *[f"  mutation: {m['tool']} ({m['provenance']}): detected {m['detected']}" for m in chain["mutation"]],
             *[f"  candidate: {c['kind']}: {c['summary']}" for c in chain["candidates"]],
             *[f"  not observed: {n}" for n in chain["not_observed"]], *[f"  unknown: {u}" for u in chain["unknowns"]]]
    _emit(chain, args.output, lines)
    return 0


def _portfolio(args: argparse.Namespace) -> int:
    from . import portfolio

    action = args.action
    if action == "add":
        project = portfolio.add(args.path, name=args.name, phase=args.phase, criticality=args.criticality, needs=args.need or [])
        payload, lines = {"added": project.name, "stacks": project.stacks}, [f"added {project.name}: " + ", ".join(s["name"] for s in project.stacks)]
    elif action == "list":
        payload = portfolio.report(include_paths=args.paths)
        lines = [f"{p['name']}: {p['status']} ({p['why']})" for p in payload["projects"]] or ["the portfolio is empty"]
    elif action == "audit":
        payload = portfolio.audit(args.project, execute=args.execute, python=args.python, timeout_s=args.timeout_s)
        lines = [f"{args.project}: tests {payload['tests_status']} at {str(payload['revision'])[:12]}; report {payload['report']}"]
    elif action == "report":
        payload = portfolio.report(include_paths=False)
        payload["feedback_overview"] = portfolio.feedback_overview()
        out = Path(args.html) if args.html else None
        if out:
            from .portfolio_html import render

            out.write_text(render(payload), encoding="utf-8")
        lines = [f"{len(payload['projects'])} projects, {len(payload['assertiva_feedback'])} Assertiva feedback entries"
                 + (f"; page: {out}" if out else "")]
    elif action == "feedback":
        payload = portfolio.add_feedback(args.project, args.kind, args.rule, args.signature, args.reproducer,
                                         args.engine_version or __version__, run_id=args.run_id, note=args.note or "")
        lines = [f"{payload['feedback_id']}: {payload['state']} ({len(payload['sightings'])} sightings)"]
    elif action == "move":
        payload = portfolio.move_feedback(args.feedback_id, args.state, args.evidence, repo=args.repo, fixed_in=args.fixed_in,
                                          retest_results=args.retest_results, duplicate_of=args.duplicate_of)
        last = payload["history"][-1]
        lines = [f"{payload['feedback_id']}: {payload['state']} (verification {last.get('verification', 'n/a')}, proof {last.get('proof', 'n/a')})"]
    elif action == "import-feedback":
        payload = portfolio.import_feedback(args.file, origin=args.origin, dry_run=args.dry_run)
        lines = [f"{payload['report_id']} from {payload['origin']}" + (" (dry run: nothing written)" if payload["dry_run"] else "")]
        lines += [f"  {e['action']:<22} {e['feedback_id']} {e['title']} (reported {e['reported_status']})" for e in payload["entries"]]
        lines += [] if payload["entries"] else ["  no feedback entries (" + str(payload.get("review_status")) + ")"]
    else:  # discover
        payload = {"owner": args.owner, "repositories": portfolio.discover(args.owner),
                   "note": "listed only: nothing was cloned or added; add a local checkout with `assertiva portfolio add PATH`"}
        lines = [f"{r['name']} ({r['visibility']}{', archived' if r['archived'] else ''}): {r['language'] or '?'}" for r in payload["repositories"]]
    _emit(payload, args.output, lines)
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        process.TRACE_PATH = state_dir(Path(args.root), "traces") / f"{args.command}-{stamp}.jsonl"
        with process.run_scope(), timeout_override(getattr(args, "timeout_s", None)):
            return args.handler(args)
    except (UsageError, ValueError, ApprovalRequiredError, SessionExistsError) as exc:
        print(f"assertiva: {exc}", file=sys.stderr)
        return 2
    except StaleBaselineError as exc:
        print(f"assertiva: refused: {exc}", file=sys.stderr)
        return 2
    except ApplyFailedError as exc:
        print(f"assertiva: {exc}", file=sys.stderr)
        return 2
    except ProjectModifiedError as exc:
        print(f"assertiva: READ-ONLY VIOLATION: {exc}", file=sys.stderr)
        if args.command == "audit" and not getattr(args, "execute", False) and not getattr(args, "run_check", None):
            print("assertiva: this static audit ran no project code: another process changed these files while it read "
                  "the tree; no report was written (rerun when the project is idle)", file=sys.stderr)
        return 3
    finally:
        process.TRACE_PATH = None


if __name__ == "__main__":
    raise SystemExit(main())
