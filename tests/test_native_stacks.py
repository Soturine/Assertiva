"""The runners of Rust, C++, PHP, Ruby and .NET against one small project each (`tests/fixtures/stacks`), with the real tools.

`GROUND_TRUTH.json` was written before the adapters ran. A stack whose tool is not on this machine is skipped, or fails when
ASSERTIVA_REQUIRE_STACKS names it (CI does)."""

import json
import os
import re
import shutil
from pathlib import Path

import pytest

from assertiva.adapters.cargo_test import CargoTestAdapter, cargo_executable
from assertiva.adapters.ctest import CTestAdapter, cmake_executable
from assertiva.adapters.dotnet_test import DotnetTestAdapter, dotnet_executable
from assertiva.adapters.phpunit import PhpUnitAdapter, phpunit_executable
from assertiva.adapters.rspec import RSpecAdapter
from assertiva.workspace import tree_fingerprint

STACKS = Path(__file__).parent / "fixtures/stacks"
TRUTH = json.loads((STACKS / "GROUND_TRUTH.json").read_text(encoding="utf-8"))
ADAPTERS = {"rust": (CargoTestAdapter, cargo_executable), "cmake": (CTestAdapter, cmake_executable), "cmake-frameworks": (CTestAdapter, cmake_executable),
            "php": (PhpUnitAdapter, lambda: shutil.which("php") and phpunit_executable(STACKS / "php")), "ruby": (RSpecAdapter, lambda: RSpecAdapter().executable(STACKS)),
            "dotnet": (DotnetTestAdapter, dotnet_executable), "dotnet-platform": (DotnetTestAdapter, dotnet_executable)}
REQUIRED = os.environ.get("ASSERTIVA_REQUIRE_STACKS", "").split(",")


def ready(stack, tmp_path):
    adapter, tool = ADAPTERS[stack]
    if not tool() and stack not in REQUIRED:
        pytest.skip(f"the tools of {stack} are not installed here")
    shutil.copytree(STACKS / stack, tmp_path / stack)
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
    assert (run.status.value, run.collection_errors) == (truth["status"], truth["errors"])
    assert truth.get("limitation") is None or truth["limitation"] in run.limitations
    failed = [i.message for i in run.invocations if i.outcome.value == "FAILED"]
    assert failed and all(m and "890" in m and str(tmp_path) not in m and "Users" not in m for m in failed), failed


@pytest.mark.integration
@pytest.mark.parametrize("stack, chosen, expected", [
    ("rust", ["shop/src/lib.rs::tests::small_orders_pay"], ["shop/src/lib.rs::tests::small_orders_pay"]),
    ("rust", ["shop/tests/orders.rs"], ["shop/tests/orders.rs::big_orders_are_free", "shop/tests/orders.rs::prints_before_it_ends"]),
    ("php", ["tests/ShippingTest.php::ShippingTest::testNegativeIsRefused"], ["tests/ShippingTest.php::ShippingTest::testNegativeIsRefused"]),
    ("ruby", ["spec/shipping_spec.rb::Shipping charges small orders"], ["spec/shipping_spec.rb::Shipping charges small orders"]),
    ("dotnet", ["tests/Orders.NUnit/ShippingTests.cs::ShippingTests.SmallOrdersPay"],
     ["tests/Orders.NUnit/ShippingTests.cs::ShippingTests.SmallOrdersPay(1,990)", "tests/Orders.NUnit/ShippingTests.cs::ShippingTests.SmallOrdersPay(9999,990)"]),
])
def test_only_the_chosen_tests_run(stack, chosen, expected, tmp_path):
    adapter, root = ready(stack, tmp_path)
    run = ran(stack, adapter, root, adapter.selection_args([*chosen, "other.py::test_x"]))
    assert sorted(i.invocation_id for i in run.invocations) == expected and run.status.value == "PASS", run.collection_errors


BROKEN = {"rust": ("shop/src/lib.rs", "-> i64 {", "-> i64 { nope();"), "cmake": ("shipping_test.cpp", "int main", "nope; int main"), "cmake-frameworks": ("shipping.h", "return total", "return nope + total"),
          "php": ("shipping.php", "function", "function function"), "ruby": ("shipping.rb", "module Shipping", "module Shipping ("),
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


@pytest.mark.parametrize("stack", sorted(s for s, truth in TRUTH.items() if "checks" in truth))
def test_what_the_tests_check_is_read_and_has_the_name_of_its_result(stack):
    from assertiva.adapters.test_facts import collect

    facts, truth = collect(STACKS / stack)[0], TRUTH[stack]
    assert {f.test_id: list(f.oracles) for f in facts} == truth["checks"]
    ran = {re.sub(r"(?<=\w)/\d+$|^\w+/" if stack == "cmake-frameworks" else r"\[.*\]$|#\d+$", "", name) for name in truth["outcomes"]}
    read = {f.test_id if stack != "cmake-frameworks" else f.test_id.partition("::")[2] for f in facts}
    assert ran - read == ({"spec/shipping_spec.rb::Shipping is faster by express"} if stack == "ruby" else set()) and not read - ran  # that one has no body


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
