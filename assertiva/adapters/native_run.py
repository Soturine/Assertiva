"""What the runners of several small units share: a .NET test project, a Cargo package, a CMake build, a Composer or Bundler
folder.

A unit has its own command, result and status, so a green one never stands for another. The whole is a pass only when
every unit ran and gave results, each one ended as its tool says, and some test passed. An adapter gives its units, the command of each and how
to read what the tool wrote; nothing here knows a tool.
"""

from __future__ import annotations

import os
import re
import shlex
import tempfile
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field, replace
from pathlib import Path

from assertiva.candidate import StageStatus
from assertiva.models import Outcome, RunEvidence, TestInvocation
from assertiva.process import CommandResult, execution_refusal, run_command
from assertiva.verification import SupportLevel

from .base import AdapterCapability

NOTHING_RAN = "no test was executed; this is not evidence of a passing suite"
IGNORED = {"node_modules", "vendor", "target", "bin", "obj", "build", "third_party", "testdata", "fixtures", "__pycache__", "venv"}
OUTPUT_LIMIT = 64 << 20


@dataclass
class Unit:
    name: str
    folder: str = ""  # relative to the project
    arguments: list[str] = field(default_factory=list)  # chosen tests or the project's own arguments
    data: object = None


@dataclass
class Read:
    """What one unit's command showed."""

    invocations: list[TestInvocation] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)  # a build that failed, a report that contradicts itself
    limitations: list[str] = field(default_factory=list)
    blocked: str | None = None  # what is missing on this machine: never a failure of the project, never a pass


def folders_with(root: Path, matches, depth: int = 6) -> list[str]:
    """Folders of the project (relative, sorted, the root as "") with a file ``matches`` accepts by its name."""
    out, pending = [], [(Path(root), 0)]
    while pending:
        folder, level = pending.pop()
        try:
            entries = list(os.scandir(folder))
        except OSError:
            continue
        if any(e.is_file() and matches(e.name) for e in entries):
            rel = folder.relative_to(root).as_posix()
            out.append("" if rel == "." else rel)
        if level < depth:
            pending += [(Path(e.path), level + 1) for e in entries
                        if e.is_dir(follow_symlinks=False) and e.name not in IGNORED and not e.name.startswith(".")]
    return sorted(out)


def files_under(root: Path, folder: str, endings: tuple[str, ...]) -> list[str]:
    """Files below a folder (relative to the root, sorted) with one of these endings, without what is installed or built."""
    out = []
    for place, folders, names in os.walk(Path(root) / folder):
        folders[:] = [f for f in folders if f not in ("node_modules", "vendor", "target", "build", "venv") and not f.startswith(".")]
        out += [(Path(place) / n).relative_to(root).as_posix() for n in names if n.endswith(endings)]
    return sorted(out)


def own_tokens(command: str, *starts: tuple[str, ...]) -> list[str] | None:
    """The words of a declared command after the tool's own; None when it is another command, or more than one."""
    try:
        tokens = shlex.split(command, posix=True)
    except ValueError:
        return None
    tokens = tokens[2:] if tokens[:2] == ["bundle", "exec"] else tokens
    if any(t in ("&&", "||", "|", ";", ">") for t in tokens):
        return None
    return next((tokens[len(s):] for s in starts if tuple(t.rsplit("/", 1)[-1] if not i else t for i, t in enumerate(tokens[:len(s)])) == s), None)


def without_options(tokens: list[str], valued: tuple[str, ...], plain: str) -> list[str]:
    """The words without the options of reports and looks: ``valued`` take the next word, ``plain`` is a pattern."""
    out, skip = [], False
    for token in tokens:
        if skip:
            skip = False
        elif token in valued:
            skip = True
        elif not re.match(plain, token):
            out.append(token)
    return out


def junit_cases(path: Path) -> tuple[list[tuple[ET.Element, TestInvocation]], list[str]]:
    """The cases of a JUnit file, each with what it says and its result, and the errors of the file."""
    from .junit import load_junit

    imported = load_junit(path)
    try:
        return list(zip(ET.parse(path).getroot().iter("testcase"), imported.invocations)), list(imported.collection_errors)
    except (OSError, ET.ParseError):
        return [], list(imported.collection_errors) or ["the JUnit file could not be read"]


def silent_tests(names: list[str]) -> list[str]:
    return [f"{len(names)} test(s) passed without making an assertion: {', '.join(names[:3])}"] if names else []


def last_lines(text: str, count: int = 3, limit: int = 400) -> str:
    return " | ".join([li.strip() for li in text.splitlines() if li.strip()][-count:])[:limit]


class NativeRunner:
    """The common life of a run. Subclasses set the names below and give ``units``, ``command`` and ``read``."""

    adapter_id = ""
    tool = ""  # as the declared checks name it
    missing = ""  # what is said when the tool is not on this machine
    variable = ""  # the environment variable that names the executable
    limits: tuple[str, ...] = ()
    environment: dict[str, str] = {}
    installed: tuple[str, ...] = ()
    copied: tuple[str, ...] = ()  # installed entries that find the project from their own address
    covers = (SupportLevel.UNSUPPORTED, "coverage is not read from this runner")

    def __init__(self, python: str | None = None, timeout_s: float = 900.0):
        self.timeout_s = timeout_s  # `python` is accepted for the common factory signature only
        self.coverage = False

    # --- given by each adapter -------------------------------------------------------------------
    def units(self, root: Path) -> list[Unit]:
        raise NotImplementedError

    def executable(self, root: Path) -> str | None:
        raise NotImplementedError

    def choose(self, root: Path, units: list[Unit], args: list[str]) -> list[Unit]:
        """The units that run for chosen tests (``file::name`` or a test file) or for a project's own arguments."""
        raise NotImplementedError

    @staticmethod
    def with_own_arguments(units: list[Unit], args: list[str]) -> list[Unit]:
        """The units a project's own arguments are for: its root when that is one, otherwise each."""
        return [Unit(u.name, u.folder, list(args)) for u in units if not u.folder] or [Unit(u.name, u.folder, list(args)) for u in units]

    @staticmethod
    def chosen_by_unit(root: Path, units: list[Unit], args: list[str]) -> list[tuple[Unit, list[tuple[str, str]]]]:
        """Each unit with its chosen tests: the file as the unit sees it, and the name ("" for the whole file)."""
        out: dict[str, tuple[Unit, list[tuple[str, str]]]] = {}
        for arg in args:
            file, _, name = arg.partition("::")
            unit = max((u for u in units if not u.folder or file.startswith(u.folder + "/")), key=lambda u: len(u.folder), default=None)
            if unit and (root / file).is_file():
                chosen = out.setdefault(unit.name, (Unit(unit.name, unit.folder), []))[1]
                chosen.append((file[len(unit.folder):].strip("/"), re.sub(r"#\d+$", "", name)))
        return list(out.values())

    def execute(self, tool: str, root: Path, unit: Unit, tmp: Path, left: float, run: RunEvidence) -> tuple[list[CommandResult], Read]:
        raise NotImplementedError

    def owns(self, test: str) -> bool:
        """Whether a selected test id is one of this runner's."""
        raise NotImplementedError

    def version(self, tool: str, root: Path) -> str:
        shown = self._command([tool, "--version"], root, 60).stdout.strip()
        return shown.splitlines()[0][:200] if shown else ""

    # --- shared ----------------------------------------------------------------------------------
    def configured(self) -> str | None:
        """The executable the variable names; "" when it names a file that is not there."""
        value = os.environ.get(self.variable)
        return (value if Path(value).is_file() else "") if value else None

    def supports(self, root: Path) -> SupportLevel:
        return SupportLevel.SUPPORTED if self.units(Path(root)) else SupportLevel.UNSUPPORTED

    def capabilities(self) -> tuple[AdapterCapability, ...]:
        s = SupportLevel.SUPPORTED
        return (AdapterCapability("native_collection", s, f"{self.tool} in every unit of the project"),
                AdapterCapability("per_test_outcomes", s, "one outcome per test the tool reports"),
                AdapterCapability("coverage", *self.covers))

    def _command(self, command: list[str], cwd: Path, timeout_s: float) -> CommandResult:
        return run_command(command, cwd, env={**os.environ, **self.environment}, timeout_s=timeout_s, output_limit=OUTPUT_LIMIT)

    def _blocked(self, reason: str, **fields) -> RunEvidence:
        return RunEvidence(adapter_id=self.adapter_id, mode="execute", status=StageStatus.BLOCKED, limitations=[reason], **fields)

    def selection_args(self, selected: list[str]) -> list[str] | None:
        """This runner's tests of a selection; None when it has none, and the suite runs whole."""
        return [s for s in selected if self.owns(s)] or None

    def run(self, root: str | Path, args: list[str] | None = None, coverage: bool = False) -> RunEvidence:
        root = Path(root)
        if refusal := execution_refusal():
            return self._blocked(refusal)
        self.coverage = coverage
        tool = self.executable(root)
        if not tool:
            return self._blocked(self.missing)
        units = self.units(root)
        chosen = units if args is None else self.choose(root, units, args)
        if not chosen:
            return self._blocked("none of the selected tests is in a unit this runner can run")
        run = RunEvidence(adapter_id=self.adapter_id, mode="execute", status=StageStatus.UNKNOWN, command=[], limitations=list(self.limits))
        run.metadata.update(provenance="ENGINE_EXECUTED", tool_version=self.version(tool, root), units=[], matrix={}, commands=[])
        deadline, blocked = time.perf_counter() + self.timeout_s, []
        with tempfile.TemporaryDirectory(prefix=f"assertiva-{self.adapter_id}-") as tmp:
            for index, unit in enumerate(chosen):
                left, key = deadline - time.perf_counter(), f"unit {unit.name}"
                if left < 1:
                    blocked.append(f"{unit.name}: not run: the time limit of {self.timeout_s:.0f}s was used before it")
                    run.metadata["matrix"][key] = "NOT_RUN"
                    continue
                place = Path(tmp) / str(index)
                place.mkdir()
                results, read = self.execute(tool, root, unit, place, left, run)
                self._keep(run, unit, results, read, blocked, left)
        run.exit_code = next((c["exit_code"] for c in run.metadata["commands"] if c["exit_code"]), 0 if run.metadata["commands"] else None)
        self._conclude(run, blocked)
        return run

    def _keep(self, run: RunEvidence, unit: Unit, results: list[CommandResult], read: Read, blocked: list[str], left: float) -> None:
        for result in results:
            run.command = run.command or list(result.command)
            run.wall_clock_s = round((run.wall_clock_s or 0) + result.duration_s, 3)
            run.metadata["commands"].append({"unit": unit.name, "folder": unit.folder or ".", "command": list(result.command),
                                             "exit_code": result.returncode, "duration_s": result.duration_s})
        ran = [i for i in read.invocations if i.outcome not in (Outcome.SKIPPED, Outcome.NOT_RUN)]
        run.metadata["units"].append({"name": unit.name, "folder": unit.folder or ".", "tests": len(read.invocations)})
        run.limitations += [li for li in read.limitations if li not in run.limitations]
        run.invocations += read.invocations
        errors = list(read.errors)
        last = results[-1] if results else None
        if last is not None and last.error:
            read.blocked = read.blocked or f"the command could not start: {last.error}"
        elif any(r.timed_out for r in results):
            errors.append(f"stopped after {left:.0f}s")
        if read.blocked and not ran and not errors:
            blocked.append(f"{unit.name}: {read.blocked}")
            run.metadata["matrix"][f"unit {unit.name}"] = "BLOCKED"
            return
        broken = errors or any(i.outcome in (Outcome.FAILED, Outcome.ERROR) for i in read.invocations)
        last = next((r for r in results if r.returncode), last)
        if last is not None and last.returncode and not broken:  # the tool says it failed and no result shows where
            errors.append(f"the command ended with code {last.returncode}: {last_lines(last.stdout + chr(10) + last.stderr) or 'no output'}")
        run.collection_errors += [f"{unit.name}: {e}" for e in errors]
        run.metadata["matrix"][f"unit {unit.name}"] = "EXECUTED" if read.invocations or errors else "NOT_RUN"
        if not read.invocations and not errors:
            run.limitations.append(f"{unit.name}: the tool found no test and still ended without an error")

    @staticmethod
    def _conclude(run: RunEvidence, blocked: list[str]) -> None:
        run.limitations += blocked
        outcomes = {i.outcome for i in run.invocations}
        ran = outcomes - {Outcome.SKIPPED, Outcome.NOT_RUN}
        if outcomes & {Outcome.FAILED, Outcome.ERROR} or run.collection_errors:
            run.status = StageStatus.FAIL
        elif blocked and not ran:
            run.status = StageStatus.BLOCKED
        elif ran and (blocked or "NOT_RUN" in run.metadata["matrix"].values()):
            run.status = StageStatus.UNKNOWN  # a unit whose tests did not run is not covered by the ones that did
        elif not ran:
            run.status = StageStatus.UNKNOWN
            run.limitations.append(NOTHING_RAN)
        else:
            run.status = StageStatus.PASS

    def installed_dependencies(self) -> tuple[str, ...]:
        return self.installed

    def copied_dependencies(self) -> tuple[str, ...]:
        return self.copied

    def dependency_folders(self, root) -> list[str]:
        return [u.folder for u in self.units(Path(root)) if u.folder] if self.installed else []

    def declared_matrix(self, root) -> dict[str, dict]:
        return {}

    def static_signals(self, root) -> dict[str, int]:
        return {}

    def static_negative_paths(self, root) -> dict[str, list[str]]:
        return {}

    def own_args(self, command: str) -> list[str] | None:
        """The arguments of a declared command of this tool, without its own report; None when they are not plain."""
        return None

    def reproduction_args(self, check) -> list[str] | None:
        if check.tool == self.tool and check.command and "${{" not in check.command:
            return self.own_args(check.command)
        return None

    def equivalent_to_default(self, args: list[str]) -> bool:
        return not args


def named(test_id: str, outcome: Outcome, *, declaration: str | None = None, parameters: str | None = None, duration_s: float | None = None,
          message: str | None = None, file: str | None = None) -> TestInvocation:
    return TestInvocation(invocation_id=test_id, declaration_id=declaration or test_id, materialization_id=test_id, parameters_id=parameters,
                          outcome=outcome, duration_s=duration_s, message=message, source_paths=(file,) if file else ())


def distinct(invocations: list[TestInvocation]) -> list[TestInvocation]:
    """Each invocation with an id of its own: a repeated one gets its position, so none hides another."""
    seen: dict[str, int] = {}
    out = []
    for item in invocations:
        seen[item.invocation_id] = count = seen.get(item.invocation_id, 0) + 1
        out.append(item if count == 1 else replace(item, invocation_id=f"{item.invocation_id}#{count}", materialization_id=f"{item.materialization_id}#{count}"))
    return out


def in_project(message: str | None, root: Path, limit: int = 1000) -> str | None:
    """A failure text with the project's files relative to it, and without the other paths of this machine."""
    from .portable_results import _ABSOLUTE

    if not message:
        return None
    for shown in {str(root), str(root.resolve()), root.as_posix(), root.resolve().as_posix()}:
        message = re.sub(re.escape(shown) + r"[\\/]", "", message, flags=re.I if os.name == "nt" else 0)
    return _ABSOLUTE.sub(lambda m: re.split(r"[\\/]", m.group())[-1] or "<path>", message.strip())[:limit]
