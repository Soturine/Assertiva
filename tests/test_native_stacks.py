"""The native runners against one small project of each stack (`tests/fixtures/stacks`), with the real tools.

`GROUND_TRUTH.json` was written before the adapters ran. A stack whose tool is not on this machine is skipped, or fails when
ASSERTIVA_REQUIRE_STACKS names it (CI does). ASSERTIVA_PREPARED_STACKS is a folder with copies of the projects whose packages
were installed before: the tests download nothing."""

import json
import os
import re
import shutil
from pathlib import Path

import pytest

from assertiva.adapters.cargo_test import CargoTestAdapter, cargo_executable
from assertiva.adapters.ctest import CTestAdapter, cmake_executable
from assertiva.adapters.dart_test import DartTestAdapter
from assertiva.adapters.dotnet_test import DotnetTestAdapter, dotnet_executable
from assertiva.adapters.minitest import MinitestAdapter
from assertiva.adapters.mix_test import MixTestAdapter
from assertiva.adapters.pest import PestAdapter
from assertiva.adapters.phpunit import PhpUnitAdapter, phpunit_executable
from assertiva.adapters.rspec import RSpecAdapter
from assertiva.adapters.sbt_test import SbtTestAdapter
from assertiva.adapters.swift_test import SwiftTestAdapter
from assertiva.workspace import tree_fingerprint

STACKS = Path(__file__).parent / "fixtures/stacks"
TRUTH = json.loads((STACKS / "GROUND_TRUTH.json").read_text(encoding="utf-8"))
ADAPTERS = {"rust": (CargoTestAdapter, cargo_executable), "cmake": (CTestAdapter, cmake_executable), "cmake-frameworks": (CTestAdapter, cmake_executable),
            "php": (PhpUnitAdapter, lambda: shutil.which("php") and phpunit_executable(STACKS / "php")), "ruby": (RSpecAdapter, lambda: RSpecAdapter().executable(STACKS)),
            "dotnet": (DotnetTestAdapter, dotnet_executable), "dotnet-platform": (DotnetTestAdapter, dotnet_executable),
            **{name: (adapter, lambda adapter=adapter: adapter().executable(STACKS)) for name, adapter in {
                "pest": PestAdapter, "minitest": MinitestAdapter, "dart": DartTestAdapter, "elixir": MixTestAdapter, "swift": SwiftTestAdapter, "scala": SbtTestAdapter}.items()}}
REQUIRED = os.environ.get("ASSERTIVA_REQUIRE_STACKS", "").split(",")
PREPARED = Path(os.environ.get("ASSERTIVA_PREPARED_STACKS") or STACKS)


def ready(stack, tmp_path):
    adapter, tool = ADAPTERS[stack]
    if not tool() and stack not in REQUIRED:
        pytest.skip(f"the tools of {stack} are not installed here")
    shutil.copytree(PREPARED / stack if (PREPARED / stack).is_dir() else STACKS / stack, tmp_path / stack, symlinks=True)
    return adapter(timeout_s=600), tmp_path / stack


def ran(stack, adapter, root, *args):
    run = adapter.run(root, *args)
    if run.status.value == "BLOCKED" and stack not in REQUIRED:
        pytest.skip(run.limitations[-1])  # a compiler or the packages are missing
    return run


@pytest.mark.integration
@pytest.mark.parametrize("stack", sorted(ADAPTERS))
def test_the_real_tool_gives_the_ground_truth(stack, tmp_path):
    adapter, root = ready(stack, tmp_path)
    run, truth = ran(stack, adapter, root), TRUTH[stack]
    assert {i.invocation_id: i.outcome.value for i in run.invocations} == truth["outcomes"]
    assert run.status.value == truth["status"] and len(run.collection_errors) == len(truth["errors"]), run.collection_errors
    assert all(said.startswith(known) for said, known in zip(run.collection_errors, truth["errors"])), run.collection_errors
    assert truth.get("limitation") is None or truth["limitation"] in run.limitations
    failed = [i.message for i in run.invocations if i.outcome.value == "FAILED"]
    assert failed and all(m and "890" in m and str(tmp_path) not in m and "Users" not in m for m in failed), failed


@pytest.mark.integration
@pytest.mark.parametrize("stack, chosen, expected", [
    ("rust", ["shop/src/lib.rs::tests::small_orders_pay"], ["shop/src/lib.rs::tests::small_orders_pay"]),
    ("rust", ["shop/tests/orders.rs"], ["shop/tests/orders.rs::big_orders_are_free", "shop/tests/orders.rs::prints_before_it_ends"]),
    ("php", ["tests/ShippingTest.php::ShippingTest::testNegativeIsRefused"], ["tests/ShippingTest.php::ShippingTest::testNegativeIsRefused"]),
    ("ruby", ["spec/shipping_spec.rb::Shipping charges small orders"], ["spec/shipping_spec.rb::Shipping charges small orders"]),
    ("pest", ["tests/ShippingTest.php::`a negative total` → it is refused", "tests/Unit/OldTest.php::OldTest::testRows"],
     ["tests/ShippingTest.php::`a negative total` → it is refused", "tests/Unit/OldTest.php::OldTest::testRows[#0]", "tests/Unit/OldTest.php::OldTest::testRows[one]"]),
    ("minitest", ["test/shipping_test.rb::big orders#test_0001_are free", "test/shipping_test.rb::ShippingTest#test_small_orders_pay"],
     ["test/shipping_test.rb::ShippingTest#test_small_orders_pay", "test/shipping_test.rb::big orders#test_0001_are free"]),
    ("dart", ["test/shipping_test.dart::big orders are free#2"], ["test/shipping_test.dart::big orders are free", "test/shipping_test.dart::big orders are free#2"]),
    ("swift", ["Tests/ShopTests/FeeTests.swift::FeeTests.byTotal(total:)", "Tests/ShopTests/ShippingTests.swift::ShippingTests.testSmallOrdersPay"],
     ["Tests/ShopTests/FeeTests.swift::FeeTests.byTotal(total:)", "Tests/ShopTests/ShippingTests.swift::ShippingTests.testSmallOrdersPay"]),
    ("scala", ["src/test/scala/FeeSpec.scala::FeeSpec.A big order should be free"],
     ["src/test/scala/FeeSpec.scala::FeeSpec.A big order should be faster by express", "src/test/scala/FeeSpec.scala::FeeSpec.A big order should be free"]),
    ("dotnet", ["tests/Orders.NUnit/ShippingTests.cs::ShippingTests.SmallOrdersPay"],
     ["tests/Orders.NUnit/ShippingTests.cs::ShippingTests.SmallOrdersPay(1,990)", "tests/Orders.NUnit/ShippingTests.cs::ShippingTests.SmallOrdersPay(9999,990)"]),
])
def test_only_the_chosen_tests_run(stack, chosen, expected, tmp_path):
    adapter, root = ready(stack, tmp_path)
    run = ran(stack, adapter, root, adapter.selection_args([*chosen, "other.py::test_x"]))
    assert sorted(i.invocation_id for i in run.invocations) == expected and run.status.value == "PASS", run.collection_errors


BROKEN = {"rust": ("shop/src/lib.rs", "-> i64 {", "-> i64 { nope();"), "cmake": ("shipping_test.cpp", "int main", "nope; int main"), "cmake-frameworks": ("shipping.h", "return total", "return nope + total"),
          "php": ("shipping.php", "function", "function function"), "ruby": ("shipping.rb", "module Shipping", "module Shipping ("),
          "pest": ("shipping.php", "function", "function function"), "minitest": ("shipping.rb", "module Shipping", "module Shipping ("),
          "dart": ("lib/shipping.dart", "return total", "return nope + total"), "elixir": ("lib/shipping.ex", "do: 990", "do: nope("),
          "swift": ("Sources/Shop/Shipping.swift", "return total", "return nope + total"), "scala": ("src/main/scala/Shipping.scala", "if total", "if nope + total"),
          "dotnet": ("src/Orders/Shipping.cs", "return total", "return nope + total"),
          "dotnet-platform": ("tests/Orders.XunitV3/FeeTests.cs", "total >= 10000", "nope >= 10000")}


@pytest.mark.integration
@pytest.mark.parametrize("stack", sorted(BROKEN))
def test_code_that_does_not_build_is_a_failure_that_says_where(stack, tmp_path):
    adapter, root = ready(stack, tmp_path)
    file, old, new = BROKEN[stack]
    text = (root / file).read_text(encoding="utf-8")
    assert old in text
    (root / file).write_text(text.replace(old, new, 1), encoding="utf-8")
    run = ran(stack, adapter, root)
    assert run.status.value == "FAIL" and run.collection_errors, run.limitations
    assert not [e for e in run.collection_errors if str(tmp_path) in e], run.collection_errors


@pytest.mark.integration
@pytest.mark.parametrize("stack, empty", [("rust", "shop/src/lib.rs"), ("dotnet", "tests/Orders.Tests/ShippingTests.cs")])
def test_a_run_without_tests_is_not_a_pass(stack, empty, tmp_path):
    adapter, root = ready(stack, tmp_path)
    if stack == "rust":
        shutil.rmtree(root / "exits")
        shutil.rmtree(root / "shop/tests")
        (root / empty).write_text("#[cfg(any())]\n#[test]\nfn never() {}\n", encoding="utf-8")
    else:
        shutil.rmtree(root / "tests/Orders.NUnit")
        (root / empty).write_text("namespace Orders.Tests; public class Nothing { }\n", encoding="utf-8")
    run = ran(stack, adapter, root)
    assert run.exit_code == 0 and run.status.value == "UNKNOWN" and "no test was executed; this is not evidence of a passing suite" in run.limitations


NO_BODY = {"ruby": {"spec/shipping_spec.rb::Shipping is faster by express"}, "pest": {"tests/ShippingTest.php::it waits for a price table"}}


@pytest.mark.parametrize("stack", sorted(s for s, truth in TRUTH.items() if "checks" in truth))
def test_what_the_tests_check_is_read_and_has_the_name_of_its_result(stack):
    from assertiva.adapters.test_facts import collect

    facts, truth = collect(STACKS / stack)[0], TRUTH[stack]
    assert {f.test_id: list(f.oracles) for f in facts} == truth["checks"]
    ran = {re.sub(r"(?<=\w)/\d+$|^\w+/" if stack == "cmake-frameworks" else r"\[.*\]$|#\d+$", "", name) for name in truth["outcomes"]}
    read = {f.test_id if stack != "cmake-frameworks" else f.test_id.partition("::")[2] for f in facts}
    assert ran - read == NO_BODY.get(stack, set()) and not read - ran


@pytest.mark.integration
def test_only_the_chosen_test_of_elixir_runs(tmp_path):
    adapter, root = ready("elixir", tmp_path)
    run = ran("elixir", adapter, root, adapter.selection_args(["test/shipping_test.exs::ShippingTest::big orders are free"]))
    assert [i.invocation_id for i in run.invocations if i.outcome.value == "PASSED"] == ["test/shipping_test.exs::ShippingTest::big orders are free"]
    assert {i.outcome.value for i in run.invocations} == {"PASSED", "SKIPPED"} and run.status.value == "PASS"  # ExUnit names what it leaves out


@pytest.mark.integration
def test_a_swift_test_that_ends_the_process_is_an_error(tmp_path):
    adapter, root = ready("swift", tmp_path)
    file = root / "Tests/ShopTests/ShippingTests.swift"
    file.write_text(file.read_text(encoding="utf-8").replace("_ = try feeInCents(1)", 'fatalError("no")'), encoding="utf-8")
    run = ran("swift", adapter, root)
    assert run.status.value == "FAIL" and "project: ShippingTests.testChecksNothing: started and has no result" in run.collection_errors[0]
    assert not [i for i in run.invocations if "ShippingTests." in i.invocation_id]


@pytest.mark.integration
@pytest.mark.parametrize("stack", ["pest", "dart"])
def test_packages_that_are_not_installed_are_not_a_failure_of_the_project(stack, tmp_path):
    adapter, _ = ready(stack, tmp_path)
    shutil.copytree(STACKS / stack, tmp_path / "bare")
    run = adapter.run(tmp_path / "bare")
    assert run.status.value == "BLOCKED" and "not" in run.limitations[-1], run.limitations


@pytest.mark.integration
@pytest.mark.parametrize("stack", sorted(ADAPTERS))
def test_an_audit_reads_runs_and_leaves_the_project_alone(stack, tmp_path, capsys):
    from assertiva import cli

    _, root = ready(stack, tmp_path)
    before = tree_fingerprint(root)
    code = cli.main(["audit", str(root), "--execute", "--report-dir", str(tmp_path / "report"), "--output", "json"])
    report = json.loads(capsys.readouterr().out)
    [run] = report["states"]["current"]["runs"]
    if run["status"] == "BLOCKED" and stack not in REQUIRED:
        pytest.skip(run["limitations"][-1])
    assert code == 0 and tree_fingerprint(root) == before
    assert run["adapter"] == ADAPTERS[stack][0].adapter_id and run["status"] == "FAIL"
    assert "NATIVE_TESTS_FAILING" in {f["code"] for f in report["findings"]}
