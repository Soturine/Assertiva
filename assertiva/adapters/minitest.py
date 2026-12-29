"""Minitest (Ruby), Rails tests included: the test files of `test/` loaded in one process, as Rake does, each result written
by a few lines that listen to Minitest itself.

A file that did not load, and a process that ended before Minitest did, are errors. Assertiva runs no `bundle install`: gems
that are not on this machine are BLOCKED.
"""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

from assertiva.models import Outcome, RunEvidence
from assertiva.verification import SupportLevel

from .native_run import NativeRunner, Read, Unit, distinct, files_under, folders_with, in_project, last_lines, named, own_tokens, silent_tests
from .rspec import NO_GEMS, minitest_specs

_FILE = re.compile(r"(?:^|/)(?:test_(?!helper\.rb)[^/]*|[^/]*_test)\.rb$")
_OUTCOMES = {"passed": Outcome.PASSED, "failed": Outcome.FAILED, "error": Outcome.ERROR, "skipped": Outcome.SKIPPED}

LISTENER = r'''
require "json"
plan = JSON.parse(File.read(ARGV.shift, encoding: "UTF-8"))
module AssertivaListener
  class << self
    attr_accessor :out, :main
    def write(data)
      out.puts(JSON.generate(data.transform_values { |v| v.is_a?(String) ? v.dup.force_encoding("UTF-8").scrub("?") : v }))
    end

    # The file of the class, for a test its class only inherits or includes; otherwise the file of the method.
    def place(result, owner)
      file = result.respond_to?(:source_location) ? result.source_location[0] : result.method(result.name).source_location[0]
      kind = Minitest::Runnable.runnables.find { |r| r.name == owner }
      if kind && kind.method_defined?(result.name) && kind.instance_method(result.name).owner != kind
        file = (Object.const_source_location(owner) || [])[0] || file
      end
      file
    rescue StandardError
      file
    end
  end

  def record(result)
    if equal?(AssertivaListener.main)  # a project may test reporters of its own
      owner = (result.respond_to?(:klass) ? result.klass : result.class.name).to_s
      state = result.skipped? ? "skipped" : result.passed? ? "passed" : result.error? ? "error" : "failed"
      AssertivaListener.write({ "class" => owner, "name" => result.name.to_s, "state" => state, "file" => AssertivaListener.place(result, owner),
                                "time" => result.time, "assertions" => result.assertions,
                                "message" => result.failures.map { |f| state == "error" ? f.message : "#{f.message}\n#{f.location}" }.join("\n")[0, 4000] })
    end
    super
  end
end
AssertivaListener.out = File.open(plan["out"], "a:UTF-8").tap { |f| f.sync = true }
plan["files"].each do |file|
  begin
    require File.expand_path(file)
  rescue StandardError, ScriptError => e
    AssertivaListener.write({ "unloaded" => file, "message" => "#{e.class}: #{e.message}\n#{(e.backtrace || []).first(3).join("\n")}"[0, 2000] })
  end
end
ARGV.replace(plan["arguments"])
if defined?(Minitest::CompositeReporter)
  require "minitest/autorun"
  Minitest::CompositeReporter.prepend(AssertivaListener)
  Minitest.singleton_class.prepend(Module.new { def init_plugins(options) = super.tap { AssertivaListener.main ||= reporter } })
  Minitest.after_run { AssertivaListener.write({ "finished" => Minitest::VERSION }) }
else
  other = defined?(Test::Unit::TestCase) ? "Test::Unit" : defined?(Minitest) ? "Minitest #{Minitest::VERSION}" : ""
  Test::Unit::AutoRunner.need_auto_run = false if defined?(Test::Unit::AutoRunner)
  AssertivaListener.write({ "other" => other })
end
'''


def read_results(path: Path, root: Path) -> Read:
    read, silent, finished = Read(), [], False
    try:
        lines = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    except (OSError, ValueError):
        return Read(errors=["the results of Minitest could not be read"])
    for item in lines:
        if "finished" in item:
            finished = True
        elif "other" in item:
            if item["other"]:
                read.blocked = f"the tests are written for {item['other']}, which is not run here"
            finished = True
        elif "unloaded" in item:
            read.errors.append(f"{item['unloaded']}: did not load: {in_project(item['message'], root, 500)}")
        else:
            file = (in_project(item["file"] or "", root) or "").replace("\\", "/")
            test_id = f"{file}::{item['class']}#{item['name']}"
            outcome = _OUTCOMES[item["state"]]
            read.invocations.append(named(test_id, outcome, duration_s=item["time"], message=in_project(item["message"], root), file=file or None))
            if outcome is Outcome.PASSED and item["assertions"] == 0:
                silent.append(test_id)
    if lines and not finished:
        read.errors.append("the process ended before Minitest finished: the tests after the last result did not run")
    missing = [re.search(r"cannot load such file -- (minitest)|(?:Bundler|Gem)::\w+: ([^\n]+)", e) for e in read.errors]
    if missing and not read.invocations and all(missing):
        return Read(blocked=f"gems of the project are not on this machine: {missing[0][1] or missing[0][2]}"[:240])
    read.invocations = distinct(read.invocations)
    read.limitations += silent_tests(silent)
    return read


class MinitestAdapter(NativeRunner):
    adapter_id = "minitest"
    test_languages = ("Minitest",)
    tool = "minitest"
    missing = "Ruby was not found (PATH or ASSERTIVA_RUBY)"
    variable = "ASSERTIVA_RUBY"
    limits = ("results are what Minitest gives its reporters: the test files run in one process, as Rake runs them",)
    environment = {"BUNDLE_FROZEN": "true", "NO_COLOR": "1", "RAILS_ENV": "test"}
    covers = (SupportLevel.UNSUPPORTED, "SimpleCov results are not read; its LCOV or Cobertura report can be imported")

    def executable(self, root: Path) -> str | None:
        configured = self.configured()
        return shutil.which("ruby") if configured is None else configured or None

    def units(self, root: Path) -> list[Unit]:
        root, out = Path(root), set()
        for folder in folders_with(root, lambda n: bool(_FILE.search(n))):
            parts = folder.split("/")
            if "test" in parts:
                out.add("/".join(parts[:parts.index("test")]))
        for folder in folders_with(root, lambda n: n.endswith("_spec.rb")):
            parts = folder.split("/")
            if "spec" in parts and minitest_specs(root / "/".join(parts[:parts.index("spec")])):
                out.add("/".join(parts[:parts.index("spec")]))
        return [Unit(f or "project", f) for f in sorted(out)]

    def owns(self, test: str) -> bool:
        file = test.partition("::")[0]
        return bool(_FILE.search(file)) or file.endswith("_spec.rb")

    def choose(self, root: Path, units: list[Unit], args: list[str]) -> list[Unit]:
        if not args or not all(self.owns(a) for a in args):
            return self.with_own_arguments(units, args)
        for unit, tests in (out := self.chosen_by_unit(root, units, args)):
            unit.data, names = list(dict.fromkeys(file for file, _ in tests)), sorted({re.escape(name).replace("/", r"\/") for _, name in tests})
            unit.arguments = ["-n", f"/^(?:{'|'.join(names)})$/"] if all(names) else []
        return [unit for unit, _ in out]

    def _files(self, root: Path, unit: Unit, run: RunEvidence) -> list[str]:
        if unit.data:
            return unit.data
        folder = root / unit.folder
        files = [f[len(unit.folder):].strip("/") for f in files_under(root, "/".join(filter(None, (unit.folder, "test"))), (".rb",)) if _FILE.search(f)]
        if minitest_specs(folder):
            files += [f[len(unit.folder):].strip("/") for f in files_under(root, "/".join(filter(None, (unit.folder, "spec"))), ("_spec.rb",))]
        if (folder / "config/application.rb").is_file():  # as `rails test` does
            kept = [f for f in files if not re.match(r"test/(?:system|dummy|fixtures)/", f)]
            if any(f.startswith("test/system/") for f in files):
                run.limitations.append(f"{unit.name}: the system tests of Rails (test/system) are not in this run, as in `rails test`")
            files = kept
        return files

    def execute(self, tool: str, root: Path, unit: Unit, tmp: Path, left: float, run: RunEvidence):
        folder, out, plan, listener = root / unit.folder, tmp / "results.jsonl", tmp / "plan.json", tmp / "listener.rb"
        files = self._files(root, unit, run)
        plan.write_text(json.dumps({"out": str(out), "files": files, "arguments": unit.arguments}), encoding="utf-8")
        listener.write_text(LISTENER, encoding="utf-8")
        bundler = shutil.which("bundle") if (folder / "Gemfile.lock").is_file() and not self.configured() else None
        command = [bundler, "exec", "ruby"] if bundler else [tool]
        result = self._command([*command, "-Ilib", "-Itest", *(["-Ispec"] if (folder / "spec").is_dir() else []), "-I.", str(listener), str(plan)], folder, left)
        said = result.stdout + "\n" + result.stderr
        if not out.is_file() or not out.read_bytes().strip():
            if found := NO_GEMS.search(said):
                return [result], Read(blocked=f"gems of the project are not on this machine: {found.group()[:240]}")
            return [result], Read(errors=[f"Minitest wrote no results: {in_project(last_lines(said), root)}"])
        read = read_results(out, root)
        if unit.folder:
            read.errors = [f"{unit.folder}/{e}" if ": did not load: " in e else e for e in read.errors]
        return [result], read

    def own_args(self, command: str) -> list[str] | None:
        return [] if own_tokens(command, ("rake", "test"), ("rails", "test"), ("rake",)) == [] else None
