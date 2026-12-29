"""Conservative test selection from a revision-scoped impact graph.

A change selects the tests with a proven path to it (E0–E3). Whenever impact is not proven the
selection widens: shared fixtures to their scope; configuration, unmapped changes, changes with
no proven path, stale graphs and "nothing changed" to the full suite; tests that reach an unknown
relation are always added and the selection is then never claimed complete. E4 heuristics may
add tests but never narrow a run. "No edge found" never means "no test needed".
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

from .impact import ImpactEdge, ImpactGraph, Relation, StaleGraphError, UnknownRelation

CLAIM = ("a green selected set proves only that the selected tests passed at this revision; "
         "it does not prove full-suite success or that the selector found every affected test")


class Trigger(str, Enum):
    SHARED_FIXTURE = "SHARED_FIXTURE"
    CONFIGURATION = "CONFIGURATION"
    UNKNOWN_RELATION = "UNKNOWN_RELATION"
    UNMAPPED_CHANGE = "UNMAPPED_CHANGE"
    NO_PROVEN_PATH = "NO_PROVEN_PATH"
    STALE_GRAPH = "STALE_GRAPH"
    NO_CHANGES = "NO_CHANGES"
    NO_TEST_NODES = "NO_TEST_NODES"
    CHANGES_UNKNOWN = "CHANGES_UNKNOWN"
    COMPONENT_DEPENDENCY = "COMPONENT_DEPENDENCY"
    DEPENDENCY_CHANGE = "DEPENDENCY_CHANGE"  # a lockfile or requirements file: installed code may change under any test
    DECLARED_MAP = "DECLARED_MAP"  # tests the project declares for a changed file (.assertiva.toml [impact]); not proven


class Confidence(str, Enum):
    PROVEN_PATHS = "PROVEN_PATHS"  # every change mapped through E0–E3 edges and no unknown relation reachable
    BOUNDED_BY_UNKNOWNS = "BOUNDED_BY_UNKNOWNS"  # widened around unknown relations: never complete
    FULL_SUITE = "FULL_SUITE"  # the selection is the whole suite


@dataclass(frozen=True)
class FileChange:
    path: str
    status: str  # A, M, D or R (copies count as additions, type changes as modifications)
    old_path: str | None = None


@dataclass(frozen=True)
class SelectionReason:
    reason: str
    tier: str | None = None
    path: tuple[str, ...] = ()
    trigger: Trigger | None = None


@dataclass(frozen=True)
class Widening:
    trigger: Trigger
    path: str | None
    full: bool
    reason: str


@dataclass
class TestSelection:
    __test__ = False  # not a test class

    revision: str
    base: str | None = None
    graph_revision: str | None = None
    git_revision: str | None = None
    changes: list[FileChange] = field(default_factory=list)
    selected: dict[str, list[SelectionReason]] = field(default_factory=dict)
    not_selected: dict[str, str] = field(default_factory=dict)
    unknown_dependencies: list[UnknownRelation] = field(default_factory=list)
    widening: list[Widening] = field(default_factory=list)
    affected_components: dict[str, str] = field(default_factory=dict)
    cosmetic: dict[str, str] = field(default_factory=dict)  # changed files whose normalized form did not change
    dependency_changes: dict[str, list[str]] = field(default_factory=dict)  # dependency file -> packages changed
    priority: list[dict] = field(default_factory=list)  # suggested order of the selected tests, from history (never a filter)
    fallback: str | None = None
    confidence: Confidence = Confidence.FULL_SUITE
    limitations: list[str] = field(default_factory=list)

    @property
    def full(self) -> bool:
        return any(w.full for w in self.widening)


def _path(edges: list[ImpactEdge]) -> tuple[str, ...]:
    return tuple(f"{e.source} -{e.relation.value}-> {e.target}" for e in edges)


def _weakest(edges: list[ImpactEdge]) -> str | None:
    return max((e.tier for e in edges), default=None)


def select_tests(
    graph: ImpactGraph,
    changes: list[FileChange],
    revision: str,
    base: str | None = None,
    must_run: set[str] | frozenset = frozenset(),
    components=None,
    previous_units: dict[str, dict[str, str]] | None = None,
    cosmetic: dict[str, str] | None = None,
    dependency_changes: dict[str, list[str]] | None = None,
    declared_map: tuple | list = (),
    removed: dict[str, list[str]] | None = None,
) -> TestSelection:
    """Select tests for ``changes``; ``components`` (a component graph) adds declared cross-component impact.
    ``cosmetic`` changes (same normalized form) select nothing and are recorded; a ``dependency_changes`` file widens
    to its component (or the full suite); ``declared_map`` rules ((changed glob, test globs), from the project) add
    the tests the project names for a change, and stand in for "unmapped" only for files no adapter relates; ``removed``
    names a file declared before and no longer does: where files are related by name, who used them is not traceable."""
    from fnmatch import fnmatch

    selection = TestSelection(revision=revision, base=base, graph_revision=graph.revision, git_revision=graph.git_revision,
                              changes=list(changes), limitations=[CLAIM, *graph.limitations],
                              cosmetic=dict(cosmetic or {}), dependency_changes=dict(dependency_changes or {}))

    def add(test: str, reason: SelectionReason) -> None:
        reasons = selection.selected.setdefault(test, [])
        if reason not in reasons:
            reasons.append(reason)

    def widen(trigger: Trigger, path: str | None, reason: str, full: bool = True) -> None:
        selection.widening.append(Widening(trigger, path, full, reason))

    try:
        graph.require(revision)
    except StaleGraphError as exc:
        widen(Trigger.STALE_GRAPH, None, str(exc))
        return _finish(selection, graph)
    if components is not None and components.revision != revision:
        widen(Trigger.STALE_GRAPH, None, "the component graph was built for another revision")
        return _finish(selection, graph)

    def tests_in(component) -> list[str]:
        prefix = component.path.rstrip("/") + "/"
        return sorted(t for t in graph.tests if t.startswith(prefix))

    if not graph.tests:
        widen(Trigger.NO_TEST_NODES, None, "no adapter mapped any test at this revision")
    if not changes:
        widen(Trigger.NO_CHANGES, None, "no change was detected; only the full suite is evidence for this state")

    facts = graph.facts()
    fixtures = {e.target for e in facts if e.relation is Relation.DEPENDS_ON_FIXTURE}
    configuration = {e.target for e in facts if e.relation in (Relation.USES_CONFIG, Relation.USES_ARTIFACT)}
    for change in changes:
        traced = False
        old = change.old_path if change.status == "R" else (change.path if change.status == "D" else None)
        if old:
            importers = graph.importers_of_missing(old)
            for test, edges in graph.affected_tests(importers, include_heuristic=False).items():
                add(test, SelectionReason(f"refers to a deleted or renamed file ({old})", _weakest(edges) or "E3", _path(edges)))
                traced = True
            if change.status == "D":
                if not traced:
                    widen(Trigger.NO_PROVEN_PATH, old, "nothing at this revision still refers to the deleted file; its impact is not proven")
                continue
        path = change.path
        if path in selection.cosmetic:
            continue  # recorded: comments or formatting only, the code that runs is the same
        if path in selection.dependency_changes:
            owner = components.owner(path) if components is not None else None
            listed = ", ".join(selection.dependency_changes[path][:8])
            scoped = [t for name in ([owner.name, *components.dependents(owner.name)] if owner is not None else [])
                      for t in tests_in(components.components[name])]
            if scoped:
                for test in scoped:
                    add(test, SelectionReason(f"dependencies of component {owner.name} changed ({listed})", None, (), Trigger.DEPENDENCY_CHANGE))
                widen(Trigger.DEPENDENCY_CHANGE, path, f"dependencies changed ({listed}); widened to component {owner.name} and its dependents", full=False)
            else:
                widen(Trigger.DEPENDENCY_CHANGE, path, f"dependencies changed ({listed}): installed code may change under any test")
            continue
        declared = [tests for pattern, tests in declared_map if fnmatch(path, pattern)]
        if declared:
            for test in sorted(graph.tests):
                if any(fnmatch(test.split("::", 1)[0], glob) for globs in declared for glob in globs):
                    add(test, SelectionReason(f"declared by the project for {path} (.assertiva.toml [impact]); not a proven path",
                                              None, (), Trigger.DECLARED_MAP))
            widen(Trigger.DECLARED_MAP, path, "the project declares which tests this file affects; the declaration is trusted, not proven", full=False)
            if path not in graph.nodes:
                continue
        if components is not None and path in components.workspace_files:
            widen(Trigger.CONFIGURATION, path, "workspace configuration affects every component")
            continue
        owner = components.owner(path) if components is not None else None
        if owner is not None:
            for dependent in components.dependents(owner.name):
                for test in tests_in(components.components[dependent]):
                    add(test, SelectionReason(f"component {dependent} depends on {owner.name} ({components.components[dependent].manifest})",
                                              "E1", (), Trigger.COMPONENT_DEPENDENCY))
        if path not in graph.nodes:
            widen(Trigger.UNMAPPED_CHANGE, path, "no adapter relates this file to any test")
            continue
        if gone := (removed or {}).get(path):
            widen(Trigger.NO_PROVEN_PATH, path, f"the change removes {', '.join(gone[:4])}; what used it cannot be traced at this revision")
        if path in configuration:
            widen(Trigger.CONFIGURATION, path, "framework, project or build configuration affects every test")
        units = _changed_units(graph, previous_units or {}, change)
        if units:
            narrowed = graph.affected_tests({f"{path}::{u}" for u in units}, include_heuristic=False)
            for test, edges in narrowed.items():
                add(test, SelectionReason(f"depends on changed unit(s) of {path}: {', '.join(sorted(units))}", _weakest(edges), _path(edges)))
            if narrowed:
                continue
        proven = graph.affected_tests({path}, include_heuristic=False)
        if path in fixtures:
            widen(Trigger.SHARED_FIXTURE, path, f"shared fixture/hook file: every test in its scope ({len(proven)}) is selected", full=False)
        for test, edges in proven.items():
            if test == path:
                add(test, SelectionReason("the test file itself changed", "E1"))
            else:
                add(test, SelectionReason(f"depends on {path}", _weakest(edges), _path(edges)))
        for test, edges in graph.affected_tests({path}).items():
            if test not in proven:
                add(test, SelectionReason(f"heuristic relation to {path} (not proof)", "E4", _path(edges)))
        if not proven and not traced:
            scope = [owner.name, *components.dependents(owner.name)] if owner is not None else []
            scoped = [t for name in scope for t in tests_in(components.components[name])]
            if scoped:
                for test in scoped:
                    add(test, SelectionReason(f"no proven path from {path}; widened to its component {owner.name} and dependents",
                                              None, (), Trigger.COMPONENT_DEPENDENCY))
                widen(Trigger.COMPONENT_DEPENDENCY, path, f"no proven path; widened to component {owner.name} and its declared dependents", full=False)
            else:
                widen(Trigger.NO_PROVEN_PATH, path, "no proven path from this change to any test; no edge found is not evidence that no test is needed")

    if changes:
        # one reverse search per unknown node (not one closure per test)
        for unknown in sorted(graph.unknowns, key=lambda u: (u.node, u.reason)):
            reaching = graph.affected_tests({unknown.node}, include_heuristic=False)
            if not reaching:
                continue
            if unknown not in selection.unknown_dependencies:
                selection.unknown_dependencies.append(unknown)
            for test in reaching:
                add(test, SelectionReason(f"depends on {unknown.node}, whose dependencies are unknown: {unknown.reason}",
                                          None, (), Trigger.UNKNOWN_RELATION))
        if selection.unknown_dependencies:
            widen(Trigger.UNKNOWN_RELATION, None,
                  f"{len(selection.unknown_dependencies)} unknown relation(s) reachable from tests; every test reaching one is selected",
                  full=False)
    if components is not None and changes:
        selection.affected_components = components.affected(changes)
        for component in components.components.values():
            if component.unknown_dependencies:
                unknown = UnknownRelation(component.path, "declares dependencies that could not be resolved: "
                                          + ", ".join(component.unknown_dependencies), revision, component.manifest)
                if unknown not in selection.unknown_dependencies:
                    selection.unknown_dependencies.append(unknown)
                for test in tests_in(component):
                    add(test, SelectionReason(unknown.reason, None, (), Trigger.UNKNOWN_RELATION))
    for test in sorted(must_run):
        add(test, SelectionReason("known failing test or reproducer", None))
    return _finish(selection, graph)


def _changed_units(graph: ImpactGraph, previous: dict[str, dict[str, str]], change: FileChange) -> set[str]:
    """Units of a modified file whose content changed; empty (follow the whole file) unless provably narrower."""
    current, before = graph.units.get(change.path), previous.get(change.path)
    if change.status != "M" or current is None or before is None or set(before) - set(current):
        return set()  # removed or renamed units: whoever used them is not traceable at this revision
    return {unit for unit, digest in current.items() if before.get(unit) != digest}


def _finish(selection: TestSelection, graph: ImpactGraph) -> TestSelection:
    if selection.changes and not selection.full and not selection.selected \
            and all(c.path in selection.cosmetic for c in selection.changes):
        # positive evidence, not a missing edge: both revisions have the same normalized form
        selection.limitations.append("every change is cosmetic (comments or formatting): no test is selected for them; "
                                     "the full suite stays the release gate")
        selection.confidence = Confidence.PROVEN_PATHS
        return selection
    if not selection.full and not selection.selected:
        selection.widening.append(Widening(Trigger.NO_PROVEN_PATH, None, True, "nothing was selected; that is never evidence that nothing needs to run"))
    if selection.full:
        triggers = ", ".join(dict.fromkeys(w.trigger.value for w in selection.widening if w.full))
        selection.fallback = f"full suite ({triggers})"
        first = next(w for w in selection.widening if w.full)
        for test in sorted(graph.tests):
            selection.selected.setdefault(test, []).append(SelectionReason(f"widened to the full suite: {first.reason}", None, (), first.trigger))
        selection.not_selected = {}
        selection.confidence = Confidence.FULL_SUITE
    else:
        selection.not_selected = {test: "no proven path from any changed file (E0–E3 edges at this revision)"
                                  for test in sorted(graph.tests - set(selection.selected))}
        bounded = selection.unknown_dependencies or any(
            (w.trigger is Trigger.COMPONENT_DEPENDENCY and w.path) or w.trigger in (Trigger.DECLARED_MAP, Trigger.DEPENDENCY_CHANGE)
            for w in selection.widening)
        selection.confidence = Confidence.BOUNDED_BY_UNKNOWNS if bounded else Confidence.PROVEN_PATHS
    if graph.unknowns and selection.confidence is Confidence.PROVEN_PATHS:
        selection.limitations.append("unknown relations exist but no test reaches them statically")
    return selection


def select_changes(root: str | Path, base: str, must_run: set[str] | frozenset = frozenset()) -> TestSelection:
    """Impact graph of the working tree plus the selection for its changes relative to ``base``."""
    from .components import build_component_graph
    from .impact import build_impact_graph

    from .adapters import impact_adapters
    from .workspace import _git

    graph = build_impact_graph(root)
    components = build_component_graph(root, revision=graph.revision)
    try:
        changes = changed_files(root, base)
    except ValueError as exc:
        selection = TestSelection(revision=graph.revision, base=base, graph_revision=graph.revision,
                                  git_revision=graph.git_revision, limitations=[CLAIM])
        selection.widening.append(Widening(Trigger.CHANGES_UNKNOWN, None, True, str(exc)))
        return _finish(selection, graph)
    from .adapters.change_digest import dependency_changes, is_dependency_file, normalized
    from .config import load_config

    previous_units, cosmetic, dependencies = {}, {}, {}
    removed = _removed_names(Path(root), base, changes, graph, [a for a in impact_adapters(root) if hasattr(a, "names")])
    for change in changes:
        if change.status not in ("M", "A"):
            continue
        before = _git(Path(root), "show", f"{base}:./{change.path}") if change.status == "M" else None
        try:
            after = (Path(root) / change.path).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            after = None
        if is_dependency_file(change.path):
            dependencies[change.path] = dependency_changes(change.path, before, after)
            continue
        if change.status != "M":
            continue
        form = normalized(change.path, before)
        if form is not None and form == normalized(change.path, after):
            cosmetic[change.path] = "only comments or formatting changed (same normalized form at both revisions)"
            continue
        if change.path in graph.units:
            for adapter in impact_adapters(root):
                digests = adapter.unit_digests(change.path, before) if before is not None and hasattr(adapter, "unit_digests") else None
                if digests is not None:
                    previous_units[change.path] = digests
    return select_tests(graph, changes, revision=graph.revision, base=base, must_run=must_run,
                        components=components if components.components else None, previous_units=previous_units,
                        cosmetic=cosmetic, dependency_changes=dependencies, declared_map=load_config(root).impact_map,
                        removed=removed)


def _removed_names(root: Path, base: str, changes: list[FileChange], graph: ImpactGraph, adapters: list) -> dict[str, list[str]]:
    """What each changed file declared at ``base`` and no changed file declares now, for the languages related by name."""
    from .workspace import _git

    before, now = {}, set()
    for change in changes:
        if change.path not in graph.nodes or change.status == "D":
            continue
        for adapter in adapters:
            try:
                now |= adapter.names(change.path, (root / change.path).read_text(encoding="utf-8", errors="replace")) or set()
            except OSError:
                pass
            text = _git(root, "show", f"{base}:./{change.old_path or change.path}") if change.status in ("M", "R") else None
            if text and (names := adapter.names(change.path, text)):
                before[change.path] = names
    return {path: sorted(names - now) for path, names in before.items() if names - now}


def prioritize(tests, observations: dict) -> list[dict]:
    """An order for running ``tests`` from recorded history (``observations``: test -> observations, oldest first, each
    with ``outcome`` and ``duration_s``): tests that failed in their last recorded run, then tests that failed before,
    then the rest by median duration (fastest first, unknown last). Ordering never removes a test from the run."""
    import statistics

    rows = []
    for test in tests:
        seen = [o for o in observations.get(test, []) if o.outcome is not None]
        failing = [o for o in seen if o.outcome in ("FAILED", "ERROR")]
        durations = [o.duration_s for o in seen if o.duration_s is not None]
        median = statistics.median(durations) if durations else None
        if seen and seen[-1].outcome in ("FAILED", "ERROR"):
            rank, why = 0, "failed in its last recorded run"
        elif failing:
            rank, why = 1, f"failed {len(failing)} of {len(seen)} recorded runs"
        elif median is not None:
            rank, why = 2, f"median {median:.3f}s over {len(durations)} recorded runs"
        else:
            rank, why = 3, "no recorded history"
        rows.append((rank, median if median is not None else float("inf"), test, why))
    return [{"test": test, "reason": why} for rank, _, test, why in sorted(rows)]


def changed_files(root: str | Path, base: str) -> list[FileChange]:
    """Changes in the working tree (committed, staged, unstaged, untracked) relative to ``base``."""
    from .workspace import _git

    root = Path(root)
    if _git(root, "rev-parse", "--verify", "--quiet", f"{base}^{{commit}}") is None:
        raise ValueError(f"unknown base revision: {base}")
    diff = _git(root, "-c", "core.quotepath=false", "diff", "--name-status", "-M", "--relative", base, "--")
    untracked = _git(root, "-c", "core.quotepath=false", "ls-files", "--others", "--exclude-standard")
    if diff is None or untracked is None:
        raise ValueError("the changes could not be read from version control")
    changes = []
    for line in diff.splitlines():
        parts = line.split("\t")
        status = parts[0][:1]
        if status == "R":
            changes.append(FileChange(parts[2], "R", old_path=parts[1]))
        elif status == "C":
            changes.append(FileChange(parts[2], "A"))
        elif status in ("A", "M", "D"):
            changes.append(FileChange(parts[1], status))
        elif status:
            changes.append(FileChange(parts[-1], "M"))
    changes += [FileChange(path, "A") for path in untracked.splitlines() if path]
    return changes
