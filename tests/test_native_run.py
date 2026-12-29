"""What every runner of several units promises, and the reports of each tool read without it."""

import base64
import json
import re
from pathlib import Path

import pytest

from assertiva.adapters import RUNNER_FACTORIES
from assertiva.config import RUNNERS
from assertiva.verification import SupportLevel


@pytest.mark.parametrize("factory", RUNNER_FACTORIES, ids=lambda f: f.__name__)
def test_every_runner_says_what_it_can_do_and_can_be_named(factory):
    adapter = factory(python=None)
    capabilities = adapter.capabilities()
    assert capabilities and all(isinstance(c.support, SupportLevel) for c in capabilities)
    assert adapter.adapter_id.removesuffix("-native") in RUNNERS
    assert adapter.supports(Path(__file__).parent / "fixtures/api-previous") is not SupportLevel.SUPPORTED


# --- libtest text -----------------------------------------------------------------------------------------------------

LIBTEST = """
running 4 tests
test tests::slow ... ignored, needs a server
test tests::negative - should panic ... ok
test tests::prints ... half a line
ok
test tests::wrong ... FAILED

failures:

---- tests::wrong stdout ----

thread 'tests::wrong' (58) panicked at src/lib.rs:8:26:
assertion `left == right` failed: fee of 1
  left: 990
 right: 890


failures:
    tests::wrong

test result: FAILED. 2 passed; 1 failed; 1 ignored; 0 measured; 0 filtered out; finished in 0.00s
"""


def libtest(text, tmp_path):
    from assertiva.adapters.cargo_test import read_libtest

    return read_libtest(text, lambda name: f"src/lib.rs::{name}", tmp_path)


def test_libtest_results_are_read_with_their_reason(tmp_path):
    read = libtest(LIBTEST, tmp_path)
    assert {i.invocation_id: i.outcome.value for i in read.invocations} == {
        "src/lib.rs::tests::slow": "SKIPPED", "src/lib.rs::tests::negative": "PASSED", "src/lib.rs::tests::prints": "PASSED", "src/lib.rs::tests::wrong": "FAILED"}
    assert read.errors == [] and "right: 890" in read.invocations[-1].message and read.invocations[0].message == "needs a server"


@pytest.mark.parametrize("text, error", [
    ("\nrunning 2 tests\n", "2 test(s) were started and have no result: the process ended before them"),
    ("\nrunning 2 tests\ntest a ... ok\ntest b ... ", "b: started and has no result"),
    ("\nrunning 1 test\ntest a ... ok\n\ntest result: ok. 3 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.00s\n", "2 test(s) were started"),
])
def test_a_libtest_result_that_is_missing_is_an_error(tmp_path, text, error):
    assert libtest(text, tmp_path).errors[0].startswith(error)


# --- TRX --------------------------------------------------------------------------------------------------------------

def trx(tmp_path, results, definitions="", summary=""):
    from assertiva.adapters.dotnet_test import read_trx

    path = tmp_path / "r.trx"
    path.write_text(f'<?xml version="1.0"?><TestRun runUser="HOST\\someone" name="someone@HOST" xmlns="http://microsoft.com/schemas/VisualStudio/TeamTest/2010"><Results>{results}</Results>'
                    f"<TestDefinitions>{definitions}</TestDefinitions><ResultSummary outcome=\"Completed\">{summary}</ResultSummary></TestRun>", encoding="utf-8")
    return read_trx(path, {"Shop.CartTests.Adds": "tests/CartTests.cs::CartTests.Adds"}, tmp_path)


def test_trx_rows_keep_the_projects_own_name_and_no_account(tmp_path):
    definition = '<UnitTest id="1"><TestMethod className="Shop.CartTests" name="Adds"/></UnitTest>'
    read = trx(tmp_path, '<UnitTestResult testId="1" testName="Shop.CartTests.Adds(a: 1)" computerName="HOST" duration="00:00:01.5" outcome="Passed"/>'
                         '<UnitTestResult testId="2" testName="Other.X" computerName="HOST" outcome="NotExecuted"/>', definition)
    first, second = read.invocations
    assert (first.invocation_id, first.declaration_id, first.duration_s) == ("tests/CartTests.cs::CartTests.Adds(a: 1)", "tests/CartTests.cs::CartTests.Adds", 1.5)
    assert second.outcome.value == "SKIPPED" and "HOST" not in repr(read) and "someone" not in repr(read)


def test_a_trx_that_counts_a_failure_it_does_not_show_is_an_error(tmp_path):
    read = trx(tmp_path, '<UnitTestResult testId="2" testName="X" outcome="Passed"/>', summary='<Counters total="2" passed="1" failed="1"/>')
    assert read.errors == ["the TRX report counts 1 failure(s) that no result shows"]


def test_a_trx_run_that_was_aborted_is_an_error(tmp_path):
    read = trx(tmp_path, '<UnitTestResult testId="2" testName="X" outcome="Passed"/>', summary='<RunInfos><RunInfo outcome="Error"><Text>The active test run was aborted.</Text></RunInfo></RunInfos>')
    assert read.errors == ["The active test run was aborted."]


# --- RSpec ------------------------------------------------------------------------------------------------------------

def test_an_rspec_file_that_does_not_load_is_an_error(tmp_path):
    from assertiva.adapters.rspec import read_json

    (tmp_path / "r.json").write_text('{"examples": [], "summary": {"failure_count": 0, "errors_outside_of_examples_count": 1}, "messages": ["\\n\\u001b[31mSyntaxError: unexpected end\\u001b[0m"]}', encoding="utf-8")
    assert read_json(tmp_path / "r.json", tmp_path).errors == ["1 error(s) outside the examples: SyntaxError: unexpected end"]


# --- commands a project declares --------------------------------------------------------------------------------------

@pytest.mark.parametrize("name, command, args", [
    ("dotnet-test", "dotnet test Shop.sln -c Release --no-build --logger trx --collect:\"XPlat Code Coverage\"", ["Shop.sln", "-c", "Release"]),
    ("dotnet-test", "dotnet test && echo done", None),
    ("cargo-test", "cargo +stable test --workspace --locked -- --nocapture", ["--workspace", "--locked", "--", "--nocapture"]),
    ("cargo-test", "cargo test --no-run", None),
    ("ctest", "ctest --test-dir build -L unit --output-on-failure -j4", ["-L", "unit"]),
    ("phpunit", "vendor/bin/phpunit --testsuite unit --log-junit out.xml --coverage-text", ["--testsuite", "unit"]),
    ("rspec", "bundle exec rspec spec/models --format progress", ["spec/models"]),
    ("pest", "./vendor/bin/pest --parallel --testsuite unit", ["--testsuite", "unit"]),
    ("minitest", "bundle exec rake test", []),
    ("minitest", "bundle exec rake lint", None),
    ("dart-test", "dart test -r expanded --coverage=out test/api", ["test/api"]),
    ("dart-test", "flutter test --coverage && echo done", None),
    ("mix-test", "mix test --cover --only slow", ["--only", "slow"]),
    ("swift-test", "swift test --parallel --xunit-output out.xml --filter Shop", ["--filter", "Shop"]),
    ("sbt-test", "sbt -v clean test", []),
    ("sbt-test", "sbt core/test", ["core/test"]),
    ("sbt-test", "sbt assembly", None),
])
def test_a_declared_command_gives_its_own_arguments(name, command, args):
    [adapter] = [a for f in RUNNER_FACTORIES if (a := f(python=None)).adapter_id == name]
    assert adapter.own_args(command) == args


@pytest.mark.parametrize("command, tool, kind", [
    ("dotnet test", "dotnet test", "TEST"), ("cargo test --workspace", "cargo test", "TEST"), ("ctest --test-dir b", "ctest", "TEST"), ("vendor/bin/phpunit", "phpunit", "TEST"),
    ("bundle exec rspec", "rspec", "TEST"), ("bundle exec rubocop", "rubocop", "LINT"), ("cargo clippy", "cargo clippy", "LINT"), ("cmake --build b", "cmake --build", "BUILD"),
    ("cargo mutants", "cargo mutants", "MUTATION"), ("vendor/bin/phpstan analyse", "phpstan", "STATIC_ANALYSIS")])
def test_the_command_is_classified(command, tool, kind):
    from assertiva.adapters.commands import classify_command

    found = classify_command(command)
    assert kind in repr(found) and tool in repr(found)


# --- where a failure was raised --------------------------------------------------------------------------------------

@pytest.mark.parametrize("message, test, expected", [
    ("System.InvalidOperationException: empty\n   at Shop.Cart.Pay() in src/Shop/Cart.cs:line 12\n   at Shop.Tests.CartTests.Pays() in tests/CartTests.cs:line 8", "tests/CartTests.cs", "PRODUCT"),
    ("Assert.Equal() Failure: Values differ\nExpected: 890\nActual:   990\n   at Shop.Tests.CartTests.Fee() in tests/CartTests.cs:line 8", "tests/CartTests.cs", "UNKNOWN"),
    ("thread 'tests::pays' panicked at src/cart.rs:9:5:\nindex out of bounds: the len is 0", "tests/api.rs", "PRODUCT"),
    ("thread 'a' panicked at tests/api.rs:9:5:\nassertion `left == right` failed\n  left: 1\n right: 2", "tests/api.rs", "UNKNOWN"),
    ("NoMethodError: undefined method `x' for nil\nlib/cart.rb:4:in `pay'\nspec/cart_spec.rb:7:in `block'", "spec/cart_spec.rb", "PRODUCT"),
    ("RuntimeException: boom\nsrc/Cart.php:9\ntests/CartTest.php:7", "tests/CartTest.php", "PRODUCT"),
])
def test_the_frame_that_raised_decides_the_origin(message, test, expected):
    from assertiva.failures import origin

    assert expected in origin(message, (test,))[0], origin(message, (test,))


def _sentences():
    """What the runners can say, as they build it: the constants, and every reason their patterns give."""
    from assertiva.adapters import (cargo_test, cpp_tests, csharp_tests, ctest, dart_test, dotnet_test, minitest, mix_test, pest, php_tests, phpunit, rspec,
                                    ruby_tests, rust_tests, sbt_test, swift_test)

    out = [limit for reader in (csharp_tests, rust_tests, php_tests, ruby_tests, cpp_tests) for limit in reader.LIMITS]
    for adapter in (dotnet_test.DotnetTestAdapter, cargo_test.CargoTestAdapter, ctest.CTestAdapter, phpunit.PhpUnitAdapter, rspec.RSpecAdapter, pest.PestAdapter,
                    minitest.MinitestAdapter, dart_test.DartTestAdapter, mix_test.MixTestAdapter, swift_test.SwiftTestAdapter, sbt_test.SbtTestAdapter):
        out += [*adapter.limits, adapter.missing]
    for module in (dotnet_test, cargo_test, ctest):
        out += [f"shop: {reason}: details" for _, reason in module._BLOCKED]
    for module in (minitest, dart_test, mix_test, pest, swift_test, sbt_test):  # what is written in the code itself, with a value in each place
        source = Path(module.__file__).read_text(encoding="utf-8")
        for said in re.findall(r'(?:errors=\[|errors\.append\(|blocked=|blocked = |limitations\.append\()f?"([^"]+)"', source):
            text = re.sub(r"\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}", "x", said)
            if re.search(r"[a-z]{3}", text):  # not only what comes from elsewhere
                out.append(text if text.startswith("x: the system") else f"shop: {text}")
    return [*out, f"shop: {dart_test.NOT_RESOLVED}", "shop: test/a_test.dart: did not load: x", "shop: test/a_test.dart: (setUpAll) failed, and the tests it is for did not run: x"]


def test_everything_a_runner_says_has_its_portuguese():
    from assertiva.report_narrative import match

    said = _sentences()
    assert len(said) > 20 and [t for t in said if match(t) is None] == []


def test_what_a_run_says_has_its_portuguese(tmp_path, monkeypatch):
    from assertiva.adapters.native_run import NativeRunner, Read, Unit, named
    from assertiva.models import Outcome
    from assertiva.process import CommandResult
    from assertiva.report_narrative import match

    def result(code):
        return CommandResult(["tool"], ".", "", 0.1, 1, code, stdout="last line\n")

    cases = {"empty": ([result(0)], Read()), "silent": ([result(3)], Read()), "late": ([CommandResult(["tool"], ".", "", 0.1, 1, None, timed_out=True)], Read()),
             "green": ([result(0)], Read([named("a", Outcome.PASSED)])), "gone": ([result(1)], Read(blocked="crates of the project are not on this machine: x"))}

    class Runner(NativeRunner):
        adapter_id, tool, missing = "cargo-test", "tool", "x"

        def executable(self, root):
            return "tool"

        def version(self, tool, root):
            return "1"

        def units(self, root):
            return [Unit(name) for name in cases]

        def execute(self, tool, root, unit, tmp, left, run):
            return cases[unit.name]

    run = Runner().run(tmp_path)
    assert run.status.value == "FAIL" and run.metadata["matrix"] == {"unit empty": "NOT_RUN", "unit silent": "EXECUTED", "unit late": "EXECUTED", "unit green": "EXECUTED", "unit gone": "BLOCKED"}
    assert [t for t in [*run.limitations, *run.collection_errors] if match(t) is None] == []
    for left, status in ((("green", "gone"), "UNKNOWN"), (("gone",), "BLOCKED"), (("empty",), "UNKNOWN"), (("green",), "PASS"), (("green", "empty"), "UNKNOWN")):
        monkeypatch.setattr(Runner, "units", lambda self, root, left=left: [Unit(name) for name in left])
        assert Runner().run(tmp_path).status.value == status, left


# --- what the newer tools write, read without them -------------------------------------------------------------------

def dart(*events):
    from assertiva.adapters.dart_test import read_events

    start = [{"type": "suite", "suite": {"id": 0, "platform": "vm", "path": "test/a_test.dart"}}]
    return read_events("\n".join(["flutter says something", *map(json.dumps, [*start, *events])]), Path("/shop"))


def dart_test(number, name, result="success", groups=(1,), **more):
    return [{"type": "testStart", "time": 1, "test": {"id": number, "name": name, "suiteID": 0, "groupIDs": list(groups)}},
            *([{"type": "error", "testID": number, "error": more.pop("error"), "stackTrace": ""}] if "error" in more else []),
            {"type": "testDone", "testID": number, "result": result, "hidden": False, "skipped": False, "time": 5, **more}]


def test_a_dart_set_up_that_failed_is_an_error_and_not_a_test():
    read = dart(*dart_test(1, "db (setUpAll)", "error", error="no database"), *dart_test(2, "adds"), {"type": "done", "success": False})
    assert read.errors == ["test/a_test.dart: db (setUpAll) failed, and the tests it is for did not run: no database"]
    assert [i.invocation_id for i in read.invocations] == ["test/a_test.dart::adds"]


def test_a_dart_run_that_was_cut_is_an_error():
    read = dart(*dart_test(1, "adds"), dart_test(2, "hangs")[0])
    assert read.errors == ["hangs: started and has no result", "the test runner ended before it finished: the tests after the last result did not run"]


def test_a_widget_test_says_what_flutter_printed():
    start, end = dart_test(1, "shows the fee", "error")
    shown = {"type": "print", "testID": 1, "messageType": "print", "message": "The following TestFailure was thrown:\nExpected: exactly one matching candidate"}
    said = {"type": "error", "testID": 1, "error": "Test failed. See exception logs above.\nThe test description was: shows the fee", "stackTrace": ""}
    [result] = dart(start, shown, said, end, {"type": "done"}).invocations
    assert result.outcome.value == "FAILED" and "exactly one matching" in result.message


def swift(text, tmp_path):
    from assertiva.adapters.swift_test import Sources, read_xctest

    (tmp_path / "Tests/ShopTests").mkdir(parents=True)
    (tmp_path / "Tests/ShopTests/FeeTests.swift").write_text("import XCTest\nfinal class FeeTests: XCTestCase { func testPays() {} }", encoding="utf-8")
    return read_xctest(text, tmp_path, Sources(tmp_path))


APPLE = '''Test Case '-[ShopTests.FeeTests testPays]' started.
/w/FeeTests.swift:9: error: -[ShopTests.FeeTests testPays] : XCTAssertEqual failed: ("990") is not equal to ("890")
Test Case '-[ShopTests.FeeTests testPays]' failed (0.012 seconds).
'''


def test_the_text_of_xctest_on_apple_systems_is_read(tmp_path):
    read = swift(APPLE + "\t Executed 1 test, with 1 failure (0 unexpected) in 0.0 (0.0) seconds\n", tmp_path)
    [result] = read.invocations
    assert (result.invocation_id, result.outcome.value, read.errors) == ("Tests/ShopTests/FeeTests.swift::FeeTests.testPays", "FAILED", []) and '"890"' in result.message


@pytest.mark.parametrize("text, error", [
    (APPLE, "XCTest ended before it finished"),
    (APPLE + "Test Case 'FeeTests.testNext' started at 2026-01-01 00:00:00.000\nFatal error: boom", "FeeTests.testNext: started and has no result")])
def test_an_xctest_run_that_was_cut_is_an_error(text, error, tmp_path):
    assert [e for e in swift(text, tmp_path).errors if e.startswith(error)]


def test_exunit_records_that_stop_are_an_error(tmp_path):
    from assertiva.adapters.mix_test import read_records

    lines = [["suite"], ["test", "passed", "ShopTest", "test pays: \u00e7 \"x\"", "test", str(tmp_path / "test/a_test.exs"), "1500", ""],
             ["test", "passed", "ShopTest", "doctest Shop.fee/1 (1)", "doctest", str(tmp_path / "test/a_test.exs"), "0", ""]]
    (tmp_path / "r").write_text("\n".join(" ".join(base64.b64encode(f".{f}".encode()).decode() for f in line) for line in lines), encoding="utf-8")
    read = read_records(tmp_path / "r", tmp_path)
    assert [i.invocation_id for i in read.invocations] == ['test/a_test.exs::ShopTest::pays: \u00e7 "x"', "test/a_test.exs::ShopTest::doctest Shop.fee/1 (1)"]
    assert read.errors == ["ExUnit ended before it finished: the tests after the last result did not run"]


@pytest.mark.parametrize("lines, errors, blocked", [
    ([{"class": "T", "name": "test_a", "state": "passed", "file": "test/t_test.rb", "time": 0, "assertions": 1, "message": ""}],
     ["the process ended before Minitest finished: the tests after the last result did not run"], None),
    ([{"unloaded": "test/t_test.rb", "message": "LoadError: cannot load such file -- minitest/autorun"}, {"other": ""}], [], "gems of the project are not on this machine: minitest"),
    ([{"unloaded": "test/t_test.rb", "message": "LoadError: cannot load such file -- shop"}, {"finished": "5"}], ["test/t_test.rb: did not load: LoadError: cannot load such file -- shop"], None),
    ([{"other": "Test::Unit"}], [], "the tests are written for Test::Unit, which is not run here")])
def test_minitest_results_that_are_missing_are_said(tmp_path, lines, errors, blocked):
    from assertiva.adapters.minitest import read_results

    (tmp_path / "r").write_text("\n".join(map(json.dumps, lines)), encoding="utf-8")
    read = read_results(tmp_path / "r", tmp_path)
    assert (read.errors, read.blocked) == (errors, blocked)


def test_specs_of_minitest_are_not_given_to_rspec(tmp_path):
    from assertiva.adapters.minitest import MinitestAdapter
    from assertiva.adapters.rspec import RSpecAdapter

    for name, helper in (("one", 'require "minitest/global_expectations/autorun"'), ("two", 'require "rspec"\nrequire "minitest"')):
        (tmp_path / name / "spec").mkdir(parents=True)
        (tmp_path / name / "spec/spec_helper.rb").write_text(helper, encoding="utf-8")
        (tmp_path / name / "spec/a_spec.rb").write_text('describe("a") { it("b") { } }', encoding="utf-8")
    assert ([u.folder for u in MinitestAdapter().units(tmp_path)], [u.folder for u in RSpecAdapter().units(tmp_path)]) == (["one"], ["two"])


def test_only_the_sbt_reports_of_this_run_count_and_a_lost_suite_is_an_error(tmp_path, monkeypatch):
    import os

    from assertiva.adapters.sbt_test import SbtTestAdapter
    from assertiva.process import CommandResult

    reports = tmp_path / "target/test-reports"
    reports.mkdir(parents=True)
    (tmp_path / "build.sbt").write_text("", encoding="utf-8")
    old = reports / "TEST-shop.Old.xml"
    old.write_text('<testsuite tests="1"><testcase classname="shop.Old" name="a"/></testsuite>', encoding="utf-8")
    os.utime(old, (1, 1))

    def command(self, words, cwd, left):
        (reports / "TEST-shop.New.xml").write_text('<testsuite tests="1"><testcase classname="shop.New" name="b"/></testsuite>', encoding="utf-8")
        return CommandResult(words, ".", "", 0.1, 1, 1, stdout="[error] Error: Total 2, Failed 0, Errors 1, Passed 1\n")

    monkeypatch.setattr(SbtTestAdapter, "_command", command)
    monkeypatch.setattr(SbtTestAdapter, "executable", lambda self, root: "sbt")
    run = SbtTestAdapter().run(tmp_path)
    assert [i.invocation_id for i in run.invocations] == ["shop.New.b"] and run.status.value == "FAIL"
    assert run.collection_errors[0].startswith("project: sbt counts 1 error(s) that no result shows")


def test_an_umbrella_of_elixir_is_one_unit(tmp_path):
    from assertiva.adapters.mix_test import MixTestAdapter

    for folder, text in (("", 'apps_path: "apps"'), ("apps/a/", "app: :a"), ("tools/", "app: :tools")):
        (tmp_path / folder / "test").mkdir(parents=True, exist_ok=True)
        (tmp_path / folder / "mix.exs").write_text(text, encoding="utf-8")
        (tmp_path / folder / "test/a_test.exs").write_text("", encoding="utf-8")
    assert [u.folder for u in MixTestAdapter().units(tmp_path)] == [""]
    (tmp_path / "mix.exs").write_text("app: :main", encoding="utf-8")
    assert [u.folder for u in MixTestAdapter().units(tmp_path)] == ["", "apps/a", "tools"]


def test_an_imported_trx_is_tied_to_the_files_of_the_project(tmp_path):
    from assertiva.adapters.portable_results import load_result_paths, relative_identities

    root = tmp_path / "shop"
    (root / "tests").mkdir(parents=True)
    (root / "tests/T.csproj").write_text('<Project><ItemGroup><PackageReference Include="xunit" /></ItemGroup></Project>', encoding="utf-8")
    (root / "tests/CartTests.cs").write_text("namespace Shop;\npublic class CartTests { [Theory, InlineData(1)] public void Adds(int a) { Assert.Equal(1, a); } }\n", encoding="utf-8")
    results = '<UnitTestResult testId="1" testName="Shop.CartTests.Adds(a: 1)" outcome="Failed"/><UnitTestResult testId="2" testName="Other.X" outcome="Passed"/>'
    definition = '<UnitTest id="1"><TestMethod className="Shop.CartTests" name="Adds"/></UnitTest>'
    trx(tmp_path, results, definition)
    [run] = relative_identities(load_result_paths(tmp_path / "r.trx"), root)
    assert (run.adapter_id, run.mode, run.status.value) == ("trx", "report", "FAIL")
    assert [i.invocation_id for i in run.invocations] == ["tests/CartTests.cs::CartTests.Adds(a: 1)", "Other.X"]
    assert run.invocations[0].source_paths == ("tests/CartTests.cs",)


@pytest.mark.parametrize("text, status", [("<TestRun><Results/></TestRun>", "UNKNOWN"), ("<TestRun><Results>", "BLOCKED"), (
    '<TestRun><Results><UnitTestResult testName="X" outcome="Passed"/></Results><ResultSummary><Counters failed="1"/></ResultSummary></TestRun>', "FAIL")])
def test_an_imported_trx_that_shows_no_pass_is_not_one(tmp_path, text, status):
    from assertiva.adapters.portable_results import load_result_paths

    (tmp_path / "ci").mkdir()
    (tmp_path / "ci/r.trx").write_text(text, encoding="utf-8")
    assert [r.status.value for r in load_result_paths(tmp_path / "ci")] == [status]


def test_bundler_alone_is_not_rspec(tmp_path, monkeypatch):
    """Ruby with Bundler, no `rspec` and no Gemfile: the tool is missing, the project is not at fault."""
    from assertiva.adapters import rspec

    (tmp_path / "spec").mkdir()
    (tmp_path / "spec/a_spec.rb").write_text("RSpec.describe('a') { it('b') { expect(1).to eq(1) } }\n", encoding="utf-8")
    monkeypatch.delenv("ASSERTIVA_RSPEC", raising=False)
    monkeypatch.setattr(rspec.shutil, "which", lambda name: "bundle" if name == "bundle" else None)
    monkeypatch.setattr(rspec.RSpecAdapter, "version", lambda self, tool, root: "2.6")
    monkeypatch.setattr(rspec.RSpecAdapter, "_command", lambda self, *a, **k: pytest.fail("nothing can run here"))
    run = rspec.RSpecAdapter().run(tmp_path)
    assert run.status.value == "BLOCKED" and "RSpec was not found (PATH or ASSERTIVA_RSPEC)" in run.limitations[-1]
