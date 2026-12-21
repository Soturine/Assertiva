from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from .candidate import StageStatus


class Outcome(str, Enum):
    PASSED = "PASSED"
    FAILED = "FAILED"
    ERROR = "ERROR"
    SKIPPED = "SKIPPED"
    XFAILED = "XFAILED"
    XPASSED = "XPASSED"
    NOT_RUN = "NOT_RUN"


class MutantStatus(str, Enum):
    KILLED = "KILLED"
    SURVIVED = "SURVIVED"
    NO_COVERAGE = "NO_COVERAGE"
    TIMEOUT = "TIMEOUT"
    ERROR = "ERROR"  # invalid mutant: did not compile/load/run
    IGNORED = "IGNORED"
    EQUIVALENT = "EQUIVALENT"
    UNKNOWN = "UNKNOWN"  # pending, not run, or a status this adapter does not know


DETECTED = frozenset({MutantStatus.KILLED, MutantStatus.TIMEOUT})
NOT_EVALUATED = frozenset({MutantStatus.ERROR, MutantStatus.IGNORED, MutantStatus.EQUIVALENT, MutantStatus.UNKNOWN})


@dataclass(frozen=True)
class MutantRecord:
    mutant_id: str
    status: MutantStatus
    native_status: str
    path: str | None = None
    line: int | None = None
    operator: str | None = None
    replacement: str | None = None
    description: str | None = None
    killed_by: tuple[str, ...] = ()
    duration_ms: float | None = None
    status_reason: str | None = None  # the tool's own reason, when it gives one ("Result based on previous run")
    # identity across two runs of the same code: what was changed where, not the tool's per-run number
    stable_id: str | None = None


@dataclass
class MutationRun:
    """Normalized mutation-tool evidence. Fields a tool does not provide stay None/empty."""

    source: str
    tool: str | None = None
    tool_version: str | None = None
    per_mutant: bool = True
    mutants: list[MutantRecord] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)  # MutantStatus value -> count
    sources: dict[str, str] = field(default_factory=dict)  # mutated file -> source text the tool saw
    test_sources: dict[str, str] = field(default_factory=dict)  # test file -> source text of the tests the tool ran
    limitations: list[str] = field(default_factory=list)
    error: str | None = None
    # True only when the mutated sources and the tests the tool ran both match the state; None: cannot be tied
    matches_state: bool | None = None
    test_locations: dict[str, str] = field(default_factory=dict)  # killing test id -> test file (or class path) when reported
    test_names: dict[str, str] = field(default_factory=dict)  # killing test id -> the test's name, when the report gives it
    # Whether each mutant names every test that detects it. Mutation tools usually stop at the first failing test, so
    # a single named killer is not exclusive detection. True or False only when the report says so (the adapter knows
    # how each format says it); None when it does not.
    killers_complete: bool | None = None
    reused: int = 0  # mutants whose result the tool carried over from an earlier run instead of executing
    orchestrated: bool = False  # Assertiva ran the tool itself on a copy of the measured state (not an imported report)
    # who produced the mutants and ran them: ENGINE_EXECUTED (orchestrated), EXTERNAL_TOOL_REPORT (a tool's report read
    # here) or OPERATOR_MANUAL (mutants a person wrote and ran, read from a manifest); None for older records
    provenance: str | None = None
    targets: tuple[str, ...] = ()  # the files an orchestrated run mutated
    config: dict = field(default_factory=dict)  # how an orchestrated run was configured (timeout, test command, …)
    # where an attempted run stopped before producing results (tool_selection, selection, baseline, runner, planning,
    # budget, copy, results, …); None for a report read from a file (its error is about the report itself)
    stage: str | None = None

    @property
    def inputs_digest(self) -> str | None:
        """sha256 over the mutated sources and the tests the run saw (None when the report carries neither)."""
        import hashlib
        import json

        if not (self.sources or self.test_sources):
            return None
        return hashlib.sha256(json.dumps([sorted(self.sources.items()), sorted(self.test_sources.items())]).encode()).hexdigest()
    incremental: bool | None = None  # the tool ran in a mode that may carry results over without marking them
    # False when the tool stopped before the end (an error exit, a report marked partial): the mutants it did not reach
    # are missing from the report, so what it lists is not the whole run. None when the report does not say.
    finished: bool | None = None
    # how the run was planned (PR #14 mutation policy): planned universe, sample design, estimate, authorization,
    # budgets, plan digest, session; empty for older records and imported reports. Populations are derived from it
    # and the mutants by mutation_accounting.accounting, never stored as claims.
    plan: dict = field(default_factory=dict)

    def count(self, status: MutantStatus) -> int:
        return self.counts.get(status.value, 0)

    @property
    def total(self) -> int:
        return sum(self.counts.values())

    @property
    def evaluated(self) -> int:
        return sum(n for s, n in self.counts.items() if MutantStatus(s) not in NOT_EVALUATED)

    def survivors(self) -> list[MutantRecord]:
        return [m for m in self.mutants if m.status is MutantStatus.SURVIVED]


@dataclass(frozen=True)
class ArtifactCheck:
    name: str  # build / install / import / tests ...
    status: StageStatus
    command: str | None = None
    duration_s: float | None = None
    detail: str = ""


@dataclass
class ArtifactEvidence:
    """Evidence that a built deliverable (not the source tree) works."""

    adapter_id: str
    kind: str
    status: StageStatus
    artifact: str | None = None
    sha256: str | None = None
    checks: list[ArtifactCheck] = field(default_factory=list)
    environment: dict[str, Any] = field(default_factory=dict)
    omitted_files: list[str] = field(default_factory=list)
    limitations: list[str] = field(default_factory=list)
    fidelity: dict[str, str] = field(default_factory=dict)  # dimension -> status: what this evidence proves


@dataclass(frozen=True)
class BudgetDecision:
    """Why a piece of expensive evidence was (or was not) produced."""

    stage: str
    decision: str  # EXECUTED / REUSED / NOT_RUN / BLOCKED
    reason: str


@dataclass(frozen=True)
class StabilityRecord:
    invocation_id: str
    outcomes: tuple["Outcome | None", ...]  # first execution first; never replaced by later ones
    durations_s: tuple[float | None, ...]
    verdict: str  # history.Stability value for this run's attempts
    probe: str | None = None  # what the bounded rerun of the full run showed, for failures that passed when rerun alone


@dataclass
class StabilityEvidence:
    attempts: int = 0
    records: list[StabilityRecord] = field(default_factory=list)
    commands: list[str] = field(default_factory=list)
    limitations: list[str] = field(default_factory=list)
    messages: dict[str, tuple] = field(default_factory=dict)  # failure messages per attempt (for fingerprints)


@dataclass(frozen=True)
class TestInvocation:
    """One concrete runnable case as reported by a native runner.

    declaration -> materialization -> invocation is preserved: an inherited or shared
    declaration can materialize in many suites, each with many parameter invocations.
    """

    invocation_id: str
    declaration_id: str
    materialization_id: str
    parameters_id: str | None = None
    markers: tuple[str, ...] = ()
    outcome: Outcome | None = None
    duration_s: float | None = None
    inherited: bool = False
    custom: bool = False
    message: str | None = None
    source_paths: tuple[str, ...] = ()  # project files that define this invocation
    attempts: int | None = None  # runner-reported attempts (retries); the outcome is the final one


@dataclass
class RunEvidence:
    """Normalized native runner evidence (collection or execution)."""

    adapter_id: str
    mode: str
    status: StageStatus
    invocations: list[TestInvocation] = field(default_factory=list)
    collection_errors: list[str] = field(default_factory=list)
    deselected: list[str] = field(default_factory=list)
    exit_code: int | None = None
    wall_clock_s: float | None = None
    command: list[str] = field(default_factory=list)
    limitations: list[str] = field(default_factory=list)
    coverage: "CoverageSummary | None" = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class TestDefinition:
    node_id: str
    path: str
    name: str
    assertion_kinds: tuple[str, ...] = ()
    smoke_like: bool = False
    negative_dims: tuple[str, ...] = ()
    error_types: tuple[str, ...] = ()
    async_unobserved: bool = False
    # what the test's assertions read from the raised error (`exit_code`, `payload`): AXF-M3-02
    error_fields: tuple[str, ...] = ()
    # every expected rejection happens while constructing a value, before any object exists: no state to check after
    rejects_construction: bool = False


@dataclass(frozen=True)
class TestCompositionRelation:
    declaration_id: str
    materialization_id: str
    relation: str
    source_path: str
    declaration_class: str | None = None
    materialization_class: str | None = None
    assertion_kinds: tuple[str, ...] = ()
    evidence_tier: str = "E1"
    limitations: tuple[str, ...] = ()


@dataclass(frozen=True)
class CoverageSummary:
    """Coverage totals. ``counts`` keeps covered/total per kind (line, branch, method...) when known."""

    line_percent: float | None = None
    branch_percent: float | None = None
    source: str | None = None
    counts: dict[str, dict[str, int]] = field(default_factory=dict)
    tool: str | None = None
    scope: str | None = None
    limitations: tuple[str, ...] = ()
    error: str | None = None
    origin: str | None = None  # MEASURED (an engine run) or INGESTED (a report read by Assertiva)
    product_counts: dict[str, dict[str, int]] = field(default_factory=dict)  # counts without test files, when per-file data exists
    files: int | None = None
    test_files: int | None = None
    # covered/total per kind for every file the report names (#18): the totals alone cannot answer "what about this module"
    per_file: dict[str, dict[str, dict[str, int]]] = field(default_factory=dict)
    source_sha256: str | None = None  # of the raw report bytes as read; not of any sanitized form
    source_retained: bool | None = None  # whether `source` still exists when the report is written (None: not checked)

    def percent(self, kind: str) -> float | None:
        count = self.counts.get(kind)
        if count and count["total"]:
            return round(count["covered"] * 100.0 / count["total"], 4)
        return {"line": self.line_percent, "branch": self.branch_percent}.get(kind)


@dataclass(frozen=True)
class Finding:
    code: str
    summary: str
    evidence: dict[str, Any] = field(default_factory=dict)
    severity: str | None = None  # set by the producing adapter for its own findings
    recommendation: str | None = None
