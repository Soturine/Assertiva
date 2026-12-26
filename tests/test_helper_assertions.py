"""Checks made inside a helper function. Python already followed them; the JavaScript and Kotlin/Java readers did not, so
such a test had no oracle and its action was reported as unchecked. Synthetic sources."""

from __future__ import annotations

import pytest
from conftest import write

from assertiva.adapters.test_facts import _javascript_facts, _jvm_facts


def _js(tmp_path, body: str, name: str = "test/cart.test.js", **files):
    write(tmp_path / name, body)
    for path, text in files.items():
        write(tmp_path / path.replace("__", "/").replace("_dot_", "."), text)
    return {f.test_id.split(" › ")[1]: f for f in _javascript_facts(tmp_path) if f.path == name}


@pytest.mark.parametrize("helper", [
    "function check(a, b) { assert.equal(a, b) }",
    "const check = (a, b) => { expect(a).toBe(b) }",
    "const check = (a, b) => assert.equal(a, b)",
    "const check = a => expect(a).toBeDefined()",
    "const check = function (a, b) { expect(a).toBe(b) }",
    "function check(a: number, b: number): void { expect(a).toBe(b) }",
    "function inner(a) { expect(a).toBe(1) }\nfunction check(a) { inner(a) }",
], ids=["function", "arrow block", "arrow expression", "one parameter", "function expression", "typed", "through another"])
def test_a_helper_of_the_same_file_that_asserts_is_an_oracle(tmp_path, helper):
    fact = _js(tmp_path, f"import assert from 'node:assert'\n{helper}\ntest('uses', () => {{ button.click(); check(n(), 1) }})\n")["uses"]
    assert (fact.oracles, fact.assertions) == (("HELPER",), 1)
    assert "ACTION_WITHOUT_CHECK" not in fact.smells


def test_a_helper_that_checks_nothing_is_not_an_oracle(tmp_path):
    facts = _js(tmp_path, """
function press(b) { b.click() }
function check(a) { expect(a).toBe(1) }
function later(a) { return () => a }
test('no check', () => { press(button); button.click() })
test('a method', () => { button.click(); page.check('#terms') })
test('its own', () => { function press2(a) { expect(a).toBe(1) } button.click(); press2(n()) })
""")
    assert facts["no check"].oracles == () and "ACTION_WITHOUT_CHECK" in facts["no check"].smells
    assert facts["a method"].oracles == ()
    assert (facts["its own"].oracles, facts["its own"].assertions) == (("VALUE",), 1)  # read in place, not counted twice


def test_an_async_helper_counts_only_when_it_is_awaited(tmp_path):
    facts = _js(tmp_path, """
async function check(a) { expect(await a).toBe(1) }
test('awaited', async () => { button.click(); await check(n()) })
test('returned', () => { button.click(); return check(n()) })
test('together', async () => { button.click(); await Promise.all([check(n()), check(m())]) })
test('forgotten', async () => { button.click(); check(n()) })
test('forgotten in a branch', async () => { button.click(); if (ready) check(n()) })
""")
    assert {name: f.assertions for name, f in facts.items()} == {"awaited": 1, "returned": 1, "together": 2, "forgotten": 0,
                                                             "forgotten in a branch": 0}
    assert "ACTION_WITHOUT_CHECK" in facts["forgotten"].smells


def test_a_helper_call_behind_a_condition_is_a_conditional_check(tmp_path):
    facts = _js(tmp_path, """
function check(a) { expect(a).toBe(1) }
test('conditional', () => { if (ready) { check(n()) } })
test('both', () => { check(n()); if (ready) { expect(m()).toBe(2) } })
""")
    assert "CONDITIONAL_ASSERTION" in facts["conditional"].smells
    assert "CONDITIONAL_ASSERTION" not in facts["both"].smells


@pytest.mark.parametrize("header, call", [
    ("import { check } from './helpers.js'", "check(n())"),
    ("import { check as same } from './helpers'", "same(n())"),
    ("import * as h from './helpers.js'", "h.check(n())"),
    ("import verify from './helpers.js'", "verify(n())"),
    ("const { check } = require('./helpers')", "check(n())"),
])
def test_a_helper_imported_from_test_support_is_followed(tmp_path, header, call):
    fact = _js(tmp_path, f"{header}\ntest('uses', () => {{ button.click(); {call} }})\n",
               test__helpers_dot_js="export function check(a) { expect(a).toBe(1) }\nexport default check\n")["uses"]
    assert (fact.oracles, fact.assertions) == (("HELPER",), 1)


def test_a_product_function_that_asserts_is_not_an_oracle(tmp_path):
    fact = _js(tmp_path, "import { pay } from '../src/pay.js'\ntest('uses', () => { button.click(); pay(1) })\n",
               src__pay_dot_js="import assert from 'node:assert'\nexport function pay(a) { assert.ok(a > 0) }\n")["uses"]
    assert fact.oracles == () and "ACTION_WITHOUT_CHECK" in fact.smells


def test_an_imported_function_that_checks_nothing_is_not_an_oracle(tmp_path):
    fact = _js(tmp_path, "import { press } from './helpers.js'\ntest('uses', () => { button.click(); press(n()) })\n",
               test__helpers_dot_js="export function press(a) { a.click() }\nexport function check(a) { expect(a).toBe(1) }\n")["uses"]
    assert fact.oracles == ()


def test_a_name_taken_from_node_assert_counts_only_in_its_own_scope(tmp_path):
    facts = _js(tmp_path, """
import assert from 'node:assert'
import { ok } from 'node:assert'
test('takes it', () => { const { equal } = assert; button.click(); equal(a, 1) })
test('another equal', () => { button.click(); equal(a, 1) })
test('replaces it', () => { const { ok } = geometry; button.click(); ok(a) })
test('uses the import', () => { button.click(); ok(a) })
describe('group', () => {
  const { match } = assert
  test('inside the group', () => { button.click(); match(a, /x/) })
})
test('outside the group', () => { button.click(); match(a, /x/) })
""")
    assert {name: f.assertions for name, f in facts.items()} == {
        "takes it": 1, "another equal": 0, "replaces it": 0, "uses the import": 1, "inside the group": 1, "outside the group": 0}


JVM = {
    "kt": """class CartTest {
  private fun same(a: Int) { assertEquals(1, a) }
  private fun brief(a: Int) = assertEquals(1, a)
  private fun through(a: Int) { same(a) }
  private fun press() { button.performClick() }
  @Test fun block() { button.performClick(); same(n()) }
  @Test fun expression() { button.performClick(); brief(n()) }
  @Test fun transitive() { button.performClick(); through(n()) }
  @Test fun nothing() { press(); button.performClick() }
  @Test fun other() { button.performClick(); model.same(n()) }
}""",
    "java": """class CartTest {
  private void same(int a) { assertEquals(1, a); }
  private static void brief(int a) throws Exception { assertThat(a).isEqualTo(1); }
  private void through(int a) { this.same(a); }
  private void press() { button.performClick(); }
  @Test void block() { button.performClick(); same(n()); }
  @Test void expression() { button.performClick(); brief(n()); }
  @Test void transitive() { button.performClick(); through(n()); }
  @Test void nothing() { press(); button.performClick(); }
  @Test void other() { button.performClick(); model.same(n()); }
}""",
}


@pytest.mark.parametrize("suffix", JVM)
def test_a_jvm_helper_of_the_same_file_that_asserts_is_an_oracle(tmp_path, suffix):
    write(tmp_path / f"src/test/x/CartTest.{suffix}", JVM[suffix])
    facts = {f.test_id.split("::")[1]: f for f in _jvm_facts(tmp_path)}
    for name in ("block", "expression", "transitive"):
        assert (facts[name].oracles, facts[name].assertions) == (("HELPER",), 1), name
        assert "ACTION_WITHOUT_CHECK" not in facts[name].smells
    for name in ("nothing", "other"):
        assert facts[name].oracles == () and "ACTION_WITHOUT_CHECK" in facts[name].smells, name


def test_a_jvm_helper_named_like_an_assertion_is_counted_once(tmp_path):
    write(tmp_path / "src/test/x/CartTest.kt", """class CartTest {
  private fun assertCart(a: Int) { assertEquals(1, a) }
  private fun assertEquals(a: Cart, b: Cart) { assertTrue(a.id == b.id) }
  @Test fun own() { button.performClick(); assertCart(n()) }
  @Test fun known() { assertEquals(a, b) }
}""")
    facts = {f.test_id.split("::")[1]: f for f in _jvm_facts(tmp_path)}
    assert (facts["own"].oracles, facts["own"].assertions, facts["own"].smells) == (("HELPER",), 1, ())
    assert (facts["known"].oracles, facts["known"].assertions) == (("VALUE",), 1)
