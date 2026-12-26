"""Everyday shapes of a test that were read as having no check, or not read at all, found on public projects: Playwright's
`expect.poll`, an `expect` around a function body, a Kotlin test whose body starts after `= runTest {`, a Kotlin name in
backticks. Synthetic sources."""

from __future__ import annotations

import pytest
from conftest import write

from assertiva.adapters.test_facts import _javascript_facts, _jvm_facts


def _facts(reader, tmp_path):
    return {f.test_id.replace(" › ", "::").split("::")[-1]: f for f in reader(tmp_path)}


@pytest.mark.parametrize("statement, oracle", [
    ("await expect.poll( editor.getContent ).toBe( `<p>a; b</p>` )", "VALUE"),
    ("await expect.poll(async () => { const r = await get(); return r.name }, { timeout: 10 }).toBe('Grace')", "VALUE"),
    ("await expect\n  .poll(() => count())\n  .not.toEqual(3)", "VALUE"),
    ("await expect.soft(page.locator('#a')).toHaveText('a')", "VALUE"),
    ("await expect.poll(() => items.length).toBeGreaterThan(0)", "EXISTENCE"),
    ("expect(() => { open(); pay(-1); }).toThrow(RangeError)", "SPECIFIC_ERROR"),
    ("expect(() => { open(); pay(-1); }).toThrow()", "BROAD_ERROR"),
    ("await expect(async () => { const a = 1; await pay(a) }).rejects.toThrow('refused')", "SPECIFIC_ERROR"),
])
def test_js_expect_with_a_function_or_through_poll(tmp_path, statement, oracle):
    write(tmp_path / "a.test.ts", f"test('one', async () => {{\n  button.click();\n  {statement}\n}})\n")
    fact = _facts(_javascript_facts, tmp_path)["one"]
    assert (fact.oracles, fact.assertions) == ((oracle,), 1) and "ACTION_WITHOUT_CHECK" not in fact.smells


def test_js_expect_that_checks_nothing_is_still_no_check(tmp_path):
    write(tmp_path / "a.test.ts", "test('one', async () => {\n  button.click();\n  expect(() => { open(); pay(); });\n  expect.poll(() => { a(); return b })\n})\n")
    assert _facts(_javascript_facts, tmp_path)["one"].oracles == ()


def test_js_expect_inside_a_text_is_not_a_check(tmp_path):
    write(tmp_path / "a.test.ts", "test('one', async () => {\n  button.click();\n  log('expect.poll(() => a).toBe(1)') // expect(() => { a(); }).toThrow()\n})\n")
    assert _facts(_javascript_facts, tmp_path)["one"].oracles == ()


KOTLIN = """package x
class ATest {
  @Test fun oneLine() = assertEquals(1, n())
  @Test
  fun coroutine() = runTest {
    val a = load()
    assertEquals(3, a)
  }
  @Test
  fun nextLine() =
    runTest(dispatcher) {
      assertEquals(3, load())
    }
  @Test
  fun `given a cart when it is paid then it is empty`() {
    assertEquals(0, cart.size)
  }
  @Test
  fun `a second one with (parentheses)`() = runTest {
    assertNotNull(cart)
  }
  @Test
  fun `only acts`() = runTest {
    button.performClick()
  }
  private fun makeCart(): Cart { return Cart() }
  @ParameterizedTest
  @ValueSource(strings = ["a", "b"])
  fun `each row is read`(row: String) { assertEquals(row, echo(row)) }
}
"""


def test_kotlin_bodies_and_names(tmp_path):
    write(tmp_path / "app/src/test/x/ATest.kt", KOTLIN)
    facts = _facts(_jvm_facts, tmp_path)
    assert {name: f.oracles for name, f in facts.items()} == {
        "oneLine": ("VALUE",), "coroutine": ("VALUE",), "nextLine": ("VALUE",), "given a cart when it is paid then it is empty": ("VALUE",),
        "a second one with (parentheses)": ("EXISTENCE",), "only acts": (), "each row is read": ("VALUE",)}
    assert facts["only acts"].smells == ("ACTION_WITHOUT_CHECK",)


@pytest.mark.parametrize("statement, oracle", [
    ("assertThatExceptionOfType(IllegalStateException.class).isThrownBy(() -> pay()).withMessageContaining(\"a\")", "SPECIFIC_ERROR"),
    ("assertThatExceptionOfType(RuntimeException.class).isThrownBy(() -> pay())", "BROAD_ERROR"),
    ("assertThatExceptionOfType(RuntimeException.class).isThrownBy(() -> pay()).withMessage(\"a\")", "SPECIFIC_ERROR"),
    ("assertThatIllegalArgumentException().isThrownBy(() -> pay())", "SPECIFIC_ERROR"),
    ("assertThatThrownBy(() -> { open(); pay(); }).isInstanceOf(PaymentRefused.class)", "SPECIFIC_ERROR"),
    ("assertThatThrownBy(() -> pay()).hasMessage(\"a\")", "SPECIFIC_ERROR"),
    ("assertThatThrownBy(() -> pay())", "BROAD_ERROR"),
])
def test_assertj_errors(tmp_path, statement, oracle):
    write(tmp_path / "src/test/java/x/ATest.java", f"package x;\nclass ATest {{ @Test void one() {{ {statement}; }} }}")
    fact = _facts(_jvm_facts, tmp_path)["one"]
    assert (fact.oracles, fact.assertions) == ((oracle,), 1)
