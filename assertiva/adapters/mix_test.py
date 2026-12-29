"""ExUnit (Elixir): `mix test` of every Mix project, an umbrella as one, read by a formatter that is loaded beside the project's.

ExUnit prints a test whose `setup_all` failed like one that passed; the formatter is given its state, and it is an error
here. Assertiva runs no `mix deps.get`: a project whose dependencies are not here is BLOCKED.
"""

from __future__ import annotations

import base64
import re
import shutil
from pathlib import Path

from assertiva.models import Outcome, RunEvidence
from assertiva.verification import SupportLevel

from .native_run import NativeRunner, Read, Unit, distinct, files_under, folders_with, in_project, last_lines, named, own_tokens, without_options

_OUTCOMES = {"passed": Outcome.PASSED, "failed": Outcome.FAILED, "invalid": Outcome.ERROR, "skipped": Outcome.SKIPPED, "excluded": Outcome.SKIPPED}
_NO_DEPENDENCIES = re.compile(r"Unchecked dependencies for environment|the dependency is not available|Could not find an SCM for dependency|Could not find (?:Hex|Rebar)|"
                              r"requires the Hex package manager|Can't continue due to errors on dependencies")
_VERSION = re.compile(r"You're trying to run [^\n]* on Elixir [^\n]* but it has declared[^\n]*")

FORMATTER = r'''
defmodule AssertivaExUnitFormatter do
  use GenServer

  def init(_options), do: {:ok, File.open!(System.fetch_env!("ASSERTIVA_EXUNIT_OUT"), [:append, :utf8])}

  def handle_cast({:suite_started, _}, out), do: write(out, ["suite"])
  def handle_cast({:suite_finished, _}, out), do: write(out, ["finished"])
  def handle_cast({:suite_finished, _, _}, out), do: write(out, ["finished"])

  def handle_cast({:test_finished, test}, out) do
    {state, message} = read(test)
    type = to_string(Map.get(test.tags, :test_type) || Map.get(test.tags, :type) || :test)
    write(out, ["test", state, inspect(test.module), to_string(test.name), type, to_string(test.tags[:file]), to_string(test.time), message])
  end

  def handle_cast(_event, out), do: {:noreply, out}

  defp read(%{state: nil}), do: {"passed", ""}
  defp read(%{state: {:skipped, reason}}), do: {"skipped", to_string(reason)}
  defp read(%{state: {:excluded, reason}}), do: {"excluded", to_string(reason)}
  defp read(%{state: {:invalid, %{state: {:failed, failures}} = module}}), do: {"invalid", shown(failures, module, :module)}
  defp read(%{state: {:invalid, _}}), do: {"invalid", ""}
  defp read(%{state: {:failed, failures}} = test), do: {"failed", shown(failures, test, :test)}

  defp shown(failures, owner, kind) do
    same = fn _, text -> text end

    if kind == :test,
      do: ExUnit.Formatter.format_test_failure(owner, failures, 1, 120, same),
      else: ExUnit.Formatter.format_test_all_failure(owner, failures, 1, 120, same)
  rescue
    _ -> inspect(failures)
  end

  defp write(out, fields) do
    IO.write(out, [Enum.map_join(fields, " ", &Base.encode64("." <> &1)), "\n"])
    {:noreply, out}
  end
end
'''


def read_records(path: Path, root: Path) -> Read:
    read, started, finished = Read(), 0, 0
    for line in path.read_text(encoding="utf-8").splitlines():
        kind, *fields = [base64.b64decode(f).decode("utf-8", errors="replace")[1:] for f in line.split(" ")]
        started, finished = started + (kind == "suite"), finished + (kind == "finished")
        if kind != "test":
            continue
        state, module, name, sort, file, time, message = fields
        file = (in_project(file, root) or "").replace("\\", "/")
        name = name.removeprefix("test ") if sort == "test" else name
        outcome = _OUTCOMES[state]
        message = f"excluded: {message}" if state == "excluded" else f"its setup_all failed: {message.strip()}" if state == "invalid" else message
        read.invocations.append(named("::".join(filter(None, (file, module, name))), outcome, duration_s=round(int(time or 0) / 1e6, 6),
                                      message=in_project(message, root), file=file or None))
    if started > finished:
        read.errors.append("ExUnit ended before it finished: the tests after the last result did not run")
    read.invocations = distinct(read.invocations)
    return read


class MixTestAdapter(NativeRunner):
    adapter_id = "mix-test"
    test_languages = ("Elixir",)
    tool = "mix test"
    missing = "Elixir was not found (PATH or ASSERTIVA_ELIXIR)"
    variable = "ASSERTIVA_ELIXIR"
    limits = ("results are what ExUnit gives its formatters: a test is its file, module and name, and one left out by a tag is SKIPPED",)
    installed = ("deps",)
    covers = (SupportLevel.UNSUPPORTED, "coverage of `mix test --cover` is not read; an LCOV or Cobertura report can be imported")

    def executable(self, root: Path) -> str | None:
        configured = self.configured()
        return shutil.which("elixir") if configured is None else configured or None

    def units(self, root: Path) -> list[Unit]:
        root = Path(root)
        folders = folders_with(root, lambda n: n == "mix.exs")
        umbrellas = [f for f in folders if re.search(r"\bapps_path:", (root / f / "mix.exs").read_text(encoding="utf-8", errors="replace"))]
        inside = {f for f in folders for u in umbrellas if f != u and f.startswith(f"{u}/" if u else "")}
        return [Unit(f or "project", f) for f in folders if f not in inside
                and next((t for t in files_under(root, f, ("_test.exs",)) if not re.search(r"(?:^|/)deps/", t)), None)]

    def owns(self, test: str) -> bool:
        return test.partition("::")[0].endswith("_test.exs")

    def choose(self, root: Path, units: list[Unit], args: list[str]) -> list[Unit]:
        if not args or not all(self.owns(a) for a in args):
            return self.with_own_arguments(units, args)
        for unit, tests in (out := self.chosen_by_unit(root, units, args)):
            names = dict.fromkeys(name.partition("::")[2] for _, name in tests)
            only = [a for n in names for a in ("--only", f"test:{n}" if re.match(r"(?:doctest|property) ", n) else f"test:test {n}")]
            unit.arguments = [*dict.fromkeys(file for file, _ in tests), *(only if all(names) else [])]
        return [unit for unit, _ in out]

    def version(self, tool: str, root: Path) -> str:
        shown = re.search(r"^Elixir \S+[^\n]*", self._command([tool, "--version"], root, 60).stdout, re.M)
        return shown.group()[:200] if shown else ""

    def execute(self, tool: str, root: Path, unit: Unit, tmp: Path, left: float, run: RunEvidence):
        formatter, out = tmp / "assertiva_formatter.exs", tmp / "results.txt"
        formatter.write_text(FORMATTER, encoding="utf-8")
        self.environment = {"ASSERTIVA_EXUNIT_OUT": str(out), "MIX_ENV": "test"}  # of this run
        result = self._command([tool, "-r", str(formatter), "-S", "mix", "test", "--formatter", "AssertivaExUnitFormatter", "--formatter", "ExUnit.CLIFormatter",
                                *unit.arguments], root / unit.folder, left)
        said = result.stdout + "\n" + result.stderr
        if not out.is_file() or not out.read_bytes().strip():
            if found := _VERSION.search(said):
                return [result], Read(blocked=found.group()[:240])
            if _NO_DEPENDENCIES.search(said):
                return [result], Read(blocked="the dependencies of the Mix project are not on this machine (`mix deps.get`)")
            errors = [" ".join(e.split()) for e in re.findall(r"^\*\* \([^\n]*(?:\n {4}[^\n]*){0,2}", said, re.M)]
            return [result], Read(errors=[f"ExUnit gave no results: {in_project(' | '.join(errors[:2]) or last_lines(said), root, 500)}"] if result.returncode else [])
        return [result], read_records(out, root)

    def own_args(self, command: str) -> list[str] | None:
        tokens = own_tokens(command, ("mix", "test"))
        return None if tokens is None else without_options(tokens, ("--formatter",), r"--(?:cover|trace|color|no-color)$")
