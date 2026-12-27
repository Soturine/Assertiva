"""A repository with several stacks: what one of them shows never stands for another.

Found on a control of our own while adding .NET, Rust, C++, PHP and Ruby: Python, Go and .NET ran, and the report said
nothing at all about the Elixir and Ruby suites beside them; and the count of Python tests read in the source was
compared with everything that ran, Go and .NET tests included."""

import json
import os

import pytest

from assertiva import cli
from assertiva.adapters import go_test, runner_adapters
from assertiva.test_languages import LANGUAGES, test_files_by_language as by_language, without_a_runner

from conftest import write

ELIXIR = 'defmodule LegacyTest do\n  use ExUnit.Case\n  test "adds" do\n    assert 1 + 1 == 2\n  end\nend\n'


def repository(root):
    """Python (passes), Go (one known failure), Rust (its tool is not here) and Elixir (nothing here runs it)."""
    write(root / "billing/tests/test_fee.py", "def fee(total):\n    return 0 if total >= 100 else 9\n\n\ndef test_fee():\n    assert fee(1) == 9\n\n\ndef test_free():\n    assert fee(100) == 0\n")
    write(root / "orders/go.mod", "module example.com/orders\n\ngo 1.21\n")
    write(root / "orders/fee.go", "package orders\n\nfunc Fee(total int) int {\n\tif total >= 100 {\n\t\treturn 0\n\t}\n\treturn 9\n}\n")
    write(root / "orders/fee_test.go", 'package orders\n\nimport "testing"\n\nfunc TestFee(t *testing.T) {\n\tif got := Fee(1); got != 9 {\n\t\tt.Fatalf("got %d", got)\n\t}\n}\n\n'
          'func TestOldFee(t *testing.T) {\n\tif got := Fee(1); got != 8 {\n\t\tt.Fatalf("got %d, want 8", got)\n\t}\n}\n')
    write(root / "engine/Cargo.toml", '[package]\nname = "engine"\nversion = "0.1.0"\n')
    write(root / "engine/src/lib.rs", "pub fn one() -> i64 { 1 }\n\n#[test]\nfn is_one() { assert_eq!(one(), 1); }\n")
    write(root / "legacy/mix.exs", "defmodule Legacy.MixProject do\nend\n")
    write(root / "legacy/test/legacy_test.exs", ELIXIR)
    return root


def audited(root, capsys, *args):
    code = cli.main(["audit", str(root), "--output", "json", *args])
    return code, json.loads(capsys.readouterr().out)


def finding(report, code):
    return next((f for f in report["findings"] if f["code"] == code), None)


# --- which files are tests, and of what -------------------------------------------------------------------------------

@pytest.mark.parametrize("path, language", [
    ("tests/test_a.py", "Python"), ("web/a.test.tsx", "JavaScript or TypeScript"), ("web/__tests__/a.js", "JavaScript or TypeScript"), ("e2e/a.cy.ts", "Cypress"),
    ("app/src/test/java/x/ATest.java", "Java, Kotlin, Scala or Groovy"), ("spec/a_spec.lua", "Lua"), ("x/a_test.go", "Go"), ("t/OrderTests.cs", ".NET"), ("tests/api.rs", "Rust"),
    ("tests/fee_test.cc", "C or C++"), ("tests/ATest.php", "PHP"), ("spec/a_spec.rb", "RSpec"), ("test/models/a_test.rb", "Minitest"), ("test/a_test.exs", "Elixir"),
    ("test/a_test.dart", "Dart"), ("Tests/AppTests/ATests.swift", "Swift"), ("tests/run.bats", "Shell"), ("tests/A.Tests.ps1", "PowerShell"), ("tests/testthat/test-a.R", "R"),
    ("test/runtests.jl", "Julia"), ("test/a_test.clj", "Clojure"), ("t/basic.t", "Perl"), ("suites/login.robot", "Robot Framework"), ("test/ASpec.hs", "Haskell"),
    ("test/a_SUITE.erl", "Erlang"), ("AppTests/ATests.m", "Objective-C"),
    # near the tests, or not the project's
    ("tests/conftest.py", None), ("tests/helpers.js", None), ("src/latest.cpp", None), ("src/contest.go", None), ("vendor/x/a_test.go", None), ("examples/test_a.py", None),
    ("tests/run.sh", None), ("tests/README.md", None), ("src/main.rs", None), ("lib/spec.rb", None)])
def test_a_test_file_is_known_by_the_name_its_tool_uses(path, language):
    assert by_language([path]) == ({language: [path]} if language else {})


def test_every_runner_says_which_tests_it_takes():
    from assertiva.adapters import RUNNER_FACTORIES

    taken = {language for factory in RUNNER_FACTORIES for language in factory(python=None).test_languages}
    assert all(factory(python=None).test_languages for factory in RUNNER_FACTORIES) and taken <= set(LANGUAGES)
    assert {"Elixir", "Dart", "Swift", "Shell", "Minitest"} <= set(LANGUAGES) - taken  # said, not run


def test_an_imported_result_that_names_the_files_counts(tmp_path):
    from assertiva.adapters.native_run import named
    from assertiva.models import Outcome, RunEvidence

    root = repository(tmp_path)
    files, adapters = ["legacy/test/legacy_test.exs", "billing/tests/test_fee.py"], runner_adapters(root)
    run = RunEvidence(adapter_id="junit", mode="report", status=None, invocations=[named("legacy/test/legacy_test.exs::adds", Outcome.PASSED)])
    assert without_a_runner(files, adapters, []) == {"Elixir": files[:1]} and without_a_runner(files, adapters, [run]) == {}


# --- the audit --------------------------------------------------------------------------------------------------------

def test_a_static_audit_names_the_language_nothing_runs(tmp_path, capsys):
    code, report = audited(repository(tmp_path / "shop"), capsys)
    found = finding(report, "TESTS_WITHOUT_A_RUNNER")
    assert code == 0 and found["severity"] == "info" and found["evidence"]["languages"] == {"Elixir": 1}


def test_one_stack_alone_has_no_such_finding(calc_project, capsys):
    assert finding(audited(calc_project, capsys)[1], "TESTS_WITHOUT_A_RUNNER") is None


@pytest.mark.integration
@pytest.mark.skipif(not go_test.go_executable(), reason="Go is not installed here")
def test_every_stack_of_the_repository_has_its_own_answer(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("ASSERTIVA_CARGO", str(tmp_path / "no-cargo"))
    root = repository(tmp_path / "shop")
    code, report = audited(root, capsys, "--execute", "--fail-on", "test-failure")
    runs = {run["adapter"]: run for run in report["states"]["current"]["runs"]}
    assert {name: run["status"] for name, run in runs.items()} == {"pytest-native": "PASS", "go-test": "FAIL", "cargo-test": "BLOCKED"}
    assert runs["go-test"]["outcomes_by_invocation"] == {"orders/fee_test.go::TestFee": "PASSED", "orders/fee_test.go::TestOldFee": "FAILED"}
    assert finding(report, "NATIVE_TESTS_FAILING")["evidence"]["tests"] == ["orders/fee_test.go::TestOldFee"]
    # what did not run is said, one line per stack
    unknown = report["remaining_unknowns"]
    assert "test outcomes of cargo-test: no result to rely on (BLOCKED), so they are UNKNOWN" in unknown
    assert "Elixir tests (1 files, such as legacy/test/legacy_test.exs): no runner of this audit takes them, so their outcomes are UNKNOWN" in unknown
    assert finding(report, "TESTS_WITHOUT_A_RUNNER")["severity"] == "medium" and report["status"] == "FINDINGS"
    assert finding(report, "STATIC_INVENTORY_DIVERGES_FROM_NATIVE") is None  # two Python tests read, two run: Go is not counted
    # the gate and the page
    assert code == 1 and report["gate"]["result"] == "FAIL"
    page = open(os.path.join(os.path.dirname(report["report_path"]), "audit.html"), encoding="utf-8").read()
    assert "Testes Elixir (1 arquivos, sem executor aqui)" in page and "Cargo" in page and "TestOldFee" in page


@pytest.mark.integration
def test_a_folder_with_its_own_pytest_configuration_is_named(tmp_path, capsys):
    root = tmp_path / "shop"
    write(root / "a/pyproject.toml", '[tool.pytest.ini_options]\npythonpath = ["src"]\n')
    write(root / "a/src/fees.py", "FEE = 9\n")
    write(root / "a/tests/test_fee.py", "from fees import FEE\n\n\ndef test_fee():\n    assert FEE == 9\n")
    [whole] = audited(root, capsys, "--execute")[1]["states"]["current"]["runs"]
    assert whole["status"] == "FAIL" and any("(a/pyproject.toml): audit such a folder" in text for text in whole["limitations"])
    [own] = audited(root / "a", capsys, "--execute")[1]["states"]["current"]["runs"]
    assert own["status"] == "PASS" and not any("audit such a folder" in text for text in own["limitations"])
