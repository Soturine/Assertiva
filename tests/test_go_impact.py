"""Which Go tests a change can affect, and how the modules of a project depend on each other."""

import pytest

from assertiva.components import build_component_graph
from assertiva.impact import build_impact_graph
from assertiva.selection import FileChange, Trigger, select_tests

from conftest import write


@pytest.fixture
def shop(tmp_path):
    write(tmp_path / "go.mod", "module example.com/shop\n\ngo 1.24\n")
    write(tmp_path / "money/money.go", "package money\n\nfunc Cents(n int) int { return n }\n")
    write(tmp_path / "money/money_test.go", 'package money\n\nimport "testing"\n\nfunc TestCents(t *testing.T) { same(t, Cents(1), 1) }\n')
    write(tmp_path / "money/helpers_test.go", 'package money\n\nimport "testing"\n\nfunc same(t *testing.T, a, b int) {\n\tif a != b {\n\t\tt.Fatal(a)\n\t}\n}\n')
    write(tmp_path / "cart/cart.go", 'package cart\n\nimport (\n\t_ "embed"\n\n\t"example.com/shop/money"\n)\n\n//go:embed rates.csv\nvar rates string\n\nfunc Total() int { return money.Cents(3) }\n')
    write(tmp_path / "cart/rates.csv", "a,1\n")
    write(tmp_path / "cart/cart_test.go", 'package cart_test\n\nimport (\n\t"testing"\n\n\t"example.com/shop/cart"\n)\n\nfunc TestTotal(t *testing.T) { _ = cart.Total() }\n')
    write(tmp_path / "ship/ship.go", "package ship\n")
    write(tmp_path / "ship/ship_test.go", 'package ship\n\nimport "testing"\n\nfunc TestShip(t *testing.T) {}\n')
    return tmp_path


def selected(root, path):
    graph = build_impact_graph(root)
    return set(select_tests(graph, [FileChange(path, "M")], graph.revision).selected)


@pytest.mark.parametrize(("changed", "tests"), [
    ("money/money.go", {"money/money_test.go", "money/helpers_test.go", "cart/cart_test.go"}),  # through the import
    ("cart/cart.go", {"cart/cart_test.go"}), ("cart/rates.csv", {"cart/cart_test.go"}),
    ("money/helpers_test.go", {"money/money_test.go", "money/helpers_test.go"}),  # what it helps
    ("ship/ship.go", {"ship/ship_test.go"})])
def test_a_change_selects_the_tests_that_compile_with_it(shop, changed, tests):
    assert selected(shop, changed) == tests


def test_a_change_of_the_module_file_selects_every_test(shop):
    assert len(selected(shop, "go.mod")) == 4


def test_a_test_that_starts_a_program_is_always_added(shop):
    write(shop / "e2e/e2e_test.go", 'package e2e\n\nimport (\n\t"os/exec"\n\t"testing"\n)\n\nfunc TestRun(t *testing.T) { _ = exec.Command("go", "run", "../cmd").Run() }\n')
    graph = build_impact_graph(shop)
    selection = select_tests(graph, [FileChange("ship/ship.go", "M")], graph.revision)
    assert set(selection.selected) == {"ship/ship_test.go", "e2e/e2e_test.go"}
    assert selection.selected["e2e/e2e_test.go"][0].trigger is Trigger.UNKNOWN_RELATION


def test_modules_depend_on_each_other_only_when_the_build_uses_the_folder(tmp_path):
    write(tmp_path / "go.mod", "module example.com/root\n")
    write(tmp_path / "lib/go.mod", "module example.com/lib\n")
    write(tmp_path / "app/go.mod", "module example.com/app\n\nrequire (\n\texample.com/lib v1.0.0\n)\n\nreplace example.com/lib => ../lib\n")
    write(tmp_path / "old/go.mod", "module example.com/old\n\nrequire example.com/lib v0.9.0\n")
    graph = build_component_graph(tmp_path)
    assert {c.name: c.depends_on for c in graph.components.values()} == {"example.com/lib": (), "example.com/app": ("example.com/lib",), "example.com/old": ()}
    write(tmp_path / "go.work", "go 1.24\n\nuse (\n\t./lib\n\t./old\n)\n")
    graph = build_component_graph(tmp_path)
    assert {c.name: c.depends_on for c in graph.components.values()}["example.com/old"] == ("example.com/lib",)
