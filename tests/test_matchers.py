"""Matchers the readers did not know: Chai's style, Hamcrest, AssertJ, Kotest, Espresso and MockMvc, and the ones a project
writes. A test whose only check was one of them had no oracle. Synthetic sources."""

from __future__ import annotations

import pytest
from conftest import write

from assertiva.adapters.test_facts import _javascript_facts, _jvm_facts


def _js(tmp_path, body: str, **files):
    write(tmp_path / "test" / "cart.test.js", body)
    for name, text in files.items():
        write(tmp_path / "test" / f"{name}.js", text)
    return {f.test_id.split(" › ")[1]: f for f in _javascript_facts(tmp_path)}


def _one(tmp_path, check: str, header: str = ""):
    return _js(tmp_path, f"{header}\ntest('one', () => {{ button.click(); {check} }})\n")["one"]


@pytest.mark.parametrize("check, oracle", [
    ("expect(n()).to.equal(3)", "VALUE"), ("expect(n()).to.deep.equal({ a: 1 })", "VALUE"), ("expect(n()).to.be.true", "VALUE"),
    ("expect(n()).to.not.be.empty;", "VALUE"), ("expect(n()).to.be.above(3)", "VALUE"), ("expect(n()).to.be.a('string')", "VALUE"),
    ("expect(n()).to.exist", "EXISTENCE"), ("expect(n()).to.be.ok", "TRUTHY"), ("expect(list.length).to.be.above(0)", "EXISTENCE"),
    ("expect(res.status).to.equal(201)", "STATUS_ONLY"), ("expect(res).to.have.status(201)", "STATUS_ONLY"),
    ("expect(run).to.throw()", "BROAD_ERROR"), ("expect(run).to.throw(TypeError)", "SPECIFIC_ERROR"),
    ("expect(spy).to.have.been.calledOnce", "INTERACTION"), ("expect(spy).to.have.been.calledWith(3)", "INTERACTION"),
    ("expect(cart).to.be.validCart()", "VALUE"),  # a plugin's or the project's own
    ("n().should.equal(3)", "VALUE"), ("cart.total.should.not.be.null", "VALUE"), ("cart.should.exist", "EXISTENCE"),
    ("expect(n())\n    .to.equal(3)", "VALUE"),
])
def test_a_chai_check_is_an_oracle(tmp_path, check, oracle):
    fact = _one(tmp_path, check)
    assert (fact.oracles, fact.assertions, fact.smells) == ((oracle,), 1, ())


def test_a_chai_chain_with_two_checks_keeps_both(tmp_path):
    fact = _one(tmp_path, "expect(cart).to.exist.and.have.property('total', 3)")
    assert (fact.oracles, fact.assertions) == (("EXISTENCE", "VALUE"), 1)


@pytest.mark.parametrize("check", ["expect(n()).to.be", "expect(n()).to.equal", "expect(n())", "cart.should.be"])
def test_a_chain_that_never_reaches_a_check_is_not_an_oracle(tmp_path, check):
    fact = _one(tmp_path, check)
    assert fact.oracles == () and "ACTION_WITHOUT_CHECK" in fact.smells


def test_a_chai_check_can_be_a_tautology_or_conditional(tmp_path):
    assert "TAUTOLOGY" in _one(tmp_path, "expect(total).to.equal(total)").smells
    assert "TAUTOLOGY" in _one(tmp_path, "expect(true).to.equal(true)").smells
    assert "CONDITIONAL_ASSERTION" in _one(tmp_path, "if (ready) { n().should.equal(3) }").smells


MATCHERS = """expect.extend({
  toPass(received) { return { pass: true, message: () => 'ok' } },
  toBeCart: (received) => ({ pass: received.items.length > 0, message: () => 'no' }),
  toBeThere(received) { const pass = received !== undefined; return { pass, message: () => 'no' } },
  toSeemRight: function (received) { return { pass: Boolean(received), message: () => 'no' } },
  toBeEither(received) {
    if (received.total === 3) { return { pass: true, message: () => 'yes' } }
    return { pass: false, message: () => 'no' }
  },
})
"""


@pytest.mark.parametrize("matcher, oracle, smells", [
    ("toPass", "VALUE", ("VACUOUS_ASSERTION",)), ("toBeCart", "VALUE", ()), ("toBeThere", "EXISTENCE", ()),
    ("toSeemRight", "TRUTHY", ()), ("toBeEither", "VALUE", ()), ("toComeFromAPackage", "VALUE", ()),
])
def test_a_matcher_of_the_project_is_judged_by_what_it_compares(tmp_path, matcher, oracle, smells):
    test = f"test('one', () => {{ button.click(); expect(cart).{matcher}() }})\n"
    fact = _js(tmp_path, MATCHERS + test)["one"]
    assert (fact.oracles, fact.assertions, fact.smells) == ((oracle,), 1, smells)
    assert _js(tmp_path, test, matchers=MATCHERS)["one"] == fact  # registered in a setup file: it serves every test


def _jvm(tmp_path, body: str, suffix: str = "kt"):
    write(tmp_path / f"src/test/x/CartTest.{suffix}", body)
    return {f.test_id.split("::")[1]: f for f in _jvm_facts(tmp_path)}


@pytest.mark.parametrize("check, oracle", [
    ("assertThat(n(), equalTo(3))", "VALUE"), ('assertThat("the total", n(), hasTotal(3))', "VALUE"), ("assertThat(cart, isValidCart())", "VALUE"),
    ("assertThat(cart, notNullValue())", "EXISTENCE"), ("assertThat(cart, is(notNullValue()))", "EXISTENCE"),
    ("assertThat(res.statusCode(), is(200))", "STATUS_ONLY"),
    ("assertThat(items).contains(3)", "VALUE"), ("assertThat(cart).hasTotal(3)", "VALUE"), ("assertThat(cart)\n      .hasTotal(3)", "VALUE"),
    ('assertThat(cart).`as`("the cart").isValid()', "VALUE"), ("assertThat(cart).isNotNull()", "EXISTENCE"), ("assertThat(found).isPresent()", "EXISTENCE"),
    ("cart should beValid()", "VALUE"), ("cart shouldNot beEmpty()", "VALUE"), ('name shouldStartWith "a"', "VALUE"), ("cart.shouldBeValid()", "VALUE"),
    ("shouldThrowAny { run() }", "BROAD_ERROR"), ("shouldThrowExactly<CartError> { run() }", "SPECIFIC_ERROR"),
    ("onView(x).check(matches(hasItems(3)))", "VALUE"), ("onView(x).check(doesNotExist())", "VALUE"), ("onView(x).check(matches(isDisplayed()))", "EXISTENCE"),
    ('mvc.perform(get("/a")).andExpect(jsonPath("$.total").value(3))', "VALUE"), ('mvc.perform(get("/a")).andExpect(jsonPath("$.id").exists())', "EXISTENCE"),
    ('mvc.perform(get("/a")).andExpect(status().isOk())', "STATUS_ONLY"), ('mvc.perform(get("/a")).andExpect(validCart())', "VALUE"),
])
def test_a_jvm_matcher_is_an_oracle(tmp_path, check, oracle):
    fact = _jvm(tmp_path, f"class CartTest {{\n  @Test fun one() {{\n    button.performClick()\n    {check}\n  }}\n}}\n")["one"]
    assert (fact.oracles, fact.assertions, fact.smells) == ((oracle,), 1, ())


@pytest.mark.parametrize("line", [
    'assertThat(cart).`as`("the cart")', "if (shouldShowRationale()) press()", "check(ready)", "policy.shouldRetry(1)",
    'log("cart should beValid()")', "// assertThat(n(), equalTo(3))", "shouldNotThrowAny { run() }",
])
def test_what_only_looks_like_a_matcher_is_not_an_oracle(tmp_path, line):
    fact = _jvm(tmp_path, f"class CartTest {{\n  @Test fun one() {{\n    button.performClick()\n    {line}\n  }}\n}}\n")["one"]
    assert fact.oracles == () and "ACTION_WITHOUT_CHECK" in fact.smells


def test_a_java_chain_over_several_lines_is_one_check(tmp_path):
    fact = _jvm(tmp_path, """class CartTest {
  @Test void one() {
    button.performClick();
    assertThat(cart)
        .hasTotal(3)
        .isEqualTo(other);
    assertThat(items).contains(1).doesNotContain(2);
  }
}""", "java")["one"]
    assert (fact.oracles, fact.assertions, fact.smells) == (("VALUE",), 2, ())
