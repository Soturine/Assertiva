"""Lua tests (Busted, plenary, LuaUnit) read into the same facts as every other language. Synthetic sources."""

import time

import pytest

from assertiva.adapters.test_facts import collect

HEAD = 'local cart = require("src.cart")\n'


def read(tmp_path, files):
    for rel, text in files.items():
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    facts, limits = collect(tmp_path)
    return {f.test_id: f for f in facts if f.language == "lua"}, limits


def one(tmp_path, body, **more):
    facts, _ = read(tmp_path, {"spec/cart_spec.lua": HEAD + more.get("before", "") + 'describe("cart", function()\n  it("works", function()\n'
                               + body + "\n  end)\nend)\n", **more.get("files", {})})
    return facts["spec/cart_spec.lua::cart works"]


def test_names_follow_the_blocks_and_a_pending_test_is_not_one(tmp_path):
    facts, limits = read(tmp_path, {"spec/cart_spec.lua": HEAD + '''
-- it("commented out", function() end)
describe("cart", function()
  local text = [[ it("in a string", function() end) ]]
  describe('total', function()
    it("adds up", function()
      for _, i in ipairs({1}) do
        if i then i = 2 end
      end
      repeat local x = 1 until x == 1
      assert.are.equal(25, cart.total())
    end)
  end)
  spec [[is called spec too]]
  test("has another name", function() assert.same({}, cart.items) end)
  pending("applies a coupon", function() assert.is_true(false) end)
  pending("later")
end)
'''})
    assert list(facts) == ["spec/cart_spec.lua::cart total adds up", "spec/cart_spec.lua::cart has another name"]
    assert facts["spec/cart_spec.lua::cart total adds up"].assertions == 1 and limits["lua"]


@pytest.mark.parametrize("body, oracles", [
    ("assert.are.equal(25, cart.total())", ("VALUE",)), ("assert.same({}, cart.items)", ("VALUE",)), ("assert.is_nil(cart.owner)", ("VALUE",)),
    ("assert.is_true(cart.empty())", ("VALUE",)), ("assert.is.Not.True(cart.empty())", ("VALUE",)), ("assert.matches('^a', cart.name)", ("VALUE",)),
    ("assert.near(1.5, cart.tax(), 0.01)", ("VALUE",)), ("assert.equal 'a'", ("VALUE",)), ("assert.same { 1 }", ("VALUE",)),
    ("assert.truthy(cart.total())", ("TRUTHY",)), ("assert.is_falsy(cart.total())", ("TRUTHY",)), ("assert.is_not_nil(cart.owner)", ("EXISTENCE",)),
    ("assert.not_nil(cart.owner)", ("EXISTENCE",)), ("assert.is_table(cart.items)", ("EXISTENCE",)), ("assert.is.string(cart.name)", ("EXISTENCE",)),
    ("assert.has_error(function() cart.add() end)", ("BROAD_ERROR",)), ("assert.has.errors(f)", ("BROAD_ERROR",)),
    ("assert.has_error(function() cart.add(1, 2) end, 'no item')", ("SPECIFIC_ERROR",)), ("assert.error_matches(f, 'no item')", ("SPECIFIC_ERROR",)),
    ("assert.has_no.errors(function() cart.add(1) end)", ("VALUE",)), ("assert.has_no_error(f)", ("VALUE",)),
    ("assert.spy(s).was.called_with(1)", ("INTERACTION",)), ("assert.stub(s).was_not.called()", ("INTERACTION",)),
    ("assert(cart.total() == 25)", ("VALUE",)), ("assert(cart.total())", ("TRUTHY",)), ("assert(cart.ready, 'x == y')", ("TRUTHY",)),
    ("assert.equal(200, res.status)", ("STATUS_ONLY",)), ("local body = assert.res_status(201, res)", ("STATUS_ONLY",)),
    ("assert.valid_order(cart.order())", ("HELPER",)),
    ("local f = assert(io.open('a'))\nassert.equal('x', f:read('a'))", ("VALUE",)),
    ("local f = assert(cart.load('a'))", ("TRUTHY",)),
    ('assert.is["true"](cart.empty())', ("VALUE",)), ("same(1, cart.total())", ("VALUE",)), ("helpers.wait_until(function() return cart.ready end)", ("EXISTENCE",)),
    ("helpers.wait_until(function() return cart.ready end)\nassert.equal(1, cart.total())", ("VALUE",)),
    ("for _, c in ipairs(cart.codes) do\n  if not c.name then assert.fail('no name') end\nend", ("GUARD",)),
    ("if not cart.ready then error('not ready') end", ("GUARD",)), ("local ok = cart.ready or fail(1)", ()),
    ("local s = 'assert.equal(1, 2)' -- assert.equal(1, 2)", ()), ("cart.total()", ()),
])
def test_each_check_is_as_strong_as_the_same_one_in_another_language(tmp_path, body, oracles):
    assert one(tmp_path, body, before="local same = assert.are.same\n").oracles == oracles


@pytest.mark.parametrize("body, smell", [
    ("local t = cart.total()\nassert.equal(t, t)", "TAUTOLOGY"), ("assert.is_true(true)", "TAUTOLOGY"), ("assert(true)", "TAUTOLOGY"), ("assert.equal(1, 1)", "TAUTOLOGY"),
    ("if cart.ready then\n  assert.equal(1, cart.total())\nend", "CONDITIONAL_ASSERTION"),
    ("for _, item in ipairs(cart.items) do\n  if item.paid then assert.equal(1, item.count) end\nend", "FILTERED_LOOP_ASSERTION"),
    ("pcall(function()\n  assert.equal(1, cart.total())\nend)", "SWALLOWED_EXCEPTION"),
    ("os.execute('sleep 1')\nassert.equal(1, cart.total())", "SLEEP"), ("ngx.sleep(1)\nassert.equal(1, cart.total())", "SLEEP"),
])
def test_a_check_that_cannot_fail_or_may_not_run_is_shown(tmp_path, body, smell):
    assert smell in one(tmp_path, body).smells


@pytest.mark.parametrize("body", [
    "if cart.ready then\n  assert.equal(1, cart.total())\nelse\n  assert.equal(0, cart.total())\nend",
    "assert.equal(1, cart.total())\nif cart.ready then assert.equal(1, cart.count()) end",
    "local ok, err = pcall(function() cart.add() end)\nassert.is_false(ok)", "assert.spy(s).was.called()", "assert.equal(cart.total(1), cart.total(2))",
    "assert.equal(t, u)", "if not cart.ready then assert.fail('x') end", "assert.equal('a', 'b')", "assert.is_not.equal(t, t)",
    "helpers.wait_until(function()\n  if cart.ready then\n    assert.equal(1, cart.total())\n    return true\n  end\nend)",
])
def test_a_check_that_always_runs_has_no_smell(tmp_path, body):
    assert not one(tmp_path, body).smells


def test_helpers_are_followed_in_the_file_and_in_the_support_module_it_requires(tmp_path):
    files = {"spec/helpers.lua": "local M = {}\nfunction M.has_total(c, n)\n  assert.equal(n, c.total())\nend\nfunction M.new()\n  return assert(load())\nend\nreturn M\n",
             "spec/support/init.lua": "return { paid = function(c) assert.is_true(c.paid) end }\n"}
    before = ('local helpers = require "spec.helpers"\nlocal support = require("spec.support")\nlocal function check(c) helpers.has_total(c, 1) end\n'
              "local make = function() return {} end\n")
    for body, oracles in (("helpers.has_total(cart, 2)", ("HELPER",)), ("check(cart)", ("HELPER",)), ("support.paid(cart)", ("HELPER",)),
                          ("make()", ()), ("helpers.new()", ()), ("other.has_total(cart, 2)", ())):
        assert one(tmp_path, body, before=before, files=files).oracles == oracles, body


def test_a_function_that_makes_tests_gives_one_test_per_call(tmp_path):
    facts, _ = read(tmp_path, {"spec/api_spec.lua": '''
local function it_types(title, fn)
  local json = fn("json")
  it(title .. " with json", json)
end
local function it_ready(title, fn)
  it(title, function() start() fn() end)
end
describe("api", function()
  it_types("creates", function(kind) return function() assert.equal(kind, create(kind)) end end)
  it_ready("starts", function() assert.is_true(ready()) end)
  it("runs others", function()
    it("inside", function() end)
    assert.equal(1, count())
  end)
end)
'''})
    assert {k.split("::")[1]: f.oracles for k, f in facts.items()} == {
        "api creates": ("VALUE",), "api starts": ("VALUE",), "api runs others": ("VALUE",)}


def test_doubles_and_boundaries(tmp_path):
    fact = one(tmp_path, "stub(cart, 'save')\nlocal s = spy.on(cart, 'log')\npackage.loaded['socket.http'] = fake\nassert.equal(1, cart.total())")
    assert fact.doubles == ("cart.save", "cart.log", "socket.http") and fact.simulated == ("HTTP",)
    fact = one(tmp_path, "local r = httpc:request_uri(url)\nassert.equal(200, r.status)")
    assert fact.boundaries == ("HTTP",) and fact.surfaces == ("RESPONSE_STATUS",)


def test_luaunit_tests_are_read_as_well(tmp_path):
    facts, _ = read(tmp_path, {"tests/test_cart.lua": '''local lu = require("luaunit")
TestCart = {}
function TestCart:setUp() self.cart = new() end
function TestCart:testTotal() lu.assertEquals(self.cart.total(), 25) end
function TestCart.test_rejects() lu.assertErrorMsgContains("no item", add) end
TestCart.testAny = function() luaunit.assertError(add) end
function TestCart:helper() lu.assertTrue(true) end
function testLoose() assertNotNil(new()) end
function test_type() lu.assertIsTable(new()) end
os.exit(lu.LuaUnit.run())
''', "src/latest.lua": "function testing() end\n"})
    assert {k.split("::")[1]: f.oracles for k, f in facts.items()} == {
        "TestCart.testTotal": ("VALUE",), "TestCart.test_rejects": ("SPECIFIC_ERROR",), "TestCart.testAny": ("BROAD_ERROR",),
        "testLoose": ("EXISTENCE",), "test_type": ("EXISTENCE",)}


def test_a_product_file_or_a_broken_one_is_not_read_as_a_test(tmp_path):
    facts, limits = read(tmp_path, {"src/it.lua": 'it("x", function() assert.equal(1, f()) end)\n', "spec/data.lua": "return {}\n",
                                    "spec/broken_spec.lua": 'describe("a", function()\n  it("never ends", function()\n    assert.equal(1, f())\n'})
    assert facts == {} and "lua" not in limits


def test_long_and_hostile_sources_end(tmp_path):
    started = time.perf_counter()
    read(tmp_path, {f"spec/h{i}_spec.lua": 'it("a", function()\n' + text for i, text in enumerate((
        "assert." * 40_000, "if x then " * 40_000, "[[" * 100_000, "function() " * 40_000, "assert.is" + "_is" * 60_000, '"' * 100_001, "a(" * 80_000,
        "local function f() f() end\n" * 5_000 + "end)"))})
    assert time.perf_counter() - started < 20
