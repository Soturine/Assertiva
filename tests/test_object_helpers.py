"""Checks made through an object: a page object, a robot, a group of helpers. A test whose only check was one of their
methods had no oracle. Synthetic sources."""

from __future__ import annotations

import pytest
from conftest import write

from assertiva.adapters.test_facts import _javascript_facts, _jvm_facts, _python_facts

HELPER, NONE = (("HELPER",), 1), ((), 0)


def _facts(reader, tmp_path):
    return {f.test_id.replace(" › ", "::").split("::")[-1]: f for f in reader(tmp_path)}


def _seen(facts):
    return {name: (f.oracles, f.assertions) for name, f in facts.items()}


# --- JavaScript / TypeScript ---------------------------------------------------------------------

JS_PAGE = """export class BasePage {
  constructor(page) { this.page = page }
  async open() { await this.page.goto('/'); return this }
  async expectTitle(t) { await expect(this.page).toHaveTitle(t) }
}
export class CartPage extends BasePage {
  readonly total: Locator = this.page.locator('#total')
  async pay() { await this.page.click('#pay') }
  async expectTotal(n: number): Promise<void> { await expect(this.total).toHaveText(n) }
  expectPaid = async () => { await this.expectTotal(0) }
  static same(a, b) { expect(a).toBe(b) }
}
export const checks = {
  total(a) { expect(a).toBe(3) },
  empty: (a) => expect(a).toBe(0), press: (b) => b.click(),
  paid: function (a) { this.total(a) },
}
"""
JS_TESTS = """
test('instance', async () => { const cart = new CartPage(page); button.click(); await cart.expectTotal(3) })
test('through this', async () => { const cart = new CartPage(page); button.click(); await cart.expectPaid() })
test('inherited', async () => { const cart = new CartPage(page); button.click(); await cart.expectTitle('a') })
test('at once', async () => { button.click(); await new CartPage(page).expectTotal(3) })
test('chained', async () => { const cart = new CartPage(page); button.click(); await cart.open().expectTotal(3) })
test('static', () => { button.click(); CartPage.same(n(), 3) })
test('literal', () => { button.click(); checks.total(n()) })
test('arrow member', () => { button.click(); checks.empty(n()) })
test('member through this', () => { button.click(); checks.paid(n()) })
test('only acts', async () => { const cart = new CartPage(page); button.click(); await cart.pay() })
test('only presses', () => { button.click(); checks.press(button) })
test('not awaited', async () => { const cart = new CartPage(page); button.click(); cart.expectTotal(3) })
test('another object', async () => { const cart = shop.cart(); button.click(); await cart.expectTotal(3) })
"""
JS_EXPECTED = {**dict.fromkeys(("instance", "through this", "inherited", "at once", "chained", "static", "literal", "arrow member",
                                "member through this"), HELPER),
               **dict.fromkeys(("only acts", "only presses", "not awaited", "another object"), NONE)}


def test_js_objects_of_the_same_file(tmp_path):
    write(tmp_path / "test" / "cart.spec.ts", JS_PAGE.replace("export ", "") + JS_TESTS)
    facts = _facts(_javascript_facts, tmp_path)
    assert _seen(facts) == JS_EXPECTED
    assert "ACTION_WITHOUT_CHECK" in facts["only acts"].smells and "ACTION_WITHOUT_CHECK" not in facts["instance"].smells


@pytest.mark.parametrize("folder, header", [
    ("test/pages", ""), ("e2e/pages", ""),
    ("pages", "import { expect, type Page } from '@playwright/test'\n"),  # outside a test folder, but it takes `expect` from a test library
])
def test_js_objects_of_another_file(tmp_path, folder, header):
    write(tmp_path / folder / "cart-page.ts", header + JS_PAGE)
    write(tmp_path / folder / "index.ts", "export { CartPage, checks } from './cart-page'\nexport * from './cart-page'\n")
    for target in ("cart-page", "index"):
        write(tmp_path / "test" / "cart.spec.ts", f"import {{ CartPage, checks }} from '../{folder}/{target}'\n" + JS_TESTS)
        assert _seen(_facts(_javascript_facts, tmp_path)) == JS_EXPECTED, target


@pytest.mark.parametrize("page, header, make", [
    ("export default class CartPage { check(a) { expect(a).toBe(3) } }", "import Cart from './page'", "new Cart()"),
    ("class CartPage { check(a) { expect(a).toBe(3) } }\nmodule.exports = CartPage", "const Cart = require('./page')", "new Cart()"),
    ("class CartPage { check(a) { expect(a).toBe(3) } }\nmodule.exports = { CartPage }", "const { CartPage: Cart } = require('./page')", "new Cart()"),
    ("export class CartPage { check(a) { expect(a).toBe(3) } }", "import * as pages from './page'", "new pages.CartPage()"),
    ("class CartPage { check(a) { expect(a).toBe(3) } }\nexport default new CartPage()", "import shared from './page'", "shared"),
    ("class CartPage { check(a) { expect(a).toBe(3) } }\nmodule.exports = new CartPage()", "const shared = require('./page')", "shared"),
])
def test_js_ways_to_hand_over_a_class_or_an_object(tmp_path, page, header, make):
    write(tmp_path / "test" / "page.js", page)
    write(tmp_path / "test" / "cart.test.js", f"{header}\ntest('uses', () => {{ const cart = {make}; button.click(); cart.check(n()) }})\n"
          + (f"test('direct', () => {{ button.click(); {make}.check(n()) }})\n" if make == "shared" else ""))
    assert set(_seen(_facts(_javascript_facts, tmp_path)).values()) == {HELPER}


def test_js_parts_of_an_object_and_other_names_for_it(tmp_path):
    write(tmp_path / "test" / "parts.ts", """
export class Header { expectTitle(t) { expect(this.title).toBe(t) } open() { this.x.click() } }
export class CartPage {
  readonly header: Header
  footer = new Header()
  constructor(page, private readonly menu: Header) { this.header = make(page); this.side = new Header() }
  checkMenu() { this.menu.expectTitle('m') }
  pressMenu() { this.menu.open() }
}
export const total = (n) => { expect(n).toBe(3) }
export const helpers = { total, header: new Header(), sum: total, open }
""")
    write(tmp_path / "test" / "cart.test.ts", """import { CartPage, helpers } from './parts'
const cart: CartPage = new CartPage(page)
const same = cart
const { sum } = helpers
function checkCart(c: CartPage) { c.checkMenu() }
function openCart(c: CartPage) { c.pressMenu() }
test('typed part', () => { button.click(); cart.header.expectTitle('a') })
test('part made in place', () => { button.click(); cart.footer.expectTitle('a') })
test('part made at the start', () => { button.click(); cart.side.expectTitle('a') })
test('part used inside', () => { button.click(); cart.checkMenu() })
test('another name', () => { button.click(); same.checkMenu() })
test('shorthand', () => { button.click(); helpers.total(n()) })
test('renamed', () => { button.click(); helpers.sum(n()) })
test('taken out', () => { button.click(); sum(n()) })
test('object in a group', () => { button.click(); helpers.header.expectTitle('a') })
test('typed argument', () => { button.click(); checkCart(cart) })
test('acts on a part', () => { button.click(); cart.header.open() })
test('acts inside', () => { button.click(); cart.pressMenu() })
test('acts on an argument', () => { button.click(); openCart(cart) })
test('two checks', () => { button.click(); cart.header.expectTitle('a'); cart.checkMenu() })
""")
    seen = _seen(_facts(_javascript_facts, tmp_path))
    assert len(seen) == 14 and seen.pop("two checks") == (("HELPER",), 2)
    assert seen == {name: NONE if name.startswith("acts") else HELPER for name in seen}


def test_js_objects_made_before_each_test(tmp_path):
    write(tmp_path / "test" / "cart.spec.ts", JS_PAGE + """
describe('cart', () => {
  let cart
  let typed: CartPage
  beforeEach(async () => { cart = new CartPage(page); typed = await build() })
  test('assigned', async () => { button.click(); await cart.expectTotal(3) })
  test('typed', async () => { button.click(); await typed.expectTotal(3) })
  test('hidden by another', async () => { const cart = shop.cart(); button.click(); await cart.expectTotal(3) })
})
test('out of scope', async () => { button.click(); await cart.expectTotal(3) })
""")
    assert _seen(_facts(_javascript_facts, tmp_path)) == {"assigned": HELPER, "typed": HELPER, "hidden by another": NONE, "out of scope": NONE}


def test_playwright_fixtures(tmp_path):
    write(tmp_path / "e2e" / "cart-page.ts", JS_PAGE)
    write(tmp_path / "e2e" / "fixtures.ts", """import { test as base } from '@playwright/test'
import { CartPage } from './cart-page'
export const test = base.extend<{ cart: CartPage; full: CartPage }>({
  cart: async ({ page }, use) => { await use(new CartPage(page)) },
  full: async ({ page }, use) => {
    const made = new CartPage(page)
    await made.pay()
    await use(made)
  },
  auto: [async ({ page }, use: Use) => { await use(new CartPage(page)) }, { scope: 'test' }],
})
""")
    write(tmp_path / "e2e" / "cart.spec.ts", """import { test } from './fixtures'
test('fixture', async ({ cart }) => { button.click(); await cart.expectTotal(3) })
test('second fixture', async ({ page, full }) => { button.click(); await full.expectTotal(3) })
test('fixture with options', async ({ auto: mine }) => { button.click(); await mine.expectTotal(3) })
test('not asked for', async ({ page }) => { button.click(); await cart.expectTotal(3) })
test('the browser page', async ({ page }) => { button.click(); await page.check('#terms') })
""")
    assert _seen(_facts(_javascript_facts, tmp_path)) == {"fixture": HELPER, "second fixture": HELPER, "fixture with options": HELPER, "not asked for": NONE, "the browser page": NONE}


def test_a_parameter_of_the_test_hides_an_object_of_the_file(tmp_path):
    write(tmp_path / "test" / "a.test.js", "const page = { check(a) { expect(a).toBe(1) } }\n"
          "test('hidden', async ({ page }) => { button.click(); await page.check('#terms') })\ntest('own', () => { button.click(); page.check(n()) })\n")
    assert _seen(_facts(_javascript_facts, tmp_path)) == {"hidden": NONE, "own": HELPER}


def test_a_js_product_class_that_asserts_is_not_an_oracle(tmp_path):
    write(tmp_path / "src" / "cart.js", "import assert from 'node:assert'\nexport class Cart { pay(a) { assert.ok(a > 0) } }\n")
    write(tmp_path / "test" / "a.test.js", "import { Cart } from '../src/cart.js'\ntest('one', () => { const cart = new Cart(); button.click(); cart.pay(1) })\n")
    assert _seen(_facts(_javascript_facts, tmp_path)) == {"one": NONE}


# --- Kotlin / Java --------------------------------------------------------------------------------

KT_ROBOT = """
open class BaseRobot { fun checkTitle(t: String) { assertEquals("a", t) } }
class CartRobot(val rule: Rule) : BaseRobot() {
  fun pay(): CartRobot { button.performClick(); return this }
  fun checkTotal(n: Int) { assertEquals(3, n) }
  fun checkPaid() = apply { checkTotal(0) }
  companion object { fun checkNone(n: Int) { assertEquals(0, n) } }
}
object Checks { fun checkSame(a: Int) { assertEquals(3, a) } }
fun cartRobot(block: CartRobot.() -> Unit) = CartRobot(rule).apply(block)
fun Cart.isRight() { assertEquals(3, total) }
fun checkTop(n: Int) { assertEquals(3, n) }
"""
KT_TESTS = """class CartTest {
  private val field = CartRobot(rule)
  lateinit var late: CartRobot
  @Test fun variable() { val cart = CartRobot(rule); button.performClick(); cart.checkTotal(3) }
  @Test fun member() { button.performClick(); field.checkTotal(3) }
  @Test fun lateMember() { button.performClick(); late.checkPaid() }
  @Test fun atOnce() { button.performClick(); CartRobot(rule).checkTotal(3) }
  @Test fun chained() { button.performClick(); CartRobot(rule).pay().checkTotal(3) }
  @Test fun inherited() { button.performClick(); field.checkTitle("a") }
  @Test fun singleton() { button.performClick(); Checks.checkSame(3) }
  @Test fun companion() { button.performClick(); CartRobot.checkNone(3) }
  @Test fun robotBlock() { button.performClick(); cartRobot { checkTotal(3) } }
  @Test fun withBlock() { button.performClick(); with(CartRobot(rule)) { checkTotal(3) } }
  @Test fun applyBlock() { button.performClick(); field.apply { checkTotal(3) } }
  @Test fun extension() { button.performClick(); cart.isRight() }
  @Test fun topLevel() { button.performClick(); checkTop(n()) }
  @Test fun onlyActs() { button.performClick(); field.pay() }
  @Test fun anotherObject() { val field = shop.cart(); button.performClick(); field.checkTotal(3) }
}
"""
KT_EXPECTED = {**dict.fromkeys(("variable", "member", "lateMember", "atOnce", "chained", "inherited", "singleton", "companion", "robotBlock",
                                "withBlock", "applyBlock", "extension", "topLevel"), HELPER), **dict.fromkeys(("onlyActs", "anotherObject"), NONE)}


def test_kotlin_objects_of_the_same_file(tmp_path):
    write(tmp_path / "app/src/test/x/CartTest.kt", "package x\n" + KT_ROBOT + KT_TESTS)
    facts = _facts(_jvm_facts, tmp_path)
    assert _seen(facts) == KT_EXPECTED
    assert "ACTION_WITHOUT_CHECK" in facts["onlyActs"].smells


def test_kotlin_objects_of_another_file(tmp_path):
    robot = tmp_path / "app/src/test/x/robots/Robots.kt"
    test = tmp_path / "app/src/test/x/CartTest.kt"
    write(robot, "package x\n" + KT_ROBOT)
    write(test, "package x\n" + KT_TESTS)
    assert _seen(_facts(_jvm_facts, tmp_path)) == KT_EXPECTED  # the same package
    write(robot, "package x.robots\n" + KT_ROBOT)
    assert set(_seen(_facts(_jvm_facts, tmp_path)).values()) == {NONE}  # another package, not imported
    write(test, "package x\nimport x.robots.*\n" + KT_TESTS)
    assert _seen(_facts(_jvm_facts, tmp_path)) == KT_EXPECTED
    names = ("CartRobot", "Checks", "cartRobot", "isRight", "checkTop")
    write(test, "package x\n" + "".join(f"import x.robots.{n}\n" for n in names) + KT_TESTS)
    assert _seen(_facts(_jvm_facts, tmp_path)) == KT_EXPECTED


def test_java_objects(tmp_path):
    write(tmp_path / "src/test/java/x/CartPage.java", """package x;
public class CartPage extends BasePage {
  public CartPage pay() { button.performClick(); return this; }
  public CartPage checkTotal(int n) { assertEquals(3, n); return this; }
}""")
    write(tmp_path / "src/test/java/x/BasePage.java", "package x;\nabstract class BasePage { void checkTitle(String t) { assertThat(t).isEqualTo(\"a\"); } }")
    write(tmp_path / "src/test/java/y/Checks.java", "package y;\npublic final class Checks { public static void checkSame(int a) { assertEquals(3, a); } }")
    write(tmp_path / "src/test/java/x/BaseTest.java", "package x;\nabstract class BaseTest { protected CartPage shared; protected void checkAll(int n) { assertEquals(3, n); } }")
    write(tmp_path / "src/test/java/x/CartTest.java", """package x;
import y.Checks;
import static y.Checks.checkSame;
class CartTest extends BaseTest {
  private final CartPage field = new CartPage();
  private CartPage made;
  @BeforeEach void setUp() { made = new CartPage(); }
  @Test void variable() { CartPage cart = new CartPage(); button.performClick(); cart.checkTotal(3); }
  @Test void inferred() { var cart = new CartPage(); button.performClick(); cart.checkTotal(3); }
  @Test void member() { button.performClick(); field.checkTotal(3); }
  @Test void thisMember() { button.performClick(); this.made.checkTotal(3); }
  @Test void inheritedMember() { button.performClick(); shared.checkTotal(3); }
  @Test void atOnce() { button.performClick(); new CartPage().checkTotal(3); }
  @Test void chained() { button.performClick(); field.pay()
      .checkTotal(3); }
  @Test void inherited() { button.performClick(); field.checkTitle("a"); }
  @Test void fromTheBaseTest() { button.performClick(); checkAll(3); }
  @Test void utility() { button.performClick(); Checks.checkSame(3); }
  @Test void staticImport() { button.performClick(); checkSame(3); }
  @Test void onlyActs() { button.performClick(); field.pay(); }
  @Test void anotherObject() { Cart field = shop.cart(); button.performClick(); field.checkTotal(3); }
}""")
    seen = _seen(_facts(_jvm_facts, tmp_path))
    nothing = {"onlyActs", "anotherObject"}
    assert len(seen) == 13 and seen == {name: NONE if name in nothing else HELPER for name in seen}


def test_kotlin_parts_of_an_object_and_robots_in_a_row(tmp_path):
    write(tmp_path / "app/src/test/x/Robots.kt", """package x
class Header { fun checkTitle(t: String) { assertEquals("a", t) }
  fun press() { button.performClick() } }
class CartPage(private val menu: Header) {
  val header = Header()
  fun checkMenu() = menu.checkTitle("m")
  fun pressMenu() { menu.press() }
}
class LoginRobot { infix fun submit(block: HomeRobot.() -> Unit): HomeRobot = HomeRobot().apply(block) }
class HomeRobot { fun checkHome() { assertEquals(1, 1 + n()) } }
fun login(block: LoginRobot.() -> Unit) = LoginRobot().apply(block)
fun checkCart(cart: CartPage) { cart.checkMenu() }
""")
    write(tmp_path / "app/src/test/x/CartTest.kt", """package x
class CartTest {
  private val cart by lazy { CartPage(Header()) }
  @Test fun part() { button.performClick(); cart.header.checkTitle("a") }
  @Test fun inside() { button.performClick(); cart.checkMenu() }
  @Test fun argument() { button.performClick(); checkCart(cart) }
  @Test fun robots() { button.performClick(); login { type("a") } submit { checkHome() } }
  @Test fun handed() { button.performClick(); cart.also { it.checkMenu() } }
  @Test fun given(cart: CartPage) { button.performClick(); cart.checkMenu() }
  @Test fun actsOnAPart() { button.performClick(); cart.header.press() }
  @Test fun actsInside() { button.performClick(); cart.pressMenu() }
}""")
    seen = _seen(_facts(_jvm_facts, tmp_path))
    assert len(seen) == 8 and seen == {name: NONE if name.startswith("acts") else HELPER for name in seen}


def test_a_jvm_product_class_that_asserts_is_not_an_oracle(tmp_path):
    write(tmp_path / "src/main/kotlin/x/Cart.kt", "package x\nclass Cart { fun pay(n: Int) { check(n > 0); assertTrue(n > 0) } }")
    write(tmp_path / "src/test/kotlin/x/CartTest.kt", "package x\nclass CartTest { @Test fun one() { button.performClick(); Cart().pay(3) } }")
    assert _seen(_facts(_jvm_facts, tmp_path)) == {"one": NONE}


# --- Python ----------------------------------------------------------------------------------------

PY_PAGE = """
class BasePage:
    def check_title(self, title):
        assert title == "a"

class CartPage(BasePage):
    def pay(self):
        return self
    def check_total(self, n):
        assert n == 3
    def check_paid(self):
        self.check_total(3)
    @staticmethod
    def check_same(a):
        assert a == 3
"""
PY_TESTS = """
import pytest

@pytest.fixture
def cart():
    return CartPage()

@pytest.fixture(name="other")
def _other():
    page = CartPage()
    yield page

@pytest.fixture
def number():
    return 3

shared = CartPage()

def test_variable():
    page = CartPage()
    page.check_total(3)

def test_at_once():
    CartPage().check_total(3)

def test_chained():
    CartPage().pay().check_total(3)

def test_with():
    with CartPage() as page:
        page.check_total(3)

def test_through_self():
    page = CartPage()
    page.check_paid()

def test_inherited():
    shared.check_title("a")

def test_static():
    CartPage.check_same(3)

def test_fixture(cart):
    cart.check_total(3)

def test_renamed_fixture(other):
    other.check_total(3)

def test_annotated(given: CartPage):
    given.check_total(3)

class TestCart:
    def setup_method(self):
        self.page = CartPage()
    def test_attribute(self):
        self.page.check_total(3)

def test_only_acts(cart):
    cart.pay()

def test_another_object(number):
    page = number.page()
    page.check_total(3)

def test_hidden(cart):
    cart = shop.cart()
    cart.check_total(3)
"""
PY_NOTHING = {"test_only_acts", "test_another_object", "test_hidden"}


def _python_seen(tmp_path):
    seen = {name: f.oracles for name, f in _facts(_python_facts, tmp_path).items()}
    assert len(seen) == 14
    return seen


def test_python_objects_of_the_same_file(tmp_path):
    write(tmp_path / "tests" / "test_cart.py", PY_PAGE + PY_TESTS)
    assert _python_seen(tmp_path) == {n: () if n in PY_NOTHING else ("HELPER",) for n in _python_seen(tmp_path)}


@pytest.mark.parametrize("header, name", [("from tests.pages import CartPage", "CartPage"), ("from pages import CartPage", "CartPage"),
                                          ("from tests import pages", "pages.CartPage"), ("import tests.pages as p", "p.CartPage")])
def test_python_objects_of_another_file(tmp_path, header, name):
    write(tmp_path / "tests" / "__init__.py", "")
    write(tmp_path / "tests" / "pages.py", PY_PAGE)
    write(tmp_path / "tests" / "test_cart.py", header + "\n" + PY_TESTS.replace("CartPage", name))
    assert _python_seen(tmp_path) == {n: () if n in PY_NOTHING else ("HELPER",) for n in _python_seen(tmp_path)}


def test_python_parts_of_an_object(tmp_path):
    write(tmp_path / "tests" / "pages.py", """
class Header:
    def check_title(self, title):
        assert title == "a"
    def press(self):
        self.button.click()

class CartPage:
    def __init__(self, menu: Header):
        self.header = Header()
        self.menu: Header = menu
    def check_menu(self):
        self.menu.check_title("m")
""")
    write(tmp_path / "tests" / "test_cart.py", """from pages import CartPage
def test_part():
    cart = CartPage(None)
    cart.header.check_title("a")
def test_inside():
    cart = CartPage(None)
    cart.check_menu()
def test_acts():
    cart = CartPage(None)
    cart.header.press()
""")
    assert {n: f.oracles for n, f in _facts(_python_facts, tmp_path).items()} == {"test_part": ("HELPER",), "test_inside": ("HELPER",), "test_acts": ()}


def test_python_classes_that_take_the_name_of_their_base(tmp_path):
    """`class Page(BasePage)` where `BasePage` is made again from `Page`: the classes name each other as bases."""
    write(tmp_path / "tests" / "test_cart.py", """from shop import Page
class Base(Page):
    def check(self, n):
        assert n == 3
class Page(Base):
    pass
class Base(Page):
    pass
def test_one():
    Page().pay()
class Other(Page):
    pass
""")
    assert _seen(_facts(_python_facts, tmp_path)) == {"test_one": NONE}


def test_a_python_fixture_of_conftest_and_a_product_class(tmp_path):
    write(tmp_path / "tests" / "pages.py", PY_PAGE)
    write(tmp_path / "tests" / "conftest.py", "import pytest\nfrom pages import CartPage\n\n@pytest.fixture\ndef cart():\n    return CartPage()\n")
    write(tmp_path / "shop" / "cart.py", "class Cart:\n    def pay(self, n):\n        assert n > 0\n")
    write(tmp_path / "tests" / "unit" / "test_cart.py", "from shop.cart import Cart\n\ndef test_fixture(cart):\n    cart.check_total(3)\n\n"
          "def test_product():\n    Cart().pay(3)\n")
    assert {n: f.oracles for n, f in _facts(_python_facts, tmp_path).items()} == {"test_fixture": ("HELPER",), "test_product": ()}


def test_the_weak_oracle_audit_sees_the_same_python_objects(tmp_path):
    from assertiva.pytest_audit import discover_pytest_definitions

    write(tmp_path / "tests" / "test_cart.py", PY_PAGE + PY_TESTS)
    kinds = {d.node_id.split("::")[-1]: d.assertion_kinds for d in discover_pytest_definitions(tmp_path)}
    assert kinds == {n: ("NO_ASSERTION",) if n in PY_NOTHING else ("HELPER_ASSERTION",) for n in kinds} and len(kinds) == 14
