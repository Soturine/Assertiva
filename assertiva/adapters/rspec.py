"""RSpec (Ruby): the project's own `rspec`, through Bundler when it has a lockfile, read from RSpec's JSON report.

A file that did not load and an error outside the examples are in the report and never a pass. Assertiva runs no `bundle
install`: gems that are not on this machine are BLOCKED.
"""

from __future__ import annotations

import json
import re
import shlex
import shutil
from pathlib import Path

from assertiva.models import Outcome, RunEvidence
from assertiva.verification import SupportLevel

from .native_run import NativeRunner, Read, Unit, distinct, folders_with, in_project, last_lines, named

_COLOR = re.compile(r"\x1b\[[0-9;]*m")
_STATES = {"passed": Outcome.PASSED, "failed": Outcome.FAILED, "pending": Outcome.SKIPPED}
NO_GEMS = re.compile(r"Could not find [^\n]* in (?:locally installed gems|any of the sources|rubygems)[^\n]*|command not found: rspec|Bundler::GemNotFound[^\n]*|"
                      r"Your Ruby version is [^\n]*|Could not find 'bundler'[^\n]*")


def read_json(path: Path, root: Path, folder: str = "") -> Read:
    read = Read()
    try:
        report = json.loads(path.read_text(encoding="utf-8", errors="replace"))
        examples = report["examples"]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return Read(errors=[f"the JSON report of RSpec could not be read: {type(exc).__name__}"])
    for example in examples:
        file = "/".join(filter(None, (folder, str(example.get("file_path") or "").removeprefix("./").replace("\\", "/"))))
        test_id = f"{file}::{' '.join(str(example.get('full_description') or example.get('description')).split())}"
        error = example.get("exception") or {}
        message = None
        if error:
            frames = "\n".join(str(f) for f in (error.get("backtrace") or [])[:5])
            message = in_project(_COLOR.sub("", f"{error.get('class')}: {str(error.get('message')).strip()}\n{frames}"), root)
        outcome = _STATES.get(str(example.get("status")))
        if outcome is None:
            read.errors.append(f"{test_id}: RSpec reports the status {example.get('status')!r}, which is not known here")
            continue
        read.invocations.append(named(test_id, outcome, duration_s=example.get("run_time"), message=message or example.get("pending_message"), file=file))
    summary = report.get("summary") or {}
    if outside := summary.get("errors_outside_of_examples_count") or 0:
        texts = [_COLOR.sub("", str(m)).strip() for m in report.get("messages") or []]
        shown = [" ".join(t.split())[:300] for t in texts if "rror" in t][:2]
        read.errors.append(f"{outside} error(s) outside the examples: {in_project(' | '.join(shown), root, 500) or 'no text'}")
    failed = sum(i.outcome is Outcome.FAILED for i in read.invocations)
    if (missing := (summary.get("failure_count") or 0) - failed) > 0:
        read.errors.append(f"the report counts {missing} failure(s) that no example shows")
    read.invocations = distinct(read.invocations)
    return read


def minitest_specs(folder: Path) -> bool:
    """Whether the files of `spec/` are Minitest's: they, or their helper, load it and none of them names RSpec."""
    texts = [p.read_text(encoding="utf-8", errors="replace") for p in sorted((folder / "spec").rglob("*.rb"))]
    return any(re.search(r"[\"']minitest[/\"']", t) for t in texts) and not any(re.search(r"\bRSpec\b|[\"']rspec\b", t) for t in texts)


class RSpecAdapter(NativeRunner):
    adapter_id = "rspec"
    test_languages = ("RSpec",)
    tool = "rspec"
    missing = "RSpec was not found (PATH or ASSERTIVA_RSPEC)"
    variable = "ASSERTIVA_RSPEC"
    limits = ("results are RSpec's JSON report: an example is its file and full description, and examples made in a loop with one name are numbered",)
    environment = {"BUNDLE_FROZEN": "true", "NO_COLOR": "1"}
    covers = (SupportLevel.UNSUPPORTED, "SimpleCov results are not read; its LCOV or Cobertura report can be imported")

    def executable(self, root: Path) -> str | None:
        configured = self.configured()
        if configured is not None:
            return configured or None
        return shutil.which("rspec") or shutil.which("bundle")

    def units(self, root: Path) -> list[Unit]:
        root, out = Path(root), []
        for folder in folders_with(root, lambda n: n.endswith("_spec.rb")):
            parts = folder.split("/")
            if "spec" in parts and (owner := "/".join(parts[:parts.index("spec")])) not in out and not minitest_specs(root / owner):
                out.append(owner)  # the folder that has `spec/`
        return [Unit(f or "project", f) for f in sorted(out)]

    def owns(self, test: str) -> bool:
        return test.partition("::")[0].endswith("_spec.rb")

    def choose(self, root: Path, units: list[Unit], args: list[str]) -> list[Unit]:
        if not args or not all(self.owns(a) for a in args):
            return [Unit(u.name, u.folder, list(args)) for u in units if not u.folder] or [Unit(u.name, u.folder, list(args)) for u in units]
        out = {}
        for arg in args:
            file, _, name = arg.partition("::")
            unit = max((u for u in units if not u.folder or file.startswith(u.folder + "/")), key=lambda u: len(u.folder), default=None)
            if unit and (root / file).is_file():
                chosen = out.setdefault(unit.name, Unit(unit.name, unit.folder, []))
                own = file[len(unit.folder):].strip("/")
                chosen.arguments += [a for a in ([own] if own not in chosen.arguments else []) + (["-e", re.sub(r"#\d+$", "", name)] if name else [])]
        return list(out.values())

    def execute(self, tool: str, root: Path, unit: Unit, tmp: Path, left: float, run: RunEvidence):
        folder, report = root / unit.folder, tmp / "rspec.json"
        bundler = shutil.which("bundle") if (folder / "Gemfile.lock").is_file() and not self.configured() else None
        if not bundler and Path(tool).stem == "bundle" and not (folder / "Gemfile").is_file():
            return [], Read(blocked=self.missing)  # Bundler is here, RSpec is not
        command = [bundler, "exec", "rspec"] if bundler else [tool] if Path(tool).stem != "bundle" else [tool, "exec", "rspec"]
        result = self._command([*command, "--no-color", "--format", "json", "--out", str(report), *unit.arguments], folder, left)
        said = result.stdout + "\n" + result.stderr
        if not report.is_file() or not report.read_bytes().strip():
            if found := NO_GEMS.search(said):
                return [result], Read(blocked=f"gems of the project are not on this machine: {found.group()[:240]}")
            return [result], Read(errors=[f"RSpec wrote no results: {in_project(last_lines(said), root)}"] if result.returncode else [])
        return [result], read_json(report, root, unit.folder)

    def own_args(self, command: str) -> list[str] | None:
        try:
            tokens = shlex.split(command, posix=True)
        except ValueError:
            return None
        if tokens[:2] == ["bundle", "exec"]:
            tokens = tokens[2:]
        if not tokens or tokens[0].rsplit("/", 1)[-1] != "rspec" or any(t in ("&&", "||", "|", ";", ">") for t in tokens):
            return None
        out, skip = [], False
        for token in tokens[1:]:
            if skip:
                skip = False
            elif token in ("--format", "-f", "--out", "-o", "--require", "-r"):
                skip = True
            elif not re.match(r"--(?:format|out|color|no-color)|-c$", token):
                out.append(token)
        return out
