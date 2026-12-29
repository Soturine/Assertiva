"""Optional configuration. Declarative settings come from the project; consent never does.

`.assertiva.toml` at the project root (or `[tool.assertiva]` in pyproject.toml) may only describe the project:

    [tests]
    runners = ["unittest"]  # when detection cannot know: pytest, unittest, django, jest, vitest, playwright, maven, gradle,
                           # node-test, busted, go-test, dotnet-test, cargo-test, ctest, phpunit, rspec, pest, minitest,
                           # dart-test, mix-test, swift-test, sbt-test
    timeout_s = 1800        # per test run (default 900; Maven 1200)

    [[impact.map]]          # files no adapter relates to tests (data, templates, SQL): which tests they affect
    changes = "data/*.json"
    tests = ["tests/test_tax.py"]

    [[checks]]              # a local gate the project enforces where there is no CI (or besides it)
    id = "verify"
    command = "python tools/verify.py"
    runs = ["python -m unittest discover -s tests"]  # the runner commands it runs: declared invocations
    enforced = "before each delivery, on the release machine"

    [scan]
    exclude = ["BACKUPS", "_archive/**"]  # in-tree snapshots/archives the static inventory does not read

A declared gate is the project's claim about where its tests are enforced: it is reported as such (origin LOCAL), its
`runs` are reproduced by the runner adapters like CI's, and its `command` is never executed by being declared.

Consent to effects outside the disposable copy is the user's, in `<ASSERTIVA_HOME>/consent.toml`, outside every
project: a cloned repository cannot authorize its own commands or unlock the user's credentials.

    [[project]]
    root = "/home/me/src/shop"
    authorize = ["python manage.py migrate"]  # exact commands (a check id is a position a later commit can reuse)
    env = ["DATABASE_URL"]                    # withheld variables the tests need; connections reach local hosts only
    provision = true                          # prepare missing environments in isolation (downloads, installers)

Nothing is required: detection works without either file. Unknown keys are reported, never guessed.
"""

from __future__ import annotations

import fnmatch
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

FILE = ".assertiva.toml"
CONSENT = "consent.toml"
_KNOWN = {"tests": {"runners", "timeout_s"}, "impact": {"map"}, "checks": {"id", "command", "runs", "enforced"},
          "scan": {"exclude"}}
_CHECK_ID = re.compile(r"[A-Za-z0-9._-]+")


@dataclass(frozen=True)
class DeclaredCheck:
    """A local gate declared by the project: what it runs and where the project says it is enforced."""

    check_id: str
    command: str
    runs: tuple[str, ...] = ()
    enforced: str | None = None
RUNNERS = ("pytest", "unittest", "django", "jest", "vitest", "playwright", "maven", "gradle", "node-test", "busted", "go-test",
           "dotnet-test", "cargo-test", "ctest", "phpunit", "rspec", "pest", "minitest", "dart-test", "mix-test", "swift-test", "sbt-test")


@dataclass(frozen=True)
class ProjectConfig:
    source: str | None = None
    authorize: tuple[str, ...] = ()
    env: tuple[str, ...] = ()
    runners: tuple[str, ...] = ()  # empty: detect from the project
    timeout_s: float | None = None
    impact_map: tuple[tuple[str, tuple[str, ...]], ...] = ()  # (changed-file glob, test globs) declared by the project
    checks: tuple[DeclaredCheck, ...] = ()  # local gates the project declares ([[checks]])
    exclude: tuple[str, ...] = ()  # root-relative paths/globs the static inventory does not read ([scan] exclude)
    provision: bool = False  # the user consented to preparing environments for this project (downloads, installers)
    problems: tuple[str, ...] = field(default=())

    def authorizes(self, check) -> bool:
        return bool(check.command) and check.command.strip() in self.authorize


def _strings(value, where: str, problems: list[str]) -> tuple[str, ...]:
    if isinstance(value, list) and all(isinstance(v, str) for v in value):
        return tuple(v.strip() for v in value if v.strip())
    problems.append(f"{where} must be a list of strings; ignored")
    return ()


def load_config(root: str | Path) -> ProjectConfig:
    root = Path(root)
    data, source = None, None
    authorize, env, consent_problems, provision = _consent(root)  # the user's, whatever the project's file says
    try:
        if (root / FILE).is_file():
            data, source = tomllib.loads((root / FILE).read_text(encoding="utf-8")), FILE
        elif (root / "pyproject.toml").is_file():
            tool = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8")).get("tool", {})
            if isinstance(tool, dict) and "assertiva" in tool:
                data, source = tool["assertiva"], "pyproject.toml [tool.assertiva]"
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        return ProjectConfig(source=FILE, authorize=authorize, env=env, provision=provision,
                             problems=(f"configuration could not be read: {exc}"[:200], *consent_problems))
    if not isinstance(data, dict):
        return ProjectConfig(authorize=authorize, env=env, provision=provision, problems=tuple(consent_problems))
    execution = data.get("execution")
    problems = [f"unknown section [{name}] ignored" for name in data if name not in _KNOWN and name != "execution"]
    if isinstance(execution, dict):
        problems += [f"execution.{key} is not read from the project; consent belongs in <ASSERTIVA_HOME>/{CONSENT}" for key in execution]
    elif execution is not None:
        problems.append(f"[execution] is not read from the project; consent belongs in <ASSERTIVA_HOME>/{CONSENT}")
    tests = data.get("tests") or {}
    if not isinstance(tests, dict):
        problems.append("[tests] must be a table; ignored")
        tests = {}
    problems += [f"unknown key tests.{key} ignored" for key in tests if key not in _KNOWN["tests"]]
    runners = _strings(tests.get("runners", []), "tests.runners", problems)
    problems += [f"unknown runner {name!r} in tests.runners ignored" for name in runners if name not in RUNNERS]
    timeout = tests.get("timeout_s")
    if timeout is not None and (isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or timeout <= 0):
        problems.append("tests.timeout_s must be a positive number; ignored")
        timeout = None
    impact = data.get("impact") or {}
    rules = []
    if not isinstance(impact, dict):
        problems.append("[impact] must be a table; ignored")
        impact = {}
    problems += [f"unknown key impact.{key} ignored" for key in impact if key not in _KNOWN["impact"]]
    for index, rule in enumerate(impact.get("map") or []):
        changes = rule.get("changes") if isinstance(rule, dict) else None
        tests = _strings(rule.get("tests", []), f"impact.map[{index}].tests", problems) if isinstance(rule, dict) else ()
        if not isinstance(changes, str) or not changes.strip() or not tests:
            problems.append(f"impact.map[{index}] needs a changes glob and a list of test globs; ignored")
            continue
        rules.append((changes.strip(), tests))
    checks = _checks(data.get("checks"), problems)
    exclude = _exclude(data.get("scan"), problems)
    return ProjectConfig(
        source=source, authorize=authorize, env=env, provision=provision,
        runners=tuple(name for name in runners if name in RUNNERS),
        timeout_s=float(timeout) if timeout is not None else None,
        impact_map=tuple(rules),
        checks=checks,
        exclude=exclude,
        problems=tuple(problems + consent_problems),
    )


def _checks(value, problems: list[str]) -> tuple[DeclaredCheck, ...]:
    if value is None:
        return ()
    if not isinstance(value, list):
        problems.append("[[checks]] must be an array of tables; ignored")
        return ()
    out: list[DeclaredCheck] = []
    for index, entry in enumerate(value):
        where = f"checks[{index}]"
        if not isinstance(entry, dict):
            problems.append(f"{where} must be a table; ignored")
            continue
        problems += [f"unknown key {where}.{key} ignored" for key in entry if key not in _KNOWN["checks"]]
        check_id, command = entry.get("id"), entry.get("command")
        if not (isinstance(check_id, str) and _CHECK_ID.fullmatch(check_id) and isinstance(command, str) and command.strip()):
            problems.append(f"{where} needs an id (letters, digits, '.', '_', '-') and a command; ignored")
            continue
        if any(c.check_id == check_id for c in out):
            problems.append(f"{where}: duplicate id {check_id!r}; ignored")
            continue
        runs = _strings(entry["runs"], f"{where}.runs", problems) if "runs" in entry else ()
        enforced = entry.get("enforced")
        if enforced is not None and not isinstance(enforced, str):
            problems.append(f"{where}.enforced must be a string; ignored")
            enforced = None
        out.append(DeclaredCheck(check_id, command.strip(), runs, (enforced or "").strip() or None))
    return tuple(out)


def _exclude(scan, problems: list[str]) -> tuple[str, ...]:
    if scan is None:
        return ()
    if not isinstance(scan, dict):
        problems.append("[scan] must be a table; ignored")
        return ()
    problems += [f"unknown key scan.{key} ignored" for key in scan if key not in _KNOWN["scan"]]
    out = []
    for pattern in _strings(scan.get("exclude", []), "scan.exclude", problems):
        rel = pattern.replace("\\", "/").strip("/")
        if pattern.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", pattern) or ".." in rel.split("/") or not rel:
            problems.append(f"scan.exclude: {pattern!r} is not a path inside the project; ignored")
            continue
        out.append(rel)
    return tuple(out)


def excluded(root: str | Path) -> tuple[str, ...]:
    """The project's `[scan] exclude` patterns (cheap: no consent lookup); empty when nothing is declared."""
    root = Path(root)
    try:
        if (root / FILE).is_file():
            data = tomllib.loads((root / FILE).read_text(encoding="utf-8"))
        elif (root / "pyproject.toml").is_file():
            data = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8")).get("tool", {}).get("assertiva", {})
        else:
            return ()
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError, AttributeError):
        return ()
    return _exclude(data.get("scan"), []) if isinstance(data, dict) else ()


def is_excluded(rel: str, patterns: tuple[str, ...]) -> bool:
    """Whether a root-relative POSIX path is, or is inside, a declared exclusion (a folder name or a glob)."""
    if not patterns:
        return False
    rel = rel.strip("/")
    parts = rel.split("/")
    prefixes = ["/".join(parts[:i]) for i in range(1, len(parts) + 1)]
    for pattern in patterns:
        base = pattern[:-3] if pattern.endswith("/**") else pattern
        if any(fnmatch.fnmatchcase(prefix, base) for prefix in prefixes):
            return True
    return False


def _consent(root: Path) -> tuple[tuple[str, ...], tuple[str, ...], list[str], bool]:
    """The user's consent for this project (authorized commands, passed-through variables), from outside it."""
    from .workspace import assertiva_home

    path = assertiva_home() / CONSENT
    problems: list[str] = []
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        return (), (), [f"{CONSENT} could not be read: {exc}"[:200]], False
    target = path_key(root)
    for entry in data.get("project", []) if isinstance(data.get("project"), list) else []:
        if not isinstance(entry, dict):
            continue
        declared = str(entry.get("root", ""))
        if not declared or not Path(declared).expanduser().is_absolute():
            problems.append(f"{CONSENT}: a project root must be an absolute path; entry {declared!r} ignored")
            continue
        if target is not None and path_key(Path(declared).expanduser()) == target:
            return (_strings(entry.get("authorize", []), "consent authorize", problems),
                    _strings(entry.get("env", []), "consent env", problems), problems, entry.get("provision") is True)
    return (), (), problems, False


def path_key(path: str | Path, windows: bool | None = None) -> str | None:
    """How the filesystem identifies a directory: the resolved real path, compared case-insensitively only on
    Windows (where NTFS folds case by default); on POSIX `/srv/App` and `/srv/app` are different directories.
    None when the path cannot be resolved (consent then matches nothing)."""
    import ntpath
    import os

    windows = os.name == "nt" if windows is None else windows
    try:
        resolved = os.path.realpath(os.fspath(path), strict=False)
    except (OSError, ValueError):
        return None
    return ntpath.normcase(resolved) if windows else resolved
