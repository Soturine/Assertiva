"""PHPUnit (PHP): the project's own `vendor/bin/phpunit`, or one on PATH, read from its JUnit log.

The log says how many assertions each test made: one that passed with none is said, because PHPUnit only calls it risky and
still ends with code 0. Assertiva runs no Composer: a project whose dependencies are not installed is BLOCKED.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import xml.etree.ElementTree as ET
from pathlib import Path

from assertiva.models import Outcome, RunEvidence
from assertiva.verification import SupportLevel

from .junit import load_junit
from .native_run import NativeRunner, Read, Unit, distinct, folders_with, in_project, last_lines, named

CONFIGURATIONS = ("phpunit.xml", "phpunit.xml.dist", "phpunit.dist.xml")
_ROW = re.compile(r"^(?P<name>\w+) with data set (?P<row>.*)$", re.S)


def phpunit_executable(folder: Path) -> str | None:
    """The PHPUnit to run: ASSERTIVA_PHPUNIT when set (and present), the project's own, otherwise `phpunit` on PATH."""
    configured = os.environ.get("ASSERTIVA_PHPUNIT")
    if configured:
        return configured if Path(configured).is_file() else None
    own = folder / "vendor/bin/phpunit"
    return str(own) if own.is_file() else shutil.which("phpunit")


def read_log(path: Path, root: Path) -> Read:
    imported = load_junit(path)
    read, silent = Read(errors=list(imported.collection_errors)), []
    try:
        report = ET.parse(path).getroot()
    except ET.ParseError:
        return Read(errors=["the JUnit log of PHPUnit could not be read"])
    for case, seen in zip(report.iter("testcase"), imported.invocations):
        file = in_project(case.get("file") or "", root) or ""
        name, row = case.get("name") or "", None
        if found := _ROW.match(name):
            name, row = found["name"], found["row"]
        owner = (case.get("class") or case.get("classname") or "").rpartition("\\")[2]
        declaration = "::".join(filter(None, (file.replace("\\", "/"), owner, name)))
        read.invocations.append(named(f"{declaration}[{row}]" if row else declaration, seen.outcome, declaration=declaration, parameters=row, duration_s=seen.duration_s,
                                      message=in_project(seen.message, root), file=file.replace("\\", "/") or None))
        if seen.outcome is Outcome.PASSED and case.get("assertions") == "0":
            silent.append(declaration)
    read.invocations = distinct(read.invocations)
    if silent:
        read.limitations.append(f"{len(silent)} test(s) passed without making an assertion: {', '.join(silent[:3])}")
    return read


class PhpUnitAdapter(NativeRunner):
    adapter_id = "phpunit"
    test_languages = ("PHP",)
    tool = "phpunit"
    missing = "PHP was not found (PATH or ASSERTIVA_PHP)"
    variable = "ASSERTIVA_PHP"
    limits = ("results are PHPUnit's JUnit log: each row of a data provider counts as one invocation",)
    installed = ("vendor",)
    # Composer's loader, and the programs that look for it, load the classes of the project they are in
    copied = ("vendor/autoload.php", "vendor/bin", "vendor/composer", "vendor/phpunit/phpunit")
    covers = (SupportLevel.UNSUPPORTED, "a Cobertura report of PHPUnit can be imported")

    def executable(self, root: Path) -> str | None:
        configured = self.configured()
        return shutil.which("php") if configured is None else configured or None

    def units(self, root: Path) -> list[Unit]:
        return [Unit(f or "project", f) for f in folders_with(Path(root), lambda n: n in CONFIGURATIONS) if not self._pest(Path(root) / f)]

    @staticmethod
    def _pest(folder: Path) -> bool:
        """Whether the tests are Pest's, which PHPUnit alone does not run."""
        try:
            declared = json.loads((folder / "composer.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False
        return isinstance(declared, dict) and "pestphp/pest" in {**(declared.get("require-dev") or {}), **(declared.get("require") or {})}

    def owns(self, test: str) -> bool:
        return test.partition("::")[0].endswith(".php")

    def choose(self, root: Path, units: list[Unit], args: list[str]) -> list[Unit]:
        if not args or not all(self.owns(a) for a in args):
            return [Unit(u.name, u.folder, list(args)) for u in units if not u.folder] or [Unit(u.name, u.folder, list(args)) for u in units]
        out = []
        for unit in units:
            mine = [a for a in args if not unit.folder or a.startswith(unit.folder + "/")]
            names = sorted({re.escape("::".join(a.partition("[")[0].split("::")[1:])) if "::" in a else re.escape(Path(a).stem) + "::" for a in mine})
            if names:
                out.append(Unit(unit.name, unit.folder, ["--filter", f"/({'|'.join(names)})/"]))
        return out

    def version(self, tool: str, root: Path) -> str:
        return self._command([tool, "-r", "echo PHP_VERSION;"], root, 60).stdout.strip()[:40]

    def execute(self, tool: str, root: Path, unit: Unit, tmp: Path, left: float, run: RunEvidence):
        folder, log = root / unit.folder, tmp / "junit.xml"
        phpunit = phpunit_executable(folder)
        if not phpunit:
            return [], Read(blocked="PHPUnit is not installed in the project (vendor/bin/phpunit) nor on PATH")
        result = self._command([tool, phpunit, "--log-junit", str(log), "--colors=never", *unit.arguments], folder, left)
        said = result.stdout + "\n" + result.stderr
        if not log.is_file() or not log.read_bytes().strip():
            if re.search(r"Failed opening required '[^']*vendor/autoload\.php|vendor/autoload\.php.*(?:No such file|does not exist)|Cannot open bootstrap script \"[^\"]*vendor", said):
                return [result], Read(blocked="the project's Composer dependencies are not installed (vendor/autoload.php)")
            if found := re.search(r"This version of PHPUnit requires PHP [^\n]*|requires? ext(?:ension)?[- ]\S+[^\n]*", said):
                return [result], Read(blocked=found.group()[:240])
            return [result], Read(errors=[f"PHPUnit wrote no results: {in_project(last_lines(said), root)}"] if result.returncode else [])
        return [result], read_log(log, root)

    def own_args(self, command: str) -> list[str] | None:
        try:
            tokens = shlex.split(command, posix=True)
        except ValueError:
            return None
        if tokens and tokens[0] == "php":
            tokens.pop(0)
        if not tokens or tokens[0].rsplit("/", 1)[-1] != "phpunit" or any(t in ("&&", "||", "|", ";", ">") for t in tokens):
            return None
        out, skip = [], False
        for token in tokens[1:]:
            if skip:
                skip = False
            elif token == "--log-junit":
                skip = True
            elif not re.match(r"--(?:log-junit|coverage|colors|testdox|no-progress)", token):
                out.append(token)
        return out
