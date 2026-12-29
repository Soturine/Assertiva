"""Which tests of .NET, Rust, PHP, Ruby and C++ a change can affect: never fewer than the build or the program can reach."""


import pytest

from assertiva.impact import build_impact_graph
from assertiva.selection import FileChange, Trigger, select_tests

from conftest import write


def choose(root, path, status="M"):
    graph = build_impact_graph(root)
    return select_tests(graph, [FileChange(path, status)], graph.revision)


def selected(root, path):
    chosen = choose(root, path)
    return "ALL" if chosen.full else set(chosen.selected)


TEST_PROJECT = '<Project><ItemGroup><PackageReference Include="Microsoft.NET.Test.Sdk" />{}</ItemGroup></Project>'
FACT = "public class {0} {{ [Fact] public void Works() => Assert.Equal(1, 1); }}\n"


@pytest.fixture
def net(tmp_path):
    write(tmp_path / "Directory.Build.props", "<Project/>")
    write(tmp_path / "src/Core/Core.csproj", '<Project><ItemGroup><Compile Include="..\\Shared\\**\\*.cs" /><EmbeddedResource Include="rates.json" /></ItemGroup></Project>')
    write(tmp_path / "src/Core/Rate.cs", "class Rate {}\n")
    write(tmp_path / "src/Core/rates.json", "{}\n")
    write(tmp_path / "src/Shared/Deep/Guard.cs", "class Guard {}\n")
    write(tmp_path / "src/Cart/Cart.csproj", '<Project><ItemGroup><ProjectReference Include="$(MSBuildThisFileDirectory)..\\core\\Core.csproj" /></ItemGroup></Project>')
    write(tmp_path / "src/Cart/Cart.cs", "class Cart {}\n")
    write(tmp_path / "src/Ship/Ship.csproj", "<Project/>")
    write(tmp_path / "src/Ship/Ship.cs", "class Ship {}\n")
    write(tmp_path / "tests/Cart.Tests/Cart.Tests.csproj", TEST_PROJECT.format('<ProjectReference Include="..\\..\\src\\Cart\\Cart.csproj" />'))
    write(tmp_path / "tests/Cart.Tests/CartTests.cs", FACT.format("CartTests"))
    write(tmp_path / "tests/Cart.Tests/Help.cs", "class Help {}\n")
    write(tmp_path / "tests/Ship.Tests/Ship.Tests.csproj", TEST_PROJECT.format('<ProjectReference Include="../../src/Ship/Ship.csproj" />'))
    write(tmp_path / "tests/Ship.Tests/ShipTests.cs", FACT.format("ShipTests"))
    return tmp_path


CART, SHIP = {"tests/Cart.Tests/CartTests.cs"}, {"tests/Ship.Tests/ShipTests.cs"}


@pytest.mark.parametrize("changed, tests", [
    ("src/Core/Rate.cs", CART), ("src/Shared/Deep/Guard.cs", CART), ("src/Core/rates.json", CART), ("src/Core/Core.csproj", CART), ("tests/Cart.Tests/Help.cs", CART),
    ("src/Ship/Ship.cs", SHIP), ("tests/Ship.Tests/ShipTests.cs", SHIP), ("Directory.Build.props", "ALL"), ("docs/notes.txt", "ALL")])
def test_a_dotnet_change_selects_the_test_projects_that_reach_it(net, changed, tests):
    write(net / "docs/notes.txt", "x\n")
    assert selected(net, changed) == tests


@pytest.mark.parametrize("project, reason", [
    ('<ProjectReference Include="$(Core)/Core.csproj" />', "only MSBuild can find"), ('<Reference Include="A"><HintPath>..\\..\\src\\Core\\bin\\A.dll</HintPath></Reference>', "another build leaves")])
def test_what_only_msbuild_knows_keeps_the_test_in_every_selection(net, project, reason):
    write(net / "tests/Ship.Tests/Ship.Tests.csproj", TEST_PROJECT.format(project))
    chosen = choose(net, "src/Core/Rate.cs")
    assert set(chosen.selected) == CART | SHIP and any(reason in u.reason for u in chosen.unknown_dependencies)


def test_a_test_project_in_another_language_of_dotnet_keeps_the_full_suite(net):
    write(net / "tests/Old.Tests/Old.Tests.fsproj", TEST_PROJECT.format(""))
    chosen = choose(net, "src/Ship/Ship.cs")
    assert chosen.full and any("F# and Visual Basic" in limitation for limitation in chosen.limitations)


@pytest.fixture
def crates(tmp_path):
    write(tmp_path / "Cargo.toml", '[workspace]\nmembers = ["money", "cart", "ship"]\n[workspace.dependencies]\nmoney = { path = "money" }\n')
    write(tmp_path / "money/Cargo.toml", '[package]\nname = "money"\nversion = "0.1.0"\n')
    write(tmp_path / "money/src/lib.rs", "mod cents;\n")
    write(tmp_path / "money/src/cents.rs", 'const T: &str = include_str!("../table.csv");\n#[cfg(test)]\nmod tests {\n    #[test]\n    fn t() { assert_eq!(1, 1); }\n}\n')
    write(tmp_path / "money/table.csv", "1\n")
    write(tmp_path / "cart/Cargo.toml", '[package]\nname = "cart"\nversion = "0.1.0"\n[dependencies]\nmoney.workspace = true\n')
    write(tmp_path / "cart/src/lib.rs", "/// ```\n/// assert!(true);\n/// ```\npub fn a() {}\n")
    write(tmp_path / "cart/tests/total.rs", "mod common;\n#[test]\nfn total() {}\n")
    write(tmp_path / "cart/tests/other.rs", "macro_rules! cases { ($n:ident) => { #[test] fn $n() {} } }\ncases!(one);\n")
    write(tmp_path / "cart/tests/common/mod.rs", "pub fn help() {}\n")
    write(tmp_path / "ship/Cargo.toml", '[package]\nname = "ship"\nversion = "0.1.0"\n')
    write(tmp_path / "ship/src/lib.rs", "#[test]\nfn s() {}\n")
    return tmp_path


CART_RS = {"cart/tests/total.rs", "cart/tests/other.rs", "cart/src/lib.rs"}


@pytest.mark.parametrize("changed, tests", [
    ("money/src/cents.rs", {"money/src/cents.rs", *CART_RS}), ("money/table.csv", {"money/src/cents.rs", *CART_RS}), ("money/Cargo.toml", {"money/src/cents.rs", *CART_RS}),
    ("cart/src/lib.rs", CART_RS), ("cart/tests/total.rs", {"cart/tests/total.rs"}), ("cart/tests/common/mod.rs", {"cart/tests/total.rs", "cart/tests/other.rs"}),
    ("ship/src/lib.rs", {"ship/src/lib.rs"}), ("Cargo.toml", "ALL")])
def test_a_rust_change_selects_the_programs_compiled_with_it(crates, changed, tests):
    assert selected(crates, changed) == tests


def test_a_rust_test_that_starts_a_program_is_always_added(crates):
    write(crates / "ship/tests/run.rs", '#[test]\nfn run() { std::process::Command::new("cart").status().unwrap(); }\n')
    write(crates / "ship/tests/own.rs", '#[test]\nfn own() { std::process::Command::new(env!("CARGO_BIN_EXE_ship")).status().unwrap(); }\n')
    chosen = choose(crates, "cart/src/lib.rs")
    assert set(chosen.selected) == {*CART_RS, "ship/tests/run.rs"} and chosen.selected["ship/tests/run.rs"][0].trigger is Trigger.UNKNOWN_RELATION


def test_a_patch_and_a_dependency_of_the_tests_count(crates):
    write(crates / "ship/Cargo.toml", '[package]\nname = "ship"\nversion = "0.1.0"\n[target."cfg(unix)".dev-dependencies]\nhelp = { path = "../money" }\n')
    assert "ship/src/lib.rs" in selected(crates, "money/src/cents.rs")
    write(crates / "ship/Cargo.toml", '[package]\nname = "ship"\nversion = "0.1.0"\n')
    write(crates / "Cargo.toml", (crates / "Cargo.toml").read_text() + '[patch.crates-io]\nserde = { path = "money" }\n')
    assert "ship/src/lib.rs" in selected(crates, "money/src/cents.rs")


def test_an_example_in_a_rust_comment_is_not_formatting():
    from assertiva.adapters.change_digest import normalized

    assert normalized("a.rs", "// one\nfn a() {}\n") == normalized("a.rs", "fn a() {}\n")
    assert normalized("a.rs", "/// ```\n/// a(1)\n/// ```\nfn a() {}\n") is None


def test_a_whole_project_runs_without_a_filter(tmp_path, net):
    from assertiva.adapters.dotnet_test import DotnetTestAdapter

    adapter = DotnetTestAdapter()
    units = adapter.units(net)
    write(net / "tests/Cart.Tests/MoreTests.cs", FACT.format("MoreTests"))
    both = ["tests/Cart.Tests/CartTests.cs", "tests/Cart.Tests/MoreTests.cs"]
    assert [(u.name, u.arguments) for u in adapter.choose(net, units, both)] == [("Cart.Tests", [])]
    [one] = adapter.choose(net, units, both[:1])
    assert "CartTests.Works" in one.arguments[1] and "MoreTests" not in one.arguments[1]




def php(name, body="", space="Shop", kind="class"):
    return f"<?php\nnamespace {space};\n{kind} {name} {{ {body} }}\n"


@pytest.fixture
def shop(tmp_path):
    write(tmp_path / "composer.json", '{"name": "acme/shop", "autoload": {"psr-4": {"Shop\\\\": "src/"}, "files": ["src/boot.php", "src/helpers.php"]}}')
    write(tmp_path / "phpunit.xml", '<phpunit bootstrap="tests/start.php"><php><const name="KIT" value="Shop\\Kit"/></php></phpunit>')
    write(tmp_path / "tests/start.php", "<?php require __DIR__ . '/../vendor/autoload.php';\n")
    write(tmp_path / "src/boot.php", "<?php date_default_timezone_set('UTC');\n")
    write(tmp_path / "src/helpers.php", "<?php\nnamespace Shop;\nfunction cents($v) { return $v * 100; }\n")
    for name, body in (("Kit", ""), ("Rate", ""), ("Cart", "function t() { return (new Rate())->of(cents(1)); }"), ("Ship", ""), ("Lone", "")):
        write(tmp_path / f"src/{name}.php", php(name, body))
    write(tmp_path / "src/Tax/Vat.php", php("Vat", "", "Shop\\Tax"))
    write(tmp_path / "tests/CartTest.php", php("CartTest", "function testT() { $this->assertSame(1, (new \\Shop\\Cart())->t()); }", "Tests"))
    write(tmp_path / "tests/ShipTest.php", php("ShipTest", "function testS() { $this->assertInstanceOf('Shop\\\\Ship', make()); }", "Tests"))
    return tmp_path


CART_PHP, SHIP_PHP = "tests/CartTest.php", "tests/ShipTest.php"


@pytest.mark.parametrize("changed, tests", [
    ("src/Cart.php", {CART_PHP}), ("src/Rate.php", {CART_PHP}), ("src/helpers.php", {CART_PHP}), ("src/Ship.php", {SHIP_PHP}), (SHIP_PHP, {SHIP_PHP}),
    ("src/boot.php", {CART_PHP, SHIP_PHP}), ("src/Kit.php", {CART_PHP, SHIP_PHP}), ("tests/start.php", {CART_PHP, SHIP_PHP}),
    ("src/Lone.php", "ALL"), ("phpunit.xml", "ALL"), ("composer.json", "ALL")])
def test_a_php_change_selects_the_tests_whose_names_reach_it(shop, changed, tests):
    assert selected(shop, changed) == tests


def test_a_php_class_name_made_when_the_program_runs(shop):
    write(shop / "tests/TaxTest.php", php("TaxTest", "function testV() { $c = 'Shop\\\\Tax\\\\' . ucfirst($n); $this->assertNotNull(new $c()); }", "Tests"))
    assert selected(shop, "src/Tax/Vat.php") == {"tests/TaxTest.php"} and selected(shop, "src/Ship.php") == {SHIP_PHP}  # the namespace is named
    write(shop / "tests/TaxTest.php", php("TaxTest", "function testV() { $c = ucfirst($n); $this->assertNotNull(new $c()); }", "Tests"))
    chosen = choose(shop, "src/Ship.php")
    assert set(chosen.selected) == {SHIP_PHP, "tests/TaxTest.php"} and "name of a class" in chosen.unknown_dependencies[0].reason


@pytest.mark.parametrize("body, reason", [("include $folder . '/x.php';", "computed"), ("exec('bin/shop');", "starts another program")])
def test_a_php_test_that_loads_or_starts_something_unnamed_is_always_added(shop, body, reason):
    write(shop / "tests/RunTest.php", php("RunTest", f"function testR() {{ {body} }}", "Tests"))
    chosen = choose(shop, "src/Ship.php")
    assert set(chosen.selected) == {SHIP_PHP, "tests/RunTest.php"} and reason in chosen.unknown_dependencies[0].reason


def test_an_installed_package_that_uses_a_class_of_the_project(shop):
    write(shop / "vendor/composer/installed.json", '{"packages": [{"name": "x/kit", "install-path": "../x/kit", "autoload": {"psr-4": {"Suite\\\\": "src/"}}}]}')
    write(shop / "vendor/x/kit/src/Base.php", "<?php namespace Suite; class Base { function r() { return new \\Shop\\Rate(); } }\n")
    write(shop / "tests/KitTest.php", php("KitTest", "function testK() { (new \\Suite\\Base())->r(); }", "Tests"))
    assert "tests/KitTest.php" in selected(shop, "src/Rate.php") and "tests/KitTest.php" not in selected(shop, "src/Ship.php")


@pytest.mark.parametrize("path, text, said", [("composer.json", '{"require": {"laravel/framework": "^11"}}', "laravel/framework"), ("tests/a.phpt", "--TEST--\n", ".phpt")])
def test_a_php_project_with_paths_no_name_shows_selects_only_changed_tests(shop, path, text, said):
    write(shop / path, text)
    chosen = choose(shop, "src/Ship.php")
    assert chosen.full and any(said in limitation for limitation in chosen.limitations)
    assert selected(shop, SHIP_PHP) == {SHIP_PHP}


def test_a_long_php_text_is_read_in_a_moment():
    import time

    from assertiva.adapters.php_impact import _BUILT

    started = time.perf_counter()
    assert not _BUILT.search("'" + "abcdefgh\\\\" * 400 + "!") and not _BUILT.search('"' + "a" * 20000)
    assert time.perf_counter() - started < 2


@pytest.fixture
def gem(tmp_path):
    write(tmp_path / "lib/shop.rb", "module Shop\n  class Cart\n    def total = 1\n  end\nend\n")
    write(tmp_path / "spec/spec_helper.rb", "require 'shop'\n")
    write(tmp_path / "spec/cart_spec.rb", "RSpec.describe Shop::Cart do\n  def cart = Shop::Cart.new\n  it('adds') { expect(cart.total).to eq 1 }\nend\n")
    write(tmp_path / "spec/fake_spec.rb", "class FakeRate\n  def of = 2\nend\nRSpec.describe FakeRate do\n  it('is') { expect(FakeRate.new.of).to eq 2 }\nend\n")
    write(tmp_path / "spec/uses_spec.rb", "require_relative 'fake_spec'\nRSpec.describe 'uses' do\n  it('is') { expect(FakeRate.new.of).to eq 2 }\nend\n")
    return tmp_path


CART_RB, FAKE_RB, USES_RB = "spec/cart_spec.rb", "spec/fake_spec.rb", "spec/uses_spec.rb"


@pytest.mark.parametrize("changed, tests", [(CART_RB, {CART_RB}), (FAKE_RB, {FAKE_RB, USES_RB}), ("lib/shop.rb", "ALL"), ("spec/spec_helper.rb", "ALL")])
def test_a_changed_ruby_test_file_runs_with_the_ones_that_use_it(gem, changed, tests):
    assert selected(gem, changed) == tests
    assert any("outside the test files" in limitation for limitation in choose(gem, changed).limitations)


@pytest.mark.parametrize("text", [
    "def help = 1\n", "RSpec.shared_examples 'a rate' do\nend\n", "module Shop\n  class Cart\n    def total = 9\n  end\nend\n", "class String\n  def cents = 1\nend\n",
    "RSpec.configure { |c| c.order = :random }\n",
    "include Shop\n", "String.prepend(Shop)\n", "Shop::Cart.class_eval do\n  def total = 9\nend\n"])
def test_a_ruby_test_file_that_adds_something_for_all_selects_all(gem, text):
    write(gem / CART_RB, text + (gem / CART_RB).read_text())
    assert selected(gem, CART_RB) == {CART_RB, FAKE_RB, USES_RB}


def test_what_a_ruby_test_file_includes_in_its_own_block_stays_there(gem):
    write(gem / CART_RB, (gem / CART_RB).read_text().replace("do\n", "do\n  include Shop\n  extend Shop\n", 1))
    assert selected(gem, CART_RB) == {CART_RB}


def test_a_name_the_change_removes_selects_the_full_suite(gem, shop):
    from assertiva.selection import select_changes

    from conftest import commit_all

    commit_all(gem)
    write(gem / FAKE_RB, (gem / FAKE_RB).read_text().replace("of", "to_i"))
    write(gem / "src/Rate.php", php("Rate", "function of() {}"))
    assert not select_changes(gem, "HEAD").full
    write(gem / FAKE_RB, (gem / FAKE_RB).read_text().replace("FakeRate", "Other"))
    chosen = select_changes(gem, "HEAD")
    assert chosen.full and "FakeRate" in chosen.fallback + chosen.widening[0].reason
    commit_all(gem)
    write(gem / "src/Rate.php", php("Price"))
    assert "removes Rate" in select_changes(gem, "HEAD").widening[0].reason
    write(gem / "src/Price.php", php("Rate"))
    assert not any("removes" in w.reason for w in select_changes(gem, "HEAD").widening)  # it moved: the new file changed too
