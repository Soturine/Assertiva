"""cargo-mutants (Rust mutation testing) run by Assertiva on a disposable copy, offline, and its `outcomes.json`.

Assertiva does not install it (`cargo-mutants` on PATH or in ASSERTIVA_CARGO_MUTANTS). Every target of the mutated package runs
(`--no-fail-fast`), so the tests of a mutant that failed are in its log. It does not try `>` for `>=`: a boundary no test looks
at is not among its mutants, and a clean result does not show one.
"""

from __future__ import annotations

import os
import re
import shutil
from collections import defaultdict
from dataclasses import replace
from pathlib import Path

from assertiva.models import MutantRecord, MutantStatus as S, MutationRun
from assertiva.process import run_command

from .native_mutation import RED, add, close, copied, owner, started

TOOL = "cargo-mutants"
KEY = "cargo-mutants"
NO_BOUNDARY = "cargo-mutants does not try `>` for `>=` nor `<` for `<=`: a limit value that no test uses is not among its mutants"
_STATUS = {"CaughtMutant": S.KILLED, "MissedMutant": S.SURVIVED, "Timeout": S.TIMEOUT, "Unviable": S.ERROR, "Failure": S.UNKNOWN, "Success": S.UNKNOWN}
_BUILT = re.compile(r"^\s*Running `.*?--crate-name \S+ .*?(?P<file>[^\s'\"]+\.rs)\b.*? --test .*?extra-filename=(?P<mark>-[0-9a-f]+)", re.M)
_RUNNING = re.compile(r"^\s*Running `[^`]*?(?P<mark>-[0-9a-f]{16})(?:\.exe)?[ `'\"]|^\s*(?P<doc>Doc-tests) \S+|^test (?P<test>.+?)(?: - should panic)? \.\.\. FAILED\s*$", re.M)


def executable() -> str | None:
    if configured := os.environ.get("ASSERTIVA_CARGO_MUTANTS"):
        return configured if Path(configured).is_file() else None
    return shutil.which("cargo-mutants")


def describe(root: Path, python: str, origin: Path) -> dict:
    from .cargo_test import CargoTestAdapter, cargo_executable

    if not CargoTestAdapter().units(root):
        return {"applies": False, "runner": None, "blocked": None, "why": "the project has no Cargo package with tests"}
    blocked = None if executable() else "cargo-mutants was not found (PATH or ASSERTIVA_CARGO_MUTANTS); Assertiva does not install it"
    blocked = blocked or (None if cargo_executable() else "Cargo was not found (PATH or ASSERTIVA_CARGO)")
    return {"applies": True, "runner": "cargo-test", "blocked": blocked, "why": "the project's Cargo packages have tests"}


def is_report(data) -> bool:
    return isinstance(data, dict) and isinstance(data.get("outcomes"), list) and "missed" in data and "caught" in data


def failed(log: str, baseline: str = "") -> list[tuple[str, str]]:
    """(root file of the test program, test) of each test that failed in a log. A program is known by the mark in its name, and
    the line that built it, here or in the log of the unmutated state, says its file."""
    built = {m["mark"]: m["file"].replace("\\", "/") for m in _BUILT.finditer(f"{baseline}\n{log}")}
    out, file = [], ""
    for found in _RUNNING.finditer(log):
        if found["test"]:
            out.append((file or found["test"].partition(" - ")[0], found["test"]) if " - " in found["test"] else (file, found["test"]))
        else:
            file = built.get(found["mark"] or "", "")
    return out


def read_report(data: dict, run: MutationRun, folder: Path | None = None) -> MutationRun:
    """`outcomes.json`; the logs beside it, when they are there, name the tests that failed."""
    from collections import Counter

    run.tool, run.tool_version, run.killers_complete = TOOL, data.get("cargo_mutants_version"), False
    logs = {o.get("log_path"): folder / str(o["log_path"]) for o in data["outcomes"] if folder and o.get("log_path")}
    logs = {name: path.read_text(encoding="utf-8", errors="replace") for name, path in logs.items() if path.is_file()}
    baseline = next((logs.get(o.get("log_path"), "") for o in data["outcomes"] if o.get("scenario") == "Baseline"), "")
    for outcome in data["outcomes"]:
        mutant = (outcome.get("scenario") or {}).get("Mutant") if isinstance(outcome.get("scenario"), dict) else None
        native = str(outcome["summary"])
        if mutant is None:
            if native not in ("Success", "CaughtMutant"):
                run.error = RED
            continue
        path, start = str(mutant["file"]).replace("\\", "/"), (mutant.get("span") or {}).get("start") or {}
        killers = []
        if native == "CaughtMutant":
            for file, test in failed(logs.get(outcome.get("log_path"), ""), baseline):
                killer = f"{file}::{test}" if file else test
                killers.append(killer)
                run.test_locations[killer], run.test_names[killer] = file, test
        name = str(mutant["name"])
        run.mutants.append(MutantRecord(
            mutant_id=name, status=_STATUS.get(native, S.UNKNOWN), native_status=native, path=path, line=start.get("line"),
            operator=str(mutant.get("genre") or "") or None, replacement=mutant.get("replacement"), description=name.partition(": ")[2] or name,
            killed_by=tuple(dict.fromkeys(killers)), stable_id=name))
    run.counts = dict(Counter(m.status.value for m in run.mutants))
    run.limitations.append(NO_BOUNDARY)
    return run


def _real_files(run: MutationRun, root: Path, folder: str) -> None:
    """A unit test is named from the root of its crate: the file that has it is the one that counts."""
    from .cargo_test import _names

    names: dict[str, dict[str, str | None]] = {}
    for killer, source in run.test_locations.items():
        path = next((p for p in (root / folder / source, root / source) if source and p.is_file()), None)
        if path:
            known = names.setdefault(source, _names(root, folder, path)).get(run.test_names[killer])
            run.test_locations[killer] = known.partition("::")[0] if known else path.relative_to(root).as_posix()


def execute(state_root: Path, python: str, targets: list[str], origin: Path, option: dict, timeout_s: float = 3600.0) -> MutationRun:
    from .cargo_test import CargoTestAdapter, cargo_executable
    from .mutation import load_mutation_report
    from .rust_tests import rust_facts

    state_root = Path(state_root)
    result = started(TOOL, state_root, targets, ".rs", lambda t: re.search(r"(?:^|/)(?:tests|benches|examples)/", t) is not None)
    if result.error:
        return result
    by_package: dict[str, list[str]] = defaultdict(list)
    for target in targets:
        folder = owner(state_root, target, lambda place: (place / "Cargo.toml").is_file())
        if folder is None:
            result.error = f"{target} is in no Cargo package"
            return result
        by_package[folder].append(target)
    result.killers_complete = True
    environment = {**os.environ, **CargoTestAdapter.environment}
    environment["PATH"] = os.pathsep.join([str(Path(cargo_executable()).parent), environment.get("PATH", "")])
    with copied(state_root) as (tmp, copy):
        for index, (folder, chosen) in enumerate(by_package.items()):
            workspace = owner(copy, f"{folder}/x" if folder else "x", lambda place: (place / "Cargo.toml").is_file()
                              and re.search(r"(?m)^\s*\[workspace", (place / "Cargo.toml").read_text(encoding="utf-8", errors="replace")) is not None)
            top = folder if workspace is None else workspace
            out = tmp / f"mutants-{index}"
            out.mkdir()
            command = [executable(), "mutants", "--dir", str(copy / top), "--output", str(out), "--no-shuffle", "--cargo-test-arg=--no-fail-fast", "--colors", "never",
                       "--jobs", str(max((os.cpu_count() or 2) // 4, 1)), *(a for t in chosen for a in ("--file", t[len(top):].strip("/")))]
            executed = run_command(command, copy / top, env=environment, timeout_s=timeout_s, output_limit=1 << 22)
            result.config[f"package {folder or '.'}"] = {"exit_code": executed.returncode}
            report = out / "mutants.out/outcomes.json"
            if executed.error or executed.timed_out or not report.is_file():
                said = [li.strip() for li in f"{executed.stdout}\n{executed.stderr}".splitlines() if li.strip()]
                result.error = f"{folder or '.'}: " + (executed.summary() if executed.error or executed.timed_out else
                                                       "cargo-mutants found nothing to change in these files" if any("No mutants found" in li for li in said)
                                                       else f"cargo-mutants wrote no report: {' | '.join(said[-3:])[:400]}")
                return result
            parsed = load_mutation_report(report)
            if parsed.error:
                result.error = f"{folder or '.'}: {parsed.error}"
                return result
            packages = [u for u in CargoTestAdapter().units(copy) if not top or u.folder == top or u.folder.startswith(f"{top}/")]
            result.killers_complete = result.killers_complete and len(packages) < 2
            _real_files(parsed, copy, folder)
            located, parsed.test_locations = parsed.test_locations, {}  # already the project's own names
            add(result, parsed, copy, top)
            result.test_locations.update(located)
            result.mutants = [replace(m, stable_id=f"{folder}: {m.stable_id}") if folder and not (m.stable_id or "").startswith(f"{folder}: ") else m for m in result.mutants]
    result.limitations.append(NO_BOUNDARY)
    if not result.killers_complete:
        result.limitations.append("only the tests of the mutated package ran for each mutant: another package of the workspace may notice one that survived")
    return close(result, state_root, rust_facts)
