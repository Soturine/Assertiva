"""Gremlins (Go mutation testing): its report and a run by the engine. The reports are the real ones of Gremlins 0.10.2
on `fixtures/go-stock`, with its own suite and with the stronger one; the last test runs the tool where it is installed."""

import json
import shutil
from pathlib import Path

import pytest

from assertiva.adapters import gremlins
from assertiva.adapters.go_test import go_executable
from assertiva.adapters.mutation import load_mutation_report, mutation_tools, run_mutation_tool
from assertiva.models import MutantStatus as S
from assertiva.process import CommandResult

from conftest import write

FIXTURES = Path(__file__).parent / "fixtures"
REPORTS = FIXTURES / "gremlins-results"


def by_operator(run, line):
    return {m.operator: m for m in run.mutants if m.path == "stock/stock.go" and m.line == line}


def test_the_report_says_which_change_no_test_noticed():
    weak, strong = (load_mutation_report(REPORTS / f"{name}.json") for name in ("weak-suite", "stronger-suite"))
    assert weak.error is None and weak.tool == "Gremlins" and weak.killers_complete is False
    # `quantity >= 10` -> `quantity > 10`: the seeded fault `discount-from-eleven`, found by the tool on its own
    survivor, killed = by_operator(weak, 83)["CONDITIONALS_BOUNDARY"], by_operator(strong, 83)["CONDITIONALS_BOUNDARY"]
    assert survivor.status is S.SURVIVED and survivor.replacement == "if quantity > 10 {" and survivor.killed_by == ()
    assert killed.status is S.KILLED and killed.killed_by == ("example.com/stock/stock.TestDiscountStartsAtTen",)
    assert survivor.stable_id == killed.stable_id == "example.com/stock/stock/stock.go:Total:CONDITIONALS_BOUNDARY#1"
    assert strong.count(S.SURVIVED) < weak.count(S.SURVIVED) and strong.count(S.KILLED) > weak.count(S.KILLED)


def test_every_state_of_a_mutant_keeps_its_meaning(tmp_path):
    states = ["KILLED", "LIVED", "NOT COVERED", "RUN TIMED OUT", "TIMED OUT", "NOT VIABLE", "ERRORED", "FLAKY", "SKIPPED", "RUNNABLE", "NEW STATE"]
    data = {"schema_version": 1, "go_module": "example.com/x", "files": [{"file_name": "x.go", "mutations": [
        {"type": "T", "status": s, "line": n, "column": 1, "package": "example.com/x/in"} for n, s in enumerate(states)]}]}
    write(tmp_path / "r.json", json.dumps(data))
    run = load_mutation_report(tmp_path / "r.json")
    assert [m.status for m in run.mutants] == [S.KILLED, S.SURVIVED, S.NO_COVERAGE, S.TIMEOUT, S.UNKNOWN, S.ERROR, S.UNKNOWN, S.UNKNOWN, S.IGNORED, S.UNKNOWN, S.UNKNOWN]
    assert {m.path for m in run.mutants} == {"in/x.go"}  # with one package the tool names the file alone
    assert "covers building" in run.mutants[4].status_reason and "NEW STATE" in run.mutants[-1].status_reason


def test_it_applies_to_go_modules_with_tests_and_says_what_is_missing(tmp_path, monkeypatch):
    def tool(root):
        return next(t for t in mutation_tools(root, "python") if t["tool"] == "gremlins")

    monkeypatch.setenv("ASSERTIVA_GREMLINS", str(tmp_path / "missing"))
    assert not tool(tmp_path)["applies"]
    write(tmp_path / "go.mod", "module example.com/x\n")
    write(tmp_path / "x_test.go", "package x\n")
    assert tool(tmp_path)["applies"] and tool(tmp_path)["blocked"] == "Gremlins was not found (PATH or ASSERTIVA_GREMLINS)"


def pretend(monkeypatch, report=None, output="", code=0):
    ran = []

    def run(command, cwd, env=None, timeout_s=None, output_limit=None):
        ran.append((command, Path(cwd), env))
        if report and "--output" in command:
            Path(command[command.index("--output") + 1]).write_text(report, encoding="utf-8")
        return CommandResult(command, str(cwd), "", 0.1, 1, code, stdout="gremlins version 0.10.2 linux/amd64" if "--version" in command else output)

    monkeypatch.setattr(gremlins, "executable", lambda: "gremlins")
    monkeypatch.setattr("assertiva.adapters.go_test.go_executable", lambda: "/opt/go/bin/go")
    monkeypatch.setattr(gremlins, "run_command", run)
    return ran


def test_only_the_target_is_mutated_in_its_own_module(tmp_path, monkeypatch):
    project = Path(shutil.copytree(FIXTURES / "go-stock", tmp_path / "p"))
    write(project / "stock/other.go", "package stock\n")
    ran = pretend(monkeypatch, (REPORTS / "weak-suite.json").read_text(encoding="utf-8"))
    run = run_mutation_tool(project, "python", ["stock/stock.go"], tool="gremlins")
    command, cwd, env = ran[-1]
    assert run.error is None and {m.path for m in run.mutants} == {"stock/stock.go"} and run.finished
    assert command[1:3] == ["unleash", "./stock"] and command[command.index("--exclude-files") + 1] == "^stock/other\\.go$"
    assert cwd != project and env["GOPROXY"] == "off" and env["PATH"].startswith(str(Path("/opt/go/bin")))
    assert run.test_locations["example.com/stock/stock.TestTotal"] == "stock/stock_test.go"
    assert list(run.sources) == ["stock/stock.go"] and list(run.test_sources) == ["stock/stock_test.go"]


def test_a_red_suite_has_no_mutants(tmp_path, monkeypatch):
    pretend(monkeypatch, output="ERROR: failed to gather coverage: impossible to executeCoverage coverage: exit status 1", code=1)
    run = run_mutation_tool(FIXTURES / "go-stock", "python", ["legacy/labels.go"], tool="gremlins")
    assert run.error == "example.com/stock/legacy: the tests do not pass on this state before mutation; no mutant was run"
    assert run.mutants == [] and run.finished is False


@pytest.mark.parametrize("target", ["stock/stock_test.go", "../x.go", "GROUND_TRUTH.json"])
def test_a_target_that_is_not_product_code_is_refused(monkeypatch, target):
    ran = pretend(monkeypatch)
    assert "mutation targets must be Go files" in run_mutation_tool(FIXTURES / "go-stock", "python", [target], tool="gremlins").error and ran == []


@pytest.mark.integration
@pytest.mark.skipif(not (gremlins.executable() and go_executable()), reason="Gremlins or Go is not installed here")
def test_the_tool_itself_tells_a_caught_change_from_a_missed_one(tmp_path):
    write(tmp_path / "go.mod", "module example.com/age\n\ngo 1.24\n")
    write(tmp_path / "age.go", "package age\n\nfunc Adult(years int) bool { return years >= 18 }\n")
    write(tmp_path / "age_test.go", 'package age\n\nimport "testing"\n\nfunc TestAdult(t *testing.T) {\n\tif !Adult(30) || Adult(5) {\n\t\tt.Fatal("30 is an adult and 5 is not")\n\t}\n}\n')
    run = run_mutation_tool(tmp_path, "python", ["age.go"], tool="gremlins")
    assert run.error is None and {m.operator: m.status for m in run.mutants} == {"CONDITIONALS_BOUNDARY": S.SURVIVED, "CONDITIONALS_NEGATION": S.KILLED}
    write(tmp_path / "red_test.go", 'package age\n\nimport "testing"\n\nfunc TestRed(t *testing.T) { t.Fatal("red") }\n')
    assert "do not pass on this state before mutation" in run_mutation_tool(tmp_path, "python", ["age.go"], tool="gremlins").error
