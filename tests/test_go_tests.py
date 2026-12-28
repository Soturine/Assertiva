"""Go tests as test facts: what each test proves, read from the files, without Go installed."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from assertiva.adapters.go_tests import go_facts
from assertiva.effectiveness import candidates

STOCK = Path(__file__).parent / "fixtures" / "go-stock"
HEAD = 'package shop\n\nimport (\n\t"testing"\n%s)\n\n'


def facts(tmp_path, body, imports="", **files):
    (tmp_path / "go.mod").write_text("module example.com/shop\n\ngo 1.24\n", encoding="utf-8")
    (tmp_path / "shop_test.go").write_text(HEAD % "".join(f"\t{i}\n" for i in imports.split(";") if i) + body, encoding="utf-8")
    for name, text in files.items():
        path = tmp_path / name.replace("__", "/")
        path = path.with_name(path.name + ".go")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return {f.test_id.split("::")[1]: f for f in go_facts(tmp_path)}


def one(tmp_path, statements, imports="", **files):
    found = facts(tmp_path, "func TestIt(t *testing.T) {\n" + statements + "\n}\n", imports, **files)
    return found["TestIt"]


TESTIFY = '"github.com/stretchr/testify/assert";"github.com/stretchr/testify/require"'


# --- the fixture's ground truth, written before the reader ----------------------------------------------------------

def test_the_reader_agrees_with_the_ground_truth():
    truth = json.loads((STOCK / "GROUND_TRUTH.json").read_text(encoding="utf-8"))["static"]
    found = {f.test_id: f for f in go_facts(STOCK)}
    assert set(found) == set(truth)  # the benchmark is not a test
    weak = {t for c in candidates(list(found.values())) if c.kind == "WEAK_ORACLE" for t in c.tests}
    false_green = {t for c in candidates(list(found.values())) if c.kind == "FALSE_GREEN" for t in c.tests}
    for test_id, expected in truth.items():
        fact = found[test_id]
        if "oracles" in expected:
            assert sorted(fact.oracles) == sorted(expected["oracles"]), test_id
        if "smells" in expected:
            assert list(fact.smells) == expected["smells"], test_id
        assert (test_id in weak) == expected.get("weak", False), test_id
        assert (test_id in false_green) == expected.get("false_green", False), test_id
        if "cases" in expected:
            assert len(fact.parameters) == expected["cases"], test_id


# --- the standard library: the condition is the check ---------------------------------------------------------------

@pytest.mark.parametrize("statements, oracle", [
    ("if got := Add(1, 2); got != 3 {\n\tt.Errorf(\"got %d\", got)\n}", "VALUE"),
    ("if !reflect.DeepEqual(got, want) {\n\tt.Fatal(got)\n}", "VALUE"),
    ("if diff := cmp.Diff(want, got); diff != \"\" {\n\tt.Error(diff)\n}", "VALUE"),
    ("if len(items) != 2 {\n\tt.FailNow()\n}", "VALUE"),
    ("if !strings.Contains(out, \"done\") {\n\tt.Error(out)\n}", "VALUE"),
    ("if err := Save(); err != nil {\n\tt.Fatal(err)\n}", "NO_ERROR"),
    ("err := Save()\nif err == nil {\n\tt.Fatal(\"no error\")\n}", "BROAD_ERROR"),
    ("err := Save()\nif !errors.Is(err, ErrFull) {\n\tt.Fatal(err)\n}", "SPECIFIC_ERROR"),
    ("err := Save()\nif err != ErrFull {\n\tt.Fatal(err)\n}", "SPECIFIC_ERROR"),
    ("err := Save()\nvar full *FullError\nif !errors.As(err, &full) {\n\tt.Fatal(err)\n}", "SPECIFIC_ERROR"),
    ("err := Save()\nif err == nil || err.Error() != \"full\" {\n\tt.Fatal(err)\n}", "SPECIFIC_ERROR"),
    ("if response.StatusCode != http.StatusOK {\n\tt.Fatal(response.Status)\n}", "STATUS_ONLY"),
    ("if w.Code != 404 {\n\tt.Fatal(w.Code)\n}", "STATUS_ONLY"),
    ("if item == nil {\n\tt.Fatal(\"no item\")\n}", "EXISTENCE"),
    ("if !store.Has(\"pen\") {\n\tt.Fatal(\"no pen\")\n}", "VALUE"),
    ("switch got := Kind(); got {\ncase \"pen\":\ndefault:\n\tt.Fatal(got)\n}", "VALUE"),
    ("select {\ncase <-done:\ncase <-time.After(time.Second):\n\tt.Fatal(\"timeout\")\n}", "EXISTENCE"),
    ("defer func() {\n\tif recover() == nil {\n\t\tt.Error(\"no panic\")\n\t}\n}()\nSave()", "BROAD_ERROR"),
])
def test_the_condition_before_a_failure_says_what_is_checked(tmp_path, statements, oracle):
    assert one(tmp_path, statements).oracles == (oracle,)


# A Go condition is a `bool` and nothing else: `if !closed` compares with one of its two values, it does not ask whether
# something is there. What stays weak is the second result that only says so, with the first one never looked at.
@pytest.mark.parametrize("statements, oracle", [
    ("if !door.Closed() {\n\tt.Fatal(\"open\")\n}", "VALUE"),
    ("called := false\nRun(func() { called = true })\nif !called {\n\tt.Fatal(\"not called\")\n}", "VALUE"),
    ("if w.Code != 200 || !routed {\n\tt.Fatal(w.Code)\n}", "VALUE"),
    ("_, ok := cache.Get(\"pen\")\nif !ok {\n\tt.Fatal(\"no pen\")\n}", "EXISTENCE"),
    ("if _, found := cache.Get(\"pen\"); !found {\n\tt.Fatal(\"no pen\")\n}", "EXISTENCE"),
    ("item, ok := items[\"pen\"]\nif !ok {\n\tt.Fatal(item)\n}", "EXISTENCE"),
    ("_, isPen := item.(*Pen)\nif !isPen {\n\tt.Fatal(item)\n}", "EXISTENCE"),
    ("_, ok := cache.Get(\"pen\")\nif ok {\n\tt.Fatal(\"still there\")\n}", "VALUE"),  # absent: nothing else to look at
    ("item, ok := items[\"pen\"]\nif !ok || item.Price != 3 {\n\tt.Fatal(item)\n}", "VALUE"),
    ("n, closed := door.State()\nif !closed {\n\tt.Fatal(n)\n}", "VALUE"),
    ("ok := door.Lock()\nif !ok {\n\tt.Fatal(\"open\")\n}", "VALUE"),
    # a flag that only says when the check applies is not the check
    ("err := Save()\nif !tt.wantErr && err != nil {\n\tt.Fatal(err)\n}", "NO_ERROR"),
    ("err := Save()\nif tt.strict && w.Code != 200 {\n\tt.Fatal(w.Code)\n}", "STATUS_ONLY"),
    ("err := Save()\nif err != nil {\n\tif !tt.shouldErr {\n\t\tt.Fatal(err)\n\t}\n} else if tt.shouldErr {\n\tt.Fatal(\"no error\")\n}", "BROAD_ERROR"),
    ("if true {\n\tt.Fatal(\"never\")\n}", "TRUTHY"),
])
def test_a_go_boolean_is_a_value_unless_it_only_says_that_something_is_there(tmp_path, statements, oracle):
    assert one(tmp_path, statements).oracles[-1:] == (oracle,)


# A set holds nothing but its members, so belonging to it is the whole check, as in `Contains`; so is being one of the names
# a test expects. In any other map the value was there to be looked at.
@pytest.mark.parametrize("before, lookup, oracle", [
    ("seen := map[string]struct{}{}", "seen[name]", "VALUE"), ("seen := make(map[string]struct{}, 2)", "seen[\"pen\"]", "VALUE"),
    ("var seen map[[2]int]struct{}", "seen[[2]int{1, 2}]", "VALUE"), ("seen := names{}", "seen[name]", "VALUE"),
    ("", "tt.members[name]", "VALUE"), ("", "wantNames[name]", "VALUE"), ("", "tt.expected[name]", "VALUE"), ("", "expected[tt.name][name]", "VALUE"),
    ("items := map[string]Item{}", "items[name]", "EXISTENCE"), ("nameSet := map[string]Item{}", "nameSet[name]", "EXISTENCE"),
    ("groups := map[string]map[string]struct{}{}", "groups[name]", "EXISTENCE"), ("rows := []map[string]struct{}{}", "rows[0][name]", "EXISTENCE"),
    ("roots := map[string]struct {\n\tName string\n}{}", "roots[name]", "EXISTENCE"), ("", "unexpected[name]", "EXISTENCE"),
])
def test_belonging_to_a_set_is_a_check_and_being_in_a_map_is_not(tmp_path, before, lookup, oracle):
    body = f"type names map[string]struct{{}}\n\ntype row struct {{\n\tmembers map[string]struct{{}}\n}}\n\nfunc TestIt(t *testing.T) {{\n{before}\n" \
           f"\tif _, ok := {lookup}; !ok {{\n\t\tt.Fatal(name)\n\t}}\n}}\n"
    assert facts(tmp_path, body)["TestIt"].oracles == (oracle,)


def test_the_same_name_can_be_a_set_in_one_test_and_a_map_in_another(tmp_path):
    test = "func Test%s(t *testing.T) {\n\tseen := map[string]%s{}\n\t_, ok := seen[\"pen\"]\n\tif !ok {\n\t\tt.Fatal(1)\n\t}\n}\n\n"
    found = facts(tmp_path, test % ("A", "struct{}") + test % ("B", "Item"))
    assert (found["TestA"].oracles, found["TestB"].oracles) == (("VALUE",), ("EXISTENCE",))
    unknown = "func Test%s(t *testing.T) {\n%s\t_, ok := seen[\"pen\"]\n\tif !ok {\n\t\tt.Fatal(1)\n\t}\n}\n\n"
    found = facts(tmp_path, test % ("A", "struct{}") + unknown % ("B", "\tseen := load()\n") + unknown % ("C", "") + unknown % ("D", "\tseen := map[int]struct{}{}\n\tseen = load()\n"))
    # in D the later value comes from an unknown function, but a variable keeps the type it was declared with
    assert [found[f"Test{x}"].oracles for x in "ABCD"] == [("VALUE",), ("EXISTENCE",), ("EXISTENCE",), ("VALUE",)]
    found = facts(tmp_path, "var seen = map[string]struct{}{}\n\n" + unknown % ("A", ""))
    assert found["TestA"].oracles == ("VALUE",)


# The type of a map can be written in another file of the package or in another package of the project.
ELSEWHERE = """package shop

import "example.com/shop/stock"

type names map[string]struct{}

type Empty struct{}

type group[T comparable] map[T]Empty

type items map[string]Item

type (
	codes  map[int]struct{}
	prices = map[string]float64
)

type store struct {
	members     names // who is in
	tags, marks map[string]struct{}
	byName      map[string]Item
	either      map[string]struct{}
}

type shelf struct {
	either map[string]Item
}

var known = map[string]struct{}{"pen": {}}

var (
	reserved = names{}
	priced   prices
	shared   = stock.Load()
)

func load() map[string]struct{} { return nil }

func read(path string) (names, error) { return nil, nil }

func table() (n int, found map[string]Item) { return 0, nil }

func (s *store) keys() names { return s.members }

func (s *store) all() map[string]struct{} { return s.tags }

func (s *shelf) all() map[string]Item { return s.either }
"""
STOCKED = """package stock

type Set map[string]struct{}

type Shelf struct {
	Labels Set
	Prices map[string]int
}

var Known = Set{}

func Load() Set { return nil }

func Prices() map[string]int { return nil }
"""


@pytest.mark.parametrize("before, lookup, oracle", [
    # a type
    ("seen := names{}", "seen[name]", "VALUE"), ("seen := make(names, 2)", "seen[name]", "VALUE"), ("var seen codes", "seen[1]", "VALUE"),
    ("seen := group[string]{}", "seen[name]", "VALUE"), ("seen := stock.Set{}", "seen[name]", "VALUE"), ("var seen stock.Set", "seen[name]", "VALUE"),
    ("seen := items{}", "seen[name]", "EXISTENCE"), ("var seen prices", "seen[name]", "EXISTENCE"), ("seen := other.Set{}", "seen[name]", "EXISTENCE"),
    # what a function returns
    ("seen := load()", "seen[name]", "VALUE"), ("var seen = load()", "seen[name]", "VALUE"), ("var seen = stock.Prices()", "seen[name]", "EXISTENCE"), ("seen, err := read(path(1))", "seen[name]", "VALUE"), ("seen := s.keys()", "seen[name]", "VALUE"),
    ("seen := stock.Load()", "seen[name]", "VALUE"), ("", "load()[name]", "VALUE"), ("", "stock.Load()[name]", "VALUE"), ("seen := load()[name]", "seen[name]", "EXISTENCE"),
    ("_, seen := table()", "seen[name]", "EXISTENCE"), ("seen := stock.Prices()", "seen[name]", "EXISTENCE"), ("seen := unknown()", "seen[name]", "EXISTENCE"),
    ("seen := load().byName", "seen[name]", "EXISTENCE"),
    # a variable or a field
    ("", "known[name]", "VALUE"), ("", "reserved[name]", "VALUE"), ("", "shared[name]", "VALUE"), ("", "stock.Known[name]", "VALUE"), ("", "priced[name]", "EXISTENCE"),
    ("", "s.members[name]", "VALUE"), ("", "s.tags[name]", "VALUE"), ("", "s.marks[name]", "VALUE"), ("seen := s.members", "seen[name]", "VALUE"),
    ("", "shelf.Labels[name]", "VALUE"), ("", "s.byName[name]", "EXISTENCE"), ("", "shelf.Prices[name]", "EXISTENCE"), ("seen := s.byName", "seen[name]", "EXISTENCE"),
    # the name says one thing in one place and another elsewhere: not known
    ("", "s.either[name]", "EXISTENCE"), ("seen := s.all()", "seen[name]", "EXISTENCE"),
    # what the test declares comes first
    ("known := map[string]Item{}", "known[name]", "EXISTENCE"), ("known := unknown()", "known[name]", "EXISTENCE"),
    ("for _, known := range rows {\n\t}", "known[name]", "EXISTENCE"),
])
def test_the_type_of_a_set_is_found_in_the_other_files_of_the_project(tmp_path, before, lookup, oracle):
    body = f"func TestIt(t *testing.T) {{\n\t{before}\n\tif _, ok := {lookup}; !ok {{\n\t\tt.Fatal(name)\n\t}}\n}}\n"
    imports = '"example.com/shop/stock";"example.org/other"'
    assert facts(tmp_path, body, imports, shelf=ELSEWHERE, stock__stock=STOCKED)["TestIt"].oracles == (oracle,)


LOOK = "func TestIt(t *testing.T) {\n\t%s\n\tif _, ok := %s; !ok {\n\t\tt.Fatal(name)\n\t}\n}\n"
KUBERNETES = '"k8s.io/apimachinery/pkg/util/sets"'


# The sets of a few well-known libraries are known by the path of their package. Nothing is read outside the project.
@pytest.mark.parametrize("imports, before, lookup, oracle", [
    (KUBERNETES, 'seen := sets.New("pen")', "seen[name]", "VALUE"), (KUBERNETES, "seen := sets.New[string]()", "seen[name]", "VALUE"),
    (KUBERNETES, "seen := sets.Set[string]{}", "seen[name]", "VALUE"), (KUBERNETES, 'seen := sets.NewString("pen")', "seen[name]", "VALUE"),
    (KUBERNETES, "var seen sets.Int64", "seen[7]", "VALUE"), (KUBERNETES, "seen := sets.StringKeySet(stock)", "seen[name]", "VALUE"),
    (KUBERNETES, "all := sets.New(names...)\n\tseen := all.Union(others)", "seen[name]", "VALUE"),
    ("kube " + KUBERNETES, "seen := kube.New(names...)", "seen[name]", "VALUE"), ('"k8s.io/utils/set"', "seen := set.New(names...)", "seen[name]", "VALUE"),
    ('"github.com/minio/minio-go/v7/pkg/set"', "seen := set.CreateStringSet(names...)", "seen[name]", "VALUE"),
    ('"github.com/samber/lo"', "seen := lo.Keyify(names)", "seen[name]", "VALUE"),
    (KUBERNETES, "groups := map[string]sets.Set[string]{}", "groups[name]", "EXISTENCE"), (KUBERNETES, "seen := sets.Unknown()", "seen[name]", "EXISTENCE"),
    (KUBERNETES, "seen := sets.List(all)", "seen[name]", "EXISTENCE"), ('"github.com/samber/lo"', "seen := lo.KeyBy(names, id)", "seen[name]", "EXISTENCE"),
    ('"example.org/other/sets"', "seen := sets.New(names...)", "seen[name]", "EXISTENCE"),
])
def test_the_sets_of_well_known_libraries(tmp_path, imports, before, lookup, oracle):
    assert facts(tmp_path, LOOK % (before, lookup), imports)["TestIt"].oracles == (oracle,)


def test_a_library_kept_in_the_project_is_read_there(tmp_path):
    bag = 'package bag\n\nimport "example.org/kinds"\n\ntype Bag struct {\n\tNames kinds.Names\n}\n\nfunc Of(names ...string) kinds.Names { return nil }\n\nfunc Count() map[string]int { return nil }\n'
    kinds = "package kinds\n\ntype Names map[string]struct{}\n"
    imports = '"example.org/bag"'
    for statement, lookup, oracle in (("seen := bag.Of()", "seen[name]", "VALUE"), ("b := bag.Bag{}", "b.Names[name]", "VALUE"), ("seen := bag.Count()", "seen[name]", "EXISTENCE")):
        assert facts(tmp_path, LOOK % (statement, lookup), imports)["TestIt"].oracles == ("EXISTENCE",)
        for name, text in (("bag", bag), ("kinds", kinds)):
            folder = tmp_path / "vendor" / "example.org" / name
            folder.mkdir(parents=True, exist_ok=True)
            (folder / f"{name}.go").write_text(text, encoding="utf-8")
        assert facts(tmp_path, LOOK % (statement, lookup), imports)["TestIt"].oracles == (oracle,)
        shutil.rmtree(tmp_path / "vendor")


def test_what_the_project_keeps_of_a_library_comes_before_what_is_known_of_it(tmp_path):
    folder = tmp_path / "vendor" / "k8s.io" / "apimachinery" / "pkg" / "util" / "sets"
    folder.mkdir(parents=True)
    (folder / "sets.go").write_text("package sets\n\nfunc New(names ...string) map[string]int { return nil }\n", encoding="utf-8")
    assert facts(tmp_path, LOOK % ("seen := sets.New()", "seen[name]"), KUBERNETES)["TestIt"].oracles == ("EXISTENCE",)


def test_a_library_is_looked_for_in_the_module_that_uses_it_and_never_outside_the_project(tmp_path):
    code = "package kinds\n\ntype Names map[string]struct{}\n"
    root = tmp_path / "project"
    for folder in (root / "tools" / "vendor" / "example.org" / "kinds", tmp_path / "secret"):
        folder.mkdir(parents=True)
        (folder / "kinds.go").write_text(code, encoding="utf-8")
    (root / "tools" / "go.mod").write_text("module example.com/tools\n", encoding="utf-8")
    test = 'package tools\n\nimport (\n\t"testing"\n\n\t"example.org/kinds"\n)\n\n' + LOOK % ("var seen kinds.Names", "seen[name]")
    (root / "tools" / "names_test.go").write_text(test, encoding="utf-8")
    facts(root, LOOK % ("var seen kinds.Names", "seen[name]"), '"example.org/kinds"')
    assert {f.path: f.oracles for f in go_facts(root)} == {"shop_test.go": ("EXISTENCE",), "tools/names_test.go": ("VALUE",)}
    for path in ("../../secret", "../secret", "example.com/shop/../secret", str(tmp_path / "secret").replace("\\", "/")):
        facts(root, LOOK % ("var seen kinds.Names", "seen[name]"), f'kinds "{path}"')
        assert {f.path: f.oracles for f in go_facts(root)}["shop_test.go"] == ("EXISTENCE",)


def test_types_that_name_each_other_and_a_file_that_does_not_close_end_the_search(tmp_path):
    body = "func TestIt(t *testing.T) {\n\tvar seen a\n\tif _, ok := seen[name]; !ok {\n\t\tt.Fatal(name)\n\t}\n}\n"
    loop = "package shop\n\ntype a b\n\ntype b a\n"
    assert facts(tmp_path, body, shelf=loop, broken="package shop\n\nfunc load( {\n\ntype c map[string\n")["TestIt"].oracles == ("EXISTENCE",)


def test_a_name_is_read_where_it_was_last_given_a_value(tmp_path):
    found = facts(tmp_path, "func TestA(t *testing.T) {\n\t_, ok := items[1]\n\tif !ok {\n\t\tt.Fatal(1)\n\t}\n}\n\n"
                            "func TestB(t *testing.T) {\n\tif ok, why := Same(1, 2); !ok {\n\t\tt.Fatal(why)\n\t}\n}\n\n"
                            "func TestC(t *testing.T) {\n\tif !ok {\n\t\tt.Fatal(1)\n\t}\n}\n")
    assert [found[f"Test{x}"].oracles for x in "ABC"] == [("EXISTENCE",), ("VALUE",), ("VALUE",)]


@pytest.mark.parametrize("statements, imports, oracle", [
    ("_, ok := cache.Get(1)\nassert.True(t, ok)", TESTIFY, "EXISTENCE"), ("_, ok := cache.Get(1)\nassert.False(t, ok)", TESTIFY, "VALUE"),
    ("assert.Truef(t, door.Closed(), \"open\")", TESTIFY, "VALUE"), ("assert.True(t, true)", TESTIFY, "TRUTHY"),
    ("assert.Eventually(t, func() bool { return door.Closed() }, time.Second, time.Millisecond)", TESTIFY, "VALUE"),
    ("c := qt.New(t)\n_, ok := cache.Get(1)\nc.Assert(ok, qt.IsTrue)", 'qt "github.com/frankban/quicktest"', "EXISTENCE"),
    ("c := qt.New(t)\nc.Assert(door.Closed(), qt.IsFalse)", 'qt "github.com/frankban/quicktest"', "VALUE"),
    ("Expect(door.Closed()).To(BeTrue())", '. "github.com/onsi/gomega"', "VALUE"),
    ("_, ok := cache.Get(1)\nExpect(ok).To(BeTrue())", '. "github.com/onsi/gomega"', "EXISTENCE"),
    ("_, ok := cache.Get(1)\nExpect(ok).To(BeFalse())", '. "github.com/onsi/gomega"', "VALUE"),
    ("Eventually(done).Should(BeClosed())", '. "github.com/onsi/gomega"', "VALUE"),
])
def test_the_libraries_read_a_boolean_the_same_way(tmp_path, statements, imports, oracle):
    assert one(tmp_path, statements, imports).oracles == (oracle,)


def test_a_check_of_the_error_does_not_hide_the_check_of_the_value(tmp_path):
    fact = one(tmp_path, "got, err := Load()\nif err != nil {\n\tt.Fatal(err)\n}\nif got.Name != \"pen\" {\n\tt.Error(got)\n}")
    assert (fact.oracles, fact.assertions, fact.smells) == (("VALUE",), 1, ())


def test_logging_is_not_a_check(tmp_path):
    fact = one(tmp_path, "t.Log(Add(1, 2))\nt.Logf(\"%d\", Add(1, 2))\nfmt.Println(\"t.Fatal(1)\") // t.Fatal(2)")
    assert (fact.oracles, fact.assertions) == ((), 0)


def test_the_test_parameter_can_have_any_name(tmp_path):
    fact = facts(tmp_path, "func TestIt(tt *testing.T) {\n\tif Add(1, 2) != 3 {\n\t\ttt.Fatal(1)\n\t}\n}\n")["TestIt"]
    assert fact.oracles == ("VALUE",)


def test_what_is_and_is_not_a_test(tmp_path):
    found = facts(tmp_path, "func TestA(t *testing.T) {}\nfunc Testing(t *testing.T) {}\nfunc TestMain(m *testing.M) {}\nfunc helper(t *testing.T) {}\n"
                            "func BenchmarkA(b *testing.B) {}\nfunc FuzzA(f *testing.F) {}\nfunc ExampleAdd() {\n\tfmt.Println(1)\n\t// Output: 1\n}\n"
                            "func ExampleSub() {\n\tfmt.Println(1)\n}\nfunc Test_b(t *testing.T) {}\nfunc Test2(t *testing.T) {}\n")
    assert sorted(found) == ["ExampleAdd", "FuzzA", "Test2", "TestA", "Test_b"]  # an example without output is only compiled


# --- libraries ------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("statement, oracle", [
    ("assert.Equal(t, 3, Add(1, 2))", "VALUE"), ("require.Equal(t, 3, Add(1, 2))", "VALUE"), ("assert.Len(t, items, 2)", "VALUE"),
    ("assert.JSONEq(t, want, got)", "VALUE"), ("assert.NoError(t, err)", "NO_ERROR"), ("require.Nil(t, err)", "NO_ERROR"),
    ("assert.Error(t, err)", "BROAD_ERROR"), ("assert.ErrorIs(t, err, ErrFull)", "SPECIFIC_ERROR"),
    ("assert.EqualError(t, err, \"full\")", "SPECIFIC_ERROR"), ("assert.ErrorContains(t, err, \"full\")", "SPECIFIC_ERROR"),
    ("assert.NotNil(t, item)", "EXISTENCE"), ("assert.Nil(t, item)", "VALUE"), ("assert.True(t, cart.Empty())", "VALUE"),
    ("assert.True(t, a > b)", "VALUE"), ("assert.Equal(t, http.StatusOK, w.Code)", "STATUS_ONLY"), ("assert.Equal(t, 200, w.Code)", "STATUS_ONLY"),
    ("assert.Panics(t, func() { Save() })", "BROAD_ERROR"), ("assert.PanicsWithValue(t, \"full\", func() { Save() })", "SPECIFIC_ERROR"),
    ("store.AssertExpectations(t)", "INTERACTION"), ("store.AssertCalled(t, \"Save\", 1)", "INTERACTION"),
])
def test_testify_checks_are_read_by_their_names(tmp_path, statement, oracle):
    assert one(tmp_path, statement, TESTIFY).oracles == (oracle,)


def test_testify_under_another_name_and_as_an_object(tmp_path):
    fact = one(tmp_path, "check := must.New(t)\ncheck.Equal(3, Add(1, 2))\nmust.EqualValues(t, 1, 1.0)", 'must "github.com/stretchr/testify/require"')
    assert (fact.oracles, fact.assertions) == (("VALUE",), 2)


def test_a_testify_suite_is_its_methods(tmp_path):
    found = facts(tmp_path, "type CartSuite struct {\n\tsuite.Suite\n}\n\nfunc (s *CartSuite) TestTotal() {\n\ts.Equal(3, Add(1, 2))\n\ts.Require().NoError(nil)\n}\n\n"
                            "func (s *CartSuite) SetupTest() {}\n\nfunc TestCart(t *testing.T) {\n\tsuite.Run(t, new(CartSuite))\n}\n", '"github.com/stretchr/testify/suite"')
    assert found["TestCart/TestTotal"].oracles == ("VALUE",)
    assert found["TestCart"].oracles == ("HELPER",)  # its checks are in the suite's methods


def test_gomock_expectations_are_checks(tmp_path):
    fact = one(tmp_path, "ctrl := gomock.NewController(t)\nstore := NewMockStore(ctrl)\nstore.EXPECT().Save(1).Return(nil)\nRun(store)", '"go.uber.org/mock/gomock"')
    assert fact.oracles == ("INTERACTION",) and fact.doubles == ("MockStore",)


@pytest.mark.parametrize("statement, imports, oracle", [
    ("Expect(Add(1, 2)).To(Equal(3))", '. "github.com/onsi/gomega"', "VALUE"),
    ("g := NewWithT(t)\ng.Expect(err).NotTo(HaveOccurred())", '. "github.com/onsi/gomega"', "NO_ERROR"),
    ("Expect(err).To(HaveOccurred())", '. "github.com/onsi/gomega"', "BROAD_ERROR"),
    ("Expect(err).To(MatchError(ErrFull))", '. "github.com/onsi/gomega"', "SPECIFIC_ERROR"),
    ("Expect(item).NotTo(BeNil())", '. "github.com/onsi/gomega"', "EXISTENCE"),
    ("assert.Assert(t, a == b)", '"gotest.tools/v3/assert"', "VALUE"), ("assert.NilError(t, err)", '"gotest.tools/v3/assert"', "NO_ERROR"),
    ("is := is.New(t)\nis.Equal(Add(1, 2), 3)", '"github.com/matryer/is"', "VALUE"),
    ("c := qt.New(t)\nc.Assert(Add(1, 2), qt.Equals, 3)", 'qt "github.com/frankban/quicktest"', "VALUE"),
])
def test_other_assertion_libraries(tmp_path, statement, imports, oracle):
    assert one(tmp_path, statement, imports).oracles == (oracle,)


# --- helpers --------------------------------------------------------------------------------------------------------

def test_a_helper_of_the_package_that_checks_is_a_check(tmp_path):
    helper = 'package shop\n\nimport "testing"\n\nfunc sameTotal(t *testing.T, got, want int) {\n\tt.Helper()\n\tif got != want {\n\t\tt.Errorf("%d", got)\n\t}\n}\n'
    assert one(tmp_path, "sameTotal(t, Add(1, 2), 3)", helpers_test=helper).oracles == ("HELPER",)


def test_a_helper_that_only_prepares_is_not_a_check(tmp_path):
    helper = 'package shop\n\nimport "testing"\n\nfunc open(t *testing.T) *Store {\n\tt.Helper()\n\ts, err := Open()\n\tif err != nil {\n\t\tt.Fatal(err)\n\t}\n\treturn s\n}\n'
    fact = one(tmp_path, "s := open(t)\ns.Close()", helpers_test=helper)
    assert fact.oracles == ()


def test_a_helper_of_another_package_is_followed(tmp_path):
    helper = 'package check\n\nimport "testing"\n\nfunc Same(t testing.TB, got, want int) {\n\tif got != want {\n\t\tt.Error(got)\n\t}\n}\n'
    assert one(tmp_path, "check.Same(t, Add(1, 2), 3)", '"example.com/shop/internal/check"', internal__check__check=helper).oracles == ("HELPER",)


# --- leads ----------------------------------------------------------------------------------------------------------

def test_a_loop_over_what_the_code_returned_may_check_nothing(tmp_path):
    loop = "for _, item := range List() {\n\tif item.Price <= 0 {\n\t\tt.Error(item)\n\t}\n}"
    assert one(tmp_path, loop).smells == ("FILTERED_LOOP_ASSERTION",)
    assert one(tmp_path, "if len(List()) != 2 {\n\tt.Fatal(1)\n}\n" + loop).smells == ()


@pytest.mark.parametrize("statements", [
    "for _, n := range []int{1, 2} {\n\tif Add(n, 0) != n {\n\t\tt.Error(n)\n\t}\n}",
    "tests := []struct{ a, want int }{{1, 1}, {2, 2}}\nfor _, tt := range tests {\n\tt.Run(\"x\", func(t *testing.T) {\n\t\tif Add(tt.a, 0) != tt.want {\n\t\t\tt.Error(1)\n\t\t}\n\t})\n}",
    "for i := 0; i < 3; i++ {\n\tif Add(i, 0) != i {\n\t\tt.Error(i)\n\t}\n}",
    "if tt.wantErr {\n\tif err == nil {\n\t\tt.Fatal(1)\n\t}\n\treturn\n}\nif got != want {\n\tt.Fatal(2)\n}",
    "if testing.Short() {\n\tt.Skip()\n}\nif got != want {\n\tt.Fatal(2)\n}",
])
def test_loops_and_branches_that_always_check_are_not_leads(tmp_path, statements):
    assert one(tmp_path, statements).smells == ()


def test_checks_behind_a_condition_are_a_lead(tmp_path):
    assert one(tmp_path, "got := Load()\nif got != nil {\n\tif got.Name != \"pen\" {\n\t\tt.Error(got)\n\t}\n}").smells == ("CONDITIONAL_ASSERTION",)
    assert one(tmp_path, "got, err := Load()\nif err != nil {\n\treturn\n}\nif got.Name != \"pen\" {\n\tt.Error(got)\n}").smells == ("CONDITIONAL_ASSERTION",)


def test_a_value_compared_with_itself(tmp_path):
    assert one(tmp_path, "if got != got {\n\tt.Error(got)\n}").smells == ("TAUTOLOGY",)
    assert one(tmp_path, "assert.Equal(t, got, got)", TESTIFY).smells == ("TAUTOLOGY",)


def test_sleeping_is_a_lead_except_when_time_is_the_subject(tmp_path):
    check = "if got != 1 {\n\tt.Error(got)\n}"
    assert one(tmp_path, "time.Sleep(time.Second)\n" + check).smells == ("SLEEP",)


def test_boundaries_and_doubles(tmp_path):
    fact = one(tmp_path, "server := httptest.NewServer(handler)\nresponse, _ := http.Get(server.URL)\nif response.StatusCode != 200 {\n\tt.Fatal(1)\n}")
    assert "HTTP" in fact.boundaries
    fact = one(tmp_path, "ledger := &fakeLedger{}\nif len(ledger.sales) != 1 {\n\tt.Fatal(1)\n}")
    assert (fact.doubles, fact.oracles) == (("fakeLedger",), ("VALUE",))


def test_the_table_is_read_as_cases(tmp_path):
    fact = one(tmp_path, "for name, tt := range map[string]struct{ a, want int }{\n\t\"one\": {1, 1},\n\t\"two\": {2, 2},\n} {\n\tt.Run(name, func(t *testing.T) {\n"
                         "\t\tif Add(tt.a, 0) != tt.want {\n\t\t\tt.Error(1)\n\t\t}\n\t})\n}")
    assert len(fact.parameters) == 2


def test_a_build_tag_says_the_level(tmp_path):
    (tmp_path / "db_test.go").write_text('//go:build integration\n\npackage shop\n\nimport "testing"\n\nfunc TestDB(t *testing.T) {}\n', encoding="utf-8")
    assert go_facts(tmp_path)[0].declared_level == "INTEGRATION"


def test_a_file_that_is_not_closed_does_not_stop_the_others(tmp_path):
    (tmp_path / "bad_test.go").write_text("package shop\n\nfunc TestBad(t *testing.T) {\n\tif x {\n", encoding="utf-8")
    assert one(tmp_path, "if got != 1 {\n\tt.Error(got)\n}").oracles == ("VALUE",)


def test_vendor_and_testdata_are_not_read(tmp_path):
    for folder in ("vendor/x", "testdata/x", "_old"):
        path = tmp_path / folder / "x_test.go"
        path.parent.mkdir(parents=True)
        path.write_text('package x\n\nimport "testing"\n\nfunc TestX(t *testing.T) {}\n', encoding="utf-8")
    assert go_facts(tmp_path) == []


# --- what the calibration on public projects taught ------------------------------------------------------------------

def test_a_library_imported_with_a_dot_is_read(tmp_path):
    fact = one(tmp_path, "err := Pay(3)\nEqual(t, err, nil)\nbad := Pay(-1)\nerr = bad\nNotEqual(t, err, nil)\nEqual(t, Add(1, 2), 3)", imports='. "github.com/go-playground/assert/v2"')
    assert set(fact.oracles) == {"VALUE", "BROAD_ERROR"} and fact.assertions == 2


def test_equal_to_nil_says_whether_there_was_an_error(tmp_path):
    assert one(tmp_path, "err := Pay(3)\nassert.Equal(t, nil, err)", imports='"github.com/stretchr/testify/assert"').oracles == ("NO_ERROR",)


def test_a_method_of_a_helper_of_another_project_package_checks(tmp_path):
    (tmp_path / "go.mod").write_text("module example.com/app\n\ngo 1.24\n")
    (tmp_path / "apptest").mkdir()
    (tmp_path / "apptest/tester.go").write_text('package apptest\n\nimport "testing"\n\ntype Tester struct{ t *testing.T }\n\nfunc New(t *testing.T) *Tester { return &Tester{t} }\n\n'
                                                'func (x *Tester) AssertBody(want string) {\n\tif Get() != want {\n\t\tx.t.Fatal("body")\n\t}\n}\n')
    (tmp_path / "app_test.go").write_text('package app\n\nimport (\n\t"testing"\n\n\t"example.com/app/apptest"\n)\n\nfunc TestIt(t *testing.T) {\n\ttester := apptest.New(t)\n\ttester.AssertBody("ok")\n}\n')
    assert go_facts(tmp_path)[0].oracles == ("HELPER",)


def test_a_check_chosen_by_the_row_of_a_table_is_not_skipped(tmp_path):
    fact = one(tmp_path, "for _, tt := range []struct{ a, want int; bad bool }{\n\t{1, 1, false},\n\t{-1, 0, true},\n} {\n\terr := Pay(tt.a)\n\tif tt.bad {\n"
                         "\t\tif !errors.Is(err, ErrAmount) {\n\t\t\tt.Error(err)\n\t\t}\n\t}\n}")
    assert fact.smells == ()


def test_a_check_behind_a_check_is_not_skipped(tmp_path):
    fact = one(tmp_path, "got, err := Load()\nif assert.NoError(t, err) {\n\tassert.Equal(t, 3, got)\n}", imports='"github.com/stretchr/testify/assert"')
    assert fact.oracles == ("VALUE",) and fact.smells == ()


def test_an_example_that_returns_early_prints_the_wrong_output(tmp_path):
    (tmp_path / "shop_test.go").write_text('package shop\n\nfunc ExampleAdd() {\n\tif err := Open(); err != nil {\n\t\treturn\n\t}\n\tfmt.Println(Add(1, 2))\n\t// Output: 3\n}\n')
    assert go_facts(tmp_path)[0].smells == ()


def test_two_messages_for_one_comparison_are_one_check(tmp_path):
    fact = one(tmp_path, "for _, v := range cases {\n\tif got := Match(v.in); got != v.want {\n\t\tif v.want {\n\t\t\tt.Error(1)\n\t\t} else {\n\t\t\tt.Error(2)\n\t\t}\n\t}\n}")
    assert fact.oracles == ("VALUE",) and fact.smells == () and fact.assertions == 1


def test_a_failure_after_the_call_that_must_panic(tmp_path):
    assert one(tmp_path, "defer func() { _ = recover() }()\nPay(-1)\nt.Error(\"did not panic\")").oracles == ("BROAD_ERROR",)


def test_cases_made_by_a_function_of_the_tests_are_not_a_result(tmp_path):
    fact = one(tmp_path, "for _, c := range longCases() {\n\tif Add(c, 0) != c {\n\t\tt.Error(c)\n\t}\n}", more_test="package shop\n\nfunc longCases() []int {\n\treturn []int{1}\n}\n")
    assert fact.smells == ()


def test_a_comparison_of_gotest_tools_is_read_through_the_assertion_that_uses_it(tmp_path):
    imports = '"gotest.tools/v3/assert";is "gotest.tools/v3/assert/cmp"'
    assert one(tmp_path, "assert.Check(t, is.Equal(got, nil))", imports).oracles == ("VALUE",)
    assert one(tmp_path, "assert.Check(t, is.Equal(got, 3))\n\tassert.Assert(t, is.Len(items, 2))", imports).assertions == 2
    assert one(tmp_path, "ok := is.Equal(got, nil)\n\t_ = ok", imports).assertions == 0  # compared, and nothing asserted


def test_an_assertion_without_all_its_arguments_does_not_end_the_audit(tmp_path):
    one(tmp_path, "assert.NotEqual(t, nil)\n\tassert.Equal(t)\n\tassert.Equal(t, nil)", '"github.com/stretchr/testify/assert"')
