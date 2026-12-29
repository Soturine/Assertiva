"""Stryker.NET (C# mutation testing) run by Assertiva on a disposable copy; its report is the JSON of the Stryker family.

The tool is the project's own (`.config/dotnet-tools.json`), or `dotnet-stryker` on PATH or in ASSERTIVA_STRYKER_NET; Assertiva
does not install it. The test projects are those that reference the project of the mutated file.
"""

from __future__ import annotations

import json
import os
import re
import shutil
from collections import defaultdict
from pathlib import Path

from assertiva.models import MutationRun
from assertiva.process import run_command

from .native_mutation import RED, add, close, copied, owner, started

TOOL = "Stryker.NET"
KEY = "stryker-net"
_PROJECT = re.compile(r"\.csproj$")
_RED = re.compile(r"failing tests?\b|tests? (?:is|are) failing|tests? failed in the initial", re.I)
UNSEEN = ("Stryker.NET saw no test reach the mutated code: either none does, or this way of running the tests hides it, so a mutant "
          "that survived shows nothing")
PREVIEW = "Stryker.NET calls its support for Microsoft.Testing.Platform a preview: check a surprising result by hand"
_PLATFORM = re.compile(r"Microsoft\.Testing\.Platform|xunit\.v3|<Enable(?:MSTest|NUnit)Runner>\s*true|MSTest\.Sdk", re.I)
_REFERENCE = re.compile(r"<ProjectReference\s[^>]*Include\s*=\s*\"([^\"]+)\"")


def command(root: Path) -> list[str] | None:
    from .dotnet_test import dotnet_executable

    if configured := os.environ.get("ASSERTIVA_STRYKER_NET"):
        return [configured] if Path(configured).is_file() else None
    try:
        tools = json.loads((root / ".config/dotnet-tools.json").read_text(encoding="utf-8-sig")).get("tools") or {}
    except (OSError, ValueError, AttributeError):
        tools = {}
    if "dotnet-stryker" in {name.lower() for name in tools} and (dotnet := dotnet_executable()):
        return [dotnet, "tool", "run", "dotnet-stryker", "--"]
    found = shutil.which("dotnet-stryker")
    return [found] if found else None


def _csharp_tests(root: Path) -> list[str]:
    from .dotnet_test import test_projects

    return [p for p in test_projects(root) if p.endswith(".csproj")]


def _references(root: Path, project: str) -> set[str]:
    """The projects a project file reaches by its references, itself included."""
    seen, pending = set(), [project]
    while pending:
        rel = pending.pop()
        path = root / rel
        if rel in seen or not path.is_file():
            continue
        seen.add(rel)
        for include in _REFERENCE.findall(path.read_text(encoding="utf-8", errors="replace")):
            try:
                pending.append((path.parent / include.replace("\\", "/")).resolve().relative_to(root.resolve()).as_posix())
            except ValueError:
                continue
    return seen


def describe(root: Path, python: str, origin: Path) -> dict:
    from .dotnet_test import dotnet_executable

    if not _csharp_tests(root):
        return {"applies": False, "runner": None, "blocked": None, "why": "the project has no C# test project"}
    blocked = None if command(root) else "Stryker.NET was not found (.config/dotnet-tools.json, PATH or ASSERTIVA_STRYKER_NET); Assertiva does not install it"
    blocked = blocked or (None if dotnet_executable() else ".NET was not found (PATH or ASSERTIVA_DOTNET)")
    return {"applies": True, "runner": "dotnet-test", "blocked": blocked, "why": "the project has C# test projects"}


def _own_settings(folder: Path) -> tuple[dict, str | None]:
    path = folder / "stryker-config.json"
    try:
        values = json.loads(path.read_text(encoding="utf-8-sig"))
    except OSError:
        return {}, None
    except ValueError:
        return {}, "stryker-config.json could not be read as JSON; Stryker.NET ran with Assertiva's settings only"
    return (values.get("stryker-config") if isinstance(values, dict) else None) or {}, None


def _settings(copy: Path, project: str, tests: list[str], targets: list[str]) -> tuple[dict, str | None]:
    """The project's own settings, and over them what is needed to conclude anything: nothing carried over, no upload."""
    from .dotnet_test import platform_runner

    folder = (copy / project).parent
    own, ignored = _own_settings(folder)
    declared = [(copy / t).read_text(encoding="utf-8", errors="replace") for t in tests]
    platform = platform_runner(copy) or any("xunit.v3" in text or _PLATFORM.search(text) and "Microsoft.NET.Test.Sdk" not in text for text in declared)
    return {**{k: v for k, v in own.items() if k not in ("dashboard-api-key", "since", "baseline", "solution", "test-case-filter")},
            "project": Path(project).name, "test-projects": [(copy / t).as_posix() for t in tests],
            "mutate": [Path(os.path.relpath(copy / t, folder)).as_posix() for t in targets], "reporters": ["json"], "disable-bail": True,
            "thresholds": {"high": 80, "low": 60, "break": 0}, "concurrency": max((os.cpu_count() or 2) // 2, 1),
            **({"test-runner": "mtp"} if platform and "test-runner" not in own else {})}, ignored


def unseen(report: dict) -> bool:
    """Every tested mutant survived and the report names no test that reached one: xUnit v3 under VSTest gives this for any suite."""
    tested = [m for file in report["files"].values() for m in file["mutants"] if m["status"] in ("Survived", "Killed", "Timeout")]
    return bool(tested) and all(m["status"] == "Survived" and not m.get("coveredBy") for m in tested)


def execute(state_root: Path, python: str, targets: list[str], origin: Path, option: dict, timeout_s: float = 3600.0) -> MutationRun:
    from .csharp_tests import csharp_facts
    from .dotnet_test import DotnetTestAdapter, local_sources, packages_here, why_blocked
    from .mutation import load_mutation_report

    state_root = Path(state_root)
    tests = _csharp_tests(state_root)
    folders = [f"{Path(t).parent.as_posix()}/" for t in tests]
    result = started(TOOL, state_root, targets, ".cs", lambda t: any(t.startswith(f) or f == "./" for f in folders))
    if result.error:
        return result
    by_project: dict[str, list[str]] = defaultdict(list)
    for target in targets:
        folder = owner(state_root, target, lambda place: any(_PROJECT.search(p.name) for p in place.glob("*.csproj")))
        if folder is None:
            result.error = f"{target} is in no C# project"
            return result
        by_project[next(p for p in (state_root / folder).glob("*.csproj")).relative_to(state_root).as_posix()].append(target)
    users = {project: [t for t in tests if project in _references(state_root, t)] for project in by_project}
    if missing := [p for p, using in users.items() if not using]:
        result.error = f"no C# test project references {missing[0]}"
        return result
    result.killers_complete = True
    with copied(state_root) as (tmp, copy):
        empty = tmp / "no-source"
        empty.mkdir()
        # MSBuild reads its properties from the environment too: packages come from this machine, as in `dotnet test` here
        environment = {**os.environ, **DotnetTestAdapter.environment, "NO_COLOR": "1", "NuGetAudit": "false",
                       "RestoreSources": ";".join([str(empty), *packages_here(), *local_sources(copy)])}
        for index, (project, chosen) in enumerate(by_project.items()):
            settings, ignored = _settings(copy, project, users[project], chosen)
            result.limitations += [ignored] if ignored else []
            result.limitations += [PREVIEW] if settings.get("test-runner") == "mtp" and PREVIEW not in result.limitations else []
            file, out = tmp / f"stryker-{index}.json", tmp / f"out-{index}"
            file.write_text(json.dumps({"stryker-config": settings}), encoding="utf-8")
            executed = run_command([*(command(copy) or command(state_root) or []), "-f", str(file), "--output", str(out), "--break-on-initial-test-failure",
                                    "--skip-version-check"], (copy / project).parent, env=environment, timeout_s=timeout_s, output_limit=1 << 22)
            result.config[f"project {project}"] = {"test_projects": users[project], "exit_code": executed.returncode}
            report = next(iter(sorted(out.rglob("mutation-report.json"))), None)
            if not report:
                said = f"{executed.stdout}\n{executed.stderr}"
                if blocked := why_blocked(said):
                    result.error, result.stage = f"{project}: {blocked}", "environment"
                    return result
                lines = [li.strip() for li in said.splitlines() if li.strip()]
                result.error = f"{project}: " + (executed.summary() if executed.error or executed.timed_out else RED if _RED.search(said)
                                                 else f"Stryker.NET wrote no report: {' | '.join(lines[-3:])[:400]}")
                return result
            parsed = load_mutation_report(report)
            if parsed.error:
                result.error = parsed.error
                return result
            if unseen(json.loads(report.read_text(encoding="utf-8-sig"))):
                result.error = f"{project}: {UNSEEN}"
                return result
            add(result, parsed, copy)
            version = re.search(r"Version: ([\d.]+)", executed.stdout or "")
            result.tool_version = version[1] if version else result.tool_version
    return close(result, state_root, csharp_facts)
