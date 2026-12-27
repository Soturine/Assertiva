"""An object a function returns (`const cart = await createCart()`, `cart.checkout()`) and a page object imported through a
TypeScript path alias: a test whose only check was a method of one had no oracle. Synthetic sources."""

from __future__ import annotations

import json

import pytest
from conftest import write

from assertiva.adapters.test_facts import _javascript_facts, _jvm_facts, _python_facts

HELPER, NONE = (("HELPER",), 1), ((), 0)


def _seen(reader, tmp_path):
    return {f.test_id.replace(" › ", "::").split("::")[-1]: (f.oracles, f.assertions) for f in reader(tmp_path)}


def _expected(seen, count):
    """The synthetic tests whose name starts with `acts` or `other` check nothing; every other one makes one check."""
    assert len(seen) == count
    return {name: NONE if name.lower().removeprefix("test_").startswith(("acts", "other")) else HELPER for name in seen}


# --- JavaScript / TypeScript ---------------------------------------------------------------------

JS_FACTORIES = """
export class DonePage { expectDone() { expect(this.done).toBe(true) } close() { this.x.click() } }
export class CartPage {
  header = createHeader()
  open() { this.x.click(); return this }
  async checkout() { await this.x.click(); return new DonePage(this.page) }
  finish(): Promise<DonePage> { return this.leave() }
  expectTotal(n) { expect(this.total).toBe(n) }
  pay() { this.x.click() }
}
export function createHeader() { return { expectTitle(t) { expect(t).toBe('a') } } }
export async function createCart(page) { const cart = new CartPage(page); await cart.pay(); return cart }
export const arrowCart = () => new CartPage()
export const typedCart = async (page): Promise<CartPage> => build(page)
export const viaAnother = () => createCart()
export function maybeCart(page) { if (!page) return null; return new CartPage(page) }
export function group() { const cart = new CartPage(); const total = (n) => { expect(n).toBe(3) }; return { cart, total, press: () => x.click() } }
export const wrapped = () => ({ expectSum(n) { expect(n).toBe(3) }, press() { x.click() } })
export function hidden() { items.forEach((i) => { return new CartPage(i) }); return shop.cart() }
"""
JS_TESTS = """
test('awaited', async () => { const cart = await createCart(page); button.click(); cart.expectTotal(3) })
test('arrow', () => { const cart = arrowCart(); button.click(); cart.expectTotal(3) })
test('by its type', async () => { const cart = await typedCart(page); button.click(); cart.expectTotal(3) })
test('through another function', async () => { const cart = await viaAnother(); button.click(); cart.expectTotal(3) })
test('or nothing', () => { const cart = maybeCart(page); button.click(); cart.expectTotal(3) })
test('taken apart', () => { const { cart } = group(); button.click(); cart.expectTotal(3) })
test('a function taken apart', () => { const { total } = group(); button.click(); total(n()) })
test('kept whole', () => { const made = group(); button.click(); made.cart.expectTotal(3) })
test('a literal', () => { const made = wrapped(); button.click(); made.expectSum(3) })
test('at once', () => { button.click(); arrowCart().expectTotal(3) })
test('at once after await', async () => { button.click(); (await createCart(page)).expectTotal(3) })
test('the next page', async () => { const cart = new CartPage(page); const done = await cart.checkout(); done.expectDone() })
test('the next page by type', async () => { const cart = new CartPage(page); const done = await cart.finish(); done.expectDone() })
test('the page itself', async () => { const cart = new CartPage(page); const same = cart.open(); same.expectTotal(3) })
test('two steps', async () => { const cart = await createCart(page); const done = await cart.checkout(); done.expectDone() })
test('a part', () => { const cart = arrowCart(); button.click(); cart.header.expectTitle('a') })
test('acts', async () => { const cart = await createCart(page); button.click(); cart.pay() })
test('acts on the next page', async () => { const cart = new CartPage(page); const done = await cart.checkout(); done.close() })
test('acts with a literal', () => { const made = wrapped(); button.click(); made.press() })
test('acts with a part', () => { const { press } = group(); button.click(); press() })
test('other function', () => { const cart = hidden(); button.click(); cart.expectTotal(3) })
test('other argument', () => { button.click(); open(arrowCart()).expectTotal(3) })
"""


def test_js_objects_a_function_returns(tmp_path):
    write(tmp_path / "test" / "a.spec.ts", JS_FACTORIES.replace("export ", "") + JS_TESTS)
    seen = _seen(_javascript_facts, tmp_path)
    assert seen == _expected(seen, 22)


def test_js_objects_a_function_of_another_file_returns(tmp_path):
    write(tmp_path / "test" / "factories.ts", JS_FACTORIES)
    names = "DonePage, CartPage, createCart, arrowCart, typedCart, viaAnother, maybeCart, group, wrapped, hidden"
    write(tmp_path / "test" / "a.spec.ts", f"import {{ {names} }} from './factories'\n" + JS_TESTS)
    seen = _seen(_javascript_facts, tmp_path)
    assert seen == _expected(seen, 22)


def test_js_functions_that_name_each_other(tmp_path):
    write(tmp_path / "test" / "a.test.js", "const a = () => b()\nconst b = () => a()\nfunction c() { const x = c(); return x }\n"
          "test('other', () => { const cart = a(); const d = c(); button.click(); cart.expectTotal(3); d.check() })\n")
    assert _seen(_javascript_facts, tmp_path) == {"other": NONE}


def test_a_long_row_of_functions_ends(tmp_path):
    """Each function returns what the next one does, further than anyone writes; brackets and calls nested as deep."""
    last = 600
    write(tmp_path / "test/a.test.js", "class Cart { check(n) { expect(n).toBe(3) } }\n"
          + "".join(f"function f{i}() {{ return f{i + 1}() }}\n" for i in range(last)) + f"function f{last}() {{ return new Cart() }}\n"
          + "const deep = " + "(" * last + "f1()" + ")" * last + "\n"
          + f"test('near', () => {{ const cart = f{last - 4}(); button.click(); cart.check(n()) }})\ntest('other', () => {{ f0().pay(); deep.pay() }})\n")
    write(tmp_path / "src/test/kotlin/x/A.kt", "package x\nclass Cart { fun sees(n: Int) { assertEquals(3, n) } }\n"
          + "".join(f"fun f{i}() = f{i + 1}()\n" for i in range(last)) + f"fun f{last}() = Cart()\n"
          + f"class T {{\n  @Test fun near() {{ val cart = f{last - 4}(); cart.sees(n()) }}\n  @Test fun other() {{ f0().pay() }}\n}}\n")
    write(tmp_path / "tests/test_a.py", "class Cart:\n    def check(self, n):\n        assert n == 3\n"
          + "".join(f"def f{i}():\n    return f{i + 1}()\n" for i in range(last)) + f"def f{last}():\n    return Cart()\n"
          + f"def test_near():\n    f{last - 1}().check(n())\ndef test_other():\n    f0().pay()\n")
    for reader, near, other in ((_javascript_facts, "near", "other"), (_jvm_facts, "near", "other"), (_python_facts, "test_near", "test_other")):
        assert {name: oracles for name, (oracles, _) in _seen(reader, tmp_path).items()} == {near: ("HELPER",), other: ()}, reader


def test_playwright_fixtures_and_what_they_lead_to(tmp_path):
    write(tmp_path / "e2e" / "pages.ts", "import { test as base } from '@playwright/test'\n" + JS_FACTORIES + """
export const test = base.extend<{ cart: CartPage }>({
  cart: async ({ page }, use) => { await use(await createCart(page)) },
  opened: async ({ page }, use) => { const made = await createCart(page); await use(made) },
})
""")
    write(tmp_path / "e2e" / "a.spec.ts", """import { test } from './pages'
test('given', async ({ cart }) => { button.click(); cart.expectTotal(3) })
test('given by a name', async ({ opened }) => { button.click(); opened.expectTotal(3) })
test('leads to a page', async ({ cart }) => { const done = await cart.checkout(); done.expectDone() })
test('acts', async ({ cart }) => { const done = await cart.checkout(); done.close() })
""")
    seen = _seen(_javascript_facts, tmp_path)
    assert seen == _expected(seen, 4)


def test_js_objects_made_by_a_function_before_each_test(tmp_path):
    write(tmp_path / "test" / "a.spec.ts", JS_FACTORIES + """
describe('cart', () => {
  let cart
  beforeEach(async () => { cart = await createCart(page) })
  test('made before', () => { button.click(); cart.expectTotal(3) })
  test('acts', () => { button.click(); cart.pay() })
})
""")
    seen = _seen(_javascript_facts, tmp_path)
    assert seen == _expected(seen, 2)


# --- TypeScript path aliases ----------------------------------------------------------------------

PAGE = "export class CartPage { check(a) { expect(a).toBe(3) } }\n"


@pytest.mark.parametrize("configs, page, spec", [
    ({"tsconfig.json": {"compilerOptions": {"baseUrl": ".", "paths": {"@pages/*": ["e2e/pages/*"]}}}}, "e2e/pages/cart.ts", "@pages/cart"),
    ({"tsconfig.json": {"compilerOptions": {"paths": {"@pages": ["./e2e/pages/index.ts"]}}}}, "e2e/pages/index.ts", "@pages"),
    ({"tsconfig.json": {"compilerOptions": {"paths": {"@/*": ["missing/*", "e2e/*"]}}}}, "e2e/pages/cart.ts", "@/pages/cart"),
    ({"tsconfig.json": {"compilerOptions": {"paths": {"@/*": ["src/*"], "@/pages/*": ["e2e/*"]}}}}, "e2e/cart.ts", "@/pages/cart"),
    ({"tsconfig.json": {"compilerOptions": {"baseUrl": "./e2e"}}}, "e2e/pages/cart.ts", "pages/cart"),
    ({"jsconfig.json": {"compilerOptions": {"baseUrl": "e2e", "paths": {"~/*": ["*"]}}}}, "e2e/pages/cart.js", "~/pages/cart"),
    ({"tsconfig.json": {"extends": "./tsconfig.base.json", "compilerOptions": {"strict": True}},
      "tsconfig.base.json": {"compilerOptions": {"paths": {"@pages/*": ["e2e/pages/*"]}}}}, "e2e/pages/cart.ts", "@pages/cart"),
    ({"e2e/tsconfig.json": {"extends": ["../config/base"]}, "config/base.json": {"compilerOptions": {"paths": {"@pages/*": ["../e2e/pages/*"]}}}},
     "e2e/pages/cart.ts", "@pages/cart"),
    ({"tsconfig.json": {"files": [], "references": [{"path": "./tsconfig.app.json"}]},
      "tsconfig.app.json": {"compilerOptions": {"paths": {"@pages/*": ["e2e/pages/*"]}}}}, "e2e/pages/cart.ts", "@pages/cart"),
])
def test_js_path_aliases(tmp_path, configs, page, spec):
    for name, config in configs.items():
        write(tmp_path / name, json.dumps(config))
    write(tmp_path / page, PAGE)
    write(tmp_path / "e2e" / "a.spec.ts", f"import {{ CartPage }} from '{spec}'\n"
          "test('one', () => { const cart = new CartPage(page); button.click(); cart.check(n()) })\n")
    assert _seen(_javascript_facts, tmp_path)["one"] == HELPER


def test_js_path_aliases_in_a_config_with_comments(tmp_path):
    write(tmp_path / "tsconfig.json", """{
  // where the pages are
  "compilerOptions": { /* "baseUrl": "x", */ "paths": { "@pages/*": ["./e2e/pages/*"], }, },
}""")
    write(tmp_path / "e2e/pages/cart.ts", PAGE)
    write(tmp_path / "e2e/a.spec.ts", "import { CartPage } from '@pages/cart'\ntest('one', () => { button.click(); new CartPage(page).check(n()) })\n")
    assert _seen(_javascript_facts, tmp_path)["one"] == HELPER


@pytest.mark.parametrize("config", ["{ not json", "[]", '{"compilerOptions": {"paths": {"@pages/*": "e2e"}}}', '{"extends": "./tsconfig.json"}',
                                    '{"extends": 3, "references": "x", "compilerOptions": {"baseUrl": 1, "paths": []}}',
                                    '{"compilerOptions": {"paths": {"@pages/*": ["../../outside/*"]}}}'])
def test_js_a_config_that_says_nothing_useful(tmp_path, config):
    write(tmp_path / "tsconfig.json", config)
    write(tmp_path / "e2e/a.spec.ts", "import { CartPage } from '@pages/cart'\ntest('one', () => { button.click(); new CartPage(page).check(n()) })\n")
    assert _seen(_javascript_facts, tmp_path) == {"one": NONE}


def test_a_js_product_module_behind_an_alias_is_not_an_oracle(tmp_path):
    write(tmp_path / "tsconfig.json", json.dumps({"compilerOptions": {"paths": {"@/*": ["src/*"]}}}))
    write(tmp_path / "src/cart.ts", "import assert from 'node:assert'\nexport class Cart { pay(a) { assert.ok(a > 0) } }\n")
    write(tmp_path / "test/a.test.ts", "import { Cart } from '@/cart'\ntest('one', () => { const cart = new Cart(); button.click(); cart.pay(1) })\n")
    assert _seen(_javascript_facts, tmp_path) == {"one": NONE}


# --- Kotlin / Java --------------------------------------------------------------------------------

def test_kotlin_objects_a_function_returns(tmp_path):
    write(tmp_path / "app/src/test/x/Robots.kt", """package x
class DoneRobot { fun checkDone() { assertEquals(1, n()) }
  fun close() { button.performClick() } }
class CartRobot(val rule: Rule) {
  fun checkout(): DoneRobot { button.performClick(); return DoneRobot() }
  fun leave() = DoneRobot()
  fun checkTotal(n: Int) { assertEquals(3, n) }
  fun pay() { button.performClick() }
  companion object { fun ready(): CartRobot = build() }
}
fun createCart(): CartRobot { return CartRobot(rule) }
fun shortCart() = CartRobot(rule).apply { pay() }
fun viaAnother() = createCart()
fun Rule.cart() = CartRobot(this)
suspend fun maybeCart(): CartRobot? = null
fun unknown() = shop.basket()
""")
    write(tmp_path / "app/src/test/x/CartTest.kt", """package x
class CartTest {
  private val field = createCart()
  private fun own() = CartRobot(rule)
  @Test fun variable() { val cart = createCart(); button.performClick(); cart.checkTotal(3) }
  @Test fun shortForm() { val cart = shortCart(); button.performClick(); cart.checkTotal(3) }
  @Test fun throughAnother() { val cart = viaAnother(); button.performClick(); cart.checkTotal(3) }
  @Test fun member() { button.performClick(); field.checkTotal(3) }
  @Test fun ownFunction() { val cart = own(); button.performClick(); cart.checkTotal(3) }
  @Test fun ofTheClass() { val cart = CartRobot.ready(); button.performClick(); cart.checkTotal(3) }
  @Test fun extension() { val cart = rule.cart(); button.performClick(); cart.checkTotal(3) }
  @Test fun orNothing() { val cart = maybeCart()!!; button.performClick(); cart.checkTotal(3) }
  @Test fun atOnce() { button.performClick(); createCart().checkTotal(3) }
  @Test fun nextPage() { val done = field.checkout(); button.performClick(); done.checkDone() }
  @Test fun nextPageAtOnce() { button.performClick(); field.checkout().checkDone() }
  @Test fun nextPageShort() { button.performClick(); createCart().leave().checkDone() }
  @Test fun inABlock() { button.performClick(); with(createCart()) { checkTotal(3) } }
  @Test fun inApply() { button.performClick(); createCart().apply { checkTotal(3) } }
  @Test fun acts() { val cart = createCart(); button.performClick(); cart.pay() }
  @Test fun actsNext() { button.performClick(); field.checkout().close() }
  @Test fun otherFunction() { val cart = unknown(); button.performClick(); cart.checkTotal(3) }
}
""")
    seen = _seen(_jvm_facts, tmp_path)
    assert seen == _expected(seen, 17)


def test_java_objects_a_method_returns(tmp_path):
    write(tmp_path / "src/test/java/x/DonePage.java", "package x;\npublic class DonePage { public void checkDone() { assertEquals(1, n()); } }")
    write(tmp_path / "src/test/java/x/CartPage.java", """package x;
public class CartPage {
  public DonePage checkout() { button.performClick(); return new DonePage(); }
  public CartPage checkTotal(int n) { assertEquals(3, n); return this; }
  public void pay() { button.performClick(); }
}""")
    write(tmp_path / "src/test/java/x/Pages.java", "package x;\npublic class Pages { public static CartPage cart() { return new CartPage(); } }")
    write(tmp_path / "src/test/java/x/CartTest.java", """package x;
import static x.Pages.cart;
class CartTest {
  private CartPage create() { return new CartPage(); }
  @Test void inferred() { var page = create(); button.performClick(); page.checkTotal(3); }
  @Test void ofAClass() { var page = Pages.cart(); button.performClick(); page.checkTotal(3); }
  @Test void ofAClassAtOnce() { button.performClick(); Pages.cart().checkTotal(3); }
  @Test void staticImport() { button.performClick(); cart().checkTotal(3); }
  @Test void nextPage() { var done = create().checkout(); button.performClick(); done.checkDone(); }
  @Test void nextPageAtOnce() { button.performClick(); create().checkout()
      .checkDone(); }
  @Test void acts() { var page = create(); button.performClick(); page.pay(); }
  @Test void otherObject() { var page = shop.cart(); button.performClick(); page.checkTotal(3); }
}""")
    seen = _seen(_jvm_facts, tmp_path)
    assert seen == _expected(seen, 8)


def test_kotlin_functions_that_name_each_other(tmp_path):
    write(tmp_path / "app/src/test/x/A.kt", "package x\nfun a() = b()\nfun b() = a()\n"
          "class T { val f = f()\n  fun f() = f\n  @Test fun other() { val cart = a(); button.performClick(); cart.checkTotal(3) } }\n")
    assert _seen(_jvm_facts, tmp_path) == {"other": NONE}


# --- Python ----------------------------------------------------------------------------------------

PY_FACTORIES = """
import contextlib

class DonePage:
    def check_done(self):
        assert self.done == 1
    def close(self):
        self.x.click()

class CartPage:
    def checkout(self):
        self.x.click()
        return DonePage()
    def finish(self) -> "DonePage":
        return self.leave()
    def check_total(self, n):
        assert n == 3
    def pay(self):
        self.x.click()
    @classmethod
    def ready(cls):
        return cls()

def make_cart():
    cart = CartPage()
    cart.pay()
    return cart

async def async_cart():
    return CartPage()

def typed_cart() -> CartPage:
    return build()

def via_another():
    return make_cart()

@contextlib.contextmanager
def opened_cart():
    yield CartPage()

def unknown():
    def inner():
        return CartPage()
    return shop.cart()
"""
PY_TESTS = """
import pytest

@pytest.fixture
def cart():
    return make_cart()

@pytest.fixture
def new_cart():
    def _make():
        return CartPage()
    return _make

class TestCart:
    def setup_method(self):
        self.cart = make_cart()
    def test_attribute(self):
        self.cart.check_total(3)

def test_variable():
    page = make_cart()
    page.check_total(3)

async def test_awaited():
    page = await async_cart()
    page.check_total(3)

async def test_awaited_at_once():
    (await async_cart()).check_total(3)

def test_by_its_type():
    page = typed_cart()
    page.check_total(3)

def test_through_another():
    page = via_another()
    page.check_total(3)

def test_with():
    with opened_cart() as page:
        page.check_total(3)

def test_at_once():
    make_cart().check_total(3)

def test_class_method():
    page = CartPage.ready()
    page.check_total(3)

def test_fixture(cart):
    cart.check_total(3)

def test_fixture_that_makes(new_cart):
    page = new_cart()
    page.check_total(3)

def test_next_page(cart):
    done = cart.checkout()
    done.check_done()

def test_next_page_at_once(cart):
    cart.checkout().check_done()

def test_next_page_by_type():
    done = CartPage().finish()
    done.check_done()

def test_acts():
    page = make_cart()
    page.pay()

def test_acts_on_the_next_page(cart):
    done = cart.checkout()
    done.close()

def test_other_function():
    page = unknown()
    page.check_total(3)
"""


def test_python_objects_a_function_returns(tmp_path):
    write(tmp_path / "tests" / "test_cart.py", PY_FACTORIES + PY_TESTS)
    seen = _seen(_python_facts, tmp_path)
    assert {k: v[0] for k, v in seen.items()} == {k: v[0] for k, v in _expected(seen, 17).items()}


@pytest.mark.parametrize("header, prefix", [("from tests.pages import *", None), ("from tests import pages", "pages.")])
def test_python_objects_a_function_of_another_file_returns(tmp_path, header, prefix):
    write(tmp_path / "tests" / "__init__.py", "")
    write(tmp_path / "tests" / "pages.py", PY_FACTORIES)
    names = ("CartPage", "make_cart", "async_cart", "typed_cart", "via_another", "opened_cart", "unknown")
    tests = PY_TESTS
    if prefix:
        import re
        tests = re.sub(rf"(?<!test_)\b({'|'.join(names)})\(|\bCartPage\b(?=\.)", lambda m: prefix + m.group(0), tests)
    else:
        header = f"from tests.pages import {', '.join(names)}"
    write(tmp_path / "tests" / "test_cart.py", header + "\n" + tests)
    seen = _seen(_python_facts, tmp_path)
    assert {k: v[0] for k, v in seen.items()} == {k: v[0] for k, v in _expected(seen, 17).items()}


def test_python_functions_that_name_each_other(tmp_path):
    write(tmp_path / "tests" / "test_a.py", "def a():\n    return b()\ndef b():\n    return a()\ndef c():\n    x = c()\n    return x\n"
          "def test_other():\n    cart = a()\n    d = c()\n    cart.check_total(3)\n    d.check()\n")
    assert _seen(_python_facts, tmp_path) == {"test_other": NONE}
