"""Stryker.NET, cargo-mutants and Infection: their reports, what they are asked to do, and real runs by the engine.

The real runs need the tools: without them the tests skip, and a tool named in ASSERTIVA_REQUIRE_MUTATORS fails instead. The PHP
project needs its packages, so ASSERTIVA_PREPARED_STACKS names the folder that has it with them (`mutation-php`).
"""

from __future__ import annotations

import json
import os
import re
import shutil
from pathlib import Path

import pytest

from assertiva import cli
from assertiva.adapters import cargo_mutants, infection, native_mutation, stryker_net
from assertiva.adapters.mutation import load_mutation_report, mutation_tools, run_mutation_tool
from assertiva.adapters.rust_tests import without_tests
from assertiva.workspace import tree_fingerprint

from conftest import write

PROJECTS = Path(__file__).parent / "fixtures" / "mutation-stacks"

LOG = """     Running `rustc --crate-name shop --edition=2021 src/lib.rs --error-format=json --emit=dep-info,link --test --check-cfg 'cfg(docsrs,test)' -C extra-filename=-d4fe96ad28974a43 --out-dir /t/deps`
     Running `rustc --crate-name orders --edition=2021 tests/orders.rs --error-format=json --emit=dep-info,link --test -C extra-filename=-75553d123732aa63 --out-dir /t/deps`
"""
RUN = """     Running `/t/deps/shop-d4fe96ad28974a43`
test fees::tests::small ... FAILED
test fees::tests::other ... ok
     Running `'C:\\t\\deps\\orders-75553d123732aa63.exe' --quiet`
test refused - should panic ... FAILED
   Doc-tests shop
test src/lib.rs - half (line 2) ... FAILED
test result: FAILED. 0 passed; 1 failed
"""


def _outcome(summary, name="src/fees.rs:4:5: replace fee -> i64 with 0", log=None):
    return {"scenario": {"Mutant": {"name": name, "file": "src/fees.rs", "span": {"start": {"line": 4, "column": 5}}, "replacement": "0", "genre": "FnValue"}},
            "summary": summary, "log_path": log}


def _cargo(folder: Path, *outcomes, baseline="Success") -> Path:
    write(folder / "log/baseline.log", LOG)
    write(folder / "log/a.log", RUN)
    write(folder / "outcomes.json", json.dumps({"outcomes": [{"scenario": "Baseline", "summary": baseline, "log_path": "log/baseline.log"}, *outcomes], "missed": 1,
                                                "caught": 1, "cargo_mutants_version": "27.1.0"}))
    return folder / "outcomes.json"


def test_the_outcomes_of_cargo_mutants_name_the_failed_tests_and_their_files(tmp_path):
    run = load_mutation_report(_cargo(tmp_path, _outcome("CaughtMutant", log="log/a.log"), _outcome("MissedMutant", "src/fees.rs:4:9: replace > with <"),
                                      _outcome("Unviable", "b"), _outcome("Timeout", "c")))
    assert (run.error, run.tool, run.tool_version) == (None, "cargo-mutants", "27.1.0")
    assert run.counts == {"KILLED": 1, "SURVIVED": 1, "ERROR": 1, "TIMEOUT": 1}
    caught, missed = run.mutants[:2]
    assert [(run.test_names[k], run.test_locations[k]) for k in caught.killed_by] == [
        ("fees::tests::small", "src/lib.rs"), ("refused", "tests/orders.rs"), ("src/lib.rs - half (line 2)", "src/lib.rs")]
    assert (missed.path, missed.line, missed.description, missed.killed_by) == ("src/fees.rs", 4, "replace > with <", ())
    assert cargo_mutants.NO_BOUNDARY in run.limitations  # a clean result must not say more than it shows


def test_a_red_baseline_of_cargo_mutants_is_an_error_not_an_empty_result(tmp_path):
    assert load_mutation_report(_cargo(tmp_path, baseline="Failure")).error == native_mutation.RED


def test_a_unit_test_written_in_the_mutated_rust_file_is_not_a_change_of_its_code():
    code = "pub fn a() -> i64 {\n    1\n}\n"
    tests = "\n#[cfg(test)]\nmod tests {\n    // }\n    #[test]\n    fn t() { assert_eq!(super::a(), 1); }\n}\n"
    assert without_tests(code + tests) == without_tests(code + tests.replace("fn t()", "fn u() {}\n    #[test]\n    fn t()")) == code.rstrip()
    assert without_tests(code.replace("1", "2") + tests) != without_tests(code + tests)
    moved = "#[cfg(test)]\nmod tests {\n}\n"  # code after a test module that grew is on other lines: not the same mutants
    assert without_tests(moved + code) != without_tests(moved.replace("}", "\n}") + code)
    assert without_tests("#[cfg(test)]\nmod tests;\nfn b() {}\n").strip() == "fn b() {}"
    assert without_tests("#[tokio::test]\nasync fn c() {}\n#[cfg(not(test))]\nfn d() {}").strip() == "#[cfg(not(test))]\nfn d() {}"


def _mutant(key, path, status="Survived"):
    return {"id": key, "mutatorName": "Plus", "replacement": "a - b", "location": {"start": {"line": 9, "column": 1}, "end": {"line": 9, "column": 5}}, "status": status}


def _logged(key, path):
    return {"id": key, "mutator": {"mutatorName": "Plus", "originalFilePath": path, "originalStartLine": 9}, "diff": "@@ @@\n-        return $a + $b;\n+        return $a - $b;\n"}


def test_the_json_log_of_infection_is_read_without_naming_tests(tmp_path):
    write(tmp_path / "i.json", json.dumps({"stats": {"msi": 50}, "escaped": [_logged("a", "/w/src/A.php")], "killed": [_logged("b", "/w/src/A.php")],
                                           "timeouted": [], "errored": [], "syntaxErrors": [], "uncovered": [_logged("c", "/w/src/B.php")], "ignored": []}))
    run = load_mutation_report(tmp_path / "i.json")
    assert (run.tool, run.error, run.killers_complete) == ("Infection", None, False)
    assert run.counts == {"SURVIVED": 1, "KILLED": 1, "NO_COVERAGE": 1}
    assert [(m.path, m.line, m.replacement, m.killed_by) for m in run.mutants][0] == ("/w/src/A.php", 9, "return $a - $b;", ())


def test_the_html_report_of_infection_gets_back_the_folder_its_files_share(tmp_path):
    report = {"schemaVersion": "1", "files": {"A.php": {"mutants": [_mutant("a", "")]}, "B.php": {"mutants": [_mutant("b", "")]}}, "testFiles": {}}
    write(tmp_path / "r.html", f"<script>\n app.report = {json.dumps(report)}\n;</script>")
    write(tmp_path / "r.log.json", json.dumps({"escaped": [_logged("a", "/w/src/A.php"), _logged("b", "/w/src/B.php")]}))
    assert list(infection.embedded(tmp_path / "r.html")["files"]) == ["/w/src/A.php", "/w/src/B.php"]


def test_the_settings_of_infection_keep_the_projects_and_drop_what_uploads_or_fails_on_a_score(tmp_path):
    write(tmp_path / "infection.json5", """{
        // the project's own
        "source": {"directories": ["src", "lib"], "excludes": ["Legacy"]}, /* two */
        "logs": {"stryker": {"report": "main"}, "text": "infection.log"},
        "minMsi": 90, "phpUnit": {"configDir": "."}, "note": "https://example.com/a", "mutators": {"@default": true,},
    }""")
    settings, note = infection._settings(tmp_path, ["src/A.php"], tmp_path / "out.html")
    assert note is None and settings["source"] == {"directories": ["src", "lib"], "excludes": ["Legacy"]}
    assert settings["logs"] == {"html": str(tmp_path / "out.html"), "json": str(tmp_path / "out.log.json")}
    assert "minMsi" not in settings and settings["mutators"] == {"@default": True} and settings["note"] == "https://example.com/a"
    write(tmp_path / "infection.json5", "{source: {directories: ['src']}}")  # JSON5 proper: said, not guessed
    settings, note = infection._settings(tmp_path, ["src/A.php"], tmp_path / "out.html")
    assert "could not be read as JSON" in note and settings["source"] == {"directories": ["src"]}


@pytest.mark.parametrize("said, expected", [
    ("Project tests must be in a passing state before running Infection.", native_mutation.RED),
    ("Neither phpdbg, xdebug nor pcov has been found", "PHP has no coverage extension here"),
    ("There must be at least one result to build HTML report.", "found nothing to change"),
    ("PHP Fatal error: out of memory", "Infection wrote no report: PHP Fatal error: out of memory")])
def test_why_infection_wrote_nothing(said, expected):
    assert expected in infection._why_nothing(said)


def test_stryker_net_gets_the_projects_that_reference_the_file_and_no_upload(tmp_path):
    root = tmp_path / "p"
    shutil.copytree(PROJECTS / "dotnet", root, ignore=shutil.ignore_patterns("bin", "obj"))
    write(root / "src/Shop/stryker-config.json", json.dumps({"stryker-config": {"reporters": ["dashboard"], "dashboard-api-key": "x", "since": {"enabled": True},
                                                                                "mutation-level": "Complete", "thresholds": {"break": 90}}}))
    settings, note = stryker_net._settings(root, "src/Shop/Shop.csproj", ["tests/Shop.Tests/Shop.Tests.csproj"], ["src/Shop/Shipping.cs"])
    assert note is None and settings["mutate"] == ["Shipping.cs"] and settings["project"] == "Shop.csproj" and settings["reporters"] == ["json"]
    assert settings["mutation-level"] == "Complete" and settings["thresholds"]["break"] == 0 and not {"since", "dashboard-api-key"} & set(settings)
    assert stryker_net._references(root, "tests/Shop.Tests/Shop.Tests.csproj") == {"tests/Shop.Tests/Shop.Tests.csproj", "src/Shop/Shop.csproj"}


@pytest.mark.parametrize("packages, platform", [
    ('<PackageReference Include="xunit.v3" /><PackageReference Include="Microsoft.NET.Test.Sdk" />', True),  # VSTest hides what xUnit v3 reaches
    ("<EnableMSTestRunner>true</EnableMSTestRunner>", True), ('<PackageReference Include="Microsoft.NET.Test.Sdk" /><EnableMSTestRunner>true</EnableMSTestRunner>', False),
    ('<PackageReference Include="xunit" /><PackageReference Include="Microsoft.NET.Test.Sdk" />', False)])
def test_stryker_net_runs_the_tests_the_way_it_can_see_them(tmp_path, packages, platform):
    write(tmp_path / "a/A.csproj", "<Project/>")
    write(tmp_path / "t/T.csproj", f"<Project>{packages}</Project>")
    assert (stryker_net._settings(tmp_path, "a/A.csproj", ["t/T.csproj"], ["a/A.cs"])[0].get("test-runner") == "mtp") is platform


def test_a_run_in_which_no_test_was_seen_to_reach_the_code_is_no_result():
    def report(*mutants):
        return {"files": {"A.cs": {"mutants": [{"status": s, "coveredBy": c} for s, c in mutants]}}}

    assert stryker_net.unseen(report(("Survived", None), ("Survived", []), ("Ignored", None)))  # recorded with xUnit v3 under VSTest
    assert not stryker_net.unseen(report(("Survived", None), ("Killed", None)))  # coverage analysis off
    assert not stryker_net.unseen(report(("Survived", ["t"]), ("NoCoverage", None))) and not stryker_net.unseen(report(("NoCoverage", None)))
    assert stryker_net._RED.search("Initial testrun has failing tests.") and not stryker_net._RED.search("Initial test run could not be completed.")


def test_everything_these_runs_say_has_its_portuguese():
    from assertiva.report_narrative import match

    said = [native_mutation.RED, f"shop: {native_mutation.RED}", stryker_net.PREVIEW, f"src/A.csproj: {stryker_net.UNSEEN}", cargo_mutants.NO_BOUNDARY, infection.BAIL]
    for module in (native_mutation, stryker_net, cargo_mutants, infection):
        source = Path(module.__file__).read_text(encoding="utf-8")
        for text in re.findall(r'f?"((?:[^"\\]|\\.)*)"', re.sub(r'""".*?"""', "", source, flags=re.S)):
            text = re.sub(r"\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}", "x", text)
            if re.search(r"[a-z]{3} [a-z]{2,} [a-z]{2,}", text) and "\\" not in text and "|" not in text and text not in stryker_net.UNSEEN and not text.startswith("the project"):
                said.append(f"{text}x" if text.endswith(": ") else text)
    fragments = [t for t in said if match(t) is None and match(f"shop: {t}") is None]
    assert len(said) > 25 and fragments == []


@pytest.mark.parametrize("statuses, broken", [(("ERROR", "IGNORED"), True), (("ERROR", "SURVIVED"), False), (("IGNORED",), False), ((), False)])
def test_a_run_whose_mutants_all_broke_is_no_result(tmp_path, statuses, broken):
    from assertiva.models import MutantRecord, MutantStatus, MutationRun

    run = MutationRun(source="x", mutants=[MutantRecord(mutant_id=s, status=MutantStatus[s], native_status=s) for s in statuses])
    native_mutation.close(run, tmp_path, lambda root: [])
    assert (run.error == native_mutation.BROKEN) is broken and run.finished is not broken


def test_a_pest_project_is_not_given_to_infection(tmp_path):
    shutil.copytree(PROJECTS.parent / "stacks/pest", tmp_path / "p")
    [option] = [t for t in mutation_tools(tmp_path / "p", "python") if t["tool"] == "infection"]
    assert not option["applies"] and "does not run Pest" in option["why"]


@pytest.mark.parametrize("tool, project, variable, missing, target, test", [
    ("stryker-net", "dotnet", "ASSERTIVA_STRYKER_NET", "Stryker.NET was not found", "src/Shop/Shipping.cs", "tests/Shop.Tests/ShippingTests.cs"),
    ("cargo-mutants", "rust", "ASSERTIVA_CARGO_MUTANTS", "cargo-mutants was not found", "src/lib.rs", "tests/orders.rs"),
    ("infection", "php", "ASSERTIVA_INFECTION", None, "src/Shipping.php", "tests/ShippingTest.php")])
def test_the_tool_of_a_project_is_named_and_never_installed_or_pointed_at_a_test(tool, project, variable, missing, target, test, monkeypatch, tmp_path):
    monkeypatch.setenv(variable, str(tmp_path / "missing"))
    [found] = [t for t in mutation_tools(PROJECTS / project, "python") if t["applies"]]
    assert found["tool"] == tool and found["blocked"] and (missing is None or missing in found["blocked"])
    assert not mutation_tools(tmp_path, "python") or not any(t["applies"] for t in mutation_tools(tmp_path, "python"))
    module = {"stryker-net": stryker_net, "cargo-mutants": cargo_mutants, "infection": infection}[tool]
    monkeypatch.setattr(module, "run_command", lambda *a, **k: pytest.fail("nothing may run"))
    for bad in (test, "../outside" + Path(target).suffix, "README.md", "src/none" + Path(target).suffix):
        assert "mutation targets must be" in module.execute(PROJECTS / project, "python", [bad], PROJECTS / project, {}).error


# --- the real tools

REAL = {"stryker-net": ("dotnet", "src/Shop/Shipping.cs", "tests/Shop.Tests/ShippingTests.cs", "Assert.Equal(0, Shipping.Fee(20000));", "Assert.Equal(0, Shipping.Fee(10000));"),
        "cargo-mutants": ("rust", "src/other.rs", "src/other.rs", "", "\n#[cfg(test)]\nmod tests {\n    #[test]\n    fn doubles() {\n        assert_eq!(super::twice(3), 6);\n    }\n}\n"),
        "infection": ("php", "src/Shipping.php", "tests/ShippingTest.php", "Shipping::fee(20000)", "Shipping::fee(10000)")}


@pytest.fixture(params=sorted(REAL))
def real(request, tmp_path):
    tool = request.param
    folder, target, test, old, new = REAL[tool]
    prepared = Path(os.environ.get("ASSERTIVA_PREPARED_STACKS") or "none") / f"mutation-{folder}"
    source = prepared if prepared.is_dir() else PROJECTS / folder
    root = tmp_path / "project"
    shutil.copytree(source, root, symlinks=True, ignore=shutil.ignore_patterns("target"))
    [option] = [t for t in mutation_tools(root, "python", root) if t["tool"] == tool]
    if option["blocked"]:
        (pytest.fail if tool in (os.environ.get("ASSERTIVA_REQUIRE_MUTATORS") or "").split(",") else pytest.skip)(option["blocked"])
    return tool, root, target, test, old, new


def test_a_real_run_proves_what_a_stronger_test_adds(real, capsys):
    tool, root, target, test, old, new = real

    def report(*args):
        capsys.readouterr()
        cli.main([*args, "--output", "json"])
        return json.loads(capsys.readouterr().out)

    before = tree_fingerprint(root)
    audit = report("audit", str(root), "--execute", "--mutate", target)
    [run] = audit["states"]["current"]["mutation"]
    assert run["error"] is None and run["config"]["selected"] == tool and run["counts"].get("SURVIVED", 0) >= 1 and run["matches_state"] is True

    workspace = Path(report("improve", str(root))["candidate_workspace"])
    text = (workspace / test).read_text(encoding="utf-8")
    assert old in text
    (workspace / test).write_text(text.replace(old, new) if old else text + new, encoding="utf-8")
    protection = report("improve", str(root), "--mutate", target)["candidate_qualification"]["protection"]
    gained = [e for e in protection["gained"] if e["kind"] == "mutant"]
    assert gained and protection["lost"] == [] and all(e["attribution"] == "TEST" and e["detected_by"] for e in gained)
    cli.main(["improve", str(root), "--discard"])
    assert tree_fingerprint(root) == before


def test_a_real_red_suite_is_refused_before_any_mutant(real):
    tool, root, target, test, old, new = real
    broken = {"stryker-net": ("src/Shop/Shipping.cs", "990", "1"), "cargo-mutants": ("src/lib.rs", "990", "1"), "infection": ("src/Shipping.php", "990", "1")}[tool]
    text = (root / broken[0]).read_text(encoding="utf-8")
    (root / broken[0]).write_text(text.replace(broken[1], broken[2], 1), encoding="utf-8")
    run = run_mutation_tool(root, "python", [target], tool=tool)
    assert native_mutation.RED in (run.error or "") and not run.mutants
