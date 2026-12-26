"""Assertions written with Node's own `assert` module (`node --test` needs no other library). The JavaScript reader only
knew `expect(...)`, so such a test had no oracle at all and its actions were reported as unchecked."""

from __future__ import annotations

import pytest
from conftest import write

from assertiva.adapters.test_facts import _javascript_facts


def _facts(tmp_path, body: str, header: str = "import assert from 'node:assert/strict';"):
    write(tmp_path / "src" / "cart.test.mjs", header + "\nimport { test } from 'node:test';\n" + body)
    return {f.test_id.split(" › ")[1]: f for f in _javascript_facts(tmp_path)}


def test_each_kind_of_node_assertion_is_an_oracle(tmp_path):
    facts = _facts(tmp_path, """
test('value', () => { assert.equal(total([1, 2]), 3); });
test('deep', () => { assert.deepStrictEqual(parse('a,b'), ['a', 'b']); });
test('pattern', () => { assert.match(label(3), /3 items (left|right)/); });
test('comparison', () => { assert.ok(total([1]) === 1); });
test('sign', () => { assert(delta(2) < 0, 'must fall'); });
test('some rows', () => { assert.ok(rows.length > 0); });
test('truthy', () => { assert.ok(find('a')); });
test('status', () => { assert.strictEqual(res.status, 200); });
test('state', () => { assert.strictEqual(job.status, 'done'); });
test('specific error', () => { assert.throws(() => parse(')'), /unbalanced/); });
test('any error', async () => { await assert.rejects(load('x')); });
test('strict namespace', () => { assert.strict.equal(total([]), 0); });
test('context', (t) => { t.assert.equal(total([]), 0); });
""")
    assert {name: f.oracles for name, f in facts.items()} == {
        "value": ("VALUE",), "deep": ("VALUE",), "pattern": ("VALUE",), "comparison": ("VALUE",), "sign": ("VALUE",),
        "some rows": ("EXISTENCE",), "truthy": ("TRUTHY",), "status": ("STATUS_ONLY",), "state": ("VALUE",),
        "specific error": ("SPECIFIC_ERROR",), "any error": ("BROAD_ERROR",), "strict namespace": ("VALUE",), "context": ("VALUE",)}
    assert all(f.assertions == 1 for f in facts.values())
    assert facts["status"].surfaces == ("RESPONSE_STATUS",)


def test_an_action_followed_by_a_node_assertion_is_checked(tmp_path):
    facts = _facts(tmp_path, """
test('checked', () => { button.click(); assert.equal(count(), 1); });
test('unchecked', () => { button.click(); });
""")
    assert "ACTION_WITHOUT_CHECK" not in facts["checked"].smells
    assert "ACTION_WITHOUT_CHECK" in facts["unchecked"].smells


def test_a_node_assertion_that_cannot_fail_is_still_reported(tmp_path):
    facts = _facts(tmp_path, """
test('constant', () => { assert.ok(true); });
test('itself', () => { assert.equal(price, price); });
test('real', () => { assert.equal(price, 3); });
test('only a name', () => { reassert(price); my.assert.equal(price, 3); });
""")
    assert "TAUTOLOGY" in facts["constant"].smells
    assert "TAUTOLOGY" in facts["itself"].smells
    assert "TAUTOLOGY" not in facts["real"].smells
    assert facts["only a name"].oracles == ()


NAMED = {
    "named": "import { equal, ok, throws } from 'node:assert/strict';",
    "beside the default": "import assert, { equal, ok, throws } from 'node:assert';",
    "several lines, with a type": "import {\n  equal,\n  ok, // truthy\n  throws,\n  type AssertPredicate,\n} from \"assert\";",
    "require": "const { equal, ok, throws } = require('node:assert').strict;",
    "dynamic import": "const { equal, ok, throws } = await import('node:assert/strict');",
}


@pytest.mark.parametrize("header", NAMED.values(), ids=NAMED)
def test_assertions_imported_by_name_are_oracles(tmp_path, header):
    facts = _facts(tmp_path, """
test('value', () => { button.click(); equal(total([1, 2]), 3); });
test('truthy', () => { ok(find('a')); });
test('any error', () => { throws(() => parse(')')); });
test('itself', () => { equal(price, price); });
""", header)
    assert {name: f.oracles for name, f in facts.items()} == {
        "value": ("VALUE",), "truthy": ("TRUTHY",), "any error": ("BROAD_ERROR",), "itself": ("VALUE",)}
    assert all(f.assertions == 1 for f in facts.values())
    assert "ACTION_WITHOUT_CHECK" not in facts["value"].smells and "TAUTOLOGY" in facts["itself"].smells


@pytest.mark.parametrize("header, call", [
    ("import { deepEqual as same } from 'node:assert/strict';", "same(total([]), 0)"),
    ("const { deepEqual: same } = require('assert');", "same(total([]), 0)"),
    ("import check from 'node:assert';", "check.equal(total([]), 0)"),
    ("import t from 'node:assert';", "t.equal(total([]), 0)"),
    ("import * as check from 'node:assert';", "check.strict.equal(total([]), 0)"),
    ("import { strict as check } from 'node:assert';", "check.strictEqual(total([]), 0)"),
    ("const check = require('node:assert/strict');", "check(total([]) === 0)"),
    ("const same = require('assert').deepStrictEqual;", "same(total([]), 0)"),
])
def test_assertions_under_another_name_are_oracles(tmp_path, header, call):
    fact = _facts(tmp_path, f"test('renamed', () => {{ {call}; }});\n", header)["renamed"]
    assert (fact.oracles, fact.assertions) == (("VALUE",), 1)


@pytest.mark.parametrize("header, call", [
    ("import assert from 'node:assert';\nconst { equal, ok } = assert;", "equal(total([]), 0)"),
    ("import assert from 'node:assert'\nconst { deepEqual: same } = assert.strict // strict", "same(total([]), 0)"),
    ("const assert = require('assert');\nconst {\n  equal,\n} = assert;", "equal(total([]), 0)"),
    ("import assert from 'node:assert';\nconst same = assert.deepStrictEqual;", "same(total([]), 0)"),
    ("import assert from 'node:assert';\nconst check = assert.strict;\nconst { equal } = check;", "equal(total([]), 0)"),
    ("import * as check from 'node:assert';\nconst { strict } = check;", "strict.equal(total([]), 0)"),
], ids=["methods", "renamed, no semicolon", "several lines", "one method", "in two steps", "the strict module"])
def test_assertions_taken_from_the_module_after_the_import_are_oracles(tmp_path, header, call):
    fact = _facts(tmp_path, f"test('taken', () => {{ button.click(); {call}; }});\n", header)["taken"]
    assert (fact.oracles, fact.assertions) == (("VALUE",), 1)
    assert "ACTION_WITHOUT_CHECK" not in fact.smells


def test_assertions_taken_from_the_test_context_are_oracles(tmp_path):
    fact = _facts(tmp_path, "test('context', (t) => { const { equal } = t.assert; equal(total([]), 0); });\n", "")["context"]
    assert (fact.oracles, fact.assertions) == (("VALUE",), 1)


@pytest.mark.parametrize("taken", [
    "const { equal } = geometry;",
    "const { equal } = geometry.assert;",
    "const { equal } = assert(geometry);",
    "const equal = assert.equal(1, 1);",
    "const equal = assert.AssertionError;",
    "const equal = assert || geometry.equal;",
    "// const { equal } = assert;",
    "const example = 'const { equal } = assert;';",
])
def test_a_name_not_taken_from_the_module_itself_is_not_an_assertion(tmp_path, taken):
    fact = _facts(tmp_path, "test('no check', () => { button.click(); equal(a, 3); });\n",
                  "import assert from 'node:assert';\n" + taken)["no check"]
    assert fact.oracles == () and "ACTION_WITHOUT_CHECK" in fact.smells


@pytest.mark.parametrize("header", [
    "import { equal } from './geometry.mjs';",
    "// import { equal } from 'node:assert';",
    "const example = \"import { equal } from 'node:assert'\";",
    "import { AssertionError as equal } from 'node:assert';",
    "import type { equal } from 'node:assert';",
], ids=["another module", "comment", "string", "not an assertion", "only a type"])
def test_a_name_that_does_not_come_from_node_assert_is_not_an_assertion(tmp_path, header):
    fact = _facts(tmp_path, "test('no check', () => { button.click(); equal(a, 3); });\n", header)["no check"]
    assert fact.oracles == () and "ACTION_WITHOUT_CHECK" in fact.smells


def test_a_method_or_a_longer_name_is_not_the_imported_assertion(tmp_path):
    fact = _facts(tmp_path, "test('no check', () => { my.equal(a, 3); isequal(a, 3); equal.call(a, 3); });\n",
                  "import { equal } from 'node:assert';")["no check"]
    assert fact.oracles == ()


def test_named_assertions_that_may_not_run_are_reported(tmp_path):
    facts = _facts(tmp_path, """
test('swallowed', () => { try { equal(total([1]), 1); } catch (e) {} });
test('conditional', () => { if (ready) { equal(total([1]), 1); } });
test('plain', () => { equal(total([1]), 1); });
""", "import { equal } from 'node:assert';")
    assert "SWALLOWED_EXCEPTION" in facts["swallowed"].smells
    assert "CONDITIONAL_ASSERTION" in facts["conditional"].smells
    assert facts["plain"].smells == ()
