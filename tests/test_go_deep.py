"""The race detector and fuzzing of Go, asked for by `--race` and `--fuzz`: read from what a real Go 1.27.5 wrote, and by running it."""

import json

import pytest

from assertiva.adapters.go_deep import fuzz_seconds, fuzz_targets, run_fuzz, run_race
from assertiva.audit import run_audit
from assertiva.cli import main

from conftest import write
from test_go_test import copied, needs_go, pretend, recorded


def events(*items, package="example.com/fuzzes/label", test="FuzzClean"):
    end = {"Package": package, "Action": "fail" if items[-1]["Action"] == "fail" else "pass", "Elapsed": 1}
    return "\n".join([*(json.dumps({"Package": package, "Test": test, **e}) for e in items), json.dumps(end)])


def passed(_folder):
    return events({"Action": "run"}, {"Action": "pass", "Elapsed": 1}), "", 0


def one_race(deep):
    assert deep.status.value == "FAIL" and len(deep.found) == 1
    [race] = deep.found
    assert {a["at"] for a in race["accesses"]} == {"x.go:12"} and any(a["access"] == "write" for a in race["accesses"]) and race["tests"] == ["x_test.go::TestMany"]
    assert deep.commands[0][3:4] == ["-timeout=" + deep.commands[0][3].split("=")[1]] and "-race" in deep.commands[0] and deep.tests == {"ran": 2, "failed": 1}
    assert not deep.limitations


def broken_target(deep):
    assert deep.status.value == "FAIL" and deep.detail.startswith("1 of 2")
    clean, short = deep.targets
    assert clean["target"] == "label/label_test.go::FuzzClean" and clean["status"] == "PASS" and clean["execs"] > 1000
    assert short["target"] == "trim/trim_test.go::FuzzShort" and short["status"] == "FAIL"
    [found] = deep.found
    said, *frames = found["message"].splitlines()
    assert said.startswith("panic: runtime error: slice bounds out of range [:8]") and frames == ["trim/trim_test.go:8", "trim/trim.go:5"]


def test_a_race_is_named_by_its_two_places(tmp_path, monkeypatch):
    pretend(monkeypatch, lambda folder: recorded(folder, "race.jsonl"))
    one_race(run_race(copied(tmp_path, "races"), 60))


def test_the_input_that_broke_a_target_is_kept(tmp_path, monkeypatch):
    project = copied(tmp_path, "fuzzes")

    def answer(folder, last=[0]):
        last[0] += 1
        if last[0] == 1:
            return recorded(folder, "label.jsonl")
        write(folder / "trim/testdata/fuzz/FuzzShort/771e938e4458e983", 'go test fuzz v1\nstring("0")\n')
        return recorded(folder, "trim.jsonl")

    ran = pretend(monkeypatch, answer)
    deep = run_fuzz(project, 60, "5s")
    broken_target(deep)
    assert deep.found[0]["inputs"] == {"trim/testdata/fuzz/FuzzShort/771e938e4458e983": 'go test fuzz v1\nstring("0")\n'}
    assert deep.found[0]["rerun"] == "go test -run=FuzzShort/771e938e4458e983 ./trim"
    assert [c[-4:] for c, _, _ in ran if c[1] == "test"] == [["-run=^$", "-fuzz=^FuzzClean$", "-fuzztime=5s", "./label"], ["-run=^$", "-fuzz=^FuzzShort$", "-fuzztime=5s", "./trim"]]


@pytest.mark.integration
@needs_go
def test_what_go_finds_now(tmp_path):
    one_race(run_race(copied(tmp_path, "races"), 300))
    deep = run_fuzz(copied(tmp_path, "fuzzes"), 300, "3s")
    broken_target(deep)
    [(name, text)] = deep.found[0]["inputs"].items()
    assert name.startswith("trim/testdata/fuzz/FuzzShort/") and text.startswith("go test fuzz v1")


@pytest.mark.parametrize("said", ["go: -race requires cgo; enable cgo by setting CGO_ENABLED=1", 'cgo: C compiler "gcc" not found: exec: "gcc": executable file not found in $PATH',
                                  "go: -race is not supported on linux/386"])
def test_a_machine_without_a_c_compiler_is_blocked(tmp_path, monkeypatch, said):
    pretend(monkeypatch, lambda folder: ("", said + "\n", 2))
    deep = run_race(copied(tmp_path, "races"), 60)
    assert deep.status.value == "BLOCKED" and "the race detector cannot run here" in deep.detail and deep.found == []


def test_a_test_that_fails_only_with_the_detector_is_said_and_is_not_a_race(tmp_path, monkeypatch):
    slow = events({"Action": "run"}, {"Action": "output", "Output": "    x_test.go:9: too slow\n"}, {"Action": "fail", "Elapsed": 1}, package="example.com/races", test="TestOne")
    pretend(monkeypatch, lambda folder: (slow, "", 1))
    project = copied(tmp_path, "races")
    deep = run_race(project, 60)
    assert deep.status.value == "UNKNOWN" and deep.found == [] and "fail only with the race detector" in deep.limitations[0]
    assert run_race(project, 60, failing={"x_test.go::TestOne"}).status.value == "PASS"  # it fails without the detector too


def test_a_race_outside_the_tests_counts(tmp_path, monkeypatch):
    def answer(folder):
        text, stderr, code = recorded(folder, "race.jsonl")
        return "\n".join(line.replace('"Test":"TestMany",', "") if "TestMany" in line and '"output"' in line else line for line in text.splitlines()), stderr, code

    pretend(monkeypatch, answer)
    deep = run_race(copied(tmp_path, "races"), 60)
    assert deep.status.value == "FAIL" and "example.com/races" in deep.found[0]["tests"]


@pytest.mark.parametrize("answer, status, said", [
    (events({"Action": "run"}, {"Action": "output", "Output": "    context deadline exceeded\n"}, {"Action": "fail", "Elapsed": 5}), "UNKNOWN", "without a result"),
    (events({"Action": "run"}, {"Action": "skip", "Elapsed": 0}), "UNKNOWN", "skipped itself"),
    (events({"Action": "run"}, {"Action": "output", "Output": "fuzz: elapsed: 5s, gathering baseline coverage: 90/800 completed\n"}, {"Action": "pass", "Elapsed": 5}),
     "UNKNOWN", "before Go tried a new input"),
    ("", "UNKNOWN", "go test ended with code 1")])
def test_a_target_without_a_result_never_passes(tmp_path, monkeypatch, answer, status, said):
    pretend(monkeypatch, lambda folder: (answer, "", int("fail" in answer or not answer)))
    deep = run_fuzz(copied(tmp_path, "fuzzes"), 60, "5s", ["label/label_test.go"])
    assert deep.status.value == status and deep.found == [] and said in deep.targets[0]["detail"]


def test_the_time_limit_is_shared_and_the_targets_left_out_are_said(tmp_path, monkeypatch):
    pretend(monkeypatch, passed)
    deep = run_fuzz(copied(tmp_path, "fuzzes"), 4, "5s")
    assert deep.status.value == "UNKNOWN" and {t["status"] for t in deep.targets} == {"NOT_RUN"} and "the time limit of 4s" in deep.targets[0]["detail"]


def test_targets_of_every_module_run_in_their_own(tmp_path, monkeypatch):
    project = copied(tmp_path, "fuzzes")
    write(project / "tools/go.mod", "module example.com/tools\n\ngo 1.24\n")
    write(project / "tools/deep/a_test.go", "package deep\n\nfunc FuzzDeep(f *testing.F) {}\nfunc Fuzzy(f *testing.F) {}\n")
    write(project / "testdata/b_test.go", "package b\n\nfunc FuzzNo(f *testing.F) {}\n")
    assert [(m.folder, file, name) for m, _, file, name in fuzz_targets(project)][-1:] == [("tools", "tools/deep/a_test.go", "FuzzDeep")] and len(fuzz_targets(project)) == 3
    ran = pretend(monkeypatch, passed)
    run_fuzz(project, 60, "1x", ["tools/deep/a_test.go"])
    command, folder, _ = ran[-1]
    assert command[-1] == "./deep" and folder == project / "tools"


@pytest.mark.parametrize("written, seconds", [("10s", 10), ("1m30s", 90), ("500ms", 0.5), ("1000x", None)])
def test_the_time_of_a_target(written, seconds):
    assert fuzz_seconds(written) == seconds


@pytest.mark.parametrize("written", ["10", "0s", "s", "-5s", "1d", "5s; rm"])
def test_a_time_go_would_not_take_is_refused(tmp_path, written, capsys):
    assert main(["audit", str(copied(tmp_path, "fuzzes")), "--execute", f"--fuzz={written}"]) == 2
    assert "--fuzz takes the time" in capsys.readouterr().err


def test_they_need_the_tests_to_run(tmp_path, capsys):
    assert main(["audit", str(copied(tmp_path, "races")), "--race"]) == 2 and "add --execute" in capsys.readouterr().err


def test_the_audit_reports_both(tmp_path, monkeypatch):
    project = copied(tmp_path, "races")
    ran = pretend(monkeypatch, lambda folder: recorded(folder, "race.jsonl"))
    report = run_audit(project, execute=True, race=True, fuzz="5s")
    race, fuzz = report["go_deep"]
    assert race["status"] == "FAIL" and fuzz["status"] == "NOT_RUN" and fuzz["detail"] == "the project has no fuzz target"
    finding = next(f for f in report["findings"] if f["code"] == "GO_DATA_RACE")
    assert finding["severity"] == "high" and finding["evidence"]["files"] == ["x.go"] and "x.go:12" in finding["evidence"]["races"][0]
    assert any("race detector of Go: 1 data race(s)" in li for li in report["claim_boundary"]["observed"])
    assert any("no fuzz target" in li for li in report["claim_boundary"]["not_evidenced"])
    assert sum("-race" in c for c, _, _ in ran) == 1
    assert run_audit(project)["go_deep"] == []


def test_a_project_without_go_says_so(tmp_path):
    write(tmp_path / "p/test_a.py", "def test_a():\n    assert 1 + 1 == 2\n")
    [race] = run_audit(tmp_path / "p", execute=True, race=True)["go_deep"]
    assert race["status"] == "NOT_RUN" and "no Go module" in race["detail"]


def test_what_the_report_says_has_a_translation():
    from assertiva.audit import FUZZ_LIMIT, RACE_LIMIT
    from assertiva.report_html import narrate

    blocked = "the race detector cannot run here: -race requires cgo (it needs cgo and a C compiler)"
    said = [RACE_LIMIT, FUZZ_LIMIT, blocked, f"race detector of Go: {blocked}", "race detector of Go: 2 data race(s) in 40 test results", "race detector of Go: no data race was reported in 9 test results",
            "race detector of Go: no data race was reported in 9 test results, and not everything ran to its end", "race detector of Go: the project has no Go module with tests",
            "race detector of Go: the change selects no Go test", "fuzzing of Go: the change selects no Go test", "fuzzing of Go: the project has no Go module with tests",
            "fuzzing of Go: the project has no fuzz target", "fuzzing of Go: no fuzz target is in the selected tests", "fuzzing of Go: 1 of 3 fuzz target(s) broke, 10s each",
            "fuzzing of Go: no input broke 2 of 3 fuzz target(s), 10s each (99 inputs tried)", "fuzzing of Go: the target skipped itself",
            "a_test.go::FuzzA: its time (3s) ended before Go tried a new input: only the inputs already known ran", "a_test.go::FuzzA: the target skipped itself",
            "a_test.go::FuzzA: the time limit of 900s was used by the targets before it", "a_test.go::FuzzA: Go ended the target at its time limit without a result (context deadline exceeded)",
            "with the race detector: example.com/x: the package did not build: undefined: y",
            "1 test(s) fail only with the race detector, and no race was reported in them (it is slower: a time limit can end first): a_test.go::TestA"]
    assert [s for s in said if narrate(s) is None] == []
