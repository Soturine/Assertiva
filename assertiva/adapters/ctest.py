"""CTest: the C and C++ tests a CMake project declares, built outside the project and read from CTest's JUnit report.

CTest knows commands, not test cases: with `gtest_discover_tests` or `catch_discover_tests` each case is a test of its own, with
`add_test` a whole program is one. Nothing is downloaded: `FetchContent` works disconnected, and what is missing is BLOCKED.
"""

from __future__ import annotations

import os
import re
import shlex
import shutil
import xml.etree.ElementTree as ET
from dataclasses import replace
from pathlib import Path

from assertiva.models import Outcome, RunEvidence
from assertiva.verification import SupportLevel

from .junit import PRODUCED_OUTSIDE, load_junit
from .native_run import NativeRunner, Read, Unit, distinct, folders_with, in_project, last_lines

_DECLARES = re.compile(r"\b(?:enable_testing|add_test|\w+_discover_tests|gtest_add_tests)\s*\(|include\s*\(\s*CTest\s*\)", re.I)
_PROJECT = re.compile(r"^\s*project\s*\(", re.M | re.I)
_BLOCKED = (
    (re.compile(r"unable to find a build program|CMAKE_\w+_COMPILER not set|No CMAKE_\w+_COMPILER could be found|could not find any instance of Visual Studio", re.I),
     "a compiler or build program is not on this machine"),
    (re.compile(r"Could not find a package configuration|Could NOT find \w+|FETCHCONTENT\w*DISCONNECTED|Could not find a configuration file", re.I),
     "a library of the project is not on this machine"),
    (re.compile(r"CMake \S+ or higher is required|unrecognized version", re.I), "the project needs a newer CMake"),
)
_BANNER = re.compile(r"^(?:Running main\(\)|Note: Google Test filter|\[[-= ]|\[ RUN|\[ +(?:OK|PASSED|FAILED)|\s*\d+ FAILED TEST|\s*$)")


def cmake_executable() -> str | None:
    """The CMake to run: ASSERTIVA_CMAKE when set (and present), otherwise `cmake` on PATH; `ctest` is the one beside it."""
    configured = os.environ.get("ASSERTIVA_CMAKE")
    if configured:
        return configured if Path(configured).is_file() else None
    return shutil.which("cmake")


class CTestAdapter(NativeRunner):
    adapter_id = "ctest"
    test_languages = ("C or C++",)
    tool = "ctest"
    missing = "CMake was not found (PATH or ASSERTIVA_CMAKE)"
    variable = "ASSERTIVA_CMAKE"
    limits = ("results are CTest's: a program added with add_test is one test, whatever number of cases it has inside",)
    environment = {"CLICOLOR": "0", "NO_COLOR": "1"}
    covers = (SupportLevel.UNSUPPORTED, "CTest measures no coverage; an LCOV or Cobertura report can be imported")

    def executable(self, root: Path) -> str | None:
        return cmake_executable()

    def units(self, root: Path) -> list[Unit]:
        folders = folders_with(Path(root), lambda n: n == "CMakeLists.txt")
        texts = {f: (Path(root) / f / "CMakeLists.txt").read_text(encoding="utf-8", errors="replace") for f in folders}
        out: list[Unit] = []
        for folder in folders:
            if any(not u.folder or folder.startswith(u.folder + "/") for u in out) or not _PROJECT.search(texts[folder]):
                continue
            below = [t for f, t in texts.items() if f == folder or not folder or f.startswith(folder + "/")]
            if any(_DECLARES.search(re.sub(r"#[^\n]*", "", t)) for t in below):
                found = re.search(r"\bproject\s*\(\s*([\w.-]+)", texts[folder], re.I)
                out.append(Unit(found[1] if found else folder or "project", folder))
        return out

    def owns(self, test: str) -> bool:
        return False  # CTest names no source file

    def choose(self, root: Path, units: list[Unit], args: list[str]) -> list[Unit]:
        return [Unit(u.name, u.folder, list(args)) for u in units]

    def execute(self, tool: str, root: Path, unit: Unit, tmp: Path, left: float, run: RunEvidence):
        source, build, report = root / unit.folder, tmp / "build", tmp / "junit.xml"
        generator = ["-G", "Ninja"] if os.name != "nt" and not os.environ.get("CMAKE_GENERATOR") and not shutil.which("make") and shutil.which("ninja") else []
        configured = self._command([tool, "-S", str(source), "-B", str(build), *generator, "-DBUILD_TESTING=ON", "-DFETCHCONTENT_FULLY_DISCONNECTED=ON"], source, left)
        if configured.returncode or configured.error or configured.timed_out:
            return [configured], self._failed(configured, root, "the project did not configure")
        left = max(left - configured.duration_s, 1)
        built = self._command([tool, "--build", str(build), "--config", "Debug", "--parallel", str(max((os.cpu_count() or 2) // 2, 1))], source, left)
        if built.returncode or built.error or built.timed_out:
            return [configured, built], self._failed(built, root, "the project did not build")
        ctest = Path(tool).with_name("ctest" + Path(tool).suffix)
        ran = self._command([str(ctest if ctest.is_file() else shutil.which("ctest") or "ctest"), "--test-dir", str(build), "-C", "Debug", "--output-junit", str(report),
                             "--timeout", str(max(int(left - built.duration_s), 1)), *unit.arguments], source, max(left - built.duration_s, 1))
        if not report.is_file():
            old = "Unknown argument" in ran.stderr + ran.stdout or "--test-dir" in ran.stderr
            return [configured, built, ran], Read(blocked="this CTest writes no JUnit report (it needs CMake 3.21 or newer)" if old else None)
        return [configured, built, ran], self._report(report, root)

    @staticmethod
    def _failed(result, root: Path, what: str) -> Read:
        text = result.stdout + "\n" + result.stderr
        for pattern, reason in _BLOCKED:
            if found := pattern.search(text):
                line = next(li.strip() for li in text.splitlines() if found.group().splitlines()[0] in li)
                return Read(blocked=f"{reason}: {in_project(line, root, 240)}")
        errors = [li.strip() for li in text.splitlines() if re.search(r"\berror\b", li, re.I)]
        return Read(errors=[f"{what}: {in_project(' | '.join(errors[:3]), root, 500) or last_lines(text)}"])

    @staticmethod
    def _report(report: Path, root: Path) -> Read:
        run = load_junit(report)
        said = {case.get("name"): case.findtext("system-out") or "" for case in ET.parse(report).getroot().iter("testcase")}
        out = []
        for item in run.invocations:
            name = item.invocation_id.rpartition("::")[2]
            message = item.message
            if item.outcome in (Outcome.FAILED, Outcome.ERROR):
                shown = "\n".join(li for li in said.get(name, "").splitlines() if not _BANNER.match(li))
                message = in_project(shown or message, root)
            out.append(replace(item, invocation_id=name, declaration_id=name, materialization_id=name, message=message))
        return Read(distinct(out), list(run.collection_errors), [li for li in run.limitations if "counts" in li and li != PRODUCED_OUTSIDE])

    def own_args(self, command: str) -> list[str] | None:
        try:
            tokens = shlex.split(command, posix=True)
        except ValueError:
            return None
        if not tokens or tokens[0].rsplit("/", 1)[-1] != "ctest" or any(t in ("&&", "||", "|", ";", ">") for t in tokens):
            return None
        out, skip = [], False
        for token in tokens[1:]:
            if skip:
                skip = False
            elif token in ("--test-dir", "-C", "--build-config", "--output-junit", "--preset", "-j", "--parallel"):
                skip = True
            elif token not in ("--output-on-failure", "-V", "-VV", "--verbose") and not re.match(r"-j\d+$|--(?:test-dir|output-junit|preset|parallel)=", token):
                out.append(token)
        return out
