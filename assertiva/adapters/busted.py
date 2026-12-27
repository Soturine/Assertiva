"""Busted adapter (Lua): the project's own `busted` runs its specs and writes a JUnit report outside the copy.

Recognized by a `.busted` configuration or by `*_spec.lua` files under `spec/`, Busted's default. The run is
`busted -o junit -Xoutput FILE`, read with the JUnit reader: per-test outcomes, pending tests, files that did not load and
hooks that failed. A machine without Busted is BLOCKED, never a pass. Assertiva installs nothing (no luarocks install).
"""

from __future__ import annotations

import os
import re
import shlex
import shutil
import tempfile
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from assertiva.candidate import StageStatus
from assertiva.models import Outcome, RunEvidence
from assertiva.process import execution_refusal, run_command
from assertiva.verification import SupportLevel

from .base import AdapterCapability
from .junit import PRODUCED_OUTSIDE, load_junit

FORMAT_LIMITS = ["results are Busted's JUnit output: a test is its file and its full name, and tests made in a loop with one name share it",
                 "no coverage is read from Busted (LuaCov is not used)"]


def busted_executable() -> str | None:
    """The Busted to run: ASSERTIVA_BUSTED when set (and present), otherwise `busted` on PATH."""
    configured = os.environ.get("ASSERTIVA_BUSTED")
    if configured:
        return configured if Path(configured).is_file() else None
    return shutil.which("busted")


def busted_args(command: str) -> list[str] | None:
    """The arguments of a `busted …` command without its own report (None when the command does not run Busted)."""
    try:
        tokens = shlex.split(command or "", posix=True)
    except ValueError:
        return None
    if not tokens or tokens[0].rsplit("/", 1)[-1] != "busted":
        return None
    out, skip = [], False
    for token in tokens[1:]:
        if skip:
            skip = False
        elif token in ("-o", "--output", "-Xoutput"):
            skip = True
        elif not re.match(r"--output=|-o\w", token):
            out.append(token)
    return out


def _spec_file(reported: str, root: Path) -> str | None:
    """The project file a `classname` names. Up to 2.2 Busted writes the path (`spec/cart_spec.lua`); 2.3 joins folder and
    file with a dot and turns the file's own dots into underscores (`spec.cart_spec_lua`), so the file is looked up in
    that folder: none, or more than one, is not guessed."""
    reported = reported.replace("\\", "/").removeprefix("./")
    if reported.endswith(".lua"):
        return reported
    folder, _, name = reported.rpartition(".")
    if "/" in name or not (root / folder).is_dir():
        return None
    found = [f for f in (root / folder).iterdir() if f.name.replace(".", "_") == name and f.is_file()]
    return (Path(folder) / found[0].name).as_posix() if len(found) == 1 else None


def reported_file(reported: str, files: list[str]) -> str | None:
    """The project file an imported report means: the one named, or the only one that ends with that name when the report
    was written from a folder of the project. A path of another machine is not matched."""
    reported = reported.replace("\\", "/").removeprefix("./")

    def written(file: str) -> str:
        folder, _, name = file.rpartition("/")
        return f"{folder}.{name.replace('.', '_')}" if folder else name.replace(".", "_")  # as Busted 2.3 does

    names = {f: f if reported.endswith(".lua") else written(f) for f in files if f.endswith(".lua")}
    found = [f for f, name in names.items() if name == reported] or [f for f, name in names.items() if name.endswith("/" + reported)]
    return found[0] if len(found) == 1 else None


def identify(run: RunEvidence, find: Callable[[str], str | None]) -> None:
    """Busted's `classname` is `file:line`: the id becomes `<file>::<full name>`, as the files are read, so a test keeps
    its identity when a line is added above it."""
    identified = []
    for invocation in run.invocations:
        found = re.search(r"(?:^|::)(?P<file>[^:]+[._]lua):\d+::(?P<name>.*)\Z", invocation.invocation_id, re.S)
        file = find(found["file"]) if found else None
        test_id = f"{file}::{found['name']}" if file else None
        identified.append(replace(invocation, invocation_id=test_id, declaration_id=test_id, materialization_id=test_id, source_paths=(file,))
                          if test_id else invocation)
    run.invocations = identified


class BustedAdapter:
    adapter_id = "busted"
    test_languages = ("Lua",)
    tool = "busted"

    def __init__(self, python: str | None = None, timeout_s: float = 900.0):
        self.timeout_s = timeout_s  # `python` is accepted for the common factory signature only

    def supports(self, root: Path) -> SupportLevel:
        root = Path(root)
        found = (root / ".busted").is_file() or any((root / "spec").rglob("*_spec.lua"))
        return SupportLevel.SUPPORTED if found else SupportLevel.UNSUPPORTED

    def capabilities(self) -> tuple[AdapterCapability, ...]:
        s, u = SupportLevel.SUPPORTED, SupportLevel.UNSUPPORTED
        return (
            AdapterCapability("native_collection", s, "busted with the project's own configuration or default pattern"),
            AdapterCapability("per_test_outcomes", s, "pass, fail, error and pending from Busted's JUnit output"),
            AdapterCapability("coverage", u, "LuaCov reports are not read"),
            AdapterCapability("static_oracle_analysis", SupportLevel.UNKNOWN, "the Lua test facts apply to the spec files"),
        )

    def _blocked(self, reason: str, **fields) -> RunEvidence:
        return RunEvidence(adapter_id=self.adapter_id, mode="execute", status=StageStatus.BLOCKED, limitations=[reason], **fields)

    def run(self, root: str | Path, args: list[str] | None = None, coverage: bool = False) -> RunEvidence:
        root = Path(root)
        refusal = execution_refusal()
        if refusal:
            return self._blocked(refusal)
        tool = busted_executable()
        if not tool:
            return self._blocked("Busted was not found (PATH or ASSERTIVA_BUSTED)")
        probe = run_command([tool, "--version"], root, timeout_s=30)
        with tempfile.TemporaryDirectory(prefix="assertiva-busted-") as tmp:
            out = Path(tmp) / "junit.xml"
            command = [tool, "-o", "junit", "-Xoutput", str(out), *(args or [])]
            result = run_command(command, root, timeout_s=self.timeout_s)
            if result.error or result.timed_out:
                return self._blocked(f"busted could not run: {result.summary()}", command=command, wall_clock_s=result.duration_s)
            if not out.is_file() or not out.read_text(encoding="utf-8", errors="replace").strip():
                return self._blocked("busted produced no results: " + " | ".join((result.stderr or result.stdout).strip().splitlines()[-3:]),
                                     command=command, wall_clock_s=result.duration_s, exit_code=result.returncode)
            run = load_junit(out)
        identify(run, lambda reported: _spec_file(reported, root))
        reported = run.status
        run.adapter_id, run.mode, run.command = self.adapter_id, "execute", command
        run.exit_code, run.wall_clock_s = result.returncode, result.duration_s
        run.metadata["provenance"] = "ENGINE_EXECUTED"
        run.metadata["busted"] = (probe.stdout or "").strip()
        run.limitations = [lim for lim in run.limitations if lim != PRODUCED_OUTSIDE] + FORMAT_LIMITS
        outcomes = {inv.outcome for inv in run.invocations}
        if reported is StageStatus.FAIL or outcomes & {Outcome.FAILED, Outcome.ERROR} or result.returncode != 0:
            run.status = StageStatus.FAIL  # a file that did not load leaves only passing tests and a failing exit code
        elif not outcomes or outcomes <= {Outcome.SKIPPED, Outcome.NOT_RUN}:
            run.status = StageStatus.UNKNOWN
            run.limitations.append("no test was executed; this is not evidence of a passing suite")
        else:
            run.status = StageStatus.PASS
        return run

    def installed_dependencies(self) -> tuple[str, ...]:
        return ("lua_modules",)

    def declared_matrix(self, root) -> dict[str, dict]:
        return {}

    def static_signals(self, root) -> dict[str, int]:
        return {}

    def static_negative_paths(self, root) -> dict[str, list[str]]:
        return {}

    def reproduction_args(self, check) -> list[str] | None:
        """Arguments of a declared `busted …` step."""
        if check.tool == self.tool and check.command and "${{" not in check.command:
            return busted_args(check.command)
        return None

    def equivalent_to_default(self, args: list[str]) -> bool:
        return not args
