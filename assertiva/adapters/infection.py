"""Infection (PHP mutation testing) run by Assertiva on a disposable copy, and its reports.

The tool is the project's own (`vendor/bin/infection`), or the one in ASSERTIVA_INFECTION or on PATH; Assertiva does not install
it, nor the coverage extension of PHP it needs (PCOV or Xdebug). Its HTML report holds the JSON of the Stryker family with the
tests that noticed each mutant; PHPUnit stops at the first, so they are a lower bound. That report drops the folder its files
share; the JSON log written with it has each mutant's whole path. The project's own loggers are left out: one of them sends the
result to a public dashboard.
"""

from __future__ import annotations

import json
import os
import re
import shutil
from collections import Counter, defaultdict
from pathlib import Path

from assertiva.models import MutantRecord, MutantStatus as S, MutationRun
from assertiva.process import run_command

from .native_mutation import RED, add, close, copied, owner, started

TOOL = "Infection"
KEY = "infection"
BAIL = "Infection stops at the first test that fails: a mutant's named killers are a lower bound, not exclusive detection"
_CONFIGURATIONS = ("infection.json5", "infection.json", "infection.json5.dist", "infection.json.dist")
_STATUS = {"escaped": S.SURVIVED, "timeouted": S.TIMEOUT, "killed": S.KILLED, "killedByStaticAnalysis": S.KILLED, "errored": S.ERROR, "syntaxErrors": S.ERROR,
           "uncovered": S.NO_COVERAGE, "ignored": S.IGNORED}


def executable(folder: Path) -> str | None:
    if configured := os.environ.get("ASSERTIVA_INFECTION"):
        return configured if Path(configured).is_file() else None
    own = folder / "vendor/bin/infection"
    return str(own) if own.is_file() else shutil.which("infection")


def describe(root: Path, python: str, origin: Path) -> dict:
    from .phpunit import PhpUnitAdapter

    units = PhpUnitAdapter().units(root)
    if not units:
        return {"applies": False, "runner": None, "blocked": None, "why": "the project has no PHPUnit configuration of its own (Infection does not run Pest)"}
    blocked = None if PhpUnitAdapter().executable(root) else PhpUnitAdapter.missing
    if not blocked and not any(executable(origin / u.folder) for u in units):
        blocked = "Infection is not installed in the project (vendor/bin/infection) nor on PATH; Assertiva does not install it"
    return {"applies": True, "runner": "phpunit", "blocked": blocked, "why": "the project has a PHPUnit configuration"}


def is_report(data) -> bool:
    return isinstance(data, dict) and "escaped" in data and "killed" in data and isinstance(data.get("stats"), dict)


def read_report(data: dict, run: MutationRun) -> MutationRun:
    """The JSON log of Infection (`logs.json`): no test is named in it."""
    run.tool, run.killers_complete = TOOL, False
    for section, status in _STATUS.items():
        for item in data.get(section) or []:
            mutator = item["mutator"]
            path, added = str(mutator["originalFilePath"]).replace("\\", "/"), re.findall(r"^\+(.*)$", item.get("diff") or "", re.M)
            replacement = re.sub(r"\s+", " ", " ".join(added)).strip() or None
            run.mutants.append(MutantRecord(
                mutant_id=str(item.get("id") or f"{path}:{mutator['originalStartLine']}:{mutator['mutatorName']}:{replacement}"), status=status, native_status=section,
                path=path, line=mutator["originalStartLine"], operator=mutator["mutatorName"], replacement=replacement,
                stable_id=f"{path}:{mutator['originalStartLine']}:{mutator['mutatorName']}:{replacement}"))
    run.counts = dict(Counter(m.status.value for m in run.mutants))
    return run


def plain_json(text: str) -> dict | None:
    """The settings of a JSON5 file when it is JSON with comments and trailing commas; None for the rest of JSON5."""
    text = re.sub(r'("(?:\\.|[^"\\])*")|//[^\n]*|/\*.*?\*/', lambda m: m[1] or "", text, flags=re.S)
    try:
        values = json.loads(re.sub(r'("(?:\\.|[^"\\])*")|,(?=\s*[}\]])', lambda m: m[1] or "", text))
    except ValueError:
        return None
    return values if isinstance(values, dict) else None


def _settings(folder: Path, targets: list[str], report: Path) -> tuple[dict, str | None]:
    own, note = {}, None
    if name := next((n for n in _CONFIGURATIONS if (folder / n).is_file()), None):
        own = plain_json((folder / name).read_text(encoding="utf-8", errors="replace"))
        if own is None:
            own, note = {}, f"{name} could not be read as JSON; Infection ran with Assertiva's settings only"
    settings = {k: v for k, v in own.items() if k not in ("$schema", "logs", "minMsi", "minCoveredMsi", "threads", "tmpDir")}
    sources = settings.get("source") if isinstance(settings.get("source"), dict) else {}
    folders = sources.get("directories") or sorted({t.split("/")[0] if "/" in t else "." for t in targets})
    return {**settings, "source": {**sources, "directories": folders}, "logs": {"html": str(report), "json": str(report.with_suffix(".log.json"))}}, note


def embedded(report: Path) -> dict:
    """The data inside the HTML report, its files under the names the JSON log gives them."""
    text = report.read_text(encoding="utf-8", errors="replace")
    data, _ = json.JSONDecoder().raw_decode(text[text.index(".report = ") + len(".report = "):])
    log = json.loads(report.with_suffix(".log.json").read_text(encoding="utf-8", errors="replace"))
    paths = {item["id"]: item["mutator"]["originalFilePath"] for section in _STATUS for item in log.get(section) or []}
    return {**data, "files": {paths.get(file["mutants"][0]["id"], name) if file["mutants"] else name: file for name, file in data["files"].items()}}


def _why_nothing(said: str) -> str:
    if re.search(r"at least one result to build|No source code was found|0 mutations were generated", said):
        return "Infection found nothing to change in these files"
    if re.search(r"tests must be in a passing state|FAILURES!|ERRORS!", said):
        return RED
    if re.search(r"(?:Neither|coverage).{0,80}(?:xdebug|pcov|phpdbg)|No code coverage driver", said, re.I | re.S):
        return "PHP has no coverage extension here (PCOV or Xdebug), which Infection needs; Assertiva does not install it"
    return "Infection wrote no report: " + " | ".join(li.strip() for li in said.splitlines() if li.strip())[-400:]


def execute(state_root: Path, python: str, targets: list[str], origin: Path, option: dict, timeout_s: float = 3600.0) -> MutationRun:
    from assertiva.workspace import link_installed

    from .mutation import load_mutation_report
    from .pest import Classes
    from .php_tests import php_facts
    from .phpunit import PhpUnitAdapter

    state_root = Path(state_root)
    result = started(TOOL, state_root, targets, ".php", lambda t: re.search(r"(?:^|/)tests?/|Test\.php$", t) is not None)
    if result.error:
        return result
    units = {u.folder for u in PhpUnitAdapter().units(state_root)}
    by_unit: dict[str, list[str]] = defaultdict(list)
    for target in targets:
        folder = owner(state_root, target, lambda place: ("" if place == state_root else place.relative_to(state_root).as_posix()) in units)
        if folder is None:
            result.error = f"{target} is in no folder with a PHPUnit configuration of its own (Infection does not run Pest)"
            return result
        by_unit[folder].append(target)
    php, result.killers_complete = PhpUnitAdapter().executable(state_root), False
    with copied(state_root) as (tmp, copy):
        for index, (folder, chosen) in enumerate(by_unit.items()):
            prefix = f"{folder}/" if folder else ""
            link_installed(copy, origin, [f"{prefix}vendor"], (), [f"{prefix}{c}" for c in PhpUnitAdapter.copied])
            place, report = copy / folder, tmp / f"infection-{index}.html"
            tool = executable(place) or executable(origin / folder)
            if not tool:
                result.error = f"{folder or '.'}: Infection is not installed in the project (vendor/bin/infection) nor on PATH; Assertiva does not install it"
                return result
            inside = [t[len(prefix):] for t in chosen]
            settings, note = _settings(place, inside, report)
            result.limitations += [note] if note else []
            configuration = place / "assertiva-infection.json5"
            configuration.write_text(json.dumps(settings), encoding="utf-8")
            executed = run_command([php, tool, "run", f"--configuration={configuration.name}", f"--filter={','.join(inside)}", "--with-uncovered", "--no-interaction",
                                    "--no-progress", "--no-ansi", f"--threads={max((os.cpu_count() or 2) // 2, 1)}"], place, env={**os.environ, "NO_COLOR": "1"},
                                   timeout_s=timeout_s, output_limit=1 << 22)
            said = f"{executed.stdout}\n{executed.stderr}"
            result.config[f"folder {folder or '.'}"] = {"source_directories": settings["source"]["directories"], "exit_code": executed.returncode}
            if executed.error or executed.timed_out or not report.is_file():
                result.error = f"{folder or '.'}: " + (executed.summary() if executed.error or executed.timed_out else _why_nothing(said))
                return result
            plain = tmp / f"infection-{index}.json"
            try:
                plain.write_text(json.dumps(embedded(report)), encoding="utf-8")
            except (OSError, ValueError, KeyError, TypeError):
                result.error = "the report of Infection could not be read"
                return result
            parsed = load_mutation_report(plain)
            if parsed.error:
                result.error = parsed.error
                return result
            classes = Classes(copy, folder)
            for test, path in list(parsed.test_locations.items()):
                if not path or not Path(path).is_file():
                    parsed.test_locations[test] = classes.find(parsed.test_names.get(test, "").partition("::")[0], "")[0]
            add(result, parsed, copy)
            version = re.search(r"version (\d+[\d.]+)", said)
            result.tool_version = version[1] if version else result.tool_version
    result.limitations.append(BAIL)
    return close(result, state_root, php_facts)
