"""`dotnet test` in every C#, F# or Visual Basic test project, each with its own result, read from its TRX report.

The packages must already be on this machine: a run gives NuGet no source to download from, and what is missing is BLOCKED
(`--provision` prepares them). A project whose tests were not found ends with code 0: that is never a pass here.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import xml.etree.ElementTree as ET
from dataclasses import replace
from pathlib import Path

from assertiva.candidate import StageStatus
from assertiva.environment import child_overlay
from assertiva.models import Outcome, RunEvidence
from assertiva.verification import SupportLevel

from .native_run import NativeRunner, Read, Unit, distinct, folders_with, in_project, last_lines, named

PROJECT = re.compile(r"\.(?:cs|fs|vb)proj$")
_TESTS = re.compile(r"Microsoft\.NET\.Test\.Sdk|<IsTestProject>\s*true|MSTest\.Sdk|\"xunit\.v3|\"TUnit\"|EnableNUnitRunner|EnableMSTestRunner", re.I)
_TEST_NAME = re.compile(r"(?:Tests?|Specs?)\.\w+proj$", re.I)
_SOURCE = re.compile(r"<add\s+[^>]*\bvalue\s*=\s*\"(?!https?:)(?P<path>[^\"]+)\"", re.I)
_BLOCKED = (
    (re.compile(r"\bNU110[1-3]\b|\bNU1301\b"), "packages of the project are not on this machine"),
    (re.compile(r"\bNETSDK1045\b|A compatible \.NET SDK was not found|does not support targeting", re.I), "the project needs another .NET SDK"),
    (re.compile(r"You must install or update \.NET|\bNETSDK1127\b", re.I), "the project needs a .NET runtime that is not on this machine"),
    (re.compile(r"\bNETSDK1147\b|\bMSB4236\b"), "the project needs an SDK or a workload that is not on this machine"),
    (re.compile(r"Unknown option '--report-trx|Option '--report-trx' is not (?:known|recognized)|unrecognized (?:command or )?argument.*report-trx", re.I),
     "the tests run on Microsoft.Testing.Platform without its TRX report (Microsoft.Testing.Extensions.TrxReport)"),
)
_OUTCOMES = {"Passed": Outcome.PASSED, "PassedButRunAborted": Outcome.PASSED, "Failed": Outcome.FAILED, "Error": Outcome.ERROR, "Timeout": Outcome.ERROR,
             "Aborted": Outcome.ERROR, "NotExecuted": Outcome.SKIPPED, "Inconclusive": Outcome.SKIPPED, "NotRunnable": Outcome.ERROR}


def dotnet_executable() -> str | None:
    """The `dotnet` to run: ASSERTIVA_DOTNET when set (and present), otherwise `dotnet` on PATH."""
    configured = os.environ.get("ASSERTIVA_DOTNET")
    if configured:
        return configured if Path(configured).is_file() else None
    return shutil.which("dotnet")


def _seconds(text: str | None) -> float | None:
    found = re.fullmatch(r"(?:(\d+)\.)?(\d+):(\d+):(\d+(?:\.\d+)?)", text or "")
    return round(int(found[1] or 0) * 86400 + int(found[2]) * 3600 + int(found[3]) * 60 + float(found[4]), 6) if found else None


def read_trx(path: Path, tests: dict[str, str] | None = None, root: Path | None = None, framework: str | None = None) -> Read:
    """The results of a TRX file. ``tests``: the project's own id of each `Namespace.Class.Method`; without it, or for a
    test it does not have, that full name is the id. The account and machine names a TRX holds are never kept."""
    read = Read()
    try:
        report = ET.parse(path).getroot()
    except (OSError, ET.ParseError) as exc:
        read.errors.append(f"the TRX report could not be read: {type(exc).__name__}")
        return read
    space = report.tag.partition("}")[0] + "}" if report.tag.startswith("{") else ""
    methods = {}
    for unit in report.iter(f"{space}UnitTest"):
        method = unit.find(f"{space}TestMethod")
        if method is not None:
            name = re.split(r"[\s(]", method.get("name") or "", maxsplit=1)[0]
            owner = (method.get("className") or "").partition(",")[0]
            methods[unit.get("id")] = (f"{owner}.{name}" if owner and not name.startswith(owner + ".") else name, name.rpartition(".")[2])
    known, unknown = tests or {}, 0
    for result in report.iter(f"{space}UnitTestResult"):
        if result.find(f"{space}InnerResults") is not None:
            continue  # the rows inside are the results
        shown = result.get("testName") or ""
        full, method = methods.get(result.get("testId"), (shown.partition("(")[0], shown.partition("(")[0].rpartition(".")[2]))
        declaration = known.get(full) or full
        parameters = shown.partition(method)[2].strip() if method in shown else shown
        outcome = _OUTCOMES.get(result.get("outcome") or "Error")
        if outcome is None:
            unknown += 1
        error = result.find(f"{space}Output/{space}ErrorInfo")
        texts = [error.findtext(f"{space}{tag}") or "" for tag in ("Message", "StackTrace")] if error is not None else []
        message = in_project("\n".join(t.strip() for t in texts if t.strip()), root or Path(path).parent)
        test_id = declaration + (parameters if parameters.startswith("(") else f"({parameters})" if parameters else "") + (f"@{framework}" if framework else "")
        file = declaration.partition("::")[0] if "::" in declaration else None
        read.invocations.append(named(test_id, outcome, declaration=declaration, parameters=parameters.strip("()") or None,
                                      duration_s=_seconds(result.get("duration")), message=message, file=file))
    read.invocations = distinct(read.invocations)
    if unknown:
        read.errors.append(f"{unknown} result(s) of the TRX report have an outcome this reader does not know")
    counters = report.find(f"{space}ResultSummary/{space}Counters")
    if counters is not None:
        counted = {k: int(v) for k, v in counters.attrib.items() if v.isdigit()}
        failed = sum(i.outcome in (Outcome.FAILED, Outcome.ERROR) for i in read.invocations)
        if (missing := sum(counted.get(k, 0) for k in ("failed", "error", "timeout", "aborted")) - failed) > 0:
            read.errors.append(f"the TRX report counts {missing} failure(s) that no result shows")
    for info in report.iter(f"{space}RunInfo"):
        text = (info.findtext(f"{space}Text") or "").strip()
        if text.startswith("Exit code indicates failure: '2'") and any(i.outcome in (Outcome.FAILED, Outcome.ERROR) for i in read.invocations):
            continue  # Microsoft.Testing.Platform repeats that a test failed
        if info.get("outcome") == "Error" and text:
            read.errors.append(in_project(text, root or Path(path).parent, 300) or "")
    return read


def test_projects(root: Path) -> list[str]:
    """The project files (relative) whose tests `dotnet test` runs."""
    root, out = Path(root), []
    shared = any(_TESTS.search((root / f).read_text(encoding="utf-8", errors="replace")) for f in ("Directory.Build.props", "Directory.Build.targets") if (root / f).is_file())
    for folder in folders_with(root, PROJECT.search):
        for path in sorted(p for p in (root / folder).iterdir() if PROJECT.search(p.name)):
            text = path.read_text(encoding="utf-8", errors="replace")
            if _TESTS.search(text) or (shared and _TEST_NAME.search(path.name)):
                out.append(path.relative_to(root).as_posix())
    return out


def platform_runner(root: Path) -> bool:
    """Whether `global.json` chooses Microsoft.Testing.Platform for `dotnet test`."""
    try:
        chosen = json.loads(re.sub(r"(?m)^\s*//.*$", "", (Path(root) / "global.json").read_text(encoding="utf-8-sig"))).get("test") or {}
    except (OSError, ValueError, AttributeError):
        return False
    return isinstance(chosen, dict) and chosen.get("runner") == "Microsoft.Testing.Platform"


def local_sources(root: Path) -> list[str]:
    """Package folders inside the project that its NuGet configuration names: they need no network."""
    out = []
    for name in ("nuget.config", "NuGet.config", "NuGet.Config"):
        path = Path(root) / name
        if path.is_file():
            for found in _SOURCE.finditer(path.read_text(encoding="utf-8", errors="replace")):
                folder = (Path(root) / found["path"].replace("\\", "/")).resolve()
                if folder.is_dir() and folder.is_relative_to(Path(root).resolve()) and str(folder) not in out:
                    out.append(str(folder))
    return out


def packages_here() -> list[str]:
    """NuGet's own package folder. It can serve as a source, which a floating version (`2.*`) needs: nothing comes from the network."""
    folder = child_overlay(dict(os.environ)).get("NUGET_PACKAGES") or str(Path.home() / ".nuget/packages")
    return [folder] if Path(folder).is_dir() else []


def why_blocked(text: str) -> str | None:
    for pattern, reason in _BLOCKED:
        if found := pattern.search(text):
            line = next(li.strip() for li in text.splitlines() if found.group().splitlines()[0] in li)
            return f"{reason}: {re.sub(r'^.*?: error ', '', line).partition('. No packages exist')[0][:240]}"
    return None


class DotnetTestAdapter(NativeRunner):
    adapter_id = "dotnet-test"
    test_languages = (".NET",)
    tool = "dotnet test"
    missing = ".NET was not found (PATH or ASSERTIVA_DOTNET)"
    variable = "ASSERTIVA_DOTNET"
    limits = ("results are the TRX report of each test project: a row of a theory counts as one invocation",)
    environment = {"DOTNET_CLI_TELEMETRY_OPTOUT": "1", "DOTNET_NOLOGO": "1", "DOTNET_CLI_UI_LANGUAGE": "en", "DOTNET_SKIP_FIRST_TIME_EXPERIENCE": "1",
                   "DOTNET_GENERATE_ASPNET_CERTIFICATE": "false", "MSBUILDDISABLENODEREUSE": "1", "VSTEST_UI_LANGUAGE": "en"}
    covers = (SupportLevel.SUPPORTED, "line and branch coverage of a project that references coverlet.collector")

    def executable(self, root: Path) -> str | None:
        return dotnet_executable()

    def units(self, root: Path) -> list[Unit]:
        return [Unit(Path(p).stem, p.rpartition("/")[0], data=p) for p in test_projects(root)]

    def owns(self, test: str) -> bool:
        return test.partition("::")[0].endswith(".cs")

    def choose(self, root: Path, units: list[Unit], args: list[str]) -> list[Unit]:
        if not args or not all(self.owns(a) for a in args):
            return [Unit("the project's own arguments", arguments=list(args))]
        from .csharp_tests import declared

        out = []
        for unit in units:
            tests = declared(root, unit.folder)
            files = {test_id.partition("::")[0] for test_id in tests.values()}
            mine = {a for a in args if "::" not in a and (not unit.folder or a.startswith(unit.folder + "/"))}
            if mine and files <= mine:  # the whole project: no filter, or a test inherited from a class of another file would be left out
                out.append(Unit(unit.name, unit.folder, [], unit.data))
                continue
            names = sorted({full for full, test_id in tests.items() for a in args if a in (test_id, test_id.partition("::")[0]) or a.partition("(")[0] == test_id})
            if names:  # a row of NUnit is part of the full name, so the name alone would miss it
                chosen = "|".join(f"FullyQualifiedName={n}|FullyQualifiedName~{n}\\(" for n in names)
                out.append(Unit(unit.name, unit.folder, ["--filter", chosen], unit.data))
        return out

    def execute(self, tool: str, root: Path, unit: Unit, tmp: Path, left: float, run: RunEvidence):
        empty = tmp / "no-source"
        empty.mkdir()
        sources = "%3B".join([str(empty), *packages_here(), *local_sources(root)])
        results = tmp / "results"
        project = [str(root / unit.data)] if unit.data else []
        if platform_runner(root):
            report = [*(["--project", *project] if project else []), "--report-trx", "--results-directory", str(results)]
        else:
            report = [*project, "--logger", "trx;LogFilePrefix=r", "--results-directory", str(results), "-nodeReuse:false"]
        command = [tool, "test", *report, *unit.arguments, f"-p:RestoreSources={sources}", "-p:NuGetAudit=false", "-p:UseSharedCompilation=false"]
        measured = self.coverage and unit.data and "coverlet.collector" in (root / unit.data).read_text(encoding="utf-8", errors="replace") and not platform_runner(root)
        if measured:
            command += ["--collect", "XPlat Code Coverage"]
        result = self._command(command, root, left)
        reports = sorted(results.rglob("*.trx")) if results.is_dir() else []
        said = result.stdout + "\n" + result.stderr
        if not reports:
            errors = sorted({in_project(li.strip(), root, 300) for li in said.splitlines() if re.search(r": error \w*\d+:", li)})
            blocked = why_blocked(said)
            return [result], Read(blocked=blocked, errors=[] if blocked or result.returncode == 0 else [f"the project did not build: {' | '.join(errors[:3])[:500] or last_lines(said)}"])
        tests = self._declared(root, unit)
        frameworks = [m[1] if (m := re.match(r"r_(net[\w.]+?)_\d{14}", p.name)) else None for p in reports]
        several = len(set(frameworks)) > 1
        read = Read()
        for path, framework in zip(reports, frameworks):
            one = read_trx(path, tests, root, framework if several else None)
            read.invocations += one.invocations
            read.errors += one.errors
        read.invocations = distinct(read.invocations)
        read.blocked = why_blocked(said) if result.returncode else None
        if measured and (found := sorted(results.rglob("coverage.cobertura.xml"))):
            self._coverage(run, found, root)
        return [result], read

    @staticmethod
    def _declared(root: Path, unit: Unit) -> dict[str, str]:
        from .csharp_tests import declared, projects

        return {k: v for folder in ([unit.folder] if unit.data else projects(root)) for k, v in declared(root, folder).items()}

    @staticmethod
    def _coverage(run: RunEvidence, found: list[Path], root: Path) -> None:
        from .coverage_reports import load_coverage_report

        if run.coverage is None and len(found) == 1:
            run.coverage = load_coverage_report(found[0], root)
        else:
            limit = "coverage of several test projects is not joined: only the first one is shown"
            if limit not in run.limitations:
                run.limitations.append(limit)

    def own_args(self, command: str) -> list[str] | None:
        try:
            tokens = shlex.split(command, posix=True)
        except ValueError:
            return None
        if tokens[:2] != ["dotnet", "test"] or any(t in ("&&", "||", "|", ";", ">", "--") for t in tokens):
            return None
        out, skip = [], False
        for token in tokens[2:]:
            if skip:
                skip = False
            elif token in ("--logger", "-l", "--results-directory", "--collect", "--settings-report", "--report-trx-filename"):
                skip = True
            elif token not in ("--no-build", "--no-restore", "--report-trx") and not re.match(r"(?:--logger|-l|--results-directory|--collect)[:=]", token):
                out.append(token)
        return out

    def equivalent_to_default(self, args: list[str]) -> bool:
        return not [a for a in args if not re.search(r"\.slnx?$|^-v|^--verbosity", a)]



def load_trx(path: str | Path) -> RunEvidence:
    """A TRX report someone else's `dotnet test` or Visual Studio wrote."""
    from .portable_results import _LIMITS, _status

    path = Path(path)
    read = read_trx(path)
    run = RunEvidence(adapter_id="trx", mode="report", status=StageStatus.UNKNOWN, command=[f"read {path}"], limitations=list(_LIMITS),
                      invocations=read.invocations, collection_errors=read.errors, metadata={"format": "TRX"})
    if read.errors and not read.invocations and read.errors[0].startswith("the TRX report could not be read"):
        run.status, run.limitations, run.collection_errors = StageStatus.BLOCKED, read.errors, []
        return run
    _status(run)
    if read.errors:
        run.status = StageStatus.FAIL
    return run


def tie_to_files(run: RunEvidence, root: Path) -> RunEvidence:
    """The results of an imported TRX with the ids the project's files give their tests; a name no file has stays as reported."""
    from .csharp_tests import declared, projects

    known = {k: v for folder in projects(Path(root)) for k, v in declared(Path(root), folder).items()}
    run.invocations = [replace(inv, declaration_id=here, materialization_id=here, invocation_id=here + inv.invocation_id[len(inv.declaration_id):],
                               source_paths=(here.partition("::")[0],)) if (here := known.get(inv.declaration_id)) else inv for inv in run.invocations]
    return run
