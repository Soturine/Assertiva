"""Pest (PHP): the project's own `vendor/bin/pest`, read from its JUnit log.

Pest writes a test by its description, and a PHPUnit class it runs by a prettified name: the class and the method are found
again in the project's files. A test that passed without an assertion is said, as for PHPUnit.
"""

from __future__ import annotations

import re
from functools import cached_property
from pathlib import Path

from assertiva.models import Outcome, RunEvidence

from .native_run import Read, Unit, distinct, files_under, folders_with, in_project, junit_cases, last_lines, named, silent_tests
from .phpunit import CONFIGURATIONS, PhpUnitAdapter, uses_pest, why_blocked

_ROW = re.compile(r"^(?P<name>.*?) with data set (?P<row>#\d+|\".*\")$", re.S)
_ROW_NAME = re.compile(r'^"(?:dataset "([^"]*)"|(.*))"$', re.S)
_CLASS = re.compile(r"^[ \t]*(?:(?:final|abstract|readonly)\s+)*class\s+(\w+)", re.M)
_METHOD = re.compile(r"\bfunction\s+(\w+)\s*\(")


def _plain(name: str) -> str:
    return re.sub(r"[\W_]", "", re.sub(r"^test", "", name, flags=re.I)).lower()


class Classes:
    """The PHPUnit classes of a project and their methods, read when a log first names one."""

    def __init__(self, root: Path, folder: str):
        self.root, self.folder = root, folder

    @cached_property
    def files(self) -> dict[str, list[tuple[str, list[str]]]]:
        out: dict[str, list[tuple[str, list[str]]]] = {}
        for rel in files_under(self.root, self.folder, (".php",)):
            text = (self.root / rel).read_text(encoding="utf-8", errors="replace")
            for name in _CLASS.findall(text):
                out.setdefault(name, []).append((rel, _METHOD.findall(text)))
        return out

    def find(self, full: str, shown: str) -> tuple[str, str]:
        """The file (or "") and the method a prettified name stands for (the name as shown when it is not one method)."""
        names = full.replace("/", "\\").split("\\")
        places = self.files.get(names[-1], [])
        near = [p for p in places if names[:-1] and p[0].lower().endswith("/".join(names[-2:]).lower() + ".php")]
        for rel, methods in (near or places)[:1] if near or len(places) == 1 else []:
            same = sorted({m for m in methods if _plain(m) == _plain(shown)})
            same = [m for m in same if m.lower().startswith("test")] or same  # its data provider often has the same words
            return rel, same[0] if len(same) == 1 else shown
        return "", shown


def read_log(path: Path, root: Path, folder: str = "") -> Read:
    cases, errors = junit_cases(path)
    read, silent, classes = Read(errors=errors), [], Classes(root, folder)
    for case, seen in cases:
        name, row = case.get("name") or "", None
        if found := _ROW.match(name):
            name, row = found["name"], _ROW_NAME.sub(lambda m: m[1] if m[1] is not None else m[2], found["row"])
        file = (in_project(case.get("file") or "", root) or "").replace("\\", "/").partition("::")[0]
        if file.endswith(".php"):
            file, declaration = "/".join(filter(None, (folder, file))), name
        else:  # a class of PHPUnit
            owner = case.get("class") or (case.get("classname") or "").replace(".", "\\")
            file, method = classes.find(owner, name)
            declaration = f"{owner.rpartition(chr(92))[2]}::{method}"
        declaration = f"{file}::{declaration}" if file else declaration
        message = in_project(seen.message, root)
        read.invocations.append(named(f"{declaration}[{row}]" if row else declaration, seen.outcome, declaration=declaration, parameters=row,
                                      duration_s=seen.duration_s, message=message.removeprefix(name) if message else None, file=file or None))
        if seen.outcome is Outcome.PASSED and case.get("assertions") == "0":
            silent.append(declaration)
    read.invocations = distinct(read.invocations)
    read.limitations += silent_tests(silent)
    return read


class PestAdapter(PhpUnitAdapter):
    adapter_id = "pest"
    tool = "pest"
    limits = ("results are Pest's JUnit log: each row of a dataset counts as one invocation",)
    copied = (*PhpUnitAdapter.copied, "vendor/pestphp/pest")

    def units(self, root: Path) -> list[Unit]:
        return [Unit(f or "project", f) for f in folders_with(Path(root), lambda n: n in CONFIGURATIONS) if uses_pest(Path(root) / f)]

    def choose(self, root: Path, units: list[Unit], args: list[str]) -> list[Unit]:
        if not args or not all(self.owns(a) for a in args):
            return self.with_own_arguments(units, args)
        for unit, tests in (out := self.chosen_by_unit(root, units, args)):
            names = sorted({re.escape(re.sub(r"\[[^\[]*\]$", "", name)).replace("/", r"\/") for _, name in tests})
            unit.arguments = (["--filter", rf"/(?:^|::|\\)(?:{'|'.join(names)})(?: with data set .*)?$/"] if all(names)
                              else list(dict.fromkeys(file for file, _ in tests)))
        return [unit for unit, _ in out]

    def execute(self, tool: str, root: Path, unit: Unit, tmp: Path, left: float, run: RunEvidence):
        folder, log = root / unit.folder, tmp / "junit.xml"
        pest = folder / "vendor/bin/pest"
        if not pest.is_file():
            return [], Read(blocked="Pest is not installed in the project (vendor/bin/pest)")
        result = self._command([tool, str(pest), "--log-junit", str(log), "--colors=never", *unit.arguments], folder, left)
        said = result.stdout + "\n" + result.stderr
        if not log.is_file() or not log.read_bytes().strip():
            if reason := why_blocked(said):
                return [result], Read(blocked=reason)
            return [result], Read(errors=[f"Pest wrote no results: {in_project(last_lines(said, 6), root)}"] if result.returncode else [])
        return [result], read_log(log, root, unit.folder)
