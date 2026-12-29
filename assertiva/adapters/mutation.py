"""Mutation-tool report adapters. Assertiva ingests existing tools; it is not a mutation engine.

Supported (see research/2026-10-05-mutation-report-formats.md):
- mutation-testing-elements JSON (Stryker family and other producers of that schema): per mutant;
- PIT ``mutations.xml``: per mutant;
- mutmut ``mutmut-cicd-stats.json``: aggregate counts only;
- Gremlins JSON (``gremlins unleash -o``): per mutant, with the first tests that detect it;
- cargo-mutants ``outcomes.json``: per mutant, with the tests its logs name when they are beside it;
- Infection JSON (``logs.json``): per mutant, no killing tests;
- Cosmic Ray ``cosmic-ray dump`` (JSON lines): per mutant, no killing tests. Its ``cr-xml`` stays unsupported: it
  cannot distinguish pending from killed (research/2026-10-19-competitive/mutation.md).

``run_mutation_tool`` runs one native tool on a copy of a state, chosen by capability (``mutation_tools``): Cosmic Ray
for Python tests under the declared runner, StrykerJS for Jest/Vitest projects, PIT for Maven builds that declare
it, Gremlins for Go modules with tests, Stryker.NET for C# test projects, cargo-mutants for Cargo packages, Infection for
PHPUnit and Pest. The run is tied to that state by the sources and tests it saw.
"""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

from assertiva.models import MutantRecord, MutantStatus as S, MutationRun

_MTE = {
    "Killed": S.KILLED, "Survived": S.SURVIVED, "NoCoverage": S.NO_COVERAGE, "Timeout": S.TIMEOUT,
    "CompileError": S.ERROR, "RuntimeError": S.ERROR, "Ignored": S.IGNORED,
}
_PIT = {
    "KILLED": S.KILLED, "SURVIVED": S.SURVIVED, "NO_COVERAGE": S.NO_COVERAGE, "TIMED_OUT": S.TIMEOUT,
    "MEMORY_ERROR": S.ERROR, "RUN_ERROR": S.ERROR, "NON_VIABLE": S.ERROR, "EQUIVALENT": S.EQUIVALENT,
}
_MUTMUT = {
    "killed": S.KILLED, "survived": S.SURVIVED, "no_tests": S.NO_COVERAGE, "timeout": S.TIMEOUT,
    "segfault": S.ERROR, "skipped": S.IGNORED, "suspicious": S.UNKNOWN, "check_was_interrupted_by_user": S.UNKNOWN,
}
_NO_REVISION = "the report does not record which revision/source it was produced from"
_BAIL = ("the report does not show that every detecting test was recorded (tools stop at the first failing test unless "
         "told otherwise): a mutant's named killers are a lower bound, not exclusive detection")


def _counted(run: MutationRun) -> MutationRun:
    run.counts = dict(Counter(m.status.value for m in run.mutants))
    return run


def _mutation_testing_elements(data: dict, run: MutationRun) -> MutationRun:
    framework = data.get("framework") or {}
    run.tool, run.tool_version = framework.get("name"), framework.get("version")
    config = data.get("config") if isinstance(data.get("config"), dict) else None  # StrykerJS writes its options here
    if config is not None and "disableBail" in config:
        run.killers_complete = config["disableBail"] is True
    if config is not None and "incremental" in config:
        run.incremental = config["incremental"] is True
    for path, result in (data.get("testFiles") or {}).items():  # test ids named in killedBy -> their file
        if isinstance((result or {}).get("source"), str):
            run.test_sources[path] = result["source"]
        for test in (result or {}).get("tests") or []:
            if isinstance(test, dict) and test.get("id") is not None:
                run.test_locations[str(test["id"])] = path
                if test.get("name"):
                    run.test_names[str(test["id"])] = str(test["name"])
    for path, result in data["files"].items():
        if isinstance(result.get("source"), str):
            run.sources[path] = result["source"]
        for item in result["mutants"]:
            native = str(item["status"])
            start = (item.get("location") or {}).get("start") or {}
            run.mutants.append(
                MutantRecord(
                    mutant_id=str(item["id"]), status=_MTE.get(native, S.UNKNOWN), native_status=native, path=path,
                    line=start.get("line"), operator=item.get("mutatorName"), replacement=item.get("replacement"),
                    description=item.get("description"), killed_by=tuple(item.get("killedBy") or ()),
                    duration_ms=item.get("duration"), status_reason=item.get("statusReason"),
                    stable_id=f"{path}:{start.get('line')}:{start.get('column')}:{item.get('mutatorName')}:{item.get('replacement')}",
                )
            )
    run.reused = sum(1 for m in run.mutants if (m.status_reason or "").startswith("Result based on previous run"))
    if run.reused:
        run.limitations.append(f"{run.reused} mutant result(s) were carried over from an earlier run, not executed in this one")
    if run.incremental:
        run.limitations.append("the tool ran incrementally: results of unchanged mutants may be carried over without a marker")
    if run.killers_complete is not True:
        run.limitations.append(_BAIL)
    return _counted(run)


def _pit(root: ET.Element, run: MutationRun) -> MutationRun:
    run.tool = "PIT"
    run.limitations.append(_NO_REVISION)
    for index, node in enumerate(root.iter("mutation")):
        native = node.get("status") or ""
        text = lambda tag: (node.findtext(tag) or "").strip() or None  # noqa: E731
        cls, source_file = text("mutatedClass"), text("sourceFile")
        package = cls.rsplit(".", 1)[0].replace(".", "/") + "/" if cls and "." in cls else ""
        killers = text("killingTest") or text("killingTests")
        for killer in (killers or "").split("|"):  # "pkg.ClassTest.method(...)" or "pkg.ClassTest.[engine:...]": its class path
            owner = killer.split("(", 1)[0].split(".[", 1)[0]
            parts = owner.split(".")
            if killer and len(parts) > 1:
                run.test_locations[killer] = "/".join(parts[:-1] if parts[-1][:1].islower() else parts)
            method = re.search(r"\[(?:method|test-template):([^(\]]+)", killer)  # a JUnit Platform unique id
            if method and len(parts) > 1:
                run.test_names[killer] = f"{parts[-1]}.{method.group(1)}"
        line = text("lineNumber")
        indexes = ",".join((i.text or "").strip() for i in node.iter("index"))
        run.mutants.append(
            MutantRecord(
                mutant_id=f"{cls}:{text('mutatedMethod')}:{line}:{text('mutator')}:{index}", status=_PIT.get(native, S.UNKNOWN),
                native_status=native, path=f"{package}{source_file}" if source_file else None,
                line=int(line) if line and line.isdigit() else None, operator=text("mutator"),
                description=text("description"), killed_by=tuple(t for t in (killers or "").split("|") if t),
                # the same bytecode instruction mutated the same way, whatever position PIT lists it in
                stable_id=f"{cls}:{text('mutatedMethod')}{text('methodDescription') or ''}:{line}:{text('mutator')}:{indexes}",
            )
        )
    if root.get("partial") == "true":
        run.limitations.append("PIT reported a partial run")
        run.finished = False
    # `killingTests` is written only with the full mutation matrix; `killingTest` names the first detector only
    if any(node.find("killingTests") is not None for node in root.iter("mutation")):
        run.killers_complete = True
    elif any(node.find("killingTest") is not None for node in root.iter("mutation")):
        run.killers_complete = False
    if run.killers_complete is not True:
        run.limitations.append(_BAIL)
    return _counted(run)


# Cosmic Ray marks work it will not run as a SKIPPED result whose output names who skipped it: its own filters
# ("Filtered line-filter", "Filtered git", "Filtered operator"; the pragma filter writes no output) and Assertiva's
# planning ("assertiva:excluded:<rule>", "assertiva:unsampled", "assertiva:not_run:<why>"). Each keeps its population.
_NATIVE_FILTERS = {"Filtered line-filter": "scope", "Filtered git": "scope", "Filtered operator": "scope"}


def _skipped(output) -> tuple[S, str]:
    from assertiva.mutation_accounting import EXCLUDED_PREFIX, NOT_RUN_PREFIX, UNSAMPLED

    text = str(output or "")
    if text.startswith("assertiva:excluded:"):
        return S.IGNORED, f"{EXCLUDED_PREFIX}scope:{text[len('assertiva:excluded:'):]}"
    if text == "assertiva:unsampled":
        return S.UNKNOWN, UNSAMPLED
    if text.startswith("assertiva:not_run:"):
        return S.UNKNOWN, f"{NOT_RUN_PREFIX} {text[len('assertiva:not_run:'):]}"
    if text in _NATIVE_FILTERS:
        return S.IGNORED, f"{EXCLUDED_PREFIX}{_NATIVE_FILTERS[text]}:Cosmic Ray {text[len('Filtered '):]} filter"
    return S.IGNORED, f"{EXCLUDED_PREFIX}tool:skipped by Cosmic Ray" + (f" ({text[:80]})" if text else " (pragma: no mutate or another filter)")


_CR_FRAME = re.compile(r'File "[^"]*cosmic_ray[\\/][^"]*"')


def _tool_failure(result: dict) -> str | None:
    """The exception line when an incompetent/exception result is a traceback raised inside Cosmic Ray itself."""
    output = str(result.get("output") or "")
    if (result.get("test_outcome") == "incompetent" or result.get("worker_outcome") == "exception") and _CR_FRAME.search(output):
        lines = [line.strip() for line in output.strip().splitlines() if line.strip()]
        return (lines[-1] if lines else "traceback")[:160]
    return None


def cosmic_ray_dump(text: str) -> list[MutantRecord]:
    """Mutants from ``cosmic-ray dump`` (one ``[work_item, result]`` JSON array per line; ``result`` is null while
    pending). The identity is the file, operator and occurrence, so the same mutant has the same id in two runs."""
    out = []
    for line in text.splitlines():
        if not line.strip():
            continue
        item, result = json.loads(line)
        for mutation in item.get("mutations") or []:
            path, operator, occurrence = str(mutation.get("module_path", "")).replace("\\", "/"), mutation.get("operator_name"), mutation.get("occurrence")
            reason = None
            if result is None:
                status, native = S.UNKNOWN, "pending"
            elif result.get("worker_outcome") == "skipped":
                native, status, reason = "skipped", *_skipped(result.get("output"))
            elif _tool_failure(result):
                # the tool raised while applying the mutant or running the tests (Cosmic Ray 8.7.0 on Windows crashes
                # decoding non-UTF-8 test output, even for a mutant the tests killed): not an invalid mutant, not a
                # detection; the mutant was not evaluated
                native, status = str(result.get("test_outcome") or result.get("worker_outcome")), S.UNKNOWN
                reason = f"not run: the tool failed while evaluating this mutant ({_tool_failure(result)})"
            elif result.get("worker_outcome") != "normal":
                native = str(result.get("worker_outcome"))
                status = {"no-test": S.NO_COVERAGE}.get(native, S.ERROR)
            else:
                native = str(result.get("test_outcome"))
                status = {"killed": S.TIMEOUT if result.get("output") == "timeout" else S.KILLED,
                          "survived": S.SURVIVED, "incompetent": S.ERROR}.get(native, S.UNKNOWN)
            start = mutation.get("start_pos") or [None]
            identity = f"{path}:{operator}:{occurrence}"
            out.append(MutantRecord(mutant_id=identity, status=status, native_status=native, path=path, stable_id=identity,
                                    line=start[0], operator=operator, description=mutation.get("definition_name"),
                                    status_reason=reason))
    return out


def _cosmic_ray(text: str, run: MutationRun) -> MutationRun:
    run.tool = "Cosmic Ray"
    run.mutants = cosmic_ray_dump(text)
    run.limitations += ["Cosmic Ray runs the whole test command for each mutant and records no killing test: per-test contribution is unknown",
                        _NO_REVISION]
    return _counted(run)


def _mutmut_stats(data: dict, run: MutationRun) -> MutationRun:
    run.tool, run.per_mutant = "mutmut", False
    run.limitations += ["aggregate counts only: no per-mutant identity, location or killing test", _NO_REVISION]
    counts: Counter = Counter()
    for key, status in _MUTMUT.items():
        counts[status.value] += int(data.get(key) or 0)
    unaccounted = int(data.get("total") or 0) - sum(counts.values())
    if unaccounted > 0:
        counts[S.UNKNOWN.value] += unaccounted
    run.counts = {k: v for k, v in counts.items() if v}
    return run


MANUAL_FORMAT = "assertiva-manual-mutation/1"
_MANUAL_LIMITS = [
    "operator-run manual mutants: a person chose, wrote and ran them; they are not generated by a tool or run by Assertiva",
    "the selected mutants are not a mutation score of the project, and the report cannot be tied to this state",
]


def _manual(data: dict, run: MutationRun) -> MutationRun:
    """A manifest of hand-written mutants (TCC-A14/A23): each names its file, operator, the sha256 of its patch, the
    tests run, the runner's exit code and the status the operator recorded. The status kept is the one the exit code
    supports: nonzero is KILLED, zero is SURVIVED; a recorded status the exit code contradicts, a missing exit code or
    a malformed patch hash is UNKNOWN with its reason."""
    import re

    run.tool, run.provenance, run.per_mutant = "manual", "OPERATOR_MANUAL", True
    run.tool_version = str(data.get("operator") or "unnamed operator")
    run.limitations += [*_MANUAL_LIMITS, _NO_REVISION]
    if data.get("revision"):
        run.config = {"declared_revision": str(data["revision"]), "runner": data.get("runner")}
    for index, item in enumerate(data.get("mutants") or [], start=1):
        declared, exit_code, digest = str(item.get("status", "")).upper(), item.get("exit_code"), str(item.get("patch_sha256", ""))
        reason = None
        if not re.fullmatch(r"[0-9a-f]{64}", digest):
            status, reason = S.UNKNOWN, "no sha256 of the mutant's patch: which change ran is not identified"
        elif not isinstance(exit_code, int) or isinstance(exit_code, bool):
            status, reason = S.UNKNOWN, "no runner exit code: the outcome is not evidenced"
        else:
            status = S.KILLED if exit_code != 0 else S.SURVIVED
            if declared and declared != status.value:
                status, reason = S.UNKNOWN, f"recorded {declared} but the runner exited {exit_code}"
        run.mutants.append(MutantRecord(
            mutant_id=str(item.get("id") or index), status=status, native_status=declared or "?", path=item.get("file"),
            line=item.get("line"), operator=item.get("operator"), description=item.get("description"),
            killed_by=tuple(item.get("tests") or ()) if status is S.KILLED else (), status_reason=reason,
            stable_id=f"manual:{digest}" if reason is None else None))
    run.counts = dict(Counter(m.status.value for m in run.mutants))
    run.killers_complete = False  # the tests named are those the operator ran, not every test that detects the mutant
    return run


def load_mutation_report(path: str | Path) -> MutationRun:
    from . import cargo_mutants, gremlins, infection

    path = Path(path)
    run = MutationRun(source=str(path))
    try:
        text = path.read_text(encoding="utf-8")
        if text.lstrip().startswith("<"):
            root = ET.fromstring(text)
            if root.tag != "mutations":
                raise ValueError(f"unsupported XML report root <{root.tag}>")
            return _pit(root, run)
        first = text.lstrip().split("\n", 1)[0]
        if first.startswith("[") and '"job_id"' in first:  # `cosmic-ray dump`: one JSON array per line
            return _cosmic_ray(text, run)
        data = json.loads(text)
        if isinstance(data, dict) and data.get("format") == MANUAL_FORMAT:
            return _manual(data, run)
        if isinstance(data, dict) and "schemaVersion" in data and isinstance(data.get("files"), dict):
            return _mutation_testing_elements(data, run)
        if gremlins.is_report(data):
            return gremlins.read_report(data, run)
        if cargo_mutants.is_report(data):
            return cargo_mutants.read_report(data, run, path.parent)
        if infection.is_report(data):
            return infection.read_report(data, run)
        if isinstance(data, dict) and {"killed", "survived", "total"} <= set(data):
            return _mutmut_stats(data, run)
        raise ValueError("unsupported mutation report format")
    except (OSError, ValueError, KeyError, TypeError, AttributeError, ET.ParseError) as exc:
        return MutationRun(source=str(path), error=f"{type(exc).__name__}: {exc}"[:300])


# Integrated tools, in the order they are listed. Each module gives ``KEY`` and ``TOOL``, ``describe(root, python,
# origin)`` (does it apply, can it run here, with which runner, why) and ``execute(state_root, python, targets, origin,
# option)``; adding a tool is adding its module here, nothing in the engine changes.
MUTATION_ADAPTERS = ("cosmic_ray", "stryker", "pit", "gremlins", "stryker_net", "cargo_mutants", "infection")


def _adapters():
    from importlib import import_module

    return [import_module(f"assertiva.adapters.{name}") for name in MUTATION_ADAPTERS]


def mutation_tools(root: str | Path, python: str, origin: str | Path | None = None) -> list[dict]:
    """Each integrated mutation tool and whether it applies to this project (language, test runner, build) and, when it
    does, whether it can run here and why not. Chosen by capability, never by project name; ``origin`` is the project
    whose installed dependencies a copy of ``root`` would use."""
    root, origin = Path(root), Path(origin or root)
    return [{"tool": adapter.KEY, "name": adapter.TOOL, **adapter.describe(root, python, origin)} for adapter in _adapters()]


def run_mutation_tool(state_root: str | Path, python: str, targets: list[str], tool: str | None = None,
                      origin: str | Path | None = None, tests: list[str] | None = None, policy=None) -> MutationRun:
    """Run one native mutation tool on a copy of ``state_root``: the one the user names, otherwise the only one that
    applies. Several applicable tools need the user's choice; a tool that does not apply or cannot run gives an
    explained error, never a result. Tools are never all run, and a missing tool is never a pass."""
    adapters = {adapter.KEY: adapter for adapter in _adapters()}
    options = mutation_tools(state_root, python, origin)
    if tool is not None and tool not in adapters:
        return MutationRun(source="mutation tool", error=f"unknown mutation tool {tool!r}; integrated: {', '.join(adapters)}", stage="tool_selection")
    named = [o for o in options if tool is None or o["tool"] == tool]
    applicable = [o for o in named if o["applies"]]
    if not applicable:
        why = "; ".join(f"{o['name']}: {o['why']}" for o in named)
        return MutationRun(source="mutation tool", error=f"no integrated mutation tool applies to this project ({why}); "
                                                        "import a report with --mutation-report", stage="tool_selection")
    if len(applicable) > 1:
        return MutationRun(source="mutation tool", error="several mutation tools apply ("
                           + "; ".join(f"{o['tool']}: {o['why']}" for o in applicable) + "); choose one with --mutation-tool", stage="tool_selection")
    chosen = applicable[0]
    if chosen["blocked"]:
        return MutationRun(source="mutation tool", tool=chosen["name"], error=chosen["blocked"], stage="environment")
    if tests:
        adapter = adapters[chosen["tool"]]
        if not getattr(adapter, "SELECTS_TESTS", False):
            return MutationRun(source="mutation tool", tool=chosen["name"],
                               error=f"{chosen['name']} cannot be limited to selected tests here; run without --mutate-tests", stage="selection")
        bad = {t: why for t in tests if (why := unsafe_test_path(Path(state_root), t))}
        if bad:
            return MutationRun(source="mutation tool", tool=chosen["name"], error="selected tests must be files or folders "
                               "inside the project, reached without links: " + "; ".join(f"{t}: {w}" for t, w in bad.items()), stage="selection")
        chosen = {**chosen, "tests": list(tests)}
    if policy is not None and not policy.is_default():
        if not getattr(adapters[chosen["tool"]], "SUPPORTS_POLICY", False):
            return MutationRun(source="mutation tool", tool=chosen["name"], stage="policy",
                               error=f"{chosen['name']} does not support the mutation execution options (scope, sample, budgets, "
                                     "session, plan only) in this version; run it without them or import its report")
        chosen = {**chosen, "policy": policy}
    try:
        run = adapters[chosen["tool"]].execute(Path(state_root), python, list(targets), Path(origin or state_root), chosen)
    except OSError as exc:  # the copy could not be made or read (a path too long, a file in use): nothing was concluded
        return MutationRun(source="mutation tool", tool=chosen["name"], orchestrated=True, targets=tuple(targets),
                           error=f"the run could not use a copy of this state ({type(exc).__name__}: {exc})"[:300], stage="copy")
    if run.error and run.stage is None:  # an engine-run tool that stopped: never presented as an unreadable report
        run.stage = "execution"
    run.config = {**run.config, "selected": chosen["tool"],
                  "selected_because": chosen["why"] + (" (named by the user)" if tool else "")}
    return run


def unsafe_test_path(root: Path, test: str) -> str | None:
    """Why ``test`` cannot be a selected test path under ``root``: absolute, escaping, a link, or missing."""
    from assertiva.workspace import is_link

    rel = Path(test)
    if rel.is_absolute() or ".." in rel.parts or not rel.parts:
        return "not a path relative to the project"
    current = Path(root)
    for part in rel.parts:
        current = current / part
        if is_link(current):
            return f"{current.relative_to(root).as_posix()} is a link"
    return None if current.exists() else "not in the project"


def unsafe_target(root: Path, target: str, suffixes: tuple[str, ...]) -> str | None:
    """Why a mutation tool must not rewrite ``target`` under ``root``, or None. Tools rewrite files in place, so every
    component from the root to the file must be a real directory or file (no symlink or junction: a link in a copy can
    point back outside it, and a write through it changes the outside), and the resolved file must lie under the
    resolved root. Adapters check it on the project and again on the copy the tool runs in."""
    from assertiva.workspace import is_link

    rel = Path(target)
    if rel.is_absolute() or ".." in rel.parts or not rel.parts or rel.suffix not in suffixes:
        return f"not a {'/'.join(suffixes)} file path relative to the project"
    current = Path(root)
    for part in rel.parts:
        current = current / part
        if is_link(current):
            return f"{current.relative_to(root).as_posix()} is a link: a write through it can reach outside the copy"
    if not current.is_file():
        return "not a file in the project"
    try:
        current.resolve().relative_to(Path(root).resolve())
    except ValueError:
        return "resolves outside the project"
    return None
