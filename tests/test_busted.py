"""Busted (Lua) run by the engine. The reports are real ones (tests/fixtures/busted-results); the last test runs the tool
itself where it is installed."""

import os
import shutil
from pathlib import Path

import pytest

from assertiva.adapters import busted, runner_adapters
from assertiva.adapters.busted import BustedAdapter, busted_args
from assertiva.adapters.ci_common import command_check
from assertiva.adapters.lua import lua_facts
from assertiva.adapters.portable_results import load_result_paths, relative_identities
from assertiva.audit import run_audit
from assertiva.process import CommandResult
from assertiva.verification import GateMode, SupportLevel

from conftest import write

REPORTS = Path(__file__).parent / "fixtures" / "busted-results"
SPEC = '''local cart = require("src.cart")
describe("cart", function()
  it("adds up price times quantity", function()
    assert.are.equal(25, cart.total({ { price = 10, qty = 2 }, { price = 5, qty = 1 } }))
  end)
  it("refuses a quantity of zero", function()
    assert.has_error(function() cart.add({}, { price = 1, qty = 0 }) end)
  end)
  pending("applies a coupon")
end)
'''


def project(root, quantity="item.qty"):
    write(root / "spec" / "cart_spec.lua", SPEC)
    write(root / "src" / "cart.lua", "local M = {}\nfunction M.total(items)\n  local sum = 0\n  for _, item in ipairs(items) do sum = sum + item.price * "
          + quantity + " end\n  return sum\nend\nfunction M.add(items, item)\n  if item.qty < 1 then error('quantity') end\n  items[#items + 1] = item\nend\nreturn M\n")
    return root


def result(command, code=0, **more):
    return CommandResult(command=command, cwd="", started_at="", duration_s=0.1, timeout_s=1, returncode=code, stdout=more.get("stdout", ""),
                         stderr=more.get("stderr", ""))


def pretend(monkeypatch, report, code):
    """The tool replaced by a real report it once wrote: what is tested is the command given and how the result is read."""
    ran = []

    def run(command, cwd, timeout_s=None, **_):
        ran.append(command)
        if "--version" in command:
            return result(command, stdout="2.2.0\n")
        if report:
            Path(command[command.index("-Xoutput") + 1]).write_text((REPORTS / report).read_text(encoding="utf-8"), encoding="utf-8")
        return result(command, code, stderr="no spec")

    monkeypatch.setattr(busted, "busted_executable", lambda: "busted")
    monkeypatch.setattr(busted, "run_command", run)
    return ran


def test_a_project_is_recognized_by_its_configuration_or_its_specs(tmp_path):
    assert [a.adapter_id for a in runner_adapters(project(tmp_path / "a"))] == ["busted"]
    write(tmp_path / "b" / ".busted", "return { default = { ROOT = { 'checks' } } }\n")
    assert BustedAdapter().supports(tmp_path / "b") is SupportLevel.SUPPORTED
    write(tmp_path / "c" / "tests" / "rotate_spec.lua", SPEC)  # plenary runs these inside Neovim
    write(tmp_path / "c" / "spec" / "openapi.lua", "return {}\n")
    assert BustedAdapter().supports(tmp_path / "c") is SupportLevel.UNSUPPORTED


@pytest.mark.parametrize("report, code, status, outcomes", [
    ("clean.xml", 0, "PASS", ["PASSED", "PASSED", "SKIPPED"]), ("failing.xml", 1, "FAIL", ["FAILED", "PASSED", "SKIPPED"]),
    ("load-error.xml", 1, "FAIL", None), ("hook-error.xml", 1, "FAIL", None), ("clean.xml", 1, "FAIL", ["PASSED", "PASSED", "SKIPPED"]),
    (None, 1, "BLOCKED", []),
])
def test_a_result_is_read_with_its_exit_code(tmp_path, monkeypatch, report, code, status, outcomes):
    ran = pretend(monkeypatch, report, code)
    run = BustedAdapter().run(project(tmp_path / "p"))
    assert run.status.value == status and run.exit_code == code
    assert outcomes is None or [i.outcome.value for i in run.invocations] == outcomes
    assert ran[-1][:3] == ["busted", "-o", "junit"] and str(tmp_path / "p") not in ran[-1][4]


@pytest.mark.parametrize("report", ["clean.xml", "clean-2.3.0.xml"])
def test_a_run_and_the_reading_of_the_files_name_a_test_the_same_way(tmp_path, monkeypatch, report):
    pretend(monkeypatch, report, 0)
    root = project(tmp_path / "p")
    ran = {i.invocation_id for i in BustedAdapter().run(root).invocations}
    assert {f.test_id for f in lua_facts(root)} == {"spec/cart_spec.lua::cart adds up price times quantity",
                                                    "spec/cart_spec.lua::cart refuses a quantity of zero"} <= ran


@pytest.mark.parametrize("files, name, expected", [
    (["spec/unit/api/cart_spec.lua"], "spec/unit/api.cart_spec_lua:3", "spec/unit/api/cart_spec.lua"),
    (["spec/v1.2/a.b_spec.lua"], "spec/v1.2.a_b_spec_lua:3", "spec/v1.2/a.b_spec.lua"), (["cart_spec.lua"], "cart_spec_lua:3", "cart_spec.lua"),
    (["spec/a.b_spec.lua", "spec/a_b_spec.lua"], "spec.a_b_spec_lua:3", None), ([], "spec.gone_spec_lua:3", None),  # never guessed
])
def test_a_file_named_without_its_dots_is_found_or_left_as_reported(tmp_path, monkeypatch, files, name, expected):
    for rel in files:
        write(tmp_path / "p" / rel, "return {}\n")
    (tmp_path / "p").mkdir(exist_ok=True)
    report = tmp_path / "r.xml"
    write(report, f'<testsuites><testsuite name="Run 1 of 1"><testcase classname="{name}" name="cart adds"/></testsuite></testsuites>')
    pretend(monkeypatch, report, 0)
    [invocation] = BustedAdapter().run(tmp_path / "p").invocations
    assert invocation.invocation_id == (f"{expected}::cart adds" if expected else f"Run 1 of 1::{name}::cart adds")
    assert invocation.source_paths == ((expected,) if expected else ())


def imported(tmp_path, *names, files=("spec/cart_spec.lua",), bodies=()):
    for rel in files:
        write(tmp_path / "p" / rel, SPEC)
    cases = "".join(f'<testcase classname="{n}" name="cart adds">{b}</testcase>' for n, b in zip(names, bodies or [""] * len(names)))
    write(tmp_path / "r.xml", f'<testsuites><testsuite name="Run 1 of 1">{cases}</testsuite></testsuites>')
    return relative_identities(load_result_paths(tmp_path / "r.xml"), tmp_path / "p")[0].invocations


@pytest.mark.parametrize("report", ["clean.xml", "clean-2.3.0.xml"])
def test_an_imported_report_names_a_test_as_the_files_do(tmp_path, report):
    root = project(tmp_path / "p")
    result = run_audit(root, junit_reports=[REPORTS / report])
    [run] = result["states"]["current"]["runs"]
    assert {f.test_id for f in lua_facts(root)} <= set(run["outcomes_by_invocation"]) and run["provenance"] == "EXTERNAL_UNVERIFIED"
    [invocation, *_] = relative_identities(load_result_paths(REPORTS / report), root)[0].invocations
    assert invocation.source_paths == ("spec/cart_spec.lua",)


@pytest.mark.parametrize("name, files, expected", [
    ("spec/cart_spec.lua:3", ["services/cart/spec/cart_spec.lua"], "services/cart/spec/cart_spec.lua"),  # written from a folder of the project
    ("spec.cart_spec_lua:3", ["services/cart/spec/cart_spec.lua"], "services/cart/spec/cart_spec.lua"),
    ("./spec/cart_spec.lua:3", ["spec/cart_spec.lua", "old/spec/cart_spec.lua"], "spec/cart_spec.lua"),
    ("spec/cart_spec.lua:3", ["a/spec/cart_spec.lua", "b/spec/cart_spec.lua"], None), ("spec.cart_spec_lua:3", ["a/spec/cart_spec.lua", "b/spec/cart_spec.lua"], None),
    ("spec.a_b_spec_lua:3", ["spec/a.b_spec.lua", "spec/a_b_spec.lua"], None), ("spec/gone_spec.lua:3", ["spec/cart_spec.lua"], None),
    ("/ci/build/spec/cart_spec.lua:3", ["spec/cart_spec.lua"], None),  # a path of another machine
])
def test_an_imported_name_is_tied_to_the_one_file_it_can_mean(tmp_path, name, files, expected):
    [invocation] = imported(tmp_path, name, files=files)
    assert invocation.invocation_id == (f"{expected}::cart adds" if expected else f"Run 1 of 1::{name}::cart adds")
    assert invocation.source_paths == ((expected,) if expected else ())


def test_a_failure_is_not_hidden_by_a_later_test_of_the_same_name(tmp_path):
    imported(tmp_path, "spec/cart_spec.lua:3", "spec/cart_spec.lua:9", bodies=["<failure>no</failure>", ""])
    result = run_audit(tmp_path / "p", junit_reports=[tmp_path / "r.xml"])
    [run] = result["states"]["current"]["runs"]
    assert run["status"] == "FAIL" and run["outcomes"] == {"FAILED": 1, "PASSED": 1}
    assert run["outcomes_by_invocation"] == {"spec/cart_spec.lua::cart adds": "FAILED"}


def test_a_missing_tool_is_blocked_and_never_a_pass(tmp_path, monkeypatch):
    monkeypatch.setattr(busted, "busted_executable", lambda: None)
    run = BustedAdapter().run(project(tmp_path / "p"))
    assert run.status.value == "BLOCKED" and "ASSERTIVA_BUSTED" in run.limitations[0]


def test_a_declared_step_keeps_its_filters_and_loses_its_own_report():
    check = command_check("gha", "c1", "busted -o junit -Xoutput out.xml --tags=unit spec/unit", "ci.yml", GateMode.UNKNOWN, {})
    assert check.kind.value == "TEST" and check.tool == "busted" and BustedAdapter().reproduction_args(check) == ["--tags=unit", "spec/unit"]
    assert busted_args("busted --output=TAP -c") == ["-c"] and busted_args("busted -oTAP") == [] and busted_args("pytest") is None


@pytest.mark.parametrize("command, kind", [("luarocks test", "TEST"), ("luacheck src", "LINT"), ("stylua --check .", "FORMAT")])
def test_other_lua_tools_of_a_pipeline_are_recognized(command, kind):
    assert command_check("gha", "c1", command, "ci.yml", GateMode.UNKNOWN, {}).kind.value == kind


@pytest.mark.integration
@pytest.mark.skipif(not (os.environ.get("ASSERTIVA_BUSTED") or shutil.which("busted")), reason="needs Busted (Lua)")
def test_a_real_run_reports_each_outcome(tmp_path):
    run = BustedAdapter().run(project(tmp_path / "ok"))
    assert run.status.value == "PASS" and [i.outcome.value for i in run.invocations] == ["PASSED", "PASSED", "SKIPPED"]
    run = BustedAdapter().run(project(tmp_path / "bad", quantity="1"))
    assert run.status.value == "FAIL" and {i.invocation_id: i.outcome.value for i in run.invocations}[
        "spec/cart_spec.lua::cart adds up price times quantity"] == "FAILED"
