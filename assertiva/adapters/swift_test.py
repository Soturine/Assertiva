"""Swift packages: `swift test`, XCTest read from its text and Swift Testing from the JUnit file it writes.

The JUnit file SwiftPM writes for XCTest exists only in parallel runs and shows a skipped test as a passed one, so the text is
read: a test that started and did not end is an error (a crash ends the whole process). Git may not reach the network
during a run: packages that are not in the cache of this machine are BLOCKED.
"""

from __future__ import annotations

import re
import shutil
from functools import cached_property
from pathlib import Path

from assertiva.models import Outcome, RunEvidence
from assertiva.verification import SupportLevel

from .native_run import NativeRunner, Read, Unit, distinct, files_under, folders_with, in_project, junit_cases, last_lines, named, own_tokens, without_options

# Linux: 'ShippingTests.testOldFee'; Apple: '-[ShopTests.ShippingTests testOldFee]'
_CASE = re.compile(r"Test Case '(?:-\[)?(?P<owner>[\w.]+)[. ](?P<name>\w+)\]?' (?P<what>started|passed|failed|skipped)(?:[^(\n]*\((?P<time>[\d.]+) seconds\))?")
_SAID = re.compile(r"^(?P<place>[^\n]+?:\d+): (?:error: )?(?:-\[)?[\w.]+[. ]\w+\]? : (?P<text>.*)$", re.M)
_TYPE = re.compile(r"\b(?:class|struct|actor|enum|extension)\s+([\w.]+)")
_FUNCTION = re.compile(r"\bfunc\s+(`[^`]+`|\w+)")
_NO_PACKAGES = re.compile(r"transport '\w+' not allowed|Failed to clone repository|failed to fetch|Couldn.t (?:update repository|fetch)|Could not resolve host|"
                          r"no such module 'XCTest'|unable to find utility \"xctest\"|is using Swift tools version [^\n]* but the installed version is [^\n]*")
_STATES = {"passed": Outcome.PASSED, "failed": Outcome.FAILED, "skipped": Outcome.SKIPPED}


class Sources:
    """Where the types and functions of the test targets are written."""

    def __init__(self, root: Path, folder: str = ""):
        self.root, self.folder = root, folder

    @cached_property
    def files(self) -> list[tuple[str, set[str], set[str]]]:
        out = []
        for rel in files_under(self.root, self.folder, (".swift",)):
            text = (self.root / rel).read_text(encoding="utf-8", errors="replace")
            if "XCTest" in text or "Testing" in text or "Tests/" in rel:
                out.append((rel, {t.rpartition(".")[2] for t in _TYPE.findall(text)}, {f.strip("`") for f in _FUNCTION.findall(text)}))
        return out

    def find(self, module: str, owner: str, name: str) -> str:
        near = [f for f in self.files if f"/{module}/" in f"/{f[0]}"] if module else []
        for files in filter(None, (near, self.files)):
            both = [f[0] for f in files if name in f[2] and (not owner or owner in f[1])] or [f[0] for f in files if owner and owner in f[1]]
            if both:
                return both[0]
        return ""


def _add(read: Read, sources: Sources, module: str, owner: str, name: str, outcome: Outcome, **fields) -> None:
    file = sources.find(module, owner.rpartition(".")[2], name.partition("(")[0].strip("`"))
    shown = ".".join(filter(None, (owner, name.removesuffix("()"))))
    read.invocations.append(named(f"{file}::{shown}" if file else ".".join(filter(None, (module, shown))), outcome, file=file or None, **fields))


def read_xctest(text: str, root: Path, sources: Sources) -> Read:
    read, going, at = Read(), None, 0
    for found in _CASE.finditer(text):
        module, _, owner = found["owner"].rpartition(".")
        if found["what"] == "started":
            if going:
                read.errors.append(f"{'.'.join(going)}: started and has no result")
            going, at = (owner, found["name"]), found.end()
            continue
        said = "\n".join(f"{m['text'].strip()}\n{m['place']}" for m in _SAID.finditer(text, at, found.start()))
        _add(read, sources, module, owner, found["name"], _STATES[found["what"]], duration_s=float(found["time"] or 0),
             message=in_project(said.replace("Test skipped - ", ""), root))
        going = None
    if going:
        read.errors.append(f"{'.'.join(going)}: started and has no result: the process ended in it, and the XCTest tests after it did not run")
    elif read.invocations and not re.search(r"Executed \d+ tests?, with", text[at:]):
        read.errors.append("XCTest ended before it finished: the tests after the last result did not run")
    return read


def read_testing(path: Path, root: Path, sources: Sources) -> Read:
    cases, errors = junit_cases(path)
    read = Read(errors=errors)
    for case, seen in cases:
        module, _, kind = (case.get("classname") or "").partition(".")
        _add(read, sources, module, kind.replace("/", "."), case.get("name") or "", seen.outcome, duration_s=seen.duration_s, message=in_project(seen.message, root))
    return read


class SwiftTestAdapter(NativeRunner):
    adapter_id = "swift-test"
    test_languages = ("Swift",)
    tool = "swift test"
    missing = "Swift was not found (PATH or ASSERTIVA_SWIFT)"
    variable = "ASSERTIVA_SWIFT"
    limits = ("results are the text of XCTest and the JUnit file of Swift Testing, where a parameterized test is one result",
              "only Swift packages run (`swift test`); the test targets of an Xcode project need `xcodebuild` and its result imported")
    environment = {"GIT_ALLOW_PROTOCOL": "file", "GIT_TERMINAL_PROMPT": "0"}
    covers = (SupportLevel.UNSUPPORTED, "an LCOV report of llvm-cov can be imported")

    def executable(self, root: Path) -> str | None:
        configured = self.configured()
        return shutil.which("swift") if configured is None else configured or None

    def units(self, root: Path) -> list[Unit]:
        root = Path(root)
        return [Unit(f or "project", f) for f in folders_with(root, lambda n: n == "Package.swift")
                if ".testTarget(" in (root / f / "Package.swift").read_text(encoding="utf-8", errors="replace")]

    def owns(self, test: str) -> bool:
        return test.partition("::")[0].endswith(".swift")

    def choose(self, root: Path, units: list[Unit], args: list[str]) -> list[Unit]:
        if not args or not all(self.owns(a) for a in args):
            return self.with_own_arguments(units, args)
        for unit, tests in (out := self.chosen_by_unit(root, units, args)):
            wanted: dict[str, None] = {}
            for file, name in tests:
                owner, _, test = name.partition("(")[0].rpartition(".")
                if name:
                    wanted[(re.escape(owner).replace(r"\.", "[./]") + "/" if owner else "") + re.escape(test) + r"(?:\(|$)"] = None
                else:
                    text = (root / unit.folder / file).read_text(encoding="utf-8", errors="replace")
                    wanted.update({f"{re.escape(kind)}/": None for kind in _TYPE.findall(text)})
            unit.arguments = ["--filter", f"(?:^|[./])(?:{'|'.join(wanted)})"]
        return [unit for unit, _ in out]

    def execute(self, tool: str, root: Path, unit: Unit, tmp: Path, left: float, run: RunEvidence):
        result = self._command([tool, "test", "--xunit-output", str(tmp / "results.xml"), *unit.arguments], root / unit.folder, left)
        said, testing = result.stdout + "\n" + result.stderr, tmp / "results-swift-testing.xml"
        sources = Sources(root, unit.folder)
        read = read_xctest(said, root, sources)
        if testing.is_file():
            other = read_testing(testing, root, sources)
            read.invocations, read.errors = read.invocations + other.invocations, read.errors + other.errors
        elif "Test run started." in said:
            read.errors.append("Swift Testing started and wrote no results: its tests are not known")
        read.invocations = distinct(read.invocations)
        if result.returncode and not read.invocations and not read.errors:
            if found := _NO_PACKAGES.search(said):
                return [result], Read(blocked=f"what the Swift package needs is not on this machine: {in_project(found.group(), root, 240)}")
            errors = list(dict.fromkeys(m.strip() for m in re.findall(r"^[^\n|]*\berror: [^\n]+", said, re.M)))
            read.errors.append(f"the package did not build: {in_project(' | '.join(errors[:3]) or last_lines(said), root, 500)}")
        return [result], read

    def own_args(self, command: str) -> list[str] | None:
        tokens = own_tokens(command, ("swift", "test"))
        return None if tokens is None else without_options(
            tokens, ("--xunit-output",), r"--(?:xunit-output=|parallel$|enable-code-coverage$|quiet$|verbose$)|-[vq]$")
