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


@pytest.mark.parametrize("statement, oracle", [
    ("coVerify { storage.put(1) }", "INTERACTION"),
    ("coVerify(exactly = 0) {\n      storage.put(1)\n    }", "INTERACTION"),
    ("verifyOrder { a.open(); b.open() }", "INTERACTION"),
    ("coVerifySequence { a.open() }", "INTERACTION"),
    ("assertIs<Success>(load())", "VALUE"),
    ("assertInstanceOf(Success::class.java, load())", "VALUE"),
    ("flow.test { awaitItem(); expectNoEvents() }", "VALUE"),
    ("lint().files(code).run().expectClean()", "VALUE"),
    ("assertLoadedAs(Path.Main)", "HELPER"),  # an extension of the scope the test runs in
    ("assertCartIsEmpty(cart)", "HELPER"),  # not found in the project's test sources: known by its name, as in Python
])
def test_kotlin_checks_known_by_name(tmp_path, statement, oracle):
    write(tmp_path / "app/src/test/x/ATest.kt", f"""package x
class ATest {{
  @Test fun `it works`() = runTest {{
    button.performClick()
    {statement}
  }}
  private suspend fun TestScope.assertLoadedAs(path: Path) {{ assertEquals(path, view.path) }}
}}""")
    fact = _facts(_jvm_facts, tmp_path)["it works"]
    assert (fact.oracles, fact.assertions) == ((oracle,), 1) and fact.smells == ()


def test_a_kotlin_function_named_like_a_check_that_checks_nothing(tmp_path):
    write(tmp_path / "app/src/test/x/ATest.kt", """package x
class ATest {
  @Test fun one() = runTest { button.performClick()
    assertLoaded(cart) }
  @Test fun two() { assertAll() }
  private fun assertLoaded(cart: Cart) { log(cart) }
}""")
    assert {n: f.oracles for n, f in _facts(_jvm_facts, tmp_path).items()} == {"one": (), "two": ()}


def test_js_checks_known_by_name(tmp_path):
    write(tmp_path / "a.spec.ts", """import { test, expect } from '@playwright/test'
class Blocks { async expectFocus(label) { await expect(this.page.locator(label)).toBeFocused() } }
test.use({ blocks: async ({ page }, use) => { await use(new Blocks(page)) }, locale: 'pt' })
for (const { assertInitialState } of fields) {
  test('handed over', async ({ page }) => { button.click(); await assertInitialState(page) })
}
test('through an object', async ({ page }) => { button.click(); await shop.cart(page).assertEmpty() })
test('used by the file', async ({ blocks }) => { button.click(); await blocks.expectFocus('a') })
test('known to check nothing', async ({ page }) => { button.click(); await assertNothing(page) })
test('types only', async ({ page }) => { button.click(); assertType<string>(name) })
async function assertNothing(page) { await page.goto('/') }
""")
    assert {n: f.oracles for n, f in _facts(_javascript_facts, tmp_path).items()} == {
        "handed over": ("HELPER",), "through an object": ("HELPER",), "used by the file": ("HELPER",), "known to check nothing": (), "types only": ()}


def test_js_expect_that_was_commented_out(tmp_path):
    write(tmp_path / "a.test.ts", "test('one', () => {\n  button.click();\n  // expect(total).toBe(3)\n})\n")
    fact = _facts(_javascript_facts, tmp_path)["one"]
    assert fact.oracles == () and fact.smells == ("ACTION_WITHOUT_CHECK",)
