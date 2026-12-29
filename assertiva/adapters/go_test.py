"""Go adapter: the project's own Go runs `go test -json` in every module of the project, inside the disposable copy.

`./...` stops at the next `go.mod`, so each module is run by itself and named with its own result: a green root never
stands for a nested module that was not reached. The results are the events Go writes (`test2json`): tests, subtests,
examples and fuzz seeds, packages that did not build, panics and timeouts. The copy runs with `GOTOOLCHAIN=local` and
`GOPROXY=off`: nothing is downloaded here, and what is missing is BLOCKED, never a pass. Assertiva does not install Go;
`--prepare-env` can put the official one, and the module cache, in its own tools folder.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import tempfile
import time
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from assertiva import environment
from assertiva.candidate import StageStatus
from assertiva.models import Outcome, RunEvidence, TestInvocation
from assertiva.process import execution_refusal, run_command
from assertiva.verification import SupportLevel

from .base import AdapterCapability
from .go_project import Module, is_test_name, modules, workspace

OUTPUT_LIMIT = 256 * 1024 * 1024
FORMAT_LIMITS = ["results are the events of `go test -json`: a test and each of its subtests count as one invocation, and a test fails when a subtest fails"]
FUZZ_SEEDS_ONLY = "fuzz targets ran with their seeds only: no new input was generated"
NOTHING_RAN = "no test was executed; this is not evidence of a passing suite"
_ACTIONS = {"pass": Outcome.PASSED, "fail": Outcome.FAILED, "skip": Outcome.SKIPPED}
_FRAME_LINE = re.compile(r"^(?:fuzz: (?:elapsed|minimizing)|=== (?:RUN|PAUSE|CONT|NAME)|\s*--- (?:PASS|FAIL|SKIP|BENCH)|PASS$|FAIL$|FAIL\t|ok  \t|exit status \d+$|coverage: )")
_SITE = re.compile(r"^(?P<pad>\s*)(?P<file>[\w.-]+\.go):(?P<line>\d+): ", re.M)
_STACK = re.compile(r"^ *\t(?P<file>\S.*?\.go):(?P<line>\d+)(?: \+0x[0-9a-f]+)?\s*$", re.M)
_PLAIN = re.compile(r"^(?:FAIL|ok  |\?   )\t|^FAIL$|^# |^\S+\.go:\d+")  # what Go before 1.24 writes between the events
_NEEDS_DOWNLOAD = re.compile(r"module lookup disabled by GOPROXY=off|no required module provides package|missing go\.sum entry|cannot find module providing|"
                             r"cannot query module|dial tcp|toolchain not available|is not in std|requires go\s*>?=?\s*[\d.]+ \(running go|download go[\d.]+")
_NEWER_GO = re.compile(r"requires go\s*>=\s*(?P<wanted>[\w.]+)[^\n]*running go (?P<has>[\w.]+)")
_BENCHMARK = re.compile(r"^(?P<name>Benchmark\S*?)(?:-\d+)?\s+(?P<runs>\d+)\s+(?P<values>.*ns/op.*)$", re.M)
_MEASURE = re.compile(r"([\d.]+(?:e[+-]?\d+)?)\s+(\S+/op|MB/s)")
_CONSTRAINED = re.compile(r"^//go:build ", re.M)
_NAME_LIMIT = re.compile(r"_(?:windows|linux|darwin|unix|freebsd|netbsd|openbsd|js|wasip1|android|ios|amd64|arm64|386|arm|wasm)_test\.go$")
_FUNCTION = re.compile(r"^func ((?:Test|Example|Fuzz)\w*)\(", re.M)
_RACE = re.compile(r"WARNING: DATA RACE\n(?P<what>.*?)(?:^==================$|\Z)", re.M | re.S)
_ACCESS = re.compile(r"^\s*(?P<kind>(?:Previous )?(?:atomic )?(?:read|write)|(?:Read|Write|Atomic read|Atomic write)) at 0x[0-9a-f]+ by [^\n]*:\n(?P<frames>.*?)(?=^\s*$|\Z)", re.M | re.S | re.I)
_RACE_FRAME = re.compile(r"^\s+(?P<file>\S.*?\.go):(?P<line>\d+)(?: \+0x[0-9a-f]+)?\s*$", re.M)
_NO_RACE_HERE = re.compile(r"-race requires cgo|-race is not supported on|-race is only supported on|C compiler \"[^\"]*\" not found|ThreadSanitizer: (?:unsupported|failed to)[^\n]*")
_FAILING_INPUT = re.compile(r"Failing input written to (testdata[/\\]fuzz[/\\]\S+)")


def go_executable() -> str | None:
    """The Go to run: ASSERTIVA_GO when set (and present), the one prepared for this run, otherwise `go` on PATH."""
    configured = os.environ.get("ASSERTIVA_GO")
    if configured:
        return configured if Path(configured).is_file() else None
    prepared = environment.ACTIVE.tools.get("go") if environment.ACTIVE else None
    return prepared or shutil.which("go")


def go_environment() -> dict[str, str]:
    """The variables of a run: the installed Go only, and no download of a toolchain or a module."""
    return {**os.environ, "GOTOOLCHAIN": "local", "GOPROXY": "off"}


def go_test_args(command: str) -> list[str] | None:
    """The arguments of a `go test …` command, without `-json`, with a bound on a fuzz run that has none; None when the
    command is not a `go test`."""
    try:
        tokens = shlex.split(command or "", posix=True)
    except ValueError:
        return None
    while tokens and re.fullmatch(r"\w+=\S*", tokens[0]):
        tokens = tokens[1:]
    if tokens[:2] != ["go", "test"]:
        return None
    args = [t for t in tokens[2:] if t.lstrip("-") not in ("json", "json=true")]
    if any(re.match(r"--?fuzz(?:=|$)", a) for a in args) and not any(re.match(r"--?fuzztime(?:=|$)", a) for a in args):
        args = ["-fuzztime=10s", *args]
    return args


@dataclass
class _Package:
    name: str
    action: str | None = None
    build: str | None = None  # the output of a build that failed
    output: list[str] = field(default_factory=list)
    tests: dict[str, dict] = field(default_factory=dict)


@dataclass
class Events:
    packages: dict[str, _Package] = field(default_factory=dict)
    lost: int = 0  # lines that start as an event and are not one
    plain: list[str] = field(default_factory=list)


def read_events(text: str) -> Events:
    """The events of `go test -json`, by package and test."""
    found, builds = Events(), defaultdict(list)

    def package(name: str) -> _Package:
        return found.packages.setdefault(name, _Package(name))

    for line in text.splitlines():
        if not line.startswith("{"):
            if line.strip():
                found.plain.append(line)
            continue
        try:
            event = json.loads(line)
            action = event["Action"]
        except (ValueError, KeyError, TypeError):
            found.lost += 1
            continue
        if action == "build-output":
            builds[event.get("ImportPath", "")].append(event.get("Output", ""))
            continue
        if action == "build-fail" or not event.get("Package"):
            continue
        current = package(event["Package"])
        name = event.get("Test")
        if name is None:
            if action == "output":
                current.output.append(event.get("Output", ""))
            elif action in _ACTIONS:
                current.action = action
                if failed := event.get("FailedBuild"):
                    current.build = "".join(builds.get(failed, [])) or failed
            continue
        test = current.tests.setdefault(name, {"action": None, "elapsed": None, "output": []})
        if action == "output":
            test["output"].append(event.get("Output", ""))
        elif action in _ACTIONS:
            test["action"], test["elapsed"] = action, event.get("Elapsed")
    # Go before 1.24 reports a package that did not build as text: `FAIL	example.com/x [build failed]`
    for line in found.plain:
        if failed := re.match(r"FAIL\t(\S+) \[(build failed|setup failed)\]", line):
            broken = package(failed[1])
            broken.action, broken.build = "fail", broken.build or failed[2]
    return found


class _Sources:
    """Where each package and test of a module is, read from its files."""

    def __init__(self, root: Path, module: Module):
        self.root, self.module = root, module
        self.folders: dict[str, dict[str, list[str]]] = {}

    def folder(self, package: str) -> str | None:
        return self.module.folder_of(package.removesuffix("_test"))

    def declared(self, folder: str) -> dict[str, list[str]]:
        """test file -> the tests, fuzz targets and examples it declares."""
        if folder not in self.folders:
            found = self.folders[folder] = {}
            for path in sorted((self.root / folder).glob("*_test.go")):
                text = path.read_text(encoding="utf-8", errors="replace")
                names = [n for n in _FUNCTION.findall(text) if n != "TestMain" and any(is_test_name(n, p) for p in ("Test", "Fuzz", "Example"))]
                found[path.relative_to(self.root).as_posix()] = names
        return self.folders[folder]

    def file(self, package: str, test: str) -> str | None:
        folder = self.folder(package)
        name = test.split("/")[0]
        return next((f for f, names in self.declared(folder).items() if name in names), None) if folder is not None else None

    def expected(self, package: str) -> list[str]:
        """Test ids that this machine would run: files with a build condition, in the text or in the name, are left out."""
        folder = self.folder(package)
        if folder is None:
            return []
        return [f"{file}::{name}" for file, names in self.declared(folder).items() for name in names if name.startswith("Test")
                and not _NAME_LIMIT.search(file) and not _CONSTRAINED.search((self.root / file).read_text(encoding="utf-8", errors="replace")[:4000])]


def _project_path(path: str, root: Path) -> str | None:
    try:
        return Path(os.path.normcase(path)).resolve().relative_to(Path(os.path.normcase(str(root))).resolve()).as_posix()
    except (ValueError, OSError):
        return None


def data_races(output: str, root: Path) -> list[dict]:
    """The races one output reports: the two accesses, each with its kind and the first line of the project that made it."""
    out = []
    for race in _RACE.finditer(output):
        accesses = []
        for access in _ACCESS.finditer(race["what"]):
            frames = [(_project_path(f["file"], root), f) for f in _RACE_FRAME.finditer(access["frames"])]
            own = next((f"{rel}:{f['line']}" for rel, f in frames if rel), None)
            other = f"{frames[0][1]['file'].replace(chr(92), '/').rsplit('/', 1)[-1]}:{frames[0][1]['line']}" if frames else "?"
            accesses.append({"access": access["kind"].lower().removeprefix("previous "), "at": own or other, "in_project": bool(own)})
        if accesses and accesses not in out:
            out.append(accesses)
    return out


def _race_message(races: list[dict]) -> str:
    return "\n".join("data race: " + " and ".join(f"{a['access']} at {a['at']}" for a in race) for race in races)


def _message(output: str, folder: str | None, root: Path) -> str | None:
    """The failure text of a test: its own lines with the file as the project names it; for a panic, what was raised and
    the project's frames, the place that raised it last."""
    prefix = f"{folder}/" if folder else ""
    if panic := re.search(r"^\s*(?:testing\.go:\d+: )?(panic: [^\n]*)", output, re.M):
        frames = []
        for frame in _STACK.finditer(output[panic.end():]):
            if (rel := _project_path(frame["file"], root)) and f"{rel}:{frame['line']}" not in frames:
                frames.append(f"{rel}:{frame['line']}")
        said = re.sub(r"\s*\[recovered[^\]]*\]", "", panic[1]).strip()
        return "\n".join([said, *reversed(frames[:12])])
    lines = [line for line in output.splitlines() if line.strip() and not _FRAME_LINE.match(line)]
    text = _SITE.sub(lambda m: f"{m['pad']}{prefix}{m['file']}:{m['line']}: ", "\n".join(lines))
    return re.sub(r"^    ", "", text, flags=re.M).strip()[-4000:] or None


def benchmarks(text: str) -> dict[str, dict[str, float]]:
    """name -> its measures (`ns/op`, `B/op`, `allocs/op`, `MB/s`). Measures of this machine now, never a verdict."""
    return {m["name"]: {"runs": int(m["runs"]), **{unit: float(value) for value, unit in _MEASURE.findall(m["values"])}} for m in _BENCHMARK.finditer(text)}


def _add_races(run: RunEvidence, races: list, test: str) -> None:
    """One entry per pair of places, whichever came first, with every test that showed it."""
    known = run.metadata.setdefault("races", [])
    for race in races:
        pair = {a["at"] for a in race}
        entry = next((r for r in known if {a["at"] for a in r["accesses"]} == pair), None)
        if entry is None:
            entry = {"accesses": race, "tests": []}
            known.append(entry)
        if test not in entry["tests"]:
            entry["tests"].append(test)


def _package_run(package: _Package, sources: _Sources, run: RunEvidence, root: Path, whole: bool) -> None:
    """One package's tests and what went wrong around them, added to the run."""
    folder = sources.folder(package.name)
    started = {name.split("/")[0] for name in package.tests}
    everything = "".join(package.output)
    parents = {name.rpartition("/")[0] for name in package.tests}
    for name, test in package.tests.items():
        if is_test_name(name.split("/")[0], "Benchmark"):  # a measure, not a test
            if test["action"] == "fail":
                run.collection_errors.append(f"{package.name}: the benchmark {name} failed: {_message(''.join(test['output']), folder, root) or 'no output'}")
            continue
        outcome = _ACTIONS.get(test["action"], Outcome.ERROR)
        output = "".join(test["output"])
        message = None
        if races := data_races(output, root):
            _add_races(run, races, f"{sources.file(package.name, name) or package.name}::{name}")
        if outcome is not Outcome.PASSED:
            message = _race_message(races) or _message(output, folder, root)
            if message is None and name in parents and outcome is Outcome.FAILED:
                message = "a subtest failed"
        if test["action"] is None:
            message = message or "the test started and never ended: " + (_message(everything, folder, root) or "the test process stopped")
        file = sources.file(package.name, name)
        top = f"{file or package.name}::{name.split('/')[0]}"
        run.invocations.append(TestInvocation(
            invocation_id=f"{file or package.name}::{name}", declaration_id=top, materialization_id=top,
            parameters_id=name.partition("/")[2] or None, markers=(f"go:{package.name}",), outcome=outcome, duration_s=test["elapsed"],
            message=message, source_paths=(file,) if file else ()))
    if races := data_races(everything, root):  # outside every test: in TestMain, or in work a test left behind
        _add_races(run, races, package.name)
    if package.build is not None:
        detail = " | ".join(line.strip() for line in package.build.splitlines() if line.strip() and not line.startswith("# "))[:600]
        run.collection_errors.append(f"{package.name}: the package did not build: {detail or 'no detail was given'}")
        return
    failed = any(t["action"] == "fail" for t in package.tests.values())
    if package.action is None:
        run.collection_errors.append(f"{package.name}: the package has no result: the run stopped before it ended")
    elif package.action == "fail" and not failed:
        detail = _message(everything, folder, root) or "no output"
        run.collection_errors.append(f"{package.name}: the package failed outside its tests: {detail[:600]}")
    if whole and not (package.action == "skip" and not package.tests):
        missing = [test_id for test_id in sources.expected(package.name) if test_id.split("::")[1] not in started]
        if missing and package.action == "pass":
            run.collection_errors.append(f"{package.name}: the package passed without running {len(missing)} of its tests: {', '.join(missing[:5])}")
        elif missing:
            run.invocations += [TestInvocation(invocation_id=t, declaration_id=t, materialization_id=t, markers=(f"go:{package.name}",), outcome=Outcome.NOT_RUN,
                                               message="the test process stopped before this test", source_paths=(t.split("::")[0],)) for t in missing]


def _blocked_by(text: str) -> str | None:
    """Why the environment, not the code, stopped a run."""
    if newer := _NEWER_GO.search(text):
        return f"the project needs Go {newer['wanted']} and this machine has {newer['has']}"
    if race := _NO_RACE_HERE.search(text):
        return f"the race detector cannot run here: {race.group()} (it needs cgo and a C compiler)"
    if needs := _NEEDS_DOWNLOAD.search(text):
        line = next(li.strip() for li in text.splitlines() if needs.group() in li)
        return f"the module's dependencies are not on this machine: {line[:300]}"
    return None


def merge_profiles(profiles: list[Path], target: Path) -> bool:
    """One coverage profile out of the modules' ones; False when nothing was measured."""
    lines, mode = [], None
    for profile in profiles:
        text = profile.read_text(encoding="utf-8", errors="replace").splitlines() if profile.is_file() else []
        mode = mode or next((li for li in text if li.startswith("mode:")), None)
        lines += [li for li in text if li and not li.startswith("mode:")]
    if lines:
        target.write_text("\n".join([mode or "mode: set", *lines]) + "\n", encoding="utf-8")
    return bool(lines)


class GoTestAdapter:
    adapter_id = "go-test"
    test_languages = ("Go",)
    tool = "go test"

    def __init__(self, python: str | None = None, timeout_s: float = 900.0):
        self.timeout_s = timeout_s  # `python` is accepted for the common factory signature only

    def supports(self, root: Path) -> SupportLevel:
        return SupportLevel.SUPPORTED if any(self._tested(Path(root), m) for m in modules(root)) else SupportLevel.UNSUPPORTED

    def capabilities(self) -> tuple[AdapterCapability, ...]:
        s = SupportLevel.SUPPORTED
        return (
            AdapterCapability("native_collection", s, "go test ./... in every module of the project"),
            AdapterCapability("per_test_outcomes", s, "tests, subtests, examples and fuzz seeds from go test -json"),
            AdapterCapability("coverage", s, "statement coverage from -coverprofile; Go measures no branch coverage"),
            AdapterCapability("static_oracle_analysis", s, "the Go test facts apply to the test files"),
        )

    @staticmethod
    def _tested(root: Path, module: Module) -> bool:
        """Whether the module has a test file of its own (nested modules, `testdata` and `vendor` left out)."""
        from .go_project import IGNORED

        folders = [root / module.folder]
        while folders:
            folder = folders.pop()
            for entry in folder.iterdir():
                if entry.is_dir():
                    if entry.name not in IGNORED and not entry.name.startswith((".", "_")) and not entry.is_symlink() and not (entry / "go.mod").is_file():
                        folders.append(entry)
                elif entry.name.endswith("_test.go") and not entry.name.startswith((".", "_")):
                    return True
        return False

    def _blocked(self, reason: str, **fields) -> RunEvidence:
        return RunEvidence(adapter_id=self.adapter_id, mode="execute", status=StageStatus.BLOCKED, limitations=[reason], **fields)

    @staticmethod
    def _commands(root: Path, found: list[Module], args: list[str] | None) -> list[tuple[Module, list[str], bool]]:
        """(module, arguments, whether the whole module runs) of each command. Test ids and test files become `-run` with
        their package; anything else is a project's own arguments, run at the root module or in every module."""
        if args is None:
            return [(m, ["-count=1", "./..."], True) for m in found if GoTestAdapter._tested(root, m)]
        if not args or not all("::" in a or a.endswith("_test.go") for a in args):
            at_root = [m for m in found if not m.folder]
            return [(m, list(args), False) for m in at_root or found]
        chosen: dict[tuple[str, str], set[str]] = defaultdict(set)
        by_folder = {m.folder: m for m in found}
        for arg in args:
            file, _, test = arg.partition("::")
            module = max((m for m in found if not m.folder or file.startswith(m.folder + "/")), key=lambda m: len(m.folder), default=None)
            if module is None or not (root / file).is_file():
                continue
            folder = PurePosixPath(file).parent.as_posix().replace(".", "", 1) if "/" not in file else PurePosixPath(file).parent.as_posix()
            names = [test.split("/")[0]] if test else _Sources(root, module).declared(folder).get(file, [])
            chosen[(module.folder, folder)].update(names)
        return [(by_folder[at], ["-count=1", f"-run=^({'|'.join(sorted(names))})$", "./" + folder[len(at):].strip("/")], False)
                for (at, folder), names in sorted(chosen.items()) if names]

    @staticmethod
    def _declares(root: Path, found: list[Module], test_id: str) -> bool:
        file, _, test = test_id.partition("::")
        folder = str(PurePosixPath(file).parent)
        return any(test.split("/")[0] in _Sources(root, m).declared("" if folder == "." else folder).get(file, []) for m in found[:1])

    def selection_args(self, selected: list[str]) -> list[str] | None:
        """The Go tests of a selection; None when it has none, and the suite runs whole."""
        return [s for s in selected if s.partition("::")[0].endswith("_test.go")] or None

    def run(self, root: str | Path, args: list[str] | None = None, coverage: bool = False, race: bool = False,
            commands: list[tuple[Module, list[str], bool]] | None = None) -> RunEvidence:
        root = Path(root)
        refusal = execution_refusal()
        if refusal:
            return self._blocked(refusal)
        go = go_executable()
        if not go:
            return self._blocked("Go was not found (PATH or ASSERTIVA_GO)")
        env = go_environment()
        probe = run_command([go, "env", "GOVERSION"], root, env=env, timeout_s=60)
        found = modules(root)
        commands = commands or self._commands(root, found, args)
        if race:
            commands = [(module, ["-race", *arguments], whole) for module, arguments, whole in commands]
        if not commands:
            return self._blocked("none of the selected tests is in a Go module of the project")
        absent = [a for a in args or [] if "::" in a and not self._declares(root, found, a)]
        outside = [u for u in workspace(root) or [] if _project_path(str(root / u), root) is None]
        if outside:
            return self._blocked(f"go.work uses a folder outside the project: {', '.join(outside[:3])}")
        run = RunEvidence(adapter_id=self.adapter_id, mode="execute", status=StageStatus.UNKNOWN, command=[], limitations=list(FORMAT_LIMITS))
        if absent:
            run.limitations.append(f"{len(absent)} selected test(s) are not in the files they name: {', '.join(absent[:3])}")
        run.metadata.update(provenance="ENGINE_EXECUTED", go=(probe.stdout or "").strip(), modules=[], matrix={})
        deadline, blocked, codes, lost, text = time.perf_counter() + self.timeout_s, [], [], 0, []
        with tempfile.TemporaryDirectory(prefix="assertiva-go-") as tmp:
            profiles = []
            for index, (module, arguments, whole) in enumerate(commands):
                name = module.path
                left = deadline - time.perf_counter()
                if left < 1:
                    blocked.append(f"{name}: not run: the time limit of {self.timeout_s:.0f}s was used by the modules before it")
                    run.metadata["matrix"][f"module {name}"] = "NOT_RUN"
                    continue
                if not any(re.match(r"--?timeout\b", a) for a in arguments):  # Go stops the test itself, and says where it was
                    arguments = [f"-timeout={max(int(left - min(10, left / 10)), 1)}s", *arguments]
                if coverage:
                    profiles.append(Path(tmp) / f"{index}.out")
                    arguments = [f"-coverprofile={profiles[-1]}", *arguments]
                command = [go, "test", "-json", *arguments]
                result = run_command(command, root / module.folder, env=env, timeout_s=left, output_limit=OUTPUT_LIMIT)
                run.command = run.command or command
                run.metadata.setdefault("commands", []).append({"module": name, "folder": module.folder or ".", "command": command, "exit_code": result.returncode,
                                                                "duration_s": result.duration_s})
                run.wall_clock_s = round((run.wall_clock_s or 0) + result.duration_s, 3)
                codes.append(result.returncode)
                events, sources = read_events(result.stdout), _Sources(root, module)
                before = len(run.invocations), len(run.collection_errors)
                reason = None
                said = "\n".join([result.stderr, *events.plain, *(p.build or "" for p in events.packages.values()), *("".join(p.output) for p in events.packages.values() if p.action == "fail" and not p.tests)])
                if result.error:
                    reason = f"go test could not start: {result.error}"
                elif result.returncode != 0:
                    reason = _blocked_by(said)
                if reason and not any(p.tests for p in events.packages.values()):
                    blocked.append(f"{name}: {reason}")
                    run.metadata["matrix"][f"module {name}"] = "BLOCKED"
                else:
                    for package in events.packages.values():
                        _package_run(package, sources, run, root, whole)
                    if result.timed_out:
                        run.collection_errors.append(f"{name}: go test was stopped after {left:.0f}s")
                    if events.lost:
                        lost += events.lost
                    new = run.invocations[before[0]:]
                    broken = len(run.collection_errors) > before[1] or any(i.outcome in (Outcome.FAILED, Outcome.ERROR) for i in new)
                    if result.returncode and not broken:
                        run.collection_errors.append(f"{name}: go test ended with code {result.returncode}: {' | '.join(said.strip().splitlines()[-3:])[:400] or 'no output'}")
                        broken = True
                    if any(i.outcome is not Outcome.NOT_RUN for i in new) or f"module {name}" not in run.metadata["matrix"]:
                        run.metadata["matrix"][f"module {name}"] = "EXECUTED" if new else "NOT_RUN"
                    self._inputs(run, root, sources, events)
                text += ["".join(p.output) + "".join("".join(t["output"]) for t in p.tests.values()) for p in events.packages.values()]
                run.metadata["modules"].append({"path": name, "folder": module.folder or ".", "go": module.go, "toolchain": module.toolchain,
                                                "packages": len(events.packages), "without_tests": sum(p.action == "skip" and not p.tests for p in events.packages.values())})
            if coverage and merge_profiles(profiles, Path(tmp) / "all.out"):
                from .coverage_reports import load_coverage_report

                run.coverage = load_coverage_report(Path(tmp) / "all.out", root)
        run.exit_code = next((c for c in codes if c), codes[0] if codes else None)
        self._conclude(run, blocked, lost, " ".join(a for _, arguments, _ in commands for a in arguments), "\n".join(text))
        return run

    @staticmethod
    def _inputs(run: RunEvidence, root: Path, sources: _Sources, events: Events) -> None:
        """A failing input that fuzzing wrote in the copy is kept in the evidence: the copy is removed."""
        for package in events.packages.values():
            for written in _FAILING_INPUT.findall("".join([*package.output, *("".join(t["output"]) for t in package.tests.values())])):
                rel = "/".join(filter(None, (sources.folder(package.name), written.replace("\\", "/"))))
                if (root / rel).is_file():
                    run.metadata.setdefault("fuzz_inputs", {})[rel] = (root / rel).read_text(encoding="utf-8", errors="replace")[:4000]

    @staticmethod
    def _conclude(run: RunEvidence, blocked: list[str], lost: int, arguments: str, text: str) -> None:
        """The status of the whole: green only when every module ran, every package ended and some test passed."""
        run.limitations += blocked
        outcomes = {i.outcome for i in run.invocations}
        ran = outcomes - {Outcome.SKIPPED, Outcome.NOT_RUN}
        if re.search(r"(?:^|\s)--?race\b", arguments):
            run.metadata["race"] = True
            for entry in run.metadata.get("races", []):
                entry["tests"].sort()
        if re.search(r"--?fuzz\b", arguments):
            from .go_deep import progress

            run.metadata["fuzzing"] = progress(text)
        if measured := benchmarks(text):
            run.metadata["benchmarks"] = measured
        if any(i.declaration_id.split("::")[1].startswith("Fuzz") for i in run.invocations) and not re.search(r"--?fuzz\b", arguments):
            run.limitations.append(FUZZ_SEEDS_ONLY)
        if lost:
            run.limitations.append(f"{lost} line(s) of the output of go test could not be read: some results may be missing")
        if outcomes & {Outcome.FAILED, Outcome.ERROR} or run.collection_errors:
            run.status = StageStatus.FAIL
        elif blocked:
            run.status = StageStatus.BLOCKED if not ran else StageStatus.UNKNOWN
        elif lost or not ran:
            run.status = StageStatus.UNKNOWN
            if not ran:
                run.limitations.append(NOTHING_RAN)
        else:
            run.status = StageStatus.PASS

    def installed_dependencies(self) -> tuple[str, ...]:
        return ()  # `vendor` is part of the project and is copied

    def declared_matrix(self, root) -> dict[str, dict]:
        """The lowest Go the project's root module declares."""
        module = next(iter(modules(root)), None)
        version = re.match(r"\d+\.\d+", module.go or "") if module else None
        place = "/".join(filter(None, (module.folder, "go.mod"))) if module else ""
        return {"go": {"values": [version.group()], "source": f"{place} go {module.go}"}} if version else {}

    def static_signals(self, root) -> dict[str, int]:
        return {}

    def static_negative_paths(self, root) -> dict[str, list[str]]:
        return {}

    def reproduction_args(self, check) -> list[str] | None:
        """Arguments of a declared `go test …` step."""
        if check.tool == self.tool and check.command and "${{" not in check.command:
            return go_test_args(check.command)
        return None

    def equivalent_to_default(self, args: list[str]) -> bool:
        return [a for a in args if a not in ("-count=1", "-v")] == ["./..."]
