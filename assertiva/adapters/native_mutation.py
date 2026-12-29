"""What the runs of Stryker.NET, cargo-mutants and Infection share: the targets that may be mutated, the disposable copy, and
the report brought back to the names of the project.
"""

from __future__ import annotations

import tempfile
from collections import Counter
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path

from assertiva.models import MutationRun
from assertiva.process import execution_refusal

BROKEN = "every mutant ended in an error of the tool or of the build: nothing was tested"
RED = "the tests do not pass on this state before mutation; no mutant was run"


def started(tool: str, state_root: Path, targets: list[str], suffix: str, is_test) -> MutationRun:
    """The run, with its error when a target may not be mutated."""
    from .mutation import unsafe_target

    result = MutationRun(source=f"{tool} run by Assertiva on {', '.join(targets)}", tool=tool, orchestrated=True, targets=tuple(targets),
                         limitations=[f"mutants were executed by Assertiva on a disposable copy of this state with {tool} and the project's own configuration"])
    result.error = execution_refusal()
    bad = {t: why for t in targets if (why := "a test file" if is_test(t) else unsafe_target(state_root, t, (suffix,)))}
    if not result.error and (bad or not targets):
        result.error = (f"mutation targets must be {suffix} files that are not tests, reached without links: "
                        + ("; ".join(f"{t}: {w}" for t, w in bad.items()) or "none given"))
    return result


@contextmanager
def copied(state_root: Path):
    """A folder for the tool's own files and a copy of the state, both removed at the end."""
    from assertiva.workspace import remove_tree, snapshot

    with tempfile.TemporaryDirectory(prefix="assertiva-mutation-") as tmp:
        copy = snapshot(state_root, Path(tmp) / "state")
        try:
            yield Path(tmp), copy
        finally:
            remove_tree(copy)


def owner(root: Path, target: str, matches) -> str | None:
    """The nearest folder above a file (relative, "" for the root) that ``matches`` accepts."""
    for folder in Path(target).parents:
        if matches(root / folder):
            return "" if folder == Path(".") else folder.as_posix()
    return None


def inside(path: str | None, *places: Path) -> str:
    """A path of the report, relative to the copy."""
    text = (path or "").replace("\\", "/")
    for place in places:
        for start in (place.as_posix(), place.resolve().as_posix()):
            if text.lower().startswith(start.lower() + "/"):
                return text[len(start) + 1:]
    return text


def add(result: MutationRun, parsed: MutationRun, copy: Path, folder: str = "") -> None:
    """The mutants of the targets, and where the tests they name are; ``folder`` is where the relative paths of the report start."""
    def name(path: str | None) -> str:
        rel = inside(path, copy)
        return f"{folder}/{rel}" if folder and rel == (path or "").replace("\\", "/") else rel

    result.tool_version = parsed.tool_version or result.tool_version
    result.mutants += [replace(m, path=name(m.path), stable_id=m.stable_id.replace(m.path, name(m.path)) if m.stable_id and m.path else m.stable_id)
                       for m in parsed.mutants if name(m.path) in result.targets]
    result.test_locations.update({test: name(path) for test, path in parsed.test_locations.items()})
    result.test_names.update(parsed.test_names)


def close(result: MutationRun, state_root: Path, facts) -> MutationRun:
    """What ties the run to the state: the mutated files and every file with tests, also of the tests that noticed nothing."""
    result.counts = dict(Counter(m.status.value for m in result.mutants))
    result.sources = {t: (state_root / t).read_text(encoding="utf-8", errors="replace") for t in result.targets}
    result.test_sources = {t: (state_root / t).read_text(encoding="utf-8", errors="replace") 
                           for t in sorted({f.path for f in facts(state_root)} | set(result.test_locations.values())) if t and (state_root / t).is_file()}
    if result.counts.get("ERROR") and not set(result.counts) - {"ERROR", "IGNORED", "UNKNOWN"}:
        result.error = BROKEN
    result.finished = result.error is None
    return result
