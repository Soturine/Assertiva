"""Gremlins (Go mutation testing) run by Assertiva on a disposable copy, and its JSON report.

Assertiva does not install Gremlins (`ASSERTIVA_GREMLINS` or PATH names it) and runs it with the project's own
`.gremlins.yaml`, offline. Gremlins runs the tests first and stops when they fail: without a green baseline there are no
mutants. Its report names the first tests that failed for each mutant, so the killers of a mutant are a lower bound.
"""

from __future__ import annotations

import os
import re
import shutil
import tempfile
from collections import Counter, defaultdict
from dataclasses import replace
from pathlib import Path, PurePosixPath

from assertiva.models import MutantRecord, MutantStatus as S, MutationRun
from assertiva.process import execution_refusal, run_command

from .go_project import Module, folder_of, modules, owner

TOOL = "Gremlins"
KEY = "gremlins"
_BUILD_OR_TESTS = "the time limit covers building the tests too: it is not known whether the tests noticed"
_STATUS = {
    "KILLED": S.KILLED, "LIVED": S.SURVIVED, "NOT COVERED": S.NO_COVERAGE, "RUN TIMED OUT": S.TIMEOUT, "TIMED OUT": S.UNKNOWN,
    "NOT VIABLE": S.ERROR, "ERRORED": S.UNKNOWN, "FLAKY": S.UNKNOWN, "SKIPPED": S.IGNORED, "RUNNABLE": S.UNKNOWN,
}
_LIMITS = ["mutants were executed by Assertiva on a disposable copy of this state with Gremlins, offline and with the project's own configuration"]
BAIL = "Gremlins stops at the first test that fails in each package: a mutant's named killers are a lower bound, not exclusive detection"


def executable() -> str | None:
    configured = os.environ.get("ASSERTIVA_GREMLINS")
    if configured:
        return configured if Path(configured).is_file() else None
    return shutil.which("gremlins")


def describe(root: Path, python: str, origin: Path) -> dict:
    """Applies to a project whose Go modules have tests."""
    from .go_test import GoTestAdapter, go_executable
    from assertiva.verification import SupportLevel

    if GoTestAdapter().supports(root) is not SupportLevel.SUPPORTED:
        return {"applies": False, "runner": None, "blocked": None, "why": "the project has no Go module with tests"}
    blocked = None if executable() else "Gremlins was not found (PATH or ASSERTIVA_GREMLINS)"
    blocked = blocked or (None if go_executable() else "Go was not found (PATH or ASSERTIVA_GO)")
    return {"applies": True, "runner": "go-test", "blocked": blocked, "why": "the project's Go modules have tests"}


def is_report(data) -> bool:
    return isinstance(data, dict) and "go_module" in data and "schema_version" in data


def read_report(data: dict, run: MutationRun) -> MutationRun:
    """Gremlins' JSON (`-o`), with paths relative to its module."""
    run.tool, run.tool_version, run.killers_complete = TOOL, data.get("gremlins_version") or data.get("version"), False
    module = str(data["go_module"])
    for file in data.get("files") or []:
        name = str(file["file_name"]).replace("\\", "/")
        for mutant in file.get("mutations") or []:
            # with one package on the command line the name is relative to it, so the package says where the file is
            inside = str(mutant.get("package") or "")[len(module):].strip("/")
            path = "/".join(filter(None, (inside or name.rpartition("/")[0], name.rpartition("/")[2])))
            native = str(mutant["status"])
            reason = ": ".join(filter(None, (mutant.get("reason"), mutant.get("reason_detail")))) or None
            if native == "TIMED OUT":
                reason = _BUILD_OR_TESTS
            elif native not in _STATUS:
                reason = f"a status this version does not know: {native}"
            replacement = mutant.get("mutated")
            run.mutants.append(MutantRecord(
                mutant_id=str(mutant.get("id") or f"{path}:{mutant['line']}:{mutant.get('column')}:{mutant['type']}"), status=_STATUS.get(native, S.UNKNOWN),
                native_status=native, path=path, line=mutant["line"], operator=mutant["type"],
                replacement=re.sub(r"\s+", " ", str(replacement)).strip() if replacement else None,
                killed_by=tuple(mutant.get("killed_by") or ()), status_reason=reason,
                stable_id=f"{module}/{mutant['id']}" if mutant.get("id") else None))
    run.counts = dict(Counter(m.status.value for m in run.mutants))
    run.limitations.append(BAIL)
    return run


def _killers(run: MutationRun, root: Path, found: list[Module]) -> None:
    """`example.com/shop/cart.TestTotal` -> the test file that declares it."""
    from .go_test import _Sources

    for killer in {k for m in run.mutants for k in m.killed_by}:
        package, _, test = killer.rpartition(".")
        folder = folder_of(found, package)
        if folder is None:
            continue
        for file, names in _Sources(root, owner(found, folder + "/") or found[0]).declared(folder).items():
            if test in names:
                run.test_locations[killer], run.test_names[killer] = file, test


def _why_nothing(output: str) -> str:
    if "failed to gather coverage" in output:
        return "the tests do not pass on this state before mutation; no mutant was run"
    return "Gremlins wrote no report: " + " | ".join(line.strip() for line in output.strip().splitlines()[-3:])[:400]


def execute(state_root: Path, python: str, targets: list[str], origin: Path, option: dict, timeout_s: float = 3600.0) -> MutationRun:
    """Mutate the target files, module by module. The other files of their packages are left out by name."""
    from assertiva.workspace import remove_tree, snapshot

    from .go_test import go_environment, go_executable
    from .mutation import load_mutation_report, unsafe_target

    state_root = Path(state_root)
    result = MutationRun(source=f"{TOOL} run by Assertiva on {', '.join(targets)}", tool=TOOL, orchestrated=True, targets=tuple(targets),
                         limitations=list(_LIMITS), killers_complete=False)
    result.error = execution_refusal()
    bad = {t: why for t in targets if (why := "a test file" if t.endswith("_test.go") else unsafe_target(state_root, t, (".go",)))}
    if not result.error and (bad or not targets):
        result.error = "mutation targets must be Go files that are not tests, reached without links: " + ("; ".join(f"{t}: {w}" for t, w in bad.items()) or "none given")
    if result.error:
        return result
    found = modules(state_root)
    by_module: dict[Module, list[str]] = defaultdict(list)
    for target in targets:
        if (module := owner(found, target)) is None:
            result.error = f"{target} is in no Go module of the project"
            return result
        by_module[module].append(target)
    tool, go = executable(), go_executable()
    env = go_environment()
    env["PATH"] = os.pathsep.join([str(Path(go).parent), env.get("PATH", "")])
    with tempfile.TemporaryDirectory(prefix="assertiva-mutation-") as tmp:
        tmp = Path(tmp)
        copy = snapshot(state_root, tmp / "state")
        try:
            version = re.search(r"\d+\.\d+\.\d+", run_command([tool, "--version"], copy, env=env, timeout_s=60).stdout or "")
            result.tool_version = version.group() if version else None
            result.finished = True
            for index, (module, chosen) in enumerate(by_module.items()):
                folder = copy / module.folder
                inside = [t[len(module.folder):].strip("/") for t in chosen]
                packages = sorted({str(PurePosixPath(t).parent) for t in inside})
                others = sorted(rel for p in packages for f in (folder / p).glob("*.go")
                                if not f.name.endswith("_test.go") and (rel := f.relative_to(folder).as_posix()) not in inside)
                report = tmp / f"gremlins-{index}.json"
                command = [tool, "unleash", *("./" + p if p != "." else "." for p in packages), "--output", str(report), "--test-map-dir", str(tmp / "map"),
                           "--retry-timed-out", "--workers", str(max((os.cpu_count() or 2) // 2, 1)), *(a for o in others for a in ("--exclude-files", f"^{re.escape(o)}$"))]
                executed = run_command(command, folder, env=env, timeout_s=timeout_s, output_limit=1 << 22)
                result.config[f"module {module.path}"] = {"packages": packages, "excluded": others, "exit_code": executed.returncode}
                if executed.error or executed.timed_out or not report.is_file():
                    result.error = f"{module.path}: " + (executed.summary() if executed.error or executed.timed_out else _why_nothing(f"{executed.stdout}\n{executed.stderr}"))
                    result.finished = False
                    return result
                parsed = load_mutation_report(report)
                if parsed.error:
                    result.error = parsed.error
                    return result
                prefix = f"{module.folder}/" if module.folder else ""
                mine = [replace(m, path=prefix + (m.path or "")) for m in parsed.mutants]
                result.mutants += [m for m in mine if m.path in targets]
            result.limitations.append(BAIL)
            result.counts = dict(Counter(m.status.value for m in result.mutants))
            _killers(result, copy, found)
            result.sources = {t: (copy / t).read_text(encoding="utf-8") for t in targets}
            result.test_sources = {p.relative_to(copy).as_posix(): p.read_text(encoding="utf-8", errors="replace")
                                   for module, chosen in by_module.items() for folder in sorted({(copy / t).parent for t in chosen}) for p in sorted(folder.glob("*_test.go"))}
        finally:
            remove_tree(copy)
    return result
