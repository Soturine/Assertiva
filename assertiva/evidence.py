"""Measure one project state (baseline / candidate / applied) and compare states.

Every measurement runs inside a disposable copy, so test side effects never reach the
measured directory. Metrics carry an explicit direction; there is no aggregate score.
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass, field, fields, is_dataclass, replace
from enum import Enum
from pathlib import Path
from typing import Any

from .adapters import artifact_adapters, runner_adapters, static_providers
from .candidate import MetricDelta, MetricDirection, MetricObservation, StageStatus, compare_metric_sets
from .models import (
    DETECTED,
    ArtifactCheck,
    ArtifactEvidence,
    BudgetDecision,
    CoverageSummary,
    MutantRecord,
    MutantStatus,
    MutationRun,
    Outcome,
    RunEvidence,
    TestInvocation,
)
from .process import execution_refusal, scoped, traced_stage
from .workspace import boundary_report, link_installed, remove_tree, snapshot


@dataclass(frozen=True)
class NegativeControl:
    """A deliberate, behavior-breaking edit the tests that claim `claim` must detect."""

    control_id: str
    path: str
    find: str
    replace: str
    claim: str
    tests: tuple[str, ...] = ()


class ControlOutcome(str, Enum):
    KILLED = "KILLED"
    SURVIVED = "SURVIVED"
    INVALID = "INVALID"


@dataclass(frozen=True)
class NegativeControlResult:
    control_id: str
    claim: str
    outcome: ControlOutcome
    detail: str


@dataclass
class StateEvidence:
    label: str
    observed_in: str
    runs: list[RunEvidence] = field(default_factory=list)
    static: dict[str, int] = field(default_factory=dict)
    negative_controls: list[NegativeControlResult] = field(default_factory=list)
    limitations: list[str] = field(default_factory=list)
    mutation: list[MutationRun] = field(default_factory=list)
    artifacts: list[ArtifactEvidence] = field(default_factory=list)
    budget: list[BudgetDecision] = field(default_factory=list)
    negative_paths: dict[str, list[str]] = field(default_factory=dict)  # test id -> dimensions (E3)
    coverage: list[CoverageSummary] = field(default_factory=list)  # ingested reports (take precedence)

    def invocation_ids(self) -> set[str]:
        return {inv.invocation_id for run in self.runs for inv in run.invocations}


def _declared(adapters, hook: str, *args) -> list:
    """What the adapters that declare ``hook`` say, together."""
    return [value for a in adapters if hasattr(a, hook) for value in getattr(a, hook)(*args)]


def installed_dependencies(adapters, root: str | Path) -> list[str]:
    """Ignored directories the runners need installed (a package manager's), at the root and in the folders of the
    project that install their own."""
    root, names = Path(root), sorted(set(_declared(adapters, "installed_dependencies")))
    folders = ["", *sorted({f"{f}/" for f in _declared(adapters, "dependency_folders", root) if f})]
    return [f"{folder}{name}" for name in names for folder in folders if not folder or (root / folder / name).is_dir()]


def local_cache_entries(adapters) -> list[str]:
    """Entries the runners write inside installed dependencies; kept in the copy, never linked."""
    return sorted(set(_declared(adapters, "tool_cache_entries")))


def _runnable(source: str | Path, adapters, origin: str | Path | None = None) -> tuple[Path, dict[str, str]]:
    """The copy, and the packages of the project whose build was copied with it: their tests may run the build."""
    from . import environment

    copy, origin = snapshot(source), Path(origin or source)
    prepared = environment.ACTIVE.dirs if environment.ACTIVE else {}
    local_only = local_cache_entries(adapters)
    copied = _declared(adapters, "copied_dependencies")
    for name in sorted(set(_declared(adapters, "installed_dependencies"))):
        # dependencies prepared for this run come from its workspace, never the project
        base = prepared[name].parent if name in prepared else origin
        names = [n for n in installed_dependencies(adapters, base)
                 if (n == name or n.endswith(f"/{name}")) and (copy / n).parent.is_dir()]
        link_installed(copy, base, names, local_only, [f"{n.removesuffix(name)}{c}" for n in names for c in copied])
    built: dict[str, str] = {}
    for folder, outputs in _declared(adapters, "built_packages", origin):
        for output in outputs:
            made, target = origin / folder / output, copy / folder / output
            if target.parent.is_dir() and not target.exists():  # ignored by the project, so not in the copy
                (shutil.copytree if made.is_dir() else shutil.copy2)(made, target)
                built[folder] = f"{built[folder]}, {output}" if folder in built else output
    return copy, built


def runnable_copy(source: str | Path, adapters, origin: str | Path | None = None) -> Path:
    """A disposable copy of the project plus what its runners need installed."""
    return _runnable(source, adapters, origin)[0]


def run_negative_control(source: Path, control: NegativeControl, adapters: list, origin: Path | None = None) -> NegativeControlResult:
    def result(outcome: ControlOutcome, detail: str) -> NegativeControlResult:
        return NegativeControlResult(control.control_id, control.claim, outcome, detail)

    if not adapters:
        return result(ControlOutcome.INVALID, "no runner adapter can execute this project")
    copy, built = _runnable(source, adapters, origin)
    try:
        target = copy / control.path
        text = target.read_text(encoding="utf-8") if target.is_file() else ""
        if text.count(control.find) != 1:
            return result(ControlOutcome.INVALID, f"expected exactly one occurrence of the target in {control.path}")
        # the same tests on the same copy before the break: only a test that passed there can detect the control
        before = [adapter.run(copy, args=list(control.tests)) for adapter in adapters]
        target.write_text(text.replace(control.find, control.replace), encoding="utf-8")
        runs = [adapter.run(copy, args=list(control.tests)) for adapter in adapters]
    finally:
        remove_tree(copy)

    if any(run.collection_errors for run in runs):
        return result(ControlOutcome.INVALID, "the control broke collection/compilation instead of behavior")
    green = {inv.invocation_id for run in before for inv in run.invocations if inv.outcome is Outcome.PASSED}
    killers = [
        inv.invocation_id
        for run in runs
        for inv in run.invocations
        if inv.outcome in (Outcome.FAILED, Outcome.ERROR) and inv.invocation_id in green
    ]
    if killers:
        return result(ControlOutcome.KILLED, "detected by " + ", ".join(sorted(killers)[:5]))
    if not green:
        return result(ControlOutcome.INVALID, "no selected test passed before the control, so none can show it detected the break")
    if all(inv.outcome is Outcome.PASSED for run in runs for inv in run.invocations if inv.invocation_id in green):
        if stale := next((f"{f} ({o})" for f, o in built.items() if control.path.startswith(f"{f}/")), None):
            return result(ControlOutcome.INVALID, f"the tests may run the build of {stale}, which a change to its sources does not rebuild")
        return result(ControlOutcome.SURVIVED, "tests that passed before stayed green with the behavior deliberately broken")
    return result(ControlOutcome.INVALID, "runner did not produce a usable result: " + ", ".join(r.status.value for r in runs))


def mutant_label(m: MutantRecord) -> str:
    where = f"{m.path}:{m.line}" if m.path else m.mutant_id
    return f"{where} {m.operator or ''}{f' ({m.replacement})' if m.replacement else ''}".strip()


def attach_mutation(state: StateEvidence, run: MutationRun, state_dir: str | Path) -> MutationRun:
    """Attach a mutation report to a state, tied to it only when the report shows both the source it mutated and the
    tests it ran, and both match the state. A report that matches the code but carries no tests is not tied: improve
    changes tests, so a report produced before the candidate's tests were written matches the candidate's code."""
    if run.error is None and (run.sources or run.test_sources):
        def norm(text: str) -> str:
            return text.replace("\r\n", "\n")

        rerooted: list[str] = []

        def local(path: str) -> Path | None:
            """The state's file for a report path. A report produced in another root (a container, a CI checkout)
            names absolute paths of that root: the file is the one whose trailing components match, when exactly one
            does. The content comparison below still decides; re-rooting only finds the candidate (v1.1 dogfood)."""
            direct = Path(state_dir) / path
            if direct.is_file() and not Path(path).is_absolute():
                return direct
            parts = [p for p in path.replace("\\", "/").split("/") if p and not p.endswith(":")]
            for start in range(1, len(parts)):
                candidate = Path(state_dir).joinpath(*parts[start:])
                if candidate.is_file():
                    rerooted.append(f"{path} -> {'/'.join(parts[start:])}")
                    return candidate
            return direct if direct.is_file() else None

        def same(path: str, source: str) -> bool:
            found = local(path)
            return found is not None and norm(found.read_text(encoding="utf-8", errors="replace")) == norm(source)

        mismatched = [path for path, source in {**run.sources, **run.test_sources}.items() if not same(path, source)]
        if rerooted and not mismatched:
            run.limitations.append("report paths from another root were matched to the project by path suffix and identical "
                                   "content: " + ", ".join(rerooted[:5]))
        if mismatched:
            run.matches_state = False
            run.limitations.append(f"report source does not match the {state.label} state: " + ", ".join(sorted(mismatched)[:5]))
        elif run.sources and run.test_sources:
            run.matches_state = True
        else:
            run.limitations.append(UNTIED_TESTS if run.sources else UNTIED_CODE)
    state.mutation.append(run)
    return run


UNTIED_TESTS = "the report does not include the tests it ran, so it cannot be tied to the tests of this state"
UNTIED_CODE = "the report does not include the source it mutated, so it cannot be tied to the code of this state"


@scoped
def measure(
    source: str | Path,
    label: str,
    observed_in: str,
    python: str | None = None,
    negative_controls: list[NegativeControl] | tuple = (),
    artifacts: bool = True,
    reason: str = "state measurement",
    origin: str | Path | None = None,
    selected: list[str] | None = None,
) -> StateEvidence:
    """Measure a state in a disposable copy; ``origin`` is the project whose installed dependencies runners use.

    ``selected`` limits each runner to those tests when it can select them; a runner that cannot
    runs its full suite, and says so.
    """
    source = Path(source)
    origin = Path(origin or source)
    adapters = runner_adapters(source, python)
    state = StateEvidence(label=label, observed_in=observed_in)
    escaping = boundary_report(source)["external_links"]
    if escaping:
        state.limitations.append(
            "project links point outside its root (" + ", ".join(escaping[:5]) + "); executions may reach their targets"
        )
    if not adapters:
        state.limitations.append("no executable runner adapter recognized this project; test evidence is UNKNOWN")
    refusal = execution_refusal()
    state.budget.append(BudgetDecision(
        "tests",
        "BLOCKED" if refusal and adapters else ("EXECUTED" if adapters else "NOT_RUN"),
        refusal if refusal and adapters else (reason if adapters else "no runner adapter supports this project"),
    ))
    linked = [name for name in installed_dependencies(adapters, origin) if (origin / name).is_dir()]
    if linked:
        state.limitations.append(
            "installed dependencies are linked from the project, not isolated (" + ", ".join(linked)
            + "); runs can read and write them, and dependency changes made by a candidate are not installed"
        )
    copy, built = _runnable(source, adapters, origin)
    if built:
        state.limitations.append("packages of the project that other code imports as they were built, not from their sources: "
                                 + ", ".join(f"{f} ({o})" for f, o in built.items()) + "; a change to those sources needs a new build to be tested")
    try:
        for adapter in adapters:
            args = None
            if selected is not None:
                args = adapter.selection_args(selected) if hasattr(adapter, "selection_args") else None
                if args is None:
                    state.limitations.append(f"{adapter.adapter_id} cannot run a selected subset; it ran its full suite")
                elif not args:
                    state.limitations.append(f"{adapter.adapter_id}: none of the selected tests belong to it; it was not run")
                    continue
            with traced_stage(f"{label}:{adapter.adapter_id}"):
                run = adapter.run(copy, args=args, coverage=True)
            run.metadata.setdefault("limits", {"timeout_s": getattr(adapter, "timeout_s", None),
                                               "timeout_source": getattr(adapter, "timeout_source", "adapter default"),
                                               "selection": "selected tests" if args else "full suite"})
            state.runs.append(run)
        for adapter in static_providers(adapters):
            for name, value in adapter.static_signals(copy).items():
                state.static[name] = state.static.get(name, 0) + value
            state.negative_paths.update(adapter.static_negative_paths(copy))
        from .adapters.test_facts import collect
        from .effectiveness import metrics as effectiveness_metrics
        from .effectiveness import summarize

        facts, limits = collect(copy)  # the same effectiveness view for every language, comparable between states
        if facts:
            state.static.update(effectiveness_metrics(summarize(facts, limits)))
    finally:
        remove_tree(copy)
    with traced_stage(f"{label}:negative-controls"):
        state.negative_controls = [run_negative_control(source, control, adapters, origin) for control in negative_controls]
    if artifacts:
        for adapter in artifact_adapters(source, python):
            with traced_stage(f"{label}:{adapter.adapter_id}"):
                evidence = adapter.qualify(source)
            evidence.environment.setdefault("timeout_s", getattr(adapter, "timeout_s", None))
            evidence.environment.setdefault("timeout_source", getattr(adapter, "timeout_source", "adapter default"))
            state.artifacts.append(evidence)
            blocked = evidence.status is StageStatus.BLOCKED and evidence.limitations
            state.budget.append(BudgetDecision(
                f"artifact:{adapter.adapter_id}", "BLOCKED" if blocked else "EXECUTED",
                evidence.limitations[0] if blocked else f"{adapter.adapter_id} builds a deliverable for this project",
            ))
    return state


def _coverage(state: StateEvidence) -> CoverageSummary | None:
    """One coverage source per state: an ingested report wins over coverage measured during runs."""
    ingested = [c for c in state.coverage if c.error is None]
    summaries = ingested or [run.coverage for run in state.runs if run.coverage and run.coverage.error is None]
    return summaries[0] if len(summaries) == 1 else None


_COVERAGE_NAMES = {"line": "line_coverage", "branch": "branch_coverage"}


def state_metrics(state: StateEvidence) -> dict[str, MetricObservation]:
    metrics: dict[str, MetricObservation] = {}

    def add(name: str, value: Any, direction: MetricDirection, unit: str | None = None, tier: str = "E1") -> None:
        metrics[name] = MetricObservation(name, value, direction, unit, tier, f"{state.label}:{state.observed_in}")

    # v1.0 (AXR-02): the counters describe runs Assertiva executed; results read from files (JUnit, CTRF, Allure) are
    # counted apart as imported_*, so 458 ingested cases never add to the 51 a native run executed
    executed_runs = [run for run in state.runs if run.mode != "report"]
    imported_runs = [run for run in state.runs if run.mode == "report"]
    if imported_runs:
        cases = [inv for run in imported_runs for inv in run.invocations]
        add("imported_invocations", len(cases), MetricDirection.CONTEXTUAL, tier="E2")
        for name, outcome in (("passed", Outcome.PASSED), ("failed", Outcome.FAILED), ("errors", Outcome.ERROR),
                              ("skipped", Outcome.SKIPPED)):
            add(f"imported_{name}", sum(inv.outcome is outcome for inv in cases), MetricDirection.CONTEXTUAL, tier="E2")
        reported = [run.metadata.get("cases_duration_sum_s") for run in imported_runs if run.metadata.get("cases_duration_sum_s") is not None]
        if reported:  # what the files say their cases took; never a wall clock (a parallel run overlaps its cases)
            add("imported_time_accumulated_s", round(sum(reported), 3), MetricDirection.CONTEXTUAL, "s", tier="E2")
    if executed_runs:
        invocations = [inv for run in executed_runs for inv in run.invocations]
        add("test_invocations", len(invocations), MetricDirection.CONTEXTUAL)
        deselected = sum(len(run.deselected) for run in executed_runs)
        if deselected:
            add("deselected", deselected, MetricDirection.CONTEXTUAL)
        known = [inv for run in executed_runs if run.metadata.get("declaration_identity") != "UNKNOWN" for inv in run.invocations]
        if known:  # a format that names cases, not declarations, never yields a declaration count
            add("test_declarations", len({inv.declaration_id for inv in known}), MetricDirection.CONTEXTUAL)
        add("inherited_materializations", sum(inv.inherited for inv in invocations), MetricDirection.CONTEXTUAL)
        add("passed", sum(inv.outcome is Outcome.PASSED for inv in invocations), MetricDirection.CONTEXTUAL)
        add("failed", sum(inv.outcome is Outcome.FAILED for inv in invocations), MetricDirection.LOWER_IS_BETTER)
        add("errors", sum(inv.outcome is Outcome.ERROR for inv in invocations), MetricDirection.LOWER_IS_BETTER)
        add("collection_errors", sum(len(run.collection_errors) for run in executed_runs), MetricDirection.LOWER_IS_BETTER)
        add("skipped", sum(inv.outcome is Outcome.SKIPPED for inv in invocations), MetricDirection.CONTEXTUAL)
        add("xfailed", sum(inv.outcome is Outcome.XFAILED for inv in invocations), MetricDirection.CONTEXTUAL)
        add("xpassed", sum(inv.outcome is Outcome.XPASSED for inv in invocations), MetricDirection.LOWER_IS_BETTER)
        wall = [run.wall_clock_s for run in executed_runs]
        add("wall_clock_s", round(sum(wall), 3) if None not in wall else None, MetricDirection.CONTEXTUAL, "s")
        accumulated = [run.metadata.get("cases_duration_sum_s") for run in executed_runs if run.metadata.get("cases_duration_sum_s") is not None]
        if accumulated:
            add("test_time_accumulated_s", round(sum(accumulated), 3), MetricDirection.CONTEXTUAL, "s")
    coverage = _coverage(state)
    if coverage:
        for kind in sorted({"line", "branch", *coverage.counts}):
            percent = coverage.percent(kind)
            if percent is None and kind not in coverage.counts:
                continue
            add(_COVERAGE_NAMES.get(kind, f"{kind}_coverage"), percent, MetricDirection.HIGHER_IS_BETTER, "%")
            if kind in coverage.counts:
                add(f"{kind}_covered", coverage.counts[kind]["covered"], MetricDirection.HIGHER_IS_BETTER)
                add(f"{kind}_total", coverage.counts[kind]["total"], MetricDirection.CONTEXTUAL)
        for kind, count in (coverage.product_counts or {}).items():  # a different population: its own metric, never mixed
            if count["total"]:
                add(f"product_{kind}_coverage", round(count["covered"] * 100.0 / count["total"], 4), MetricDirection.HIGHER_IS_BETTER, "%")
    static_directions = {
        "weak_oracle_tests": MetricDirection.LOWER_IS_BETTER,
        "broad_error_expectations": MetricDirection.LOWER_IS_BETTER,
        "error_status_only_tests": MetricDirection.LOWER_IS_BETTER,
        "expected_error_contracts": MetricDirection.CONTEXTUAL,
        "negative_path_tests": MetricDirection.CONTEXTUAL,
        "negative_paths_without_contract_detail": MetricDirection.LOWER_IS_BETTER,
        "negative_paths_with_state_after_rejection": MetricDirection.HIGHER_IS_BETTER,
        "false_green_candidates": MetricDirection.LOWER_IS_BETTER,
        "false_green_tests": MetricDirection.LOWER_IS_BETTER,
        "fidelity_mismatches": MetricDirection.LOWER_IS_BETTER,
        "redundancy_candidates": MetricDirection.LOWER_IS_BETTER,
        "redundancy_tests": MetricDirection.LOWER_IS_BETTER,
        # more distinct checks is better only when they check something new; contextual, never a goal by itself
        "distinct_oracle_signatures": MetricDirection.CONTEXTUAL,
    }
    for name, value in state.static.items():
        add(name, value, static_directions.get(name, MetricDirection.INFORMATIONAL), tier="E3")
    if state.negative_controls:
        valid = [r for r in state.negative_controls if r.outcome is not ControlOutcome.INVALID]
        add("negative_controls_killed", sum(r.outcome is ControlOutcome.KILLED for r in valid), MetricDirection.HIGHER_IS_BETTER)
        add("negative_controls_survived", sum(r.outcome is ControlOutcome.SURVIVED for r in valid), MetricDirection.LOWER_IS_BETTER)
        add("negative_controls_invalid", len(state.negative_controls) - len(valid), MetricDirection.LOWER_IS_BETTER)
    # only runs tied to this state (the source they mutated and the tests they ran match it) measure it; an
    # untied report stays visible in the report as a lead, never as this state's numbers
    usable = [run for run in state.mutation if run.error is None and run.matches_state is True]
    if usable:
        tier = "E0"
        add("mutation_evaluated", sum(r.evaluated for r in usable), MetricDirection.CONTEXTUAL, tier=tier)
        add("mutation_killed", sum(sum(r.count(s) for s in DETECTED) for r in usable), MetricDirection.HIGHER_IS_BETTER, tier=tier)
        add("mutation_survived", sum(r.count(MutantStatus.SURVIVED) for r in usable), MetricDirection.LOWER_IS_BETTER, tier=tier)
        add("mutation_no_coverage", sum(r.count(MutantStatus.NO_COVERAGE) for r in usable), MetricDirection.LOWER_IS_BETTER, tier=tier)
    if state.artifacts:
        statuses = {a.status for a in state.artifacts}
        value = 0 if StageStatus.FAIL in statuses else (1 if statuses == {StageStatus.PASS} else None)
        add("artifact_qualified", value, MetricDirection.HIGHER_IS_BETTER, tier="E0")
    return metrics


_MUTATION_COUNTS = ("mutation_killed", "mutation_survived", "mutation_no_coverage")


def compare_states(before: StateEvidence, after: StateEvidence) -> list[MetricDelta]:
    baseline, candidate = state_metrics(before), state_metrics(after)
    # Runtime is only better/worse when the same invocations ran; otherwise it is contextual.
    if "wall_clock_s" in baseline and "wall_clock_s" in candidate and before.invocation_ids() == after.invocation_ids():
        for metrics in (baseline, candidate):
            old = metrics["wall_clock_s"]
            metrics["wall_clock_s"] = MetricObservation(old.name, old.value, MetricDirection.LOWER_IS_BETTER, old.unit, old.evidence_tier, old.provenance)
    # A coverage percentage is only better/worse over the same population (denominator).
    notes = {}
    for name in [n for n in baseline if n.endswith("_total") and n in candidate]:
        kind = name[: -len("_total")]
        before_total, after_total = baseline[name].value, candidate[name].value
        percent = _COVERAGE_NAMES.get(kind, f"{kind}_coverage")
        if before_total != after_total and percent in baseline and percent in candidate:
            for metrics in (baseline, candidate):
                old = metrics[percent]
                metrics[percent] = MetricObservation(old.name, old.value, MetricDirection.CONTEXTUAL, old.unit, old.evidence_tier, old.provenance)
            notes[percent] = (
                f"denominator changed: {baseline[kind + '_covered'].value}/{before_total} -> "
                f"{candidate[kind + '_covered'].value}/{after_total}; the percentages measure different populations"
            )
    # Mutation counts are only better/worse over the same number of evaluated mutants.
    evaluated = (baseline.get("mutation_evaluated"), candidate.get("mutation_evaluated"))
    if all(evaluated) and evaluated[0].value != evaluated[1].value:
        for metrics in (baseline, candidate):
            for name in _MUTATION_COUNTS:
                old = metrics[name]
                metrics[name] = MetricObservation(old.name, old.value, MetricDirection.CONTEXTUAL, old.unit, old.evidence_tier, old.provenance)
    return [replace(d, note=notes[d.name]) if d.name in notes else d for d in compare_metric_sets(baseline, candidate)]


# --- JSON persistence -----------------------------------------------------------------

def to_jsonable(value: Any) -> Any:
    if is_dataclass(value) and not isinstance(value, type):
        return {f.name: to_jsonable(getattr(value, f.name)) for f in fields(value)}
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, dict):
        return {str(k): to_jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [to_jsonable(v) for v in value]
    return value


def _run_from(data: dict) -> RunEvidence:
    run = RunEvidence(**{**data, "status": StageStatus(data["status"]), "invocations": [], "coverage": None})
    run.coverage = _coverage_from(data["coverage"]) if data.get("coverage") else None
    run.invocations = [
        TestInvocation(**{
            **inv,
            "markers": tuple(inv["markers"]),
            "source_paths": tuple(inv["source_paths"]),
            "outcome": Outcome(inv["outcome"]) if inv["outcome"] else None,
        })
        for inv in data["invocations"]
    ]
    return run


def _coverage_from(data: dict) -> CoverageSummary:
    # keys written only by the report (`paths`) or by a later version are not fields: read what this version knows
    known = {f.name for f in fields(CoverageSummary)}
    return CoverageSummary(**{**{k: v for k, v in data.items() if k in known}, "limitations": tuple(data.get("limitations") or ())})


def state_from_dict(data: dict) -> StateEvidence:
    return StateEvidence(
        label=data["label"],
        observed_in=data["observed_in"],
        runs=[_run_from(run) for run in data["runs"]],
        static=dict(data["static"]),
        negative_controls=[
            NegativeControlResult(**{**r, "outcome": ControlOutcome(r["outcome"])}) for r in data["negative_controls"]
        ],
        limitations=list(data["limitations"]),
        negative_paths={k: list(v) for k, v in data.get("negative_paths", {}).items()},
        budget=[BudgetDecision(**d) for d in data.get("budget", [])],
        coverage=[_coverage_from(c) for c in data.get("coverage", [])],
        mutation=[
            MutationRun(**{
                **m,
                "mutants": [
                    MutantRecord(**{**r, "status": MutantStatus(r["status"]), "killed_by": tuple(r["killed_by"])})
                    for r in m["mutants"]
                ],
            })
            for m in data.get("mutation", [])
        ],
        artifacts=[
            ArtifactEvidence(**{
                **a,
                "status": StageStatus(a["status"]),
                "checks": [ArtifactCheck(**{**c, "status": StageStatus(c["status"])}) for c in a["checks"]],
            })
            for a in data.get("artifacts", [])
        ],
    )
