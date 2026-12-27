"""What the readers of 1.7.0 said they did not follow: a function that returns objects of different classes, aliases of
Jest, Vite and Node, packages of the same workspace, a fake that states what it needs of itself, a test that only waits,
JUnit's `ExpectedException`, and a Kotlin or Java matcher that cannot fail. Synthetic sources."""

from __future__ import annotations

import json

import pytest
from conftest import write

from assertiva.adapters.test_facts import _javascript_facts, _jvm_facts, _python_facts


def _facts(reader, tmp_path):
    return {f.test_id.replace(" › ", "::").split("::")[-1]: f for f in reader(tmp_path)}


def _checked(reader, tmp_path):
    """Name -> whether a helper that checks was seen. A test whose name starts with `acts` calls none."""
    return {name: f.oracles == ("HELPER",) for name, f in _facts(reader, tmp_path).items()}


def _as_named(found, count):
    assert len(found) == count
    assert found == {name: not name.lower().removeprefix("test_").startswith("acts") for name in found}


# --- a function that returns objects of different classes -----------------------------------------

def test_js_function_with_two_classes(tmp_path):
    write(tmp_path / "test/a.spec.ts", """
class Phone { expectOpen() { expect(this.open).toBe(true) } expectBar() { expect(this.bar).toBe(1) } close() { x.click() } }
class Desk { expectOpen() { expect(this.open).toBe(false) } expectBar() { x.click() } close() { x.click() } expectWide() { expect(this.w).toBe(9) } }
function menu(small) { if (small) return new Phone(); return new Desk() }
const pick = (small) => small ? new Phone() : new Desk()
test('both check', () => { const m = menu(true); b.click(); m.expectOpen() })
test('one line', () => { const m = pick(true); b.click(); m.expectOpen() })
test('only one class has it', () => { const m = menu(false); b.click(); m.expectWide() })
test('acts when one of them does not check', () => { const m = menu(true); b.click(); m.expectBar() })
test('acts', () => { const m = menu(true); b.click(); m.close() })
""")
    _as_named(_checked(_javascript_facts, tmp_path), 5)


def test_python_function_with_two_classes(tmp_path):
    write(tmp_path / "tests/pages.py", """
class Phone:
    def check_open(self): assert self.open
    def check_bar(self): assert self.bar
    def close(self): self.x.click()
class Desk:
    def check_open(self): assert not self.open
    def check_bar(self): self.x.click()
    def close(self): self.x.click()
def menu(small):
    if small:
        return Phone()
    return Desk()
def pick(small):
    return Phone() if small else Desk()
""")
    write(tmp_path / "tests/test_a.py", """
import pytest
from tests.pages import menu, pick
@pytest.fixture
def opened(request):
    return menu(request.param)
def test_both_check(): m = menu(True); m.close(); m.check_open()
def test_one_line(): m = pick(True); m.close(); m.check_open()
def test_through_a_fixture(opened): opened.close(); opened.check_open()
def test_acts_when_one_of_them_does_not_check(): m = menu(True); m.check_bar()
def test_acts(): m = menu(True); m.close()
""")
    _as_named(_checked(_python_facts, tmp_path), 5)


def test_jvm_function_with_a_common_type(tmp_path):
    write(tmp_path / "app/src/test/x/Menus.kt", """package x
interface Menu { fun isOpen(); fun hasBar(); fun close() }
class Phone : Menu {
  override fun isOpen() { assertTrue(open) }
  override fun hasBar() { assertEquals(1, bar) }
  override fun close() { x.click() }
}
class Desk : Menu {
  override fun isOpen() { assertFalse(open) }
  override fun hasBar() { x.click() }
  override fun close() { x.click() }
}
fun menu(small: Boolean): Menu = if (small) Phone() else Desk()
fun pick(small: Boolean) = if (small) Phone() else Desk()
fun choose(kind: Int) = when (kind) { 1 -> Phone() else -> Desk() }
""")
    write(tmp_path / "app/src/test/x/MenuTest.kt", """package x
class MenuTest {
  @Test fun byItsType() { val m = menu(true); m.close(); m.isOpen() }
  @Test fun byWhatItMakes() { val m = pick(true); m.close(); m.isOpen() }
  @Test fun byWhen() { val m = choose(1); m.close(); m.isOpen() }
  @Test fun actsWhenOneOfThemDoesNotCheck() { val m = menu(true); m.hasBar() }
  @Test fun actsWhenOneOfThemDoesNotCheckEither() { val m = pick(true); m.hasBar() }
  @Test fun acts() { val m = menu(true); m.close() }
}
""")
    _as_named(_checked(_jvm_facts, tmp_path), 6)


def test_java_function_with_a_common_type(tmp_path):
    write(tmp_path / "app/src/test/java/x/MenuTest.java", """package x;
abstract class Menu { abstract void isOpen(); abstract void hasBar(); }
class Phone extends Menu { void isOpen() { assertTrue(open); } void hasBar() { assertEquals(1, bar); } }
class Desk extends Menu { void isOpen() { assertFalse(open); } void hasBar() { x.click(); } }
class MenuTest {
  Menu menu(boolean small) { if (small) { return new Phone(); } return new Desk(); }
  @Test void both() { Menu m = menu(true); x.click(); m.isOpen(); }
  @Test void inPlace() { menu(true).isOpen(); }
  @Test void actsWhenOneOfThemDoesNotCheck() { Menu m = menu(true); m.hasBar(); }
}
""")
    _as_named(_checked(_jvm_facts, tmp_path), 3)


# --- where an import leads -------------------------------------------------------------------------

PAGE = "export class CartPage { expectTotal(n) { expect(this.total).toBe(n) } pay() { this.x.click() } }\n"
USES = """import { CartPage } from '%s'
test('checks', () => { const cart = new CartPage(); b.click(); cart.expectTotal(3) })
test('acts', () => { const cart = new CartPage(); b.click(); cart.pay() })
"""


@pytest.mark.parametrize(("files", "spec"), [
    ({"jest.config.js": "module.exports = { moduleNameMapper: { '^@pages/(.*)$': '<rootDir>/test/pages/$1' } }"}, "@pages/cart"),
    ({"jest.config.ts": "export default { rootDir: './test', moduleNameMapper: { \"^@pages/(.*)$\": [\"<rootDir>/none/$1\", \"<rootDir>/pages/$1\"], } }"}, "@pages/cart"),
    ({"jest.config.json": json.dumps({"moduleNameMapper": {"^cart-page$": "<rootDir>/test/pages/cart.ts"}})}, "cart-page"),
    ({"package.json": json.dumps({"jest": {"moduleNameMapper": {"^~pages/(.*)$": "<rootDir>/test/pages/$1"}}})}, "~pages/cart"),
    ({"vite.config.ts": "export default defineConfig({ resolve: { alias: { '@pages': path.resolve(__dirname, './test/pages') } } })"}, "@pages/cart"),
    ({"vitest.config.mts": "export default { resolve: { alias: { '@pages': fileURLToPath(new URL('./test/pages', import.meta.url)) } } }"}, "@pages/cart"),
    ({"vite.config.js": "export default { resolve: { alias: [{ find: '@pages', replacement: path.join(__dirname, 'test', 'pages') }] } }"}, "@pages/cart"),
    ({"vite.config.js": "export default { resolve: { alias: [{ find: /^@pages/, replacement: '/test/pages' }] } }"}, "@pages/cart"),
    ({"package.json": json.dumps({"imports": {"#pages/*": "./test/pages/*.ts"}})}, "#pages/cart"),
    ({"package.json": json.dumps({"imports": {"#cart": {"types": "./x.d.ts", "default": "./test/pages/cart.ts"}}})}, "#cart"),
])
def test_aliases_of_other_tools(tmp_path, files, spec):
    for name, text in files.items():
        write(tmp_path / name, text)
    write(tmp_path / "test/pages/cart.ts", PAGE)
    write(tmp_path / "test/a.spec.ts", USES % spec)
    assert _checked(_javascript_facts, tmp_path) == {"checks": True, "acts": False}


@pytest.mark.parametrize("config", [
    "module.exports = { moduleNameMapper: { '^@pages/(.*)$': '<rootDir>/src/$1' } }",  # a product module
    "module.exports = { moduleNameMapper: { '^@pages/(': '<rootDir>/test/pages/$1' } }",  # not an expression
    "module.exports = { moduleNameMapper: { '^@pages/(.*)$': '<rootDir>/../../outside/$1' } }",
    "module.exports = { /* moduleNameMapper: { '^@pages/(.*)$': '<rootDir>/test/pages/$1' } */ }",
    "module.exports = { moduleNameMapper: pathsToModuleNameMapper(paths) }",
])
def test_an_alias_that_does_not_lead_to_test_support(tmp_path, config):
    write(tmp_path / "jest.config.js", config)
    write(tmp_path / "test/pages/cart.ts", PAGE)
    write(tmp_path / "src/cart.ts", PAGE)
    write(tmp_path / "test/a.spec.ts", USES % "@pages/cart")
    assert _checked(_javascript_facts, tmp_path) == {"checks": False, "acts": False}


@pytest.mark.parametrize(("manifest", "file", "spec"), [
    ({"main": "src/index.ts"}, "src/index.ts", "@acme/test-kit"),
    ({"exports": {".": {"import": "./lib/main.ts"}}}, "lib/main.ts", "@acme/test-kit"),
    ({"exports": {"./pages": "./pages/cart.ts"}}, "pages/cart.ts", "@acme/test-kit/pages"),
    ({"main": "dist/index.js"}, "src/index.ts", "@acme/test-kit"),  # not built: its source
    ({}, "pages/cart.ts", "@acme/test-kit/pages/cart"),
])
def test_a_package_of_the_same_workspace(tmp_path, manifest, file, spec):
    write(tmp_path / "package.json", json.dumps({"private": True, "workspaces": ["packages/*"]}))
    write(tmp_path / "packages/kit/package.json", json.dumps({"name": "@acme/test-kit", **manifest}))
    write(tmp_path / f"packages/kit/{file}", "import { expect } from '@playwright/test'\n" + PAGE)
    write(tmp_path / "packages/app/package.json", json.dumps({"name": "@acme/app"}))
    write(tmp_path / "packages/app/test/a.spec.ts", USES % spec)
    assert _checked(_javascript_facts, tmp_path) == {"checks": True, "acts": False}


def test_a_product_package_of_the_workspace_is_not_followed(tmp_path):
    write(tmp_path / "package.json", json.dumps({"private": True, "workspaces": ["packages/*"]}))
    write(tmp_path / "packages/cart/package.json", json.dumps({"name": "@acme/cart", "main": "index.ts"}))
    write(tmp_path / "packages/cart/index.ts", PAGE)
    write(tmp_path / "packages/app/package.json", json.dumps({"name": "@acme/app"}))
    write(tmp_path / "packages/app/test/a.spec.ts", USES % "@acme/cart")
    assert _checked(_javascript_facts, tmp_path) == {"checks": False, "acts": False}


def test_python_fixtures_of_a_local_plugin(tmp_path):
    write(tmp_path / "tests/fixtures_cart.py", """
import pytest
class CartPage:
    def check_total(self, n): assert self.total == n
    def pay(self): self.x.click()
@pytest.fixture
def cart(): return CartPage()
@pytest.fixture
def other(): return CartPage()
""")
    write(tmp_path / "tests/conftest.py", "pytest_plugins = ['tests.fixtures_cart']\n")
    write(tmp_path / "tests/test_a.py", """
def test_checks(cart): cart.pay(); cart.check_total(3)
def test_acts(cart): cart.pay()
""")
    write(tmp_path / "tests/test_b.py", """
from tests.fixtures_cart import other
def test_imported(other): other.pay(); other.check_total(3)
def test_acts_imported(other): other.pay()
""")
    _as_named(_checked(_python_facts, tmp_path), 4)


# --- a fake that states what it needs of itself ----------------------------------------------------

def test_a_fake_that_must_be_open(tmp_path):
    write(tmp_path / "tests/test_a.py", """
class FakeGateway:
    def __init__(self): self.open = False; self.limit = 9; self.sent = []; self.token = None
    def charge(self, n):
        assert self.open
        self.total = n
    def top(self, n):
        assert n <= self.limit
        self.total += n
    def login(self):
        assert self.token is None, "twice"
        self.token = 'a'
    def done(self): assert self.sent == [1]
    def stop(self, n):
        assert self.sent == [n]
        self.open = False
    def empty(self):
        assert not self.sent
        self.open = False
def test_acts_charge(): g = FakeGateway(); g.charge(3)
def test_acts_top(): g = FakeGateway(); g.top(3)
def test_acts_login(): g = FakeGateway(); g.login()
def test_done(): g = FakeGateway(); pay(g); g.done()
def test_stop(): g = FakeGateway(); pay(g); g.stop(3)
def test_empty(): g = FakeGateway(); pay(g); g.empty()
""")
    _as_named(_checked(_python_facts, tmp_path), 6)
    write(tmp_path / "test/a.spec.ts", """
class FakeGateway {
  open = false; limit = 9; sent = []; token = null
  charge(n) { expect(this.open).toBe(true); this.total = n }
  top(n) { assert(n <= this.limit); this.total += n }
  login() { assert(this.token === null); this.token = 'a' }
  done() { expect(this.sent).toEqual([1]) }
  stop(n) { expect(this.sent).toEqual([n]); this.open = false }
}
test('acts charge', () => { const g = new FakeGateway(); g.charge(3) })
test('acts top', () => { const g = new FakeGateway(); g.top(3) })
test('acts login', () => { const g = new FakeGateway(); g.login() })
test('done', () => { const g = new FakeGateway(); pay(g); g.done() })
test('stop', () => { const g = new FakeGateway(); pay(g); g.stop(3) })
""")
    _as_named(_checked(_javascript_facts, tmp_path), 5)
    write(tmp_path / "app/src/test/x/GatewayTest.kt", """package x
class FakeGateway {
  var open = false; var limit = 9; val sent = mutableListOf<Int>(); var token: String? = null
  fun charge(n: Int) { check(open) { "closed" }; total = n }
  fun top(n: Int) { check(n <= limit); total += n }
  fun login() { assertTrue(token == null); token = "a" }
  fun done() { assertEquals(listOf(1), sent) }
  fun stop(n: Int) { assertEquals(listOf(n), sent); open = false }
}
class GatewayTest {
  @Test fun actsCharge() { val g = FakeGateway(); g.charge(3) }
  @Test fun actsTop() { val g = FakeGateway(); g.top(3) }
  @Test fun actsLogin() { val g = FakeGateway(); g.login() }
  @Test fun done() { val g = FakeGateway(); pay(g); g.done() }
  @Test fun stop() { val g = FakeGateway(); pay(g); g.stop(3) }
}
""")
    _as_named(_checked(_jvm_facts, tmp_path), 5)


# --- a test that only waits ------------------------------------------------------------------------

def _waits(reader, tmp_path, names):
    facts = _facts(reader, tmp_path)
    assert {n: f.oracles for n, f in facts.items() if n in names} == dict.fromkeys(names, ("EXISTENCE",))
    assert not any("ACTION_WITHOUT_CHECK" in facts[n].smells for n in names)
    return {n: f.oracles for n, f in facts.items() if n not in names}


def test_js_waits(tmp_path):
    write(tmp_path / "e2e/a.spec.ts", """
import { test } from '@playwright/test'
test('url', async ({ page }) => { await page.click('#a'); await page.waitForURL('/done') })
test('selector', async ({ page }) => { await page.click('#a'); await page.waitForSelector('#b') })
test('locator', async ({ page }) => { await page.click('#a'); await page.locator('#b').waitFor() })
test('event', async ({ page }) => { const popup = page.waitForEvent('popup'); await page.click('#a'); await popup })
test('response', async ({ page }) => { await Promise.all([page.waitForResponse('/api'), page.click('#a')]) })
test('alias', () => { cy.get('#a').click(); cy.wait('@saved') })
test('not awaited', async ({ page }) => { await page.click('#a'); page.waitForURL('/done') })
test('time', async ({ page }) => { await page.click('#a'); await page.waitForTimeout(500); cy.wait(500) })
test('load', async ({ page }) => { await page.click('#a'); await page.waitForLoadState('networkidle') })
test('and checks', async ({ page }) => { await page.click('#a'); await page.waitForURL('/done'); expect(await page.title()).toBe('a') })
""")
    assert _waits(_javascript_facts, tmp_path, ("url", "selector", "locator", "event", "response", "alias")) == {
        "not awaited": (), "time": (), "load": (), "and checks": ("VALUE",)}


def test_jvm_waits(tmp_path):
    write(tmp_path / "app/src/test/x/WaitTest.kt", """package x
class WaitTest {
  @Test fun compose() { rule.onNodeWithText("a").performClick(); rule.waitUntil(5_000) { seen() } }
  @Test fun composeNode() { rule.onNodeWithText("a").performClick(); rule.waitUntilExactlyOneExists(hasText("b")) }
  @Test fun awaitility() { send(); await().atMost(5, SECONDS).until { store.size == 1 } }
  @Test fun awaitilityInfix() { send(); await atMost Duration.ofSeconds(5) until { done } }
  @Test fun selenium() { button.click(); WebDriverWait(driver, 5).until(ExpectedConditions.titleIs("a")) }
  @Test fun turbine() = runTest { flow.test { send(); awaitItem() } }
  @Test fun turbineEnd() = runTest { flow.test { awaitComplete() } }
  @Test fun idle() { rule.onNodeWithText("a").performClick(); rule.waitForIdle() }
  @Test fun latch() { send(); latch.await(1, SECONDS) }
  @Test fun range() { for (i in 0.until(3)) send(i) }
  @Test fun deferred() = runTest { async { send() }.await() }
  @Test fun andChecks() { send(); await().until { done }; assertEquals(3, total) }
}
""")
    waited = ("compose", "composeNode", "awaitility", "awaitilityInfix", "selenium", "turbine", "turbineEnd")
    assert _waits(_jvm_facts, tmp_path, waited) == {"idle": (), "latch": (), "range": (), "deferred": (), "andChecks": ("VALUE",)}


def test_python_waits(tmp_path):
    write(tmp_path / "tests/test_a.py", """
def test_url(page): page.click('#a'); page.wait_for_url('/done')
def test_locator(page): page.click('#a'); page.locator('#b').wait_for()
def test_popup(page):
    with page.expect_popup():
        page.click('#a')
def test_selenium(driver): driver.find_element('a').click(); WebDriverWait(driver, 5).until(EC.title_is('a'))
async def test_event(bus): bus.send(); await asyncio.wait_for(bus.seen.wait(), 1)
def test_time(page): page.click('#a'); page.wait_for_timeout(500)
def test_load(page): page.click('#a'); page.wait_for_load_state()
def test_thread(bus): bus.send(); bus.seen.wait(1)
def test_and_checks(page): page.click('#a'); page.wait_for_url('/done'); assert page.title() == 'a'
""")
    waited = ("test_url", "test_locator", "test_popup", "test_selenium", "test_event")
    assert _waits(_python_facts, tmp_path, waited) == {"test_time": (), "test_load": (), "test_thread": (), "test_and_checks": ("VALUE",)}


# --- errors a JUnit 4 or TestNG test announces ------------------------------------------------------

def test_errors_announced_before_the_call(tmp_path):
    write(tmp_path / "app/src/test/java/x/ErrorTest.java", """package x;
class ErrorTest {
  @Rule public ExpectedException thrown = ExpectedException.none();
  @Test public void type() { thrown.expect(CartError.class); cart.pay(); }
  @Test public void message() { thrown.expectMessage("empty"); cart.pay(); }
  @Test public void cause() { thrown.expectCause(isA(CartError.class)); cart.pay(); }
  @Test public void any() { thrown.expect(Exception.class); cart.pay(); }
  @Test(expected = CartError.class) public void annotated() { cart.pay(); }
  @Test(expected = Exception.class) public void annotatedAny() { cart.pay(); }
  @Test(expectedExceptions = CartError.class) public void testng() { cart.pay(); }
  @Test(timeout = 100) public void timed() { cart.pay(); }
  @Test public void other() { mail.expect(3); cart.pay(); }
}
""")
    write(tmp_path / "app/src/test/x/ErrorKtTest.kt", """package x
class ErrorKtTest {
  @get:Rule val failure: ExpectedException = ExpectedException.none()
  @Test fun kotlin() { failure.expectMessage("empty"); cart.pay() }
  @Test(expected = CartError::class) fun kotlinAnnotated() { cart.pay() }
}
""")
    facts = _facts(_jvm_facts, tmp_path)
    assert {n: f.oracles for n, f in facts.items()} == {
        **dict.fromkeys(("type", "message", "cause", "annotated", "testng", "kotlin", "kotlinAnnotated"), ("SPECIFIC_ERROR",)),
        "any": ("BROAD_ERROR",), "annotatedAny": ("BROAD_ERROR",), "timed": (), "other": ()}
    assert facts["type"].surfaces == ("EXCEPTION",) or "EXCEPTION" in facts["type"].surfaces


# --- calls that were not seen ----------------------------------------------------------------------

def test_kotlin_calls_with_only_a_block_and_through_a_property(tmp_path):
    write(tmp_path / "app/src/test/x/BlockTest.kt", """package x
class BlockTest {
  private fun rejects(block: () -> Unit) { val e = assertThrows<CartError> { block() }; assertEquals("a", e.message) }
  private fun runs(block: () -> Unit) { block() }
  private fun Cart.isPaid() { assertTrue(paid) }
  private fun Cart.pay() { x.click() }
  @Test fun onlyABlock() { rejects { cart.pay() } }
  @Test fun onlyAnEmptyBlock() { rejects { } }
  @Test fun throughAProperty() { slot.captured.isPaid() }
  @Test fun throughAPropertyOfACall() { slots.first().captured.isPaid() }
  @Test fun actsWithABlock() { runs { cart.pay() } }
  @Test fun actsThroughAProperty() { slot.captured.pay() }
}
""")
    _as_named(_checked(_jvm_facts, tmp_path), 6)


def test_named_arguments_are_not_an_expected_error(tmp_path):
    write(tmp_path / "app/src/test/x/NamedTest.kt", """package x
class NamedTest {
  @Test fun total() { assertEquals(expected = 3, actual = cart.total) }
}
""")
    assert _facts(_jvm_facts, tmp_path)["total"].oracles == ("VALUE",)


def test_android_lint_and_spring_7(tmp_path):
    write(tmp_path / "app/src/test/x/LintTest.kt", """package x
class LintTest {
  @Test fun report() { lint().files(kotlin(source)).run().expect("src/A.kt:1: Error") }
  @Test fun reportOnTheNextLine() {
    lint()
      .files(kotlin(source))
      .run()
      .expect(EXPECTED)
  }
  @Test fun ran() { lint().files(kotlin(source)).run() }
  @Test fun rest() { restTestClient.get().uri("/a").exchange().expectStatus().isOk() }
}
""")
    facts = _facts(_jvm_facts, tmp_path)
    assert {n: f.oracles for n, f in facts.items()} == {"report": ("VALUE",), "reportOnTheNextLine": ("VALUE",), "ran": (), "rest": ("STATUS_ONLY",)}
    assert facts["rest"].boundaries == ("HTTP",)


# --- a matcher that cannot fail --------------------------------------------------------------------

def test_a_jvm_matcher_that_always_passes(tmp_path):
    write(tmp_path / "app/src/test/java/x/Matchers.java", """package x;
class Matchers {
  static Matcher<Cart> paid() { return new TypeSafeMatcher<Cart>() {
    @Override protected boolean matchesSafely(Cart c) { return true; }
    public void describeTo(Description d) { d.appendText("paid"); } }; }
  static Matcher<Cart> open() { return new TypeSafeMatcher<Cart>() {
    @Override protected boolean matchesSafely(Cart c) { return c.isOpen(); }
    public void describeTo(Description d) { } }; }
  static Matcher<Cart> full() { return new IsFull(); }
}
class IsFull extends BaseMatcher<Cart> { public boolean matches(Object c) { return true; } }
class CartAssert extends AbstractAssert<CartAssert, Cart> {
  static CartAssert assertThat(Cart c) { return new CartAssert(c); }
  CartAssert hasTotal(int n) { return this; }
  CartAssert hasItems(int n) { if (actual.items() != n) { failWithMessage("no"); } return this; }
}
""")
    write(tmp_path / "app/src/test/java/x/CartTest.java", """package x;
import static x.Matchers.*;
class CartTest {
  @Test void always() { assertThat(cart, paid()); }
  @Test void alwaysInside() { assertThat(cart, is(paid())); }
  @Test void alwaysByClass() { assertThat(cart, new IsFull()); }
  @Test void alwaysThroughAFunction() { assertThat(cart, full()); }
  @Test void alwaysAssertJ() { CartAssert.assertThat(cart).hasTotal(3); }
  @Test void alwaysHamcrest() { assertThat(cart, is(anything())); }
  @Test void looks() { assertThat(cart, open()); }
  @Test void looksAssertJ() { CartAssert.assertThat(cart).hasItems(3); }
  @Test void looksToo() { CartAssert.assertThat(cart).hasTotal(3).hasItems(3); }
}
""")
    write(tmp_path / "app/src/test/x/KotestTest.kt", """package x
fun bePaid() = Matcher<Cart> { MatcherResult(true, { "a" }, { "b" }) }
fun beOpen() = Matcher<Cart> { c -> MatcherResult(c.open, { "a" }, { "b" }) }
val beFull = object : Matcher<Cart> { override fun test(value: Cart) = MatcherResult(true, { "a" }, { "b" }) }
class KotestTest {
  @Test fun alwaysKotest() { cart should bePaid() }
  @Test fun alwaysKotestObject() { cart should beFull }
  @Test fun looksKotest() { cart should beOpen() }
}
""")
    facts = _facts(_jvm_facts, tmp_path)
    assert {n: "VACUOUS_ASSERTION" in f.smells for n, f in facts.items()} == {n: n.startswith("always") for n in facts}
    assert len(facts) == 12


def test_objects_that_lead_to_each_other_end(tmp_path):
    """Forty classes whose methods give one of two others: joining what was already joined never ended."""
    count = 40
    write(tmp_path / "test/a.spec.ts", "".join(
        f"class A{i} {{ next(s) {{ return s ? new A{(i + 1) % count}() : new A{(i + 7) % count}() }} expectOk() {{ expect(this.ok).toBe(true) }} }}\n" for i in range(count))
        + "test('two steps', () => { const a = new A0(); b.click(); a.next(1).next(0).expectOk() })\n")
    write(tmp_path / "app/src/test/x/A.kt", "package x\n" + "".join(
        f"class A{i} {{ fun next(s: Boolean) = if (s) A{(i + 1) % count}() else A{(i + 7) % count}()\n fun isOk() {{ assertTrue(ok) }} }}\n" for i in range(count))
        + "class T {\n @Test fun twoSteps() { val a = A0(); val b = a.next(true); b.next(false).isOk() }\n}\n")
    write(tmp_path / "tests/test_a.py", "".join(
        f"class A{i}:\n    def next(self, s): return A{(i + 1) % count}() if s else A{(i + 7) % count}()\n    def check_ok(self): assert self.ok\n" for i in range(count))
        + "def test_two_steps():\n    a = A0()\n    b = a.next(1)\n    b.next(0).check_ok()\n")
    for reader in (_javascript_facts, _jvm_facts, _python_facts):
        _as_named(_checked(reader, tmp_path), 1)
