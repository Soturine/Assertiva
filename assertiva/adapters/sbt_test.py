"""sbt (Scala, and Java in the same build): `sbt test`, read from the JUnit files sbt writes for every framework.

Only the files of this run are read. sbt is offline: a build whose sbt or libraries are not in the caches of this machine is
BLOCKED. A suite that could not be created has no file; the totals sbt prints show it.
"""

from __future__ import annotations

import os
import re
import shutil
from functools import cached_property
from pathlib import Path

from assertiva.models import Outcome, RunEvidence
from assertiva.verification import SupportLevel

from .native_run import NativeRunner, Read, Unit, distinct, files_under, folders_with, in_project, junit_cases, last_lines, named, own_tokens

_COLOR = re.compile(r"\x1b\[[0-9;]*m")
_TYPE = re.compile(r"^[ \t]*(?:(?:final|public|abstract|sealed|open|case)\s+)*(?:class|object)\s+(\w+)", re.M)
_PACKAGE = re.compile(r"^\s*package\s+([\w.]+)", re.M)
_TOTALS = re.compile(r"(?:Passed|Failed|Error): Total \d+, Failed (\d+), Errors (\d+), Passed \d+", re.I)
_MISSING = re.compile(r"Error downloading [^\n]*|ResolveException[^\n]*|download error: [^\n]*|Could not (?:retrieve|find) sbt [^\n]*|not found: https?://[^\n]*|"
                      r"No java installations? (?:was|were) (?:detected|found)[^\n]*|java: command not found|JAVA_HOME[^\n]*not[^\n]*")


class Sources:
    def __init__(self, root: Path, folder: str = ""):
        self.root, self.folder = root, folder

    @cached_property
    def files(self) -> dict[str, list[tuple[str, str]]]:
        out: dict[str, list[tuple[str, str]]] = {}
        for rel in files_under(self.root, self.folder, (".scala", ".java")):
            if re.search(r"(?:^|/)(?:test|it)\w*/|[tT]ests?/", rel):
                text = (self.root / rel).read_text(encoding="utf-8", errors="replace")
                package = ".".join(_PACKAGE.findall(text))
                for name in _TYPE.findall(text):
                    out.setdefault(name, []).append((package, rel))
        return out

    def find(self, full: str) -> str:
        package, _, name = full.rpartition(".")
        places = self.files.get(name.partition("$")[0], [])
        return next((rel for p, rel in places if p == package), places[0][1] if len(places) == 1 else "")


def read_reports(paths: list[Path], root: Path, sources: Sources) -> Read:
    read = Read()
    for path in sorted(paths):
        cases, errors = junit_cases(path)
        read.errors += [e for e in errors if e not in read.errors]
        for case, seen in cases:
            owner = case.get("classname") or ""
            file, name = sources.find(owner), " ".join(_COLOR.sub("", case.get("name") or "").split())
            shown = f"{owner.rpartition('.')[2] if file else owner}.{name}"
            read.invocations.append(named(f"{file}::{shown}" if file else shown, seen.outcome, duration_s=max(seen.duration_s or 0, 0),
                                          message=in_project(_COLOR.sub("", seen.message or ""), root), file=file or None))
    read.invocations = distinct(read.invocations)
    return read


class SbtTestAdapter(NativeRunner):
    adapter_id = "sbt-test"
    test_languages = ("Java, Kotlin, Scala or Groovy",)
    tool = "sbt"
    missing = "sbt was not found (PATH or ASSERTIVA_SBT)"
    variable = "ASSERTIVA_SBT"
    limits = ("results are the JUnit files sbt writes: a test is its file, class and name, and the same test on another platform or Scala version is numbered",)
    environment = {"NO_COLOR": "1"}
    covers = (SupportLevel.UNSUPPORTED, "a Cobertura report of sbt-scoverage can be imported")

    def executable(self, root: Path) -> str | None:
        configured = self.configured()
        return shutil.which("sbt") if configured is None else configured or None

    def units(self, root: Path) -> list[Unit]:
        found = folders_with(Path(root), lambda n: n == "build.sbt")
        return [Unit(f or "project", f) for f in found if not any(f != o and f.startswith(f"{o}/" if o else "") for o in found)]

    def owns(self, test: str) -> bool:
        return test.partition("::")[0].endswith(".scala")

    def choose(self, root: Path, units: list[Unit], args: list[str]) -> list[Unit]:
        if not args or not all(self.owns(a) for a in args):
            return self.with_own_arguments(units, args)
        for unit, tests in (out := self.chosen_by_unit(root, units, args)):
            classes: dict[str, None] = {}
            for file in dict.fromkeys(file for file, _ in tests):
                text = (root / unit.folder / file).read_text(encoding="utf-8", errors="replace")
                classes.update({".".join([*_PACKAGE.findall(text), name]): None for name in _TYPE.findall(text)})
            unit.arguments = [f"testOnly {' '.join(classes)}"]
        return [unit for unit, _ in out]

    def version(self, tool: str, root: Path) -> str:
        return ""  # `sbt --version` may download the version it names

    @staticmethod
    def _wanted(folder: Path) -> str:
        """The sbt version the build asks for."""
        try:
            wanted = re.search(r"^\s*sbt\.version\s*=\s*(\S+)", (folder / "project/build.properties").read_text(encoding="utf-8"), re.M)
        except OSError:
            return ""
        return wanted[1] if wanted else ""

    @staticmethod
    def _absent(wanted: str) -> bool:
        """Whether the launcher would download this version."""
        settings = " ".join(os.environ.get(n, "") for n in ("SBT_OPTS", "JAVA_OPTS", "JAVA_TOOL_OPTIONS"))
        if not wanted or "sbt.boot" in settings or "sbt.global" in settings or "sbt-boot" in settings:
            return False
        return not any((Path.home() / ".sbt/boot").glob(f"scala-*/org.scala-sbt/sbt/{wanted}"))

    def execute(self, tool: str, root: Path, unit: Unit, tmp: Path, left: float, run: RunEvidence):
        folder, marker = root / unit.folder, tmp / "started"
        if self._absent(wanted := self._wanted(folder)):
            return [], Read(blocked=f"sbt {wanted}, the version of the build, is not on this machine")
        whole = "test" if re.match(r"[01]\.", wanted or "1.") else "testFull"  # since sbt 2 `test` leaves out what its cache says passed
        marker.write_text("", encoding="utf-8")
        result = self._command([tool, "--batch", "-Dsbt.color=false", "-Dsbt.supershell=false", "-Dsbt.offline=true", *(unit.arguments or [whole])], folder, left)
        said, since = _COLOR.sub("", result.stdout + "\n" + result.stderr), marker.stat().st_mtime_ns
        paths = [p for p in folder.rglob("test-reports/*.xml") if p.stat().st_mtime_ns >= since]
        read = read_reports(paths, root, Sources(root, unit.folder))
        lost = sum(int(errors) for _, errors in _TOTALS.findall(said)) - sum(i.outcome is Outcome.ERROR for i in read.invocations)
        if lost > 0:
            read.errors.append(f"sbt counts {lost} error(s) that no result shows: {in_project(last_lines(said), root)}")
        if result.returncode and not read.invocations and not read.errors:
            if found := _MISSING.search(said):
                return [result], Read(blocked=f"what the sbt build needs is not on this machine: {in_project(found.group(), root, 240)}")
            errors = [e.strip() for e in re.findall(r"^\[error\] +(?:-- )?([^\n]*\.(?:scala|java|sbt):\d+[^\n]*)", said, re.M)]
            read.errors.append(f"the build did not reach the tests: {in_project(' | '.join(errors[:3]) or last_lines(said), root, 500)}")
        return [result], read

    def own_args(self, command: str) -> list[str] | None:
        tokens = own_tokens(command, ("sbt",))
        plain = [t for t in tokens or [] if not t.startswith("-") and t != "clean"]
        if len(plain) != 1:
            return None
        return [] if plain == ["test"] else plain if re.fullmatch(r"(?:[\w-]+/)?(?:test|testOnly .+)", plain[0]) else None
