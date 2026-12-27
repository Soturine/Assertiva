"""`go test` run by the engine. Every project of `fixtures/go-edge` is read twice with the same expectations: from the
events a real Go 1.27.5 wrote for it, and by running Go itself where it is installed."""

import json
import shutil
from pathlib import Path

import pytest

from assertiva.adapters import go_test, runner_adapters
from assertiva.adapters.ci_common import command_check
from assertiva.adapters.coverage_reports import load_coverage_report
from assertiva.adapters.go_project import modules
from assertiva.adapters.go_test import GoTestAdapter, go_test_args, read_events
from assertiva.adapters.go_tests import go_facts
from assertiva.failures import origin, raise_site
from assertiva.process import CommandResult
from assertiva.verification import GateMode, SupportLevel

from conftest import write

FIXTURES = Path(__file__).parent / "fixtures"
EDGE = FIXTURES / "go-edge"
STOCK = FIXTURES / "go-stock"
needs_go = pytest.mark.skipif(not go_test.go_executable(), reason="Go is not installed here")

# project -> (status, outcome of each test, what each collection error or limitation must say)
EXPECTED = {
    "broken": ("FAIL", {"ok/ok_test.go::TestFine": "PASSED"}, ["example.com/broken: the package did not build", "undefined: undefinedName"]),
    "panics": ("FAIL", {"x_test.go::TestBefore": "PASSED", "x_test.go::TestAt": "FAILED", "x_test.go::TestAfter": "NOT_RUN"}, []),
    "slow": ("FAIL", {"x_test.go::TestQuick": "PASSED", "x_test.go::TestForever": "ERROR", "x_test.go::TestNever": "NOT_RUN"}, []),
    "exits": ("FAIL", {}, ["the package passed without running 1 of its tests: x_test.go::TestAdd"]),
    "mainfails": ("FAIL", {"x_test.go::TestAdd": "PASSED"}, ["failed outside its tests", "the database is still open"]),
    "subs": ("FAIL", {"x_test.go::TestTable": "FAILED", "x_test.go::TestTable/a_b": "PASSED", "x_test.go::TestTable/a_b#01": "FAILED"}, []),
    "offline": ("BLOCKED", {}, ["the module's dependencies are not on this machine", "github.com/stretchr/testify"]),
    "newer": ("BLOCKED", {}, ["the project needs Go 1.99 and this machine has 1."]),
    "skips": ("UNKNOWN", {"x_test.go::TestAdd": "SKIPPED"}, ["no test was executed"]),
}


def result(command, code=0, stdout="", stderr=""):
    return CommandResult(command=command, cwd="", started_at="", duration_s=0.1, timeout_s=1, returncode=code, stdout=stdout, stderr=stderr)


def pretend(monkeypatch, answer):
    """Go replaced by what it once wrote. ``answer(folder)`` gives (events, stderr, exit code)."""
    ran = []

    def run(command, cwd, env=None, timeout_s=None, output_limit=None):
        ran.append((command, Path(cwd), env))
        if command[1] == "env":
            return result(command, stdout="go1.27.5\n")
        events, stderr, code = answer(Path(cwd))
        return result(command, code, events, stderr)

    monkeypatch.setattr(go_test, "go_executable", lambda: "go")
    monkeypatch.setattr(go_test, "run_command", run)
    return ran


def recorded(folder, name="events.jsonl"):
    events = (folder / name).read_text(encoding="utf-8").replace("{ROOT}", str(folder).replace("\\", "/"))
    stderr = (folder / "stderr.txt").read_text(encoding="utf-8") if (folder / "stderr.txt").is_file() else ""
    return events, stderr, int('"Action":"fail"' in events or bool(stderr))


def copied(tmp_path, name):
    return Path(shutil.copytree(EDGE / name, tmp_path / name))


def agrees(run, name):
    status, outcomes, said = EXPECTED[name]
    assert run.status.value == status, (run.limitations, run.collection_errors)
    assert {i.invocation_id: i.outcome.value for i in run.invocations} == outcomes
    everything = " ".join(run.collection_errors + run.limitations)
    assert all(part in everything for part in said), everything


@pytest.mark.parametrize("name", EXPECTED)
def test_what_go_wrote_is_read(tmp_path, monkeypatch, name):
    ran = pretend(monkeypatch, recorded)
    agrees(GoTestAdapter().run(copied(tmp_path, name)), name)
    command, _, env = ran[-1]
    assert command[:3] == ["go", "test", "-json"] and command[-2:] == ["-count=1", "./..."]
    assert env["GOTOOLCHAIN"] == "local" and env["GOPROXY"] == "off"  # nothing is downloaded by a run


@pytest.mark.integration
@needs_go
@pytest.mark.parametrize("name", [n for n in EXPECTED if n != "slow"])
def test_what_go_does_now_is_read_the_same_way(tmp_path, monkeypatch, name):
    monkeypatch.setenv("GOMODCACHE", str(tmp_path / "modules"))  # `offline` must not find testify on this machine
    agrees(GoTestAdapter(timeout_s=120).run(copied(tmp_path, name)), name)


# --- what a failure says ----------------------------------------------------------------------------------------------

def test_a_failure_names_the_file_as_the_project_does(tmp_path, monkeypatch):
    pretend(monkeypatch, recorded)
    run = GoTestAdapter().run(copied(tmp_path, "subs"))
    by_id = {i.invocation_id: i for i in run.invocations}
    failed = by_id["x_test.go::TestTable/a_b#01"]
    assert failed.message == "x_test.go:12: Add = 3, want 4"
    assert failed.declaration_id == "x_test.go::TestTable" and failed.parameters_id == "a_b#01" and failed.markers == ("go:example.com/subs",)
    assert by_id["x_test.go::TestTable"].message == "a subtest failed"
    assert origin(failed.message, failed.source_paths)[1].startswith("an assertion did not hold")


def test_a_panic_ends_where_the_project_raised_it(tmp_path, monkeypatch):
    pretend(monkeypatch, recorded)
    run = GoTestAdapter().run(copied(tmp_path, "panics"))
    message = next(i.message for i in run.invocations if i.outcome.value == "FAILED")
    assert message.splitlines()[0] == "panic: runtime error: index out of range [3] with length 1"
    assert message.splitlines()[-1] == "x.go:5"
    assert raise_site(message) == ("panic", "x.go:5")
    assert origin(message, ("x_test.go",))[0] == "PRODUCT"


def test_a_test_that_never_ended_is_not_a_pass(tmp_path, monkeypatch):
    kept = [line for line in (EDGE / "subs/events.jsonl").read_text(encoding="utf-8").splitlines()]
    cut = next(i for i, line in enumerate(kept) if '"Test":"TestTable/a_b#01"' in line)
    pretend(monkeypatch, lambda folder: ("\n".join([*kept[:cut + 1], kept[cut + 1][:40]]), "", 1))
    run = GoTestAdapter().run(copied(tmp_path, "subs"))
    outcomes = {i.invocation_id: i.outcome.value for i in run.invocations}
    assert outcomes["x_test.go::TestTable/a_b#01"] == "ERROR" and run.status.value == "FAIL"
    assert any("the package has no result" in e for e in run.collection_errors)
    assert any("1 line(s) of the output" in li for li in run.limitations)


def test_lost_results_are_never_a_pass(tmp_path, monkeypatch):
    lines = (EDGE / "broken/events.jsonl").read_text(encoding="utf-8").splitlines()
    ok = [line for line in lines if "broken/ok" in line]
    project = copied(tmp_path, "broken")
    (project / "x_test.go").unlink()
    pretend(monkeypatch, lambda folder: ("\n".join([*ok, '{"Action":"run","Pack']), "", 0))
    assert GoTestAdapter().run(project).status.value == "UNKNOWN"


def test_older_go_reports_a_build_failure_as_text():
    events = read_events("# example.com/a [example.com/a.test]\n./a_test.go:5:2: undefined: x\nFAIL\texample.com/a [build failed]\nFAIL\n")
    assert events.packages["example.com/a"].build == "build failed" and not events.lost


def test_an_exit_code_nothing_explains_is_a_failure(tmp_path, monkeypatch):
    lines = [line for line in (EDGE / "broken/events.jsonl").read_text(encoding="utf-8").splitlines() if "broken/ok" in line]
    project = copied(tmp_path, "broken")
    (project / "x_test.go").unlink()
    pretend(monkeypatch, lambda folder: ("\n".join(lines), "go: something else went wrong", 2))
    run = GoTestAdapter().run(project)
    assert run.status.value == "FAIL" and "go test ended with code 2: go: something else went wrong" in run.collection_errors[0]


# --- modules ----------------------------------------------------------------------------------------------------------

def test_every_module_runs_and_names_its_result(tmp_path, monkeypatch):
    project = Path(shutil.copytree(STOCK, tmp_path / "stock"))
    ran = pretend(monkeypatch, lambda folder: (recorded(EDGE / "skips")[0], "", 0))
    run = GoTestAdapter().run(project)
    assert [cwd.relative_to(project).as_posix() for command, cwd, _ in ran if command[1] == "test"] == [".", "legacy"]
    assert [m["path"] for m in run.metadata["modules"]] == ["example.com/stock", "example.com/stock/legacy"]
    assert {c["folder"] for c in run.metadata["commands"]} == {".", "legacy"}


@pytest.mark.integration
@needs_go
def test_a_green_root_does_not_hide_the_module_it_never_reaches():
    truth = json.loads((STOCK / "GROUND_TRUTH.json").read_text(encoding="utf-8"))["native"]
    run = GoTestAdapter(timeout_s=300).run(STOCK, coverage=True)
    failing = {i.invocation_id.split("::")[1] for i in run.invocations if i.outcome.value == "FAILED"}
    assert failing == set(truth["module example.com/stock/legacy"]["failing"]) and run.status.value == "FAIL"
    assert {i.invocation_id.split("::")[1] for i in run.invocations if i.outcome.value == "SKIPPED"} == set(truth["skipped"])
    assert not {i.invocation_id.split("::")[1] for i in run.invocations} & set(truth["not_tests"])
    assert {c["exit_code"] for c in run.metadata["commands"]} == {0, 1}
    assert {i.declaration_id for i in run.invocations} == {f.test_id for f in go_facts(STOCK)}  # read and run name a test alike
    assert set(run.coverage.per_file) == {"stock/stock.go", "web/web.go", "legacy/labels.go"} and run.coverage.percent("branch") is None


def test_folders_that_are_not_the_projects_are_left_out(tmp_path):
    for folder in ("", "tools", "vendor/x", "testdata/y", "tests/fixtures/z", "_old", ".cache/w"):
        write(tmp_path / folder / "go.mod", f"module example.com/{folder or 'root'}\n\ngo 1.24\n")
    assert [m.folder for m in modules(tmp_path)] == ["", "tools"]


def test_a_workspace_that_leaves_the_project_is_not_run(tmp_path, monkeypatch):
    project = copied(tmp_path, "skips")
    write(project / "go.work", "go 1.24\n\nuse (\n\t.\n\t../other\n)\n")
    pretend(monkeypatch, recorded)
    run = GoTestAdapter().run(project)
    assert run.status.value == "BLOCKED" and "go.work uses a folder outside the project: ../other" in run.limitations[0]


def test_no_go_is_blocked(tmp_path, monkeypatch):
    monkeypatch.setenv("ASSERTIVA_GO", str(tmp_path / "missing"))
    run = GoTestAdapter().run(copied(tmp_path, "skips"))
    assert run.status.value == "BLOCKED" and run.limitations == ["Go was not found (PATH or ASSERTIVA_GO)"]


def test_only_a_project_with_go_tests_is_recognized(tmp_path):
    write(tmp_path / "go.mod", "module example.com/x\n")
    write(tmp_path / "x.go", "package x\n")
    assert GoTestAdapter().supports(tmp_path) is SupportLevel.UNSUPPORTED
    write(tmp_path / "in/x_test.go", "package in\n")
    assert [a.adapter_id for a in runner_adapters(tmp_path)] == ["go-test"]


# --- selection and declared commands ----------------------------------------------------------------------------------

def test_a_selection_runs_only_its_packages(tmp_path, monkeypatch):
    project = Path(shutil.copytree(STOCK, tmp_path / "stock"))
    ran = pretend(monkeypatch, lambda folder: ("", "", 0))
    GoTestAdapter().run(project, args=["stock/stock_test.go::TestTotal/one_unit", "web/web_test.go", "legacy/labels_test.go::TestLabelIsUpperCase"])
    commands = [(command[4:], cwd.name) for command, cwd, _ in ran if command[1] == "test"]
    assert commands == [(["-count=1", "-run=^(TestTotal)$", "./stock"], "stock"),
                        (["-count=1", "-run=^(TestSaleAnswersOK|TestUnknownItemIsNotFound)$", "./web"], "stock"),
                        (["-count=1", "-run=^(TestLabelIsUpperCase)$", "./"], "legacy")]


def test_a_selected_test_that_does_not_exist_is_said(tmp_path, monkeypatch):
    pretend(monkeypatch, lambda folder: ("", "", 0))
    run = GoTestAdapter().run(copied(tmp_path, "skips"), args=["x_test.go::TestGone"])
    assert run.status.value == "UNKNOWN" and any("TestGone" in li for li in run.limitations)


@pytest.mark.parametrize(("command", "args"), [
    ("go test ./...", ["./..."]), ("CGO_ENABLED=1 go test -race -json ./...", ["-race", "./..."]),
    ("go test -fuzz=FuzzTotal ./stock", ["-fuzztime=10s", "-fuzz=FuzzTotal", "./stock"]),
    ("go test -fuzz FuzzTotal -fuzztime 1m ./stock", ["-fuzz", "FuzzTotal", "-fuzztime", "1m", "./stock"]),
    ("go vet ./...", None), ("gotestsum ./...", None)])
def test_a_declared_command_is_reproduced(command, args):
    assert go_test_args(command) == args


def test_a_declared_step_is_run_by_the_adapter():
    check = command_check("gha", "c1", "go test -race ./...", "ci.yml", GateMode.UNKNOWN, {})
    assert GoTestAdapter().reproduction_args(check) == ["-race", "./..."]
    assert not GoTestAdapter().equivalent_to_default(["-race", "./..."]) and GoTestAdapter().equivalent_to_default(["-v", "./..."])


@pytest.mark.parametrize(("command", "kind"), [
    ("go vet ./...", "STATIC_ANALYSIS"), ("staticcheck ./...", "STATIC_ANALYSIS"), ("golangci-lint run", "LINT"), ("golangci-lint fmt", "FORMAT"),
    ("gofmt -l .", "FORMAT"), ("govulncheck ./...", "DEPENDENCY"), ("gremlins unleash", "MUTATION"), ("gotestsum -- -race ./...", "TEST")])
def test_the_other_go_tools_are_checks_of_their_own(command, kind):
    assert command_check("gha", "c1", command, "ci.yml", GateMode.UNKNOWN, {}).kind.value == kind


def test_preparing_modules_is_not_a_check():
    assert command_check("gha", "c1", "go mod download", "ci.yml", GateMode.UNKNOWN, {}) is None


def test_the_go_a_project_declares_is_compared_with_the_one_ci_selects(tmp_path):
    from assertiva.adapters.github_actions import GitHubActionsAdapter

    write(tmp_path / "go.mod", "module example.com/x\n\ngo 1.24.3\n")
    assert GoTestAdapter().declared_matrix(tmp_path) == {"go": {"values": ["1.24"], "source": "go.mod go 1.24.3"}}
    for given, values in (("go-version: '1.27'", ["1.27"]), ("go-version-file: go.mod", ["*"])):
        write(tmp_path / ".github/workflows/ci.yml", f"on: push\njobs:\n  t:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/setup-go@v6\n        with:\n          {given}\n      - run: go test ./...\n")
        [check] = GitHubActionsAdapter().discover(tmp_path)
        assert check.metadata["matrix_values"]["go"] == values


def test_a_benchmark_is_a_measure_and_not_a_test(tmp_path, monkeypatch):
    pretend(monkeypatch, lambda folder: recorded(EDGE / "subs", "benchmark.jsonl"))
    run = GoTestAdapter().run(copied(tmp_path, "subs"), args=["-run=^$", "-bench=.", "./..."])
    assert run.invocations == [] and run.status.value == "UNKNOWN"
    assert run.metadata["benchmarks"]["BenchmarkAdd"] == {"runs": 100, "ns/op": 13.0, "B/op": 0.0, "allocs/op": 0.0}


def test_an_input_that_fuzzing_found_is_kept(tmp_path, monkeypatch):
    project = copied(tmp_path, "skips")

    def fuzz(folder):
        write(folder / "testdata/fuzz/FuzzSmall/09c1", "go test fuzz v1\nint(10)\n")
        event = {"Package": "example.com/skips", "Test": "FuzzSmall"}
        said = "    Failing input written to testdata/fuzz/FuzzSmall/09c1\n"
        return "\n".join(json.dumps({**event, **e}) for e in ({"Action": "run"}, {"Action": "output", "Output": said}, {"Action": "fail", "Elapsed": 1})), "", 1

    pretend(monkeypatch, fuzz)
    run = GoTestAdapter().run(project, args=["-fuzz=FuzzSmall", "-fuzztime=10s", "."])
    assert run.status.value == "FAIL"
    assert run.metadata["fuzz_inputs"] == {"testdata/fuzz/FuzzSmall/09c1": "go test fuzz v1\nint(10)\n"}


# --- coverage ---------------------------------------------------------------------------------------------------------

def test_a_profile_counts_each_block_once(tmp_path):
    write(tmp_path / "go.mod", "module example.com/shop\n\ngo 1.24\n")
    profile = write(tmp_path / "c.out", "mode: count\nexample.com/shop/cart/cart.go:3.2,5.3 4 0\nexample.com/shop/cart/cart.go:3.2,5.3 4 7\n"
                                        "example.com/shop/cart/cart.go:6.2,7.3 1 0\nexample.org/other/x.go:1.1,2.2 5 1\n")
    summary = load_coverage_report(tmp_path / "c.out" if profile is None else profile, tmp_path)
    assert summary.counts == {"statement": {"covered": 9, "total": 10}} and summary.line_percent is None and summary.branch_percent is None
    assert set(summary.per_file) == {"cart/cart.go", "example.org/other/x.go"}


@pytest.mark.parametrize("text", ["mode: set\n", "mode: set\nnot a block\n"])
def test_a_profile_without_blocks_gives_no_number(tmp_path, text):
    (tmp_path / "c.out").write_text(text)
    assert load_coverage_report(tmp_path / "c.out").error
