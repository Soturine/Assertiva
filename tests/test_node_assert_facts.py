"""Assertions written with Node's own `assert` module (`node --test` needs no other library). The JavaScript reader only
knew `expect(...)`, so such a test had no oracle at all and its actions were reported as unchecked."""

from __future__ import annotations

from conftest import write

from assertiva.adapters.test_facts import _javascript_facts


def _facts(tmp_path, body: str):
    write(tmp_path / "src" / "cart.test.mjs",
          "import assert from 'node:assert/strict';\nimport { test } from 'node:test';\n" + body)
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
