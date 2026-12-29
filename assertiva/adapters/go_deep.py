"""What `go test` can look for beyond the tests as written: data races (`-race`) and inputs nobody thought of (`-fuzz`).

Both run in the disposable copy with the project's own Go, and only when asked: a race build is slower, and fuzzing takes the
time it is given for each target. A race that is not found, or a target that survived its time, is no proof: the detector sees only
what the tests ran, and fuzzing only the inputs it tried.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from assertiva.candidate import StageStatus
from assertiva.models import Outcome, RunEvidence

from .go_project import IGNORED, Module, is_test_name, modules
from .go_test import FORMAT_LIMITS, FUZZ_SEEDS_ONLY, NOTHING_RAN, GoTestAdapter, _Sources

DEFAULT_FUZZ = "10s"
_DURATION = re.compile(r"(?:\d+(?:\.\d+)?(?:ms|s|m|h))+|\d+x")
_PROGRESS = re.compile(r"fuzz: elapsed: (?P<elapsed>\S+), execs: (?P<execs>\d+) \([^)]*\), new interesting: (?P<new>\d+)")
_SECONDS = {"ms": 0.001, "s": 1, "m": 60, "h": 3600}


def fuzz_seconds(written: str) -> float | None:
    """The time of one target in seconds; None for a number of runs (`1000x`). A ValueError says what is accepted."""
    if not _DURATION.fullmatch(written) or not re.search(r"[1-9]", written):
        raise ValueError(f"--fuzz takes the time of each target (10s, 1m30s) or its number of runs (1000x), not {written!r}")
    return None if written.endswith("x") else sum(float(n) * _SECONDS[u] for n, u in re.findall(r"([\d.]+)(ms|s|m|h)", written))


@dataclass
class Deep:
    """One of the two: what ran and what it found, as the report keeps it."""

    kind: str
    status: StageStatus
    detail: str
    commands: list[list[str]] = field(default_factory=list)
    found: list[dict] = field(default_factory=list)
    targets: list[dict] = field(default_factory=list)
    tests: dict[str, int] = field(default_factory=dict)
    limitations: list[str] = field(default_factory=list)

    def record(self) -> dict:
        return {"kind": self.kind, "tool": "go test", "status": self.status.value, "detail": self.detail, "commands": self.commands, "found": self.found,
                "targets": self.targets, "tests": self.tests, "limitations": self.limitations}


def _commands(run: RunEvidence) -> list[list[str]]:
    return [c["command"] for c in run.metadata.get("commands", [])]


def _said(run: RunEvidence) -> list[str]:
    return [li for li in run.limitations if li not in (*FORMAT_LIMITS, FUZZ_SEEDS_ONLY, NOTHING_RAN)]


def run_race(copy: Path, timeout_s: float, selected: list[str] | None = None, failing: set[str] = frozenset()) -> Deep:
    """The tests once more, built with the race detector. ``failing`` are the tests that fail without it."""
    run = GoTestAdapter(timeout_s=timeout_s).run(copy, args=selected, race=True)
    ran = [i for i in run.invocations if i.outcome not in (Outcome.SKIPPED, Outcome.NOT_RUN)]
    tests = {"ran": len(ran), "failed": sum(i.outcome in (Outcome.FAILED, Outcome.ERROR) for i in ran)}
    races = run.metadata.get("races", [])
    said = [*_said(run), *(f"with the race detector: {e}" for e in run.collection_errors[:5])]
    racing = {t for race in races for t in race["tests"]}
    only_here = sorted(i.invocation_id for i in ran if i.outcome in (Outcome.FAILED, Outcome.ERROR) and i.invocation_id not in failing
                       and not any(i.invocation_id == t or t.startswith(i.invocation_id + "/") for t in racing))
    if only_here:
        said.append(f"{len(only_here)} test(s) fail only with the race detector, and no race was reported in them (it is slower: a time limit can end first): {', '.join(only_here[:5])}")
    if races:
        status, detail = StageStatus.FAIL, f"{len(races)} data race(s) in {len(ran)} test results"
    elif run.status is StageStatus.BLOCKED or not ran:
        status, detail = StageStatus.BLOCKED if run.status is StageStatus.BLOCKED else StageStatus.UNKNOWN, said[-1] if said else "no test was executed"
    elif run.collection_errors or only_here or run.status is StageStatus.UNKNOWN:
        status, detail = StageStatus.UNKNOWN, f"no data race was reported in {len(ran)} test results, and not everything ran to its end"
    else:
        status, detail = StageStatus.PASS, f"no data race was reported in {len(ran)} test results"
    return Deep("race", status, detail, _commands(run), races, [], tests, said)


def fuzz_targets(root: Path) -> list[tuple[Module, str, str, str]]:
    """(module, its folder in the project, file, name) of each fuzz target."""
    out = []
    for module in modules(root):
        sources, folders = _Sources(root, module), [root / module.folder]
        while folders:
            folder = folders.pop(0)
            folders += sorted(e for e in folder.iterdir() if e.is_dir() and e.name not in IGNORED and not e.name.startswith((".", "_")) and not e.is_symlink()
                              and not (e / "go.mod").is_file())
            rel = folder.relative_to(root).as_posix()
            rel = "" if rel == "." else rel
            out += [(module, rel, file, name) for file, names in sources.declared(rel).items() for name in names if is_test_name(name, "Fuzz")]
    return out


def run_fuzz(copy: Path, timeout_s: float, each: str = DEFAULT_FUZZ, selected: list[str] | None = None) -> Deep:
    """Each fuzz target by itself for ``each`` (Go fuzzes one at a time), with the inputs that broke it."""
    chosen = {s.partition("::")[0] for s in selected} if selected is not None else None
    targets = [t for t in fuzz_targets(Path(copy)) if chosen is None or t[2] in chosen]
    if not targets:
        return Deep("fuzz", StageStatus.NOT_RUN, "the project has no fuzz target" if chosen is None else "no fuzz target is in the selected tests")
    commands = [(module, ["-run=^$", f"-fuzz=^{name}$", f"-fuzztime={each}", "./" + folder[len(module.folder):].strip("/")], False) for module, folder, _, name in targets]
    out = Deep("fuzz", StageStatus.PASS, "")
    left = timeout_s
    for (module, folder, file, name), command in zip(targets, commands):
        row = {"target": f"{file}::{name}", "status": "NOT_RUN", "time": each}
        out.targets.append(row)
        if left < max(fuzz_seconds(each) or 1, 1) + 1:
            row["detail"] = f"the time limit of {timeout_s:.0f}s was used by the targets before it"
            continue
        run = GoTestAdapter(timeout_s=left).run(copy, commands=[command])
        left -= run.wall_clock_s or 0
        out.commands += _commands(run)
        progress = run.metadata.get("fuzzing") or {}
        row.update(progress)
        done = next((i for i in run.invocations if i.parameters_id is None), None)
        if run.status is StageStatus.BLOCKED:
            row.update(status="BLOCKED", detail=(_said(run) or ["no reason given"])[-1])
        elif done is None or run.collection_errors or done.outcome is Outcome.ERROR:
            row.update(status="UNKNOWN", detail=" | ".join(run.collection_errors)[:400] or (done.message if done else None) or "the target left no result")
        elif done.outcome is Outcome.FAILED and "fuzz_inputs" not in run.metadata and re.search(r"context deadline exceeded\s*\Z", done.message or ""):
            row.update(status="UNKNOWN", detail="Go ended the target at its time limit without a result (context deadline exceeded)")
        elif done.outcome is Outcome.FAILED:
            row["status"] = "FAIL"
            inputs = run.metadata.get("fuzz_inputs", {})
            out.found.append({"target": row["target"], "message": done.message, "inputs": inputs,
                              "rerun": f"go test -run={name}/{next(iter(inputs)).rsplit('/', 1)[-1]} ./{folder}".rstrip("/") if inputs else None})
        elif done.outcome is Outcome.SKIPPED:
            row.update(status="UNKNOWN", detail="the target skipped itself")
        elif not progress.get("execs"):
            row.update(status="UNKNOWN", detail=f"its time ({each}) ended before Go tried a new input: only the inputs already known ran")
        else:
            row["status"] = "PASS"
    by = {s: [t for t in out.targets if t["status"] == s] for s in ("PASS", "FAIL", "BLOCKED", "UNKNOWN", "NOT_RUN")}
    ran = by["PASS"] + by["FAIL"]
    out.limitations = [f"{t['target']}: {t['detail']}" for t in out.targets if t.get("detail")]
    if by["FAIL"]:
        out.status, out.detail = StageStatus.FAIL, f"{len(by['FAIL'])} of {len(targets)} fuzz target(s) broke, {each} each"
    elif not ran:
        out.status = StageStatus.BLOCKED if by["BLOCKED"] else StageStatus.UNKNOWN
        out.detail = out.limitations[0].partition(": ")[2] if out.limitations else "no fuzz target ran"
    else:
        out.status = StageStatus.PASS if len(ran) == len(targets) else StageStatus.UNKNOWN
        out.detail = f"no input broke {len(ran)} of {len(targets)} fuzz target(s), {each} each ({sum(t.get('execs', 0) for t in ran)} inputs tried)"
    return out


def progress(text: str) -> dict:
    """The last count a fuzz run printed."""
    last = None
    for last in _PROGRESS.finditer(text):
        pass
    return {"execs": int(last["execs"]), "new_interesting": int(last["new"])} if last else {}
