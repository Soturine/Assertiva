"""Dart and Flutter: `package:test` of every package that has tests, read from its JSON reporter.

`dart test` starts with a `pub get` of its own when it finds a package changed, and that downloads: the test runner is
started from the resolved packages instead, and `flutter test` with `--no-pub`. A package that was not resolved on this
machine is BLOCKED. A file that did not load and a `setUpAll` that failed are errors, since the tests behind them did not run.
"""

from __future__ import annotations

import json
import os
import re
import shutil
from pathlib import Path
from urllib.parse import unquote, urlparse
from urllib.request import url2pathname

from assertiva.models import Outcome, RunEvidence
from assertiva.verification import SupportLevel

from .native_run import NativeRunner, Read, Unit, distinct, files_under, folders_with, in_project, last_lines, named, own_tokens, without_options

_RESULTS = {"success": Outcome.PASSED, "failure": Outcome.FAILED, "error": Outcome.ERROR}
_AROUND = re.compile(r"(?:^|\s)\((?:setUpAll|tearDownAll)\)$")
NOT_RESOLVED = "the packages of the project are not resolved on this machine (`dart pub get` or `flutter pub get`)"


def read_events(text: str, root: Path, folder: str = "") -> Read:
    read, suites, tests, said, printed, done = Read(), {}, {}, {}, {}, None
    for line in text.splitlines():
        if not line.startswith("{"):
            continue  # what the tests and Flutter print
        try:
            event = json.loads(line)
        except ValueError:
            continue
        kind = event.get("type")
        if kind == "suite":
            suites[event["suite"]["id"]] = event["suite"]
        elif kind == "testStart":
            tests[event["test"]["id"]] = {**event["test"], "started": event.get("time") or 0}
        elif kind == "error":
            said.setdefault(event["testID"], []).append(f"{str(event.get('error')).strip()}\n{str(event.get('stackTrace') or '').strip()}".strip())
        elif kind == "print":
            (said if event.get("messageType") == "skip" else printed).setdefault(event["testID"], []).append(str(event.get("message")))
        elif kind == "done":
            done = event
        elif kind == "testDone" and event.get("testID") in tests:
            test = tests.pop(event["testID"])
            suite, name = suites.get(test.get("suiteID"), {}), " ".join(str(test["name"]).split())
            file = (in_project(str(suite.get("path") or ""), root / folder) or "").replace("\\", "/")
            file = "/".join(filter(None, (folder, file)))
            text, result = "\n".join(said.get(event["testID"], [])), str(event.get("result"))
            if text.startswith("Test failed. See exception logs above"):  # a widget test: Flutter prints what failed
                text = "\n".join([*printed.get(event["testID"], []), text])
                result = "failure" if "TestFailure" in text else result
            message = in_project(text, root)
            loading = not test.get("groupIDs")
            if loading or _AROUND.search(name):
                if event.get("result") != "success":
                    what = "did not load" if loading else f"{name} failed, and the tests it is for did not run"
                    read.errors.append(f"{file}: {what}: {' '.join((message or 'no text').split())[:500]}")
            elif not event.get("hidden"):
                outcome = Outcome.SKIPPED if event.get("skipped") else _RESULTS.get(result, Outcome.ERROR)
                read.invocations.append(named(f"{file}::{name}", outcome, duration_s=round(((event.get("time") or 0) - test["started"]) / 1000, 3),
                                              message=message, parameters=suite.get("platform"), file=file or None))
    platforms = {i.parameters_id for i in read.invocations}
    read.invocations = distinct([i if len(platforms) < 2 or not i.parameters_id else named(
        f"{i.invocation_id}[{i.parameters_id}]", i.outcome, declaration=i.declaration_id, parameters=i.parameters_id, duration_s=i.duration_s,
        message=i.message, file=i.source_paths[0] if i.source_paths else None) for i in read.invocations])
    if left := [t["name"] for t in tests.values() if t.get("groupIDs")]:
        read.errors.append(f"{left[0]}: started and has no result")
    if done is None and (suites or read.invocations):
        read.errors.append("the test runner ended before it finished: the tests after the last result did not run")
    return read


class DartTestAdapter(NativeRunner):
    adapter_id = "dart-test"
    test_languages = ("Dart",)
    tool = "dart test"
    missing = "neither Dart nor Flutter was found (PATH, ASSERTIVA_DART or ASSERTIVA_FLUTTER)"
    variable = "ASSERTIVA_DART"
    limits = ("results are the JSON reporter of package:test: a test is its file and full name, and tests with one name are numbered",)
    installed = (".dart_tool",)
    copied = (".dart_tool/package_config.json", ".dart_tool/package_graph.json", ".dart_tool/version")  # the first says where the project itself is
    covers = (SupportLevel.UNSUPPORTED, "its LCOV report can be imported")

    def tool_cache_entries(self) -> tuple[str, ...]:
        return ("pub", "test", "build", "flutter_build", "hooks_runner", "dartpad", "build_resolvers", "native_assets.yaml")

    def executable(self, root: Path) -> str | None:
        configured = self.configured()
        if configured is not None:
            return configured or None
        return shutil.which("dart") or self._flutter()

    @staticmethod
    def _flutter() -> str | None:
        configured = os.environ.get("ASSERTIVA_FLUTTER")
        return (configured if Path(configured).is_file() else None) if configured else shutil.which("flutter")

    @staticmethod
    def _needs_flutter(folder: Path) -> bool:
        return bool(re.search(r"^\s*sdk:\s*[\"']?flutter\b", (folder / "pubspec.yaml").read_text(encoding="utf-8", errors="replace"), re.M))

    def units(self, root: Path) -> list[Unit]:
        root = Path(root)
        return [Unit(f or "project", f) for f in folders_with(root, lambda n: n == "pubspec.yaml")
                if next(iter(files_under(root, "/".join(filter(None, (f, "test"))), ("_test.dart",))), None)]

    def owns(self, test: str) -> bool:
        return test.partition("::")[0].endswith("_test.dart")

    def choose(self, root: Path, units: list[Unit], args: list[str]) -> list[Unit]:
        if not args or not all(self.owns(a) for a in args):
            return self.with_own_arguments(units, args)
        for unit, tests in (out := self.chosen_by_unit(root, units, args)):
            names = sorted({re.sub(r"([\\^$.|?*+()\[\]{}/])", r"\\\1", re.sub(r"\[[\w-]+\]$", "", name)).replace(" ", r"\s+") for _, name in tests})
            unit.arguments = [*(["--name", f"^(?:{'|'.join(names)})$"] if all(names) else []), *dict.fromkeys(file for file, _ in tests)]
        return [unit for unit, _ in out]

    @staticmethod
    def _resolved(root: Path, folder: Path) -> Path | None:
        """The package configuration of the package, or of the workspace it is in."""
        while True:
            if (folder / ".dart_tool/package_config.json").is_file():
                return folder / ".dart_tool/package_config.json"
            if folder == root or root not in folder.parents:
                return None
            folder = folder.parent

    @staticmethod
    def _runner(config: Path) -> Path | None:
        try:
            packages = json.loads(config.read_text(encoding="utf-8"))["packages"]
            uri = next(p["rootUri"] for p in packages if p["name"] == "test")
        except (OSError, ValueError, KeyError, TypeError, StopIteration):
            return None
        place = Path(url2pathname(urlparse(uri).path)) if uri.startswith("file:") else config.parent / unquote(uri)
        return place / "bin/test.dart" if (place / "bin/test.dart").is_file() else None

    def execute(self, tool: str, root: Path, unit: Unit, tmp: Path, left: float, run: RunEvidence):
        folder = root / unit.folder
        config = self._resolved(root, folder)
        if not config:
            return [], Read(blocked=NOT_RESOLVED)
        if self._needs_flutter(folder):
            flutter = self._flutter()
            if not flutter:
                return [], Read(blocked="Flutter was not found (PATH or ASSERTIVA_FLUTTER)")
            command = [flutter, "test", "--no-pub", "--machine"]
        elif runner := self._runner(config):
            command = [tool, f"--packages={config}", str(runner), "--reporter", "json"]
        else:
            return [], Read(blocked="package:test is not among the resolved packages of the project")
        result = self._command([*command, *unit.arguments], folder, left)
        said = result.stderr + "\n" + result.stdout
        read = read_events(result.stdout, root, unit.folder)
        if not read.invocations and not read.errors and result.returncode:
            read.errors.append(f"the test runner gave no results: {in_project(last_lines(said), root)}")
        return [result], read

    def own_args(self, command: str) -> list[str] | None:
        tokens = own_tokens(command, ("dart", "test"), ("flutter", "test"))
        return None if tokens is None else without_options(tokens, ("-r", "--reporter", "--file-reporter"),
                                                           r"--(?:reporter|file-reporter|coverage|machine|no-pub|chain-stack-traces)|--(?:no-)?color$")

    def reproduction_args(self, check) -> list[str] | None:
        return self.own_args(check.command) if check.tool in ("dart test", "flutter test") and check.command and "${{" not in check.command else None
