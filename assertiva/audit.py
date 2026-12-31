"""`assertiva audit`: read-only assurance audit over the Verification Surface.

Read-only is enforced, not promised: the whole audit runs inside ``read_only_guard``,
which fails if any project file (including caches and ignored files) changed. Executing
tests is opt-in and always happens in a disposable copy of the project.
"""

from __future__ import annotations

import dataclasses
import re
import sys
from pathlib import Path

from .adapters import artifact_adapters, runner_adapters, static_providers
from .adapters.coverage_reports import load_coverage_report
from .adapters.junit import load_junit  # noqa: F401  (kept for callers importing it from here)
from .adapters.portable_results import load_result_paths, relative_identities, to_ctrf
from .adapters.accessibility import findings as accessibility_findings, load_accessibility
from .adapters.contracts import findings as contract_findings, load_contract_evidence, oasdiff_junit_evidence
from .adapters.mutation import load_mutation_report
from .config import ProjectConfig, load_config
from .evidence import StateEvidence, attach_mutation, measure, mutant_label, runnable_copy
from .candidate import StageStatus
from .models import BudgetDecision, Finding, MutantStatus, Outcome
from .failures import clusters as failure_clusters, origin as failure_origin
from contextlib import ExitStack

from . import environment
from .adapters.provisioning import plan, prepare
from .process import passthrough, resolve_interpreter, scoped, traced_stage, withheld_variables
from .reproduction import reproduce_check
from .history import record_state
from .adapters.ci_runs import green, identity, load_ci_run
from .report import audit_model, execution_budget, execution_manifest, selection_summary
from .selection import select_changes
from .verification import GateMode, VerificationKind, artifact_lineage, delivery_matrix, discover_surface, matrix_findings, surface_findings
from .workspace import boundary_report, capture_baseline, project_files, read_only_guard, remove_tree


def _imported_findings(imported: list) -> list[Finding]:
    """Failures and errors that imported result files report: their source (the file's name, never its path), their
    trust (EXTERNAL_UNVERIFIED: the revision and environment that produced them are not verified) and the cases."""
    failed = [(run, inv) for run in imported for inv in run.invocations if inv.outcome in (Outcome.FAILED, Outcome.ERROR)]
    errors = [e for run in imported for e in run.collection_errors]
    if not failed and not errors:
        return []
    bad = [run for run in imported if run.collection_errors or any(r is run for r, _ in failed)]
    sources = []
    for run in bad:
        read = next((c for c in run.command if str(c).startswith("read ")), "")
        name = Path(str(read).removeprefix("read ").strip()).name if read else None
        entry = {"adapter": run.adapter_id, "file": name}
        if entry not in sources:
            sources.append(entry)
    return [Finding(
        "IMPORTED_TEST_RESULTS_FAILING",
        "Imported test results report failures; Assertiva did not run these tests.",
        {"count": len(failed), "tests": [inv.invocation_id for _, inv in failed][:20],
         "files": sorted({p for _, inv in failed for p in inv.source_paths})[:20], "collection_errors": len(errors),
         "sources": sources, "provenance": "EXTERNAL_UNVERIFIED",
         "revision": "not verified: the file does not prove which revision or environment produced it"})]


_MISSING_MODULE = re.compile(r"No module named '([^']+)'")


def environment_collection_cause(runs, unprepared_steps, root: Path) -> dict | None:
    """Attribute collection errors to the environment when that is the only explanation the evidence allows.

    Decided only when part of the environment was not prepared and every collection error is a missing module that
    is not one of the project's own top-level packages (``root/<name>`` or ``root/src/<name>``): then no test ran
    because the interpreter lacks third-party code, which says nothing about the tests or the product. Any other
    error, or a prepared environment, leaves the errors undecided (``None``)."""
    if not unprepared_steps:
        return None
    missing: dict[str, int] = {}
    total = 0
    for run in runs:
        details = run.metadata.get("collection_error_details", {})
        for node in run.collection_errors:
            total += 1
            top = _third_party_missing(str((details.get(node) or {}).get("cause", "")), root)
            if top is None:
                return None
            missing[top] = missing.get(top, 0) + 1
    if not total:
        return None
    return {"origin": "ENVIRONMENT", "count": total, "of": total,
            "missing_modules": dict(sorted(missing.items(), key=lambda item: (-item[1], item[0]))),
            "unprepared_steps": [step.step_id for step in unprepared_steps],
            "basis": "every collection error is a module missing from the interpreter and not a project package, "
                     "while the environment was not prepared"}


def _third_party_missing(text: str, root: Path) -> str | None:
    """The top-level name of a module the failure text says is missing, when it is not one of the project's packages."""
    match = _MISSING_MODULE.search(text or "")
    if match is None:
        return None
    top = match.group(1).split(".", 1)[0]
    return None if any((base / top).exists() or (base / f"{top}.py").exists() for base in (root, root / "src")) else top


def environment_failure_cause(runs, unprepared_steps, root: Path) -> dict | None:
    """Failing invocations attributed to the environment when most of them (at least half) say a third-party module is
    missing while the environment was not prepared (VozNativa dogfood, issue #22: 404 of 482, in setUpClass and imports
    inside tests, with no file and line for the raise-site grouping). The count is stated; the rest stay undecided."""
    if not unprepared_steps:
        return None
    failed = [inv for run in runs for inv in run.invocations if inv.outcome in (Outcome.FAILED, Outcome.ERROR)]
    missing: dict[str, int] = {}
    for inv in failed:
        top = _third_party_missing(inv.message or "", root)
        if top:
            missing[top] = missing.get(top, 0) + 1
    count = sum(missing.values())
    if not failed or count * 2 < len(failed):
        return None
    return {"origin": "ENVIRONMENT", "count": count, "of": len(failed),
            "missing_modules": dict(sorted(missing.items(), key=lambda item: (-item[1], item[0]))),
            "unprepared_steps": [step.step_id for step in unprepared_steps],
            "basis": "most failing invocations say a module missing from the interpreter and not a project package, "
                     "while the environment was not prepared"}


def _native_findings(current: StateEvidence, static_total: int, reported: tuple = (), inventoried: frozenset = frozenset()) -> list[Finding]:
    """``reported``: runs whose failures a declared-check finding already reports (one cause, one finding)."""
    findings = []
    considered = [run for run in current.runs if not any(run is r for r in reported)]
    # CP-B (v1.0): results read from files (JUnit, CTRF, Allure) are another source; their failures are reported as
    # such and never as the native runner's
    own = [run for run in considered if run.mode != "report"]
    findings += _imported_findings([run for run in considered if run.mode == "report"])
    invocations = [inv for run in own for inv in run.invocations]
    errors = [e for run in own for e in run.collection_errors]
    if errors:
        findings.append(Finding("NATIVE_COLLECTION_ERRORS", "The native runner could not collect some tests.", {"count": len(errors), "errors": errors[:20]}))
    failed = [inv for inv in invocations if inv.outcome in (Outcome.FAILED, Outcome.ERROR)]
    failing = [inv.invocation_id for inv in failed]
    if failing:
        evidence, first = {"count": len(failing), "tests": failing[:20]}, None
        top = failure_clusters([(inv.invocation_id, inv.message) for inv in failed])[:1]
        if top and top[0]["count"] * 2 >= len(failing):  # most failures, one cause: the next step says it (AG-03); tests stay listed
            cause = top[0]
            sample = next(inv.message for inv in failed if inv.invocation_id == cause["invocations"][0])
            kind, why = failure_origin(sample)
            first = (f"{cause['count']} of {len(failing)} failing invocations share one cause: {cause['exception']} at "
                     f"{cause['raised_at']} (origin {kind}); triage that cause before the individual tests.")
            evidence["dominant_cause"] = {"exception": cause["exception"], "raised_at": cause["raised_at"], "count": cause["count"],
                                          "of": len(failing), "origin": kind, "origin_basis": why, "basis": cause["basis"]}
        findings.append(Finding("NATIVE_TESTS_FAILING", "Some tests fail or error in the current state.", evidence, recommendation=first))
    shadowed = [run for run in own if (run.metadata.get("source_identity") or {}).get("status") == "MISMATCH"]
    if shadowed:
        modules = sorted({m for run in shadowed for m in run.metadata["source_identity"]["from_outside_the_copy"]})
        findings.append(Finding(
            "SOURCE_IDENTITY_MISMATCH",
            "The tests imported the project's own modules from an installed copy instead of the source tree under test.",
            {"count": len(modules), "modules": modules[:20], "files": {m: f for run in shadowed for m, f in run.metadata["source_identity"]["modules"].items()
                                                if m in modules}, "adapters": [run.adapter_id for run in shadowed],
             "unexpected_count": sum(run.metadata["source_identity"].get("unexpected") or 0 for run in shadowed),
             "names_truncated": any(run.metadata["source_identity"].get("names_truncated") for run in shadowed),
             "basis": "OBSERVED"}))
    # only the runs of the language that was inventoried: tests of another stack are not in the count
    executed = [inv for run in current.runs if run.mode == "execute" and run.adapter_id in inventoried for inv in run.invocations]
    # The static inventory counts runnable nodes (definitions + inherited/composed materializations) and never expands
    # parameters; the comparable native unit is the materialization, not the invocation (one per parameter case).
    materializations = {inv.materialization_id for inv in executed}
    if executed and static_total and len(materializations) != static_total:
        findings.append(
            Finding(
                "STATIC_INVENTORY_DIVERGES_FROM_NATIVE",
                "Native collection differs from static inventory; native collection is authoritative for what runs.",
                {
                    "static_definitions_and_materializations": static_total,
                    "native_materializations": len(materializations),
                    "native_invocations": len(executed),
                    "native_declarations": len({inv.declaration_id for inv in executed}),
                    "inherited_materializations": sum(inv.inherited for inv in executed),
                    "parameterized_invocations": sum(inv.parameters_id is not None for inv in executed),
                },
            )
        )
    return findings


def _prepare(root: Path, python: str | None, consented: bool) -> environment.Prepared:
    """A run workspace, the plan for this project and, with consent, its preparation (removed when the run ends)."""
    home = environment.assertiva_home()
    if home == root or root in home.parents:  # a workspace there would be written into the project
        prepared = environment.Prepared()
        prepared.steps = plan(root, python, prepared)
        for step in prepared.steps:
            if step.status == "PLANNED":
                step.status, step.detail = "BLOCKED", "ASSERTIVA_HOME is inside the project: nothing is prepared there"
        return prepared
    workspace = environment.new_workspace()
    prepared = environment.Prepared(workspace=workspace)
    prepared.cleanups.append(lambda: environment.remove_workspace(workspace))  # runs last: services stop before their data goes
    with traced_stage("environment:prepare"):
        prepared.steps = plan(root, python, prepared)
        prepare(root, prepared.steps, prepared, consented)
    environment.write_manifest(prepared, {"project": str(root), "consented": consented})
    return prepared


def environment_summary(prepared: environment.Prepared, executed: bool) -> dict:
    return {
        "isolation": environment.ISOLATION_COPY if executed else environment.ISOLATION_STATIC,
        "isolation_limits": ["a disposable copy and a virtual environment are not a security sandbox: project code runs as the user, with network access"]
        if executed else [],
        "requirements": prepared.requirements, "steps": [step.__dict__ for step in prepared.steps], "services": prepared.services,
        "tools": prepared.tools, "interpreter": prepared.python,
        "workspace": {"path": str(prepared.workspace), "removed_at_end": True} if prepared.workspace else None,
    }


def _effectiveness(root: Path, current: StateEvidence) -> tuple[dict, list]:
    """What the tests prove, per language, from the same facts and rules for every language (never a score); and the
    facts themselves, for reconciling what was read with what ran."""
    from .adapters.test_facts import collect
    from .effectiveness import summarize

    facts, limits = collect(root)
    return summarize(facts, limits, current.mutation), facts


def unexecuted_test_files(facts, runs) -> list[str]:
    """Test files read in the source that no executed run named.

    Compared per language, and only for a language whose runs name source files of it: a runner that identifies tests
    by class (JUnit) or a run that names no file gives nothing to compare, so nothing is claimed. Found dogfooding an npm
    workspace: Vitest ran at the root while the Playwright suite lived in a workspace package with its own config; the
    audit counted its browser tests statically and never said they were not run."""
    own = [run for run in runs if run.mode == "execute" and run.invocations]
    ran: set[str] = set()
    for run in own:
        for inv in run.invocations:
            paths = inv.source_paths or (inv.declaration_id.split(" \u203a ")[0].split("::")[0],)
            ran.update(str(p).replace("\\", "/") for p in paths if p)
    by_language: dict[str, set[str]] = {}
    for fact in facts:
        if fact.shared and fact.path not in ran:
            continue  # what uses it names another file
        by_language.setdefault(fact.language, set()).add(fact.path)
    missing: list[str] = []
    for files in by_language.values():
        if files & ran:
            missing += sorted(files - ran)
    return sorted(missing)


def _effectiveness_findings(summary: dict) -> list[Finding]:
    """One finding per candidate: a lead for the agent to confirm, contextualize or reject in its assessment (with
    per-test subjects), never a conclusion. The Python weak-oracle signal already comes from the static inventory."""
    findings = []
    for candidate in summary.get("candidates", []):
        if candidate["kind"] == "WEAK_ORACLE":
            if candidate["language"] != "python":
                findings.append(Finding("WEAK_ORACLE_SIGNAL", "Some direct test definitions expose weak deterministic oracle signals.",
                                        {"language": candidate["language"], "count": candidate["count"], "tests": candidate["tests"],
                                         "signals": candidate["detail"].get("oracles", {})}))
            continue
        kind, evidence = candidate["kind"], {key: candidate[key] for key in ("language", "count", "tests", "shows", "why", "resolve_with", "basis", "detail")}
        if kind == "FALSE_GREEN":
            findings.append(Finding("FALSE_GREEN_CANDIDATE", "Some tests can pass while the behavior they protect is broken (static pattern, to be confirmed).",
                                    evidence, severity="medium", recommendation=candidate["recommendation"]))
        elif kind == "FIDELITY_MISMATCH":
            findings.append(Finding("TEST_FIDELITY_MISMATCH", "Some tests declared integration or end-to-end replace every boundary they cross.",
                                    evidence, severity="medium", recommendation=candidate["recommendation"]))
        elif kind in ("REDUNDANCY", "DUPLICATE_CASES"):
            findings.append(Finding("REDUNDANCY_CANDIDATE", "Some tests appear to repeat the same evidence; review before consolidating anything.",
                                    evidence, severity="info", recommendation=candidate["recommendation"]))
        elif kind == "SMELL":
            findings.append(Finding("TEST_SMELL_SIGNALS", "Some tests show maintenance or determinism smells; they are leads, not verdicts.",
                                    evidence, severity="info", recommendation=candidate["recommendation"]))
    return findings


def _now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _observed_ci(paths, baseline) -> tuple[list[dict], list[Finding]]:
    """Provider runs the caller exported, each tied (or not) to the audited revision."""
    runs, findings = [], []
    for path in paths:
        run = load_ci_run(path)
        run["identity"] = identity(run, baseline.revision, baseline.dirty)
        run["provenance"] = "EXTERNAL_VERIFIED" if run["identity"] == "SAME_REVISION" else "EXTERNAL_UNVERIFIED"
        runs.append(run)
        if run.get("error"):
            findings.append(Finding("CI_RUN_UNREADABLE", "A CI run export could not be read; it provides no evidence.", {"source": run["source"], "error": run["error"]}))
        elif run["identity"] == "OTHER_REVISION":
            findings.append(Finding("CI_RUN_FOR_ANOTHER_REVISION", "The CI run provided is for another commit; it says nothing about the audited revision.",
                                    {"run": run.get("url") or run.get("id"), "run_sha": run["head_sha"], "audited_revision": baseline.revision}, severity="medium"))
        elif run["identity"] == "SAME_REVISION" and not green(run):
            findings.append(Finding("CI_RUN_NOT_GREEN", "The provider reports the CI run for this revision as not successful.",
                                    {"run": run.get("url") or run.get("id"), "conclusion": run["conclusion"],
                                     "failed_jobs": [j["name"] for j in run["jobs"] if j["conclusion"] not in ("success", "skipped", "neutral", None)]},
                                    severity="high"))
    return runs, findings


def _boundary_findings(report: dict) -> list[Finding]:
    findings = []
    if report["external_links"]:
        kinds = report.get("external_link_kinds") or {}
        tooling_only = all(kinds.get(link) == "AGENT_TOOL" for link in report["external_links"])
        findings.append(Finding(
            "PROJECT_LINK_ESCAPES_ROOT",
            "Project links point outside the project root; they are not followed or copied, but executions can reach their targets.",
            {"count": len(report["external_links"]), "links": report["external_links"][:30], "kinds": {link: kinds.get(link, "UNKNOWN") for link in report["external_links"][:30]}},
            # an agent's or editor's own tool install is a fact worth stating, not a risk of the product
            severity="info" if tooling_only else None,
        ))
    if report["broken_links"]:
        findings.append(Finding("BROKEN_PROJECT_LINK", "Some project links point to nothing.", {"count": len(report["broken_links"]), "links": report["broken_links"][:30]}))
    if report.get("unreadable"):
        findings.append(Finding(
            "PROJECT_ENTRIES_UNREADABLE",
            "Some project entries exist but could not be read; they are missing from the inventory, the copies and every result.",
            {"count": len(report["unreadable"]), "paths": report["unreadable"][:30], "basis": "OBSERVED",
             "hint": "on Windows, paths longer than 260 characters need long paths enabled (LongPathsEnabled) or a shorter location"},
            severity="high",
        ))
    if report["nested_repositories"]:
        findings.append(Finding(
            "NESTED_REPOSITORY",
            "Nested repositories or submodules are included from the working tree; their own history is not inspected.",
            {"count": len(report["nested_repositories"]), "paths": report["nested_repositories"][:30]},
        ))
    return findings


# Build backends named by PEP 517 projects; a build that cannot import one never reached the project's packaging.
BUILD_BACKENDS = frozenset({"setuptools", "hatchling", "flit_core", "poetry", "pdm", "mesonpy", "scikit_build_core",
                            "maturin", "wheel", "enscons", "sipbuild"})


# Distribution names of the backends (as written in ``build-system.requires``) for each importable module.
_BACKEND_DISTS = {"setuptools": {"setuptools"}, "hatchling": {"hatchling"}, "flit_core": {"flit-core", "flit_core"},
                  "poetry": {"poetry-core", "poetry_core", "poetry"}, "pdm": {"pdm-backend", "pdm-pep517", "pdm"},
                  "mesonpy": {"meson-python", "meson_python"}, "scikit_build_core": {"scikit-build-core"},
                  "maturin": {"maturin"}, "wheel": {"wheel"}, "enscons": {"enscons"}, "sipbuild": {"sip"}}


def _declared_build_requires(root: Path | None) -> set[str] | None:
    """Normalised names in ``[build-system] requires``; None when there is no pyproject.toml (a legacy setup.py
    project, built with setuptools by default) or it cannot be read."""
    if root is None or not (root / "pyproject.toml").is_file():
        return None
    try:
        import tomllib
        data = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    requires = (data.get("build-system") or {}).get("requires")
    if requires is None:
        return None          # no build-system table: pip falls back to setuptools, as for a legacy project
    return {re.split(r"[<>=!~;\[\s]", str(r), 1)[0].strip().lower().replace("_", "-") for r in requires}


def environment_build_cause(failed_checks, root: Path | None) -> dict | None:
    """Attribute an artifact build failure to the environment when the build could not import a backend the
    project declares.

    VozNativa dogfood (2026-11-18): with build isolation disabled in the environment (``PIP_NO_BUILD_ISOLATION``,
    which pip reads as *disable*), ``pip wheel`` used the project interpreter, which had no ``setuptools``; the report
    said "fix packaging" for a project whose own package gate builds the same wheel. Decided only when every failed
    check is a missing build-backend module that is not one of the project's own top-level packages **and** that the
    project declares in ``build-system.requires`` (or implies, without a build-system table). A backend the project
    does not declare is the project's configuration (``origin: PROJECT_CONFIGURATION``), not the environment; anything
    else stays undecided (``None``)."""
    missing = set()
    for check in failed_checks:
        match = _MISSING_MODULE.search(str(check.detail or ""))
        if match is None:
            return None
        top = match.group(1).split(".", 1)[0]
        if top not in BUILD_BACKENDS:
            return None
        if root is not None and any((base / top).exists() or (base / f"{top}.py").exists() for base in (root, root / "src")):
            return None
        missing.add(top)
    if not missing:
        return None
    declared = _declared_build_requires(root)
    undeclared = sorted(m for m in missing if declared is not None and not
                        ({d.replace("_", "-") for d in _BACKEND_DISTS.get(m, {m})} & declared))
    if undeclared:
        return {"origin": "PROJECT_CONFIGURATION", "missing_build_backends": sorted(missing),
                "undeclared_build_backends": undeclared,
                "basis": "the build needs a backend that build-system.requires does not declare; with isolation the "
                         "build would fail the same way"}
    return {"origin": "ENVIRONMENT", "missing_build_backends": sorted(missing),
            "basis": "the build could not import a backend the project declares from the interpreter that ran it; the "
                     "project's packaging was never reached"}


def _checkout_reads(artifact, failed_checks) -> dict | None:
    """The tests, and nothing else, failed, each one on a file it reads from the checkout (issue #114)."""
    read = getattr(artifact, "environment", {}).get("tests_read_the_checkout")
    if not read or [c.name for c in failed_checks] != ["tests"]:
        return None
    return {"origin": "TESTS_READ_THE_CHECKOUT", "failing_tests": read["failing_tests"], "uncollected": read["uncollected"],
            "files": read["files"][:30],
            "basis": "the missing paths are inside the copy the tests ran in, not in the environment the wheel was "
                     "installed in, and the project has those files"}


def _artifact_findings(current: StateEvidence, root: Path | None = None) -> list[Finding]:
    findings = []
    for a in current.artifacts:
        if a.status is not StageStatus.PASS:
            failed = [c for c in a.checks if c.status is not StageStatus.PASS]
            evidence = {"artifact": a.artifact, "status": a.status.value,
                        "checks": [f"{c.name}: {c.status.value}: {c.detail}" for c in failed]}
            cause = environment_build_cause(failed, root)
            recommendation = None
            if cause is not None and cause["origin"] == "PROJECT_CONFIGURATION":
                evidence["dominant_cause"] = cause
                recommendation = ("build-system.requires does not declare the backend the build imports ("
                                  + ", ".join(cause["undeclared_build_backends"]) + "); declare it in pyproject.toml.")
            elif cause is not None:
                evidence["dominant_cause"] = cause
                backends = ", ".join(cause["missing_build_backends"])
                recommendation = (
                    f"the interpreter that built the artifact lacks the build backend ({backends}); with build isolation "
                    "disabled (for example PIP_NO_BUILD_ISOLATION set in the environment) pip uses that interpreter. "
                    "Install the backend there or enable isolation before reading this as a packaging defect.")
            elif (read := _checkout_reads(a, failed)) is not None:
                evidence["dominant_cause"] = read
                recommendation = (
                    "every test that failed or could not be collected opens a file of the checkout (" + ", ".join(read["files"][:5]) + "), and the packaged "
                    "folders are left out of the copy the wheel is tested in. Check that the package does not need these "
                    "files; if it does not, run those tests against the source tree only.")
            findings.append(
                Finding(
                    "ARTIFACT_QUALIFICATION_FAILED" if a.status is StageStatus.FAIL else "ARTIFACT_QUALIFICATION_INCOMPLETE",
                    "The built artifact was not verified as working; source-tree results do not cover it.",
                    evidence, recommendation=recommendation,
                )
            )
        if a.omitted_files:
            findings.append(
                Finding("ARTIFACT_OMITS_SOURCE_FILES", "Files inside packaged directories are not in the artifact (they may be intentionally excluded).",
                        {"artifact": a.artifact, "count": len(a.omitted_files), "files": a.omitted_files[:30]})
            )
    return findings


MUTANTS_LISTED = 20


def _undetected(run) -> dict:
    """The mutants no test detected (survived and not covered), counted completely: `count` is what an assessment's
    review scope is checked against (AXF-04), the list is bounded and says so, and every mutant keeps its id."""
    undetected = [m for m in run.mutants if m.status in (MutantStatus.SURVIVED, MutantStatus.NO_COVERAGE)]
    listed = undetected[:MUTANTS_LISTED]
    return {
        "count": len(undetected),
        "survivors": [mutant_label(m) + (" [no coverage]" if m.status is MutantStatus.NO_COVERAGE else "") for m in listed],
        "mutant_ids": [m.mutant_id for m in listed],
        "listed": len(listed), "truncated": len(undetected) > len(listed),
        "sites": len({(m.path, m.line) if m.path else m.mutant_id for m in undetected}),
        "complete_list": "the report's mutation evidence (survivor_sites) lists every undetected mutant of the run",
    }


def _mutation_findings(current: StateEvidence) -> list[Finding]:
    findings = []
    for run in current.mutation:
        if run.error and run.stage == "authorization":  # PR #14 policy: a stop after planning, not a failure
            plan = run.plan or {}
            findings.append(Finding("MUTATION_PLAN_REQUIRES_AUTHORIZATION",
                                    "The planned mutation work exceeds what runs without authorization; it was planned and estimated, not run.",
                                    {"tool": run.tool, "targets": list(run.targets), "universe": plan.get("universe"),
                                     "pending": (plan.get("estimate") or {}).get("pending"),
                                     "estimate_s": (plan.get("estimate") or {}).get("seconds"),
                                     "options": (plan.get("authorization") or {}).get("options", [])}))
        elif run.error and run.stage == "plan":
            plan = run.plan or {}
            findings.append(Finding("MUTATION_PLAN_ONLY", "The mutation run was planned and estimated only, as requested; no mutant ran.",
                                    {"tool": run.tool, "targets": list(run.targets), "universe": plan.get("universe"),
                                     "estimate": plan.get("estimate")}, severity="info"))
        elif run.error and run.stage:  # AXF-VN-01: a run that never produced results is not an unreadable report
            findings.append(Finding("MUTATION_RUN_NOT_COMPLETED", "A mutation run stopped before producing results; it provides no evidence.",
                                    {"tool": run.tool, "stage": run.stage, "error": run.error, "targets": list(run.targets),
                                     "selected_tests": list((run.config.get("test_selection") or {}).get("tests") or [])}))
        elif run.error:
            findings.append(Finding("MUTATION_REPORT_UNREADABLE", "A mutation report could not be read; it provides no evidence.", {"source": run.source, "error": run.error}))
        elif run.matches_state is False:
            findings.append(Finding("MUTATION_REPORT_SOURCE_MISMATCH", "A mutation report was produced for different source than the audited project.", {"source": run.source, "limitations": run.limitations}))
        elif run.matches_state is not True:
            findings.append(Finding("MUTATION_REPORT_UNTIED", "A mutation report cannot be tied to the audited code and tests; its results are leads, not this state's evidence.",
                                    {"tool": run.tool, "source": run.source, "evaluated": run.evaluated,
                                     "survived": run.count(MutantStatus.SURVIVED), "no_coverage": run.count(MutantStatus.NO_COVERAGE),
                                     **_undetected(run), "limitations": run.limitations}))
        elif run.count(MutantStatus.SURVIVED) or run.count(MutantStatus.NO_COVERAGE):
            findings.append(
                Finding(
                    "MUTATION_SURVIVORS",
                    "Deliberate defects went undetected; a high mutation score does not cover these behaviors.",
                    {
                        "tool": run.tool, "source": run.source,
                        "survived": run.count(MutantStatus.SURVIVED), "no_coverage": run.count(MutantStatus.NO_COVERAGE),
                        "evaluated": run.evaluated, **_undetected(run),
                    },
                )
            )
    return findings


RACE_LIMIT = "the race detector sees only what the tests ran together: no report is not proof that there is no race"
FUZZ_LIMIT = "fuzzing tries inputs for the time it is given: a target that did not break is not proven for the others"


def _declared_checks(root: Path, surface, requested, adapters, python: str | None, budget: list, revision: dict,
                     config: ProjectConfig, reusable: list) -> tuple[list[dict], list[Finding], list, list]:
    """Reproduce the discovered checks the caller named, in one disposable copy (never in the project).

    Naming a check selects it; test runners and side-effect-free checks run, other kinds need the project
    owner's authorization (`.assertiva.toml`), deploy/publish and compound shell steps never run."""
    by_id = {c.check_id: c for c in surface.checks}
    unknown = [c for c in requested if c not in by_id]
    if unknown:
        raise ValueError(f"no discovered check {', '.join(unknown)}; discovered check ids are listed in verification_surface")
    results, findings, runs, copies, runs_reported = [], [], [], [], []

    def copy() -> Path:
        if not copies:
            copies.append(runnable_copy(root, adapters, root))
        return copies[0]

    try:
        for check_id in dict.fromkeys(requested):
            check = by_id[check_id]
            done = reproduce_check(check, copy, adapters, python, revision, config.authorizes, reusable,
                                   authorize_hint=" (the exact command in <ASSERTIVA_HOME>/consent.toml)")
            results.append(done.record)
            budget.extend(done.budget)
            if done.run is not None and done.run not in reusable:
                done.run.metadata["reproduces_check"] = check_id
                runs.append(done.run)
            if done.status is StageStatus.FAIL:
                allowed = check.gate in (GateMode.ALLOWED_FAILURE, GateMode.ADVISORY)
                evidence = {"check_id": check_id, "command": check.command, "detail": done.record["detail"], "gate": check.gate.value}
                if done.run is not None:  # per-test evidence: the failing tests belong to this finding, not to a second one
                    evidence["failing_tests"] = [i.invocation_id for i in done.run.invocations if i.outcome in (Outcome.FAILED, Outcome.ERROR)][:20]
                    evidence["collection_errors"] = done.run.collection_errors[:20]
                    runs_reported.append(done.run)
                findings.append(Finding("DECLARED_CHECK_FAILED", "A declared verification check failed when reproduced in an isolated copy.",
                                        evidence, severity="info" if allowed else "high"))
    finally:
        for path in copies:
            remove_tree(path)
    return results, findings, runs, runs_reported


def _go_deep(root: Path, adapters, race: bool, fuzz: str | None, selected: list[str] | None, runs: list) -> tuple[list[dict], list[Finding]]:
    """The data races and the fuzzing asked for, in a disposable copy of their own."""
    from .adapters.go_deep import run_fuzz, run_race

    go = next((a for a in adapters if a.adapter_id == "go-test"), None)
    asked = [kind for kind, wanted in (("race", race), ("fuzz", fuzz)) if wanted]
    if go is None:
        return [{"kind": kind, "tool": "go test", "status": StageStatus.NOT_RUN.value, "detail": "the project has no Go module with tests"} for kind in asked], []
    tests = [s for s in selected if s.partition("::")[0].endswith("_test.go")] if selected is not None else None
    done, findings = [], []
    copy = runnable_copy(root, adapters, root)
    try:
        for kind in asked:
            if tests == []:
                done.append({"kind": kind, "tool": "go test", "status": StageStatus.NOT_RUN.value, "detail": "the change selects no Go test"})
                continue
            if kind == "race":
                failing = {i.invocation_id for run in runs for i in run.invocations if i.outcome in (Outcome.FAILED, Outcome.ERROR)}
                result = run_race(copy, go.timeout_s, tests, failing)
            else:
                result = run_fuzz(copy, go.timeout_s, fuzz, tests)
            done.append(result.record())
            if result.found and kind == "race":
                findings.append(Finding("GO_DATA_RACE", "Two goroutines use the same memory without waiting for each other.",
                                        {"count": len(result.found), "races": [" and ".join(f"{a['access']} at {a['at']}" for a in r["accesses"]) for r in result.found][:20],
                                         "tests": sorted({t for r in result.found for t in r["tests"]})[:20],
                                         "files": sorted({a["at"].rpartition(":")[0] for r in result.found for a in r["accesses"] if a["in_project"]})[:20]}))
            elif result.found:
                findings.append(Finding("GO_FUZZ_FAILURE", "Fuzzing found an input that breaks a fuzz target.",
                                        {"count": len(result.found), "targets": [f["target"] for f in result.found][:20],
                                         "messages": [(f["message"] or "").splitlines()[0][:300] if f["message"] else "no message" for f in result.found][:20],
                                         "inputs": {name: text for f in result.found[:20] for name, text in f["inputs"].items()},
                                         "rerun": [f["rerun"] for f in result.found if f["rerun"]][:20]}))
    finally:
        remove_tree(copy)
    return done, findings


@scoped
def _priority(root: Path, tests: list[str]) -> list[dict]:
    """The selected tests in the order history suggests (see ``selection.prioritize``); empty without history."""
    import sqlite3

    from .history import HistoryError, HistoryStore
    from .selection import prioritize

    try:
        store = HistoryStore.for_project(root)
    except HistoryError:
        return []
    if store is None:
        return []
    try:
        return prioritize(tests, store.file_observations(tests))
    except sqlite3.Error:  # history never fails the audit
        return []
    finally:
        store.close()


def run_audit(
    root: str | Path,
    coverage_json: str | Path | None = None,
    execute: bool = False,
    python: str | None = None,
    mutation_reports: list[str | Path] | tuple = (),
    junit_reports: list[str | Path] | tuple = (),
    coverage_reports: list[str | Path] | tuple = (),
    accessibility_reports: list[str | Path] | tuple = (),
    contract_reports: list[str | Path] | tuple = (),
    export_ctrf: bool = False,
    changed_since: str | None = None,
    run_checks: list[str] | tuple = (),
    ci_runs: list[str | Path] | tuple = (),
    provision: bool = False,
    mutation_targets: list[str] | tuple = (),
    mutation_tool: str | None = None,
    mutation_tests: list[str] | tuple = (),
    mutation_policy=None,
    dependencies: bool = False,
    race: bool = False,
    fuzz: str | None = None,
) -> dict:
    root = Path(root).resolve()
    python = resolve_interpreter(python) if python else python  # once, before any child runs elsewhere (AXF-01)
    started = _now()
    selection = None
    findings: list[Finding] = []
    limitations: list[str] = []
    config = load_config(root)
    limitations += [f"configuration ({config.source}): {problem}" for problem in config.problems]
    if config.exclude:  # declared by the project: said in the report, never silent
        limitations.append(f"scan.exclude ({config.source}): {', '.join(config.exclude)} are not read by the static "
                           "inventory; what they contain is not evidenced")
    with read_only_guard(root), passthrough(config.env), ExitStack() as stack:
        baseline = capture_baseline(root)
        surface = discover_surface(root)
        # What execution needs, prepared outside the project (only with the user's consent), before any runner exists.
        prepared = environment.Prepared()
        if execute:
            prepared = stack.enter_context(environment.active(_prepare(root, python, provision or config.provision)))
            python = prepared.python or python
        else:
            with traced_stage("environment:plan"):
                prepared.steps = plan(root, python, prepared)
            for step in prepared.steps:
                if step.status == "PLANNED":
                    step.status, step.detail = "NOT_RUN", "static audit: nothing is prepared (audit --execute --provision would)"
        adapters = runner_adapters(root, python)
        if changed_since:
            selection = select_changes(root, changed_since)
            selection.priority = _priority(root, sorted(selection.selected))
        if not adapters:
            findings.append(
                Finding(
                    "NO_EXECUTABLE_TEST_ADAPTER_RECOGNIZED",
                    "No executable test adapter recognized this project. Assertiva does not infer that it has zero tests.",
                )
            )
            limitations.append("test evidence is UNKNOWN for this toolchain until an adapter or portable report is available")
        static_total, inventories = 0, {}
        for adapter in static_providers(adapters):
            static_audit = getattr(adapter, "static_audit", None)
            if static_audit is None:
                continue
            static = static_audit(root, coverage_json or next(iter(coverage_reports), None))
            findings.extend(static.findings)
            inventories[adapter.adapter_id] = static.tests
            static_total += len(static.tests) + len(static.materializations)
            limitations.append(f"{adapter.adapter_id}: static inventory is bounded source analysis, not native collection")
        if execute and adapters:
            subset = sorted(selection.selected) if selection is not None and not selection.full else None
            current = measure(root, "current", "isolated-project-copy", python,
                              reason="requested: audit --execute" + (" (selected set)" if subset else ""), selected=subset)
        else:
            current = StateEvidence("current", "static-analysis")
            not_requested = ("not executed by this call: test outcomes, coverage and artifact behavior stay UNKNOWN; "
                             "audit --execute measures them in a disposable copy")
            current.budget += [BudgetDecision("tests", "NOT_RUN", not_requested), BudgetDecision("artifact", "NOT_RUN", not_requested)]
            for adapter in static_providers(adapters):
                known = (inventories[adapter.adapter_id],) if adapter.adapter_id in inventories else ()
                current.static.update(adapter.static_signals(root, *known))
            if adapters:
                limitations.append("tests were not executed; --execute collects native evidence by running project code in an isolated copy")
        reproduced, declared_findings, reproduced_runs, runs_reported = [], [], [], []
        if run_checks:
            revision = {"digest": baseline.digest, "vcs_revision": baseline.revision, "dirty": baseline.dirty}
            reproduced, declared_findings, reproduced_runs, runs_reported = _declared_checks(
                root, surface, list(run_checks), adapters, python, current.budget, revision, config, list(current.runs))
        findings.extend(declared_findings)
        go_deep = []
        if (race or fuzz) and execute:
            go_deep, deep_findings = _go_deep(root, adapters, race, fuzz, sorted(selection.selected) if selection is not None and not selection.full else None, current.runs)
            findings.extend(deep_findings)
        if not current.runs:
            current.runs.extend(reproduced_runs)
        diffs = []  # oasdiff's JUnit report given as test results: contract evidence, never failing tests
        if junit_reports:
            from .adapters.api_collections import insomnia_names, postman_names
            from .api_surface import operation_names

            imported = [run for report in junit_reports for run in load_result_paths(report)]
            diffs = [oasdiff_junit_evidence(run) for run in imported if run.metadata.get("producer") == "oasdiff"]
            imported = [run for run in imported if run.metadata.get("producer") != "oasdiff"]
            current.runs.extend(relative_identities(imported, root, postman_names(root), operation_names(root),
                                                   {"inso": insomnia_names(root)}))
        accessibility = [load_accessibility(report) for report in accessibility_reports]
        for result in accessibility:
            findings.extend(accessibility_findings(result))
        contracts = [load_contract_evidence(item) for item in contract_reports] + diffs
        if any(item["kind"] == "api-document" for item in contracts):
            from .api_surface import compare_previous

            contracts = [compare_previous(root, item) if item["kind"] == "api-document" else item for item in contracts]
        for item in contracts:
            findings.extend(contract_findings(item))
        if current.runs:
            findings.extend(_native_findings(current, static_total, tuple(runs_reported),
                                             frozenset(a.adapter_id for a in adapters if hasattr(a, "static_audit"))))
            if any(run.invocations for run in current.runs):  # native collection found tests: the static "none" is contradicted
                findings = [f for f in findings if f.code != "NO_TESTS_DISCOVERED"]
        for report in [*coverage_reports, *([coverage_json] if coverage_json else [])]:
            summary = load_coverage_report(report)
            current.coverage.append(summary)
            if summary.error:
                findings.append(Finding("COVERAGE_REPORT_UNREADABLE", "A coverage report could not be read; it provides no evidence.",
                                        {"source": summary.source, "error": summary.error}))
        for report in mutation_reports:
            attach_mutation(current, load_mutation_report(report), root)
        if mutation_targets and execute:  # the native tool runs on a copy; the run is tied to this state by what it saw
            from .adapters.mutation import run_mutation_tool

            attach_mutation(current, run_mutation_tool(root, python or sys.executable, list(mutation_targets), mutation_tool, root,
                                                       list(mutation_tests) or None, policy=mutation_policy), root)
        elif mutation_targets:
            limitations.append("mutation targets were given without --execute: no mutant was run")
        findings.extend(_mutation_findings(current))
        dependency_view = None
        if dependencies:  # opt-in, offline, read-only: declared vs locked vs installed, and static usage
            from .dependencies import findings as dependency_findings, inventory

            dependency_view = inventory(root, python)
            findings.extend(dependency_findings(dependency_view))
        effectiveness, facts = _effectiveness(root, current)
        findings.extend(_effectiveness_findings(effectiveness))
        from .kinds_of_test import survey

        files = project_files(root)
        kinds = survey(root, files)  # leads for the agent: no finding, no status
        from .api_surface import findings as api_findings, removed_still_called, surface as api_view

        findings.extend(api_findings(api_view(root, [f.path for f in facts])))
        findings.extend(removed_still_called(root, [f.path for f in facts], contracts))
        # a selected-set run already says which mapped files it left out; this reconciles full runs only
        partial = selection is not None and not selection.full
        unexecuted = [] if partial else unexecuted_test_files(facts, current.runs)
        if unexecuted:
            findings.append(Finding(
                "TEST_FILES_NOT_EXECUTED", "Some test files found in the source were in no executed run; their outcomes are UNKNOWN.",
                {"count": len(unexecuted), "files": unexecuted[:20], "basis": "INFERRED",
                 "why": "the runs executed other test files of the same language; these may belong to another runner, a "
                        "workspace package with its own configuration, or a pattern the run excludes"},
                severity="medium",
                recommendation="Find the runner that owns these files (a workspace package's config, a separate script) and "
                               "run it, or record why they are out of scope; until then they are neither passing nor failing."))
        from .test_languages import without_a_runner

        unrun = without_a_runner(files, adapters, current.runs)
        if unrun:
            findings.append(Finding(
                "TESTS_WITHOUT_A_RUNNER", "The project has test files in a language no runner of this audit takes; their outcomes are UNKNOWN.",
                {"count": sum(map(len, unrun.values())), "languages": {name: len(files) for name, files in unrun.items()},
                 "files": [f for files in unrun.values() for f in files][:20], "basis": "INFERRED"},
                severity="medium" if execute else "info"))
        findings.extend(_artifact_findings(current, root))
        findings.extend(surface_findings(surface))
        declared: dict[str, dict] = {}
        for adapter in adapters:
            if hasattr(adapter, "declared_matrix"):
                declared.update(adapter.declared_matrix(root))
        covered = delivery_matrix(surface, adapters)
        findings.extend(matrix_findings(surface, declared, covered))
        delivered = {}
        for adapter in artifact_adapters(root, python):
            for evidence in current.artifacts:
                if hasattr(adapter, "delivered_candidates") and evidence.adapter_id == adapter.adapter_id:
                    delivered.setdefault(evidence.artifact or "", []).extend(adapter.delivered_candidates(root, evidence))
        lineage, lineage_findings = artifact_lineage(surface, current.artifacts, delivered, baseline.revision)
        findings.extend(lineage_findings)
        review = [c for adapter in static_providers(adapters) if hasattr(adapter, "review_candidates") for c in adapter.review_candidates(root)]
        findings.extend(_boundary_findings(boundary_report(root)))
    withheld = withheld_variables()
    if withheld:
        limitations.append("credential-like environment variables were withheld from executed project code: " + ", ".join(withheld))
    unprepared = [s for s in prepared.steps if s.status in ("BLOCKED", "FAILED")]
    if unprepared:
        findings.append(Finding("ENVIRONMENT_NOT_PREPARED",
                                "Part of the environment the tests need could not be prepared; what depends on it was not executed.",
                                {"steps": [{"step": s.step_id, "status": s.status, "why": s.detail} for s in unprepared]}, severity="info"))
        collection = next((f for f in findings if f.code == "NATIVE_COLLECTION_ERRORS"), None)
        own_runs = [run for run in current.runs if run.mode != "report"]
        cause = environment_collection_cause(own_runs, unprepared, root) if collection is not None else None
        if cause is not None:  # Finding is frozen: replace it in place in the list
            modules = ", ".join(cause["missing_modules"])
            findings[findings.index(collection)] = dataclasses.replace(
                collection, evidence={**collection.evidence, "dominant_cause": cause},
                recommendation=(
                    f"all {cause['count']} collection errors are third-party modules missing from the interpreter "
                    f"({modules}) while the environment was not prepared; prepare it (audit --provision) before reading "
                    f"them as test or product failures."))
        failing = next((f for f in findings if f.code == "NATIVE_TESTS_FAILING"), None)
        failure_cause = environment_failure_cause(own_runs, unprepared, root) if failing is not None else None
        if failure_cause is not None and not failing.evidence.get("dominant_cause"):
            modules = ", ".join(failure_cause["missing_modules"])
            findings[findings.index(failing)] = dataclasses.replace(
                failing, evidence={**failing.evidence, "dominant_cause": failure_cause},
                recommendation=(
                    f"{failure_cause['count']} of {failure_cause['of']} failing invocations say a third-party module is "
                    f"missing from the interpreter ({modules}) while the environment was not prepared; prepare it "
                    f"(audit --provision) and read the remaining {failure_cause['of'] - failure_cause['count']} after that."))
    observed_ci, ci_findings = _observed_ci(ci_runs, baseline)
    findings.extend(ci_findings)
    status = "UNKNOWN" if not adapters and not current.runs else ("FINDINGS" if findings else "NO_FINDINGS_IN_SCOPE")
    for run in current.runs:
        limitations.extend(f"{run.adapter_id}: {item}" for item in run.limitations)
        if run.deselected:
            limitations.append(f"{run.adapter_id}: {len(run.deselected)} tests were deselected by the run's own filters; they are not evidenced")
    report = audit_model(root, baseline, findings, current, surface, limitations, [a.adapter_id for a in adapters], status)
    report["execution_budget"] = execution_budget("execute" if execute and adapters else "static", current.budget)
    report["test_selection"] = selection_summary(selection)
    if accessibility_reports:
        report["accessibility"] = accessibility
    if contracts:
        report["contracts"] = contracts
    executed = [run for run in current.runs if run.mode == "execute" and run.invocations]
    if executed and export_ctrf:  # portable results out, on request: beside the report (write_report), never in the project
        report["exported"] = {"ctrf": to_ctrf(executed, "assertiva", f"assertiva {report['provenance']['assertiva_version']}")}
    report["delivery"] = {"matrix": {"declared": declared, "ci": covered}, "artifact_lineage": lineage}
    report["review_candidates"] = review
    report["declared_checks"] = reproduced
    report["go_deep"] = go_deep
    for deep in go_deep:
        what = "race detector" if deep["kind"] == "race" else "fuzzing"
        ran = deep["status"] in (StageStatus.PASS.value, StageStatus.FAIL.value)
        report["claim_boundary"]["observed" if ran else "not_evidenced"].append(f"{what} of Go: {deep['detail']}")
        report["claim_boundary"]["limitations"] += [li for li in deep.get("limitations", []) if li != deep["detail"] and li not in report["claim_boundary"]["limitations"]]
        if ran:
            report["claim_boundary"]["limitations"].append(RACE_LIMIT if deep["kind"] == "race" else FUZZ_LIMIT)
    if go_deep:
        report["remaining_unknowns"] = list(report["claim_boundary"]["not_evidenced"])
    report["ci_runs"] = observed_ci
    for run in report["ci_runs"]:
        if not run.get("error"):
            report["claim_boundary"]["observed"].append(
                f"CI run reported by {run['provider']} for {run['head_sha'][:12]}: {run['conclusion']} ({run['identity']})")
    report["environment"] = environment_summary(prepared, execute)
    report["test_effectiveness"] = effectiveness
    report["test_kinds"] = kinds
    if unexecuted:
        sample = ", ".join(unexecuted[:3]) + (", ..." if len(unexecuted) > 3 else "")
        report["claim_boundary"]["not_evidenced"].append(
            f"{len(unexecuted)} test files read in the source were in no executed run ({sample}): their outcomes are UNKNOWN")
        report["remaining_unknowns"] = list(report["claim_boundary"]["not_evidenced"])
    if unrun:
        report["claim_boundary"]["not_evidenced"] += [
            f"{name} tests ({len(files)} files, such as {files[0]}): no runner of this audit takes them, so their outcomes are UNKNOWN"
            for name, files in unrun.items()]
        report["remaining_unknowns"] = list(report["claim_boundary"]["not_evidenced"])
    if dependencies:
        report["dependencies"] = dependency_view
    report["execution_manifest"] = execution_manifest(root, baseline, current, started, junit_reports, coverage_reports,
                                                      mutation_reports, ci_runs, withheld)
    boundary = report["claim_boundary"]
    for check in reproduced:
        if check["status"] != StageStatus.NOT_RUN.value:
            boundary["observed"].append(f"declared check {check['check_id']} reproduced in an isolated copy: {check['status']} ({check['detail']})")
    if any(c["kind"] == VerificationKind.TEST.value and c["status"] != StageStatus.NOT_RUN.value for c in reproduced) and not current.runs:
        swap = "no tests were executed; test outcomes are UNKNOWN"
        boundary["not_evidenced"] = ["per-test outcomes are UNKNOWN: declared test checks ran as whole commands" if x == swap else x
                                     for x in boundary["not_evidenced"]]
        report["remaining_unknowns"] = list(boundary["not_evidenced"])
    report["history"] = None
    if execute and current.runs:
        reasons = {test: why[0].reason for test, why in (selection.selected.items() if selection else ())}
        selection_brief = {"confidence": selection.confidence.value, "full": selection.full} if selection else None
        coverage = next((c for c in [*current.coverage, *(r.coverage for r in current.runs)] if c and c.error is None), None)
        report["history"] = record_state(
            root, "audit", "current", baseline.digest, baseline.revision, current.runs, selection=selection_brief,
            selection_reasons=reasons, coverage={"tool": coverage.tool, "counts": coverage.counts} if coverage else None,
            artifacts=[{"kind": a.kind, "artifact": a.artifact, "sha256": a.sha256, "status": a.status.value} for a in current.artifacts],
        )
    if selection is not None:
        boundary = report["claim_boundary"]
        counts = report["test_selection"]["counts"]
        if execute and not selection.full:
            boundary["observed"].append(f"selected-set run: {counts['selected']} of {counts['mapped']} mapped test files ({selection.confidence.value})")
            boundary["not_evidenced"].append(f"full-suite outcome: {counts['not_selected']} mapped test files were not run")
        boundary["limitations"] += [lim for lim in selection.limitations if lim not in boundary["limitations"]]
    return report
