"""Checks a Kotlin or Java test makes with a library of its own: a screenshot (Roborazzi, Paparazzi), Spring's
WebTestClient and REST-assured. Such a test looked like one that checks nothing. Synthetic sources."""

from __future__ import annotations

from conftest import write

from assertiva.adapters.test_facts import _jvm_facts


def _facts(tmp_path):
    return {f.test_id.split("::")[-1]: f for f in _jvm_facts(tmp_path)}


def _oracles(tmp_path):
    return {name: (f.oracles, f.assertions) for name, f in _facts(tmp_path).items()}


def test_screenshots_in_kotlin(tmp_path):
    write(tmp_path / "app/src/test/x/ShotTest.kt", """package x
import app.cash.paparazzi.Paparazzi
class ShotTest {
  @get:Rule val shots = Paparazzi(deviceConfig = PIXEL_5)
  @Test fun roborazzi() { composeTestRule.onRoot().captureRoboImage("a.png") }
  @Test fun roborazziBlock() { captureRoboImage { Cart() } }
  @Test fun roborazziScreen() { captureScreenRoboImage() }
  @Test fun roborazziLast() { composeTestRule.onRoot().captureRoboLastImage(rule, "a.png") { press() } }
  @Test fun paparazzi() { shots.snapshot { Cart() } }
  @Test fun paparazziView() { shots.snapshot(view, name = "a") }
  @Test fun paparazziGif() { shots.gif(view) }
  @Test fun dropshots() { dropshots.assertSnapshot(view, "a") }
  @Test fun shot() { compareScreenshot(composeRule) }
  @Test fun selfie() { expectSelfie(cart()).toMatchDisk() }
  @Test fun withAValue() { composeTestRule.onRoot().captureRoboImage(); assertEquals(3, cart.total) }
  @Test fun onlyRecords() { composeTestRule.onRoot().captureRoboGif(rule, "a.gif") { press() } }
  @Test fun otherSnapshot() { val seen = state.snapshot(); store.gif(seen) }
}
""")
    facts = _facts(tmp_path)
    assert {n: (f.oracles, f.assertions) for n, f in facts.items()} == {
        **dict.fromkeys(("roborazzi", "roborazziBlock", "roborazziScreen", "roborazziLast", "paparazzi", "paparazziView", "paparazziGif", "dropshots", "shot", "selfie"),
                        (("SNAPSHOT",), 1)), "withAValue": (("SNAPSHOT", "VALUE"), 2), "otherSnapshot": ((), 0), "onlyRecords": ((), 0)}
    assert "SNAPSHOT_ONLY" in facts["roborazzi"].smells and "SNAPSHOT_ONLY" not in facts["withAValue"].smells


def test_a_screenshot_taken_by_a_helper(tmp_path):
    """The helper lives in the main sources of a module made for tests, as in multi-module Android projects."""
    write(tmp_path / "core/screenshot-testing/src/main/kotlin/x/util/Shots.kt", """package x.util
import com.github.takahirom.roborazzi.captureRoboImage
fun Rule.captureAll(name: String, body: () -> Unit) { devices.forEach { this.onRoot().captureRoboImage(name) } }
fun open(name: String) { launch(name) }
""")
    write(tmp_path / "feature/cart/src/test/kotlin/x/ShotTest.kt", """package x
import x.util.captureAll
import x.util.open
class ShotTest {
  @Test fun all() { composeTestRule.captureAll("cart") { Cart() } }
  @Test fun onlyOpens() { open("cart") }
}
""")
    assert _oracles(tmp_path) == {"all": (("HELPER",), 1), "onlyOpens": ((), 0)}


def test_only_a_module_made_for_tests_lends_its_main_sources(tmp_path):
    robot = "package x\n%sclass Robot { fun sees(n: Int) { assertTrue(n > 0) } }\n"
    test = "package x\nclass CartTest { @Test fun one() { button.performClick(); Robot().sees(3) } }"
    write(tmp_path / "app/src/test/kotlin/x/CartTest.kt", test)
    write(tmp_path / "core/src/main/kotlin/x/Robot.kt", robot % "import org.junit.Assert.assertTrue\n")
    assert _oracles(tmp_path) == {"one": ((), 0)}  # a product module
    (tmp_path / "core/src/main/kotlin/x/Robot.kt").unlink()
    write(tmp_path / "core-testing/src/main/kotlin/x/Robot.kt", robot % "")
    assert _oracles(tmp_path) == {"one": ((), 0)}  # nothing of a test library in it
    write(tmp_path / "core-testing/src/main/kotlin/x/Robot.kt", robot % "import org.junit.Assert.assertTrue\n")
    assert _oracles(tmp_path) == {"one": (("HELPER",), 1)}


def test_web_test_client(tmp_path):
    write(tmp_path / "src/test/java/x/CartTest.java", """package x;
class CartTest {
  @Test void status() { webTestClient.get().uri("/cart").exchange().expectStatus().isOk(); }
  @Test void statusNumber() { client.get().uri("/cart").exchange()
      .expectStatus()
      .isEqualTo(404); }
  @Test void body() { webTestClient.get().uri("/cart").exchange().expectBody(Cart.class).isEqualTo(cart); }
  @Test void path() {
    webTestClient.get().uri("/cart").exchange()
      .expectStatus().isOk()
      .expectBody()
      .jsonPath("$.total").isEqualTo(3)
      .jsonPath("$.name").value(startsWith("a;b"));
  }
  @Test void oneLine() { webTestClient.get().uri("/c").exchange().expectStatus().isOk().expectBody().jsonPath("$.total").isEqualTo(3); }
  @Test void there() { webTestClient.get().uri("/cart").exchange().expectBody().jsonPath("$.id").exists().jsonPath("$.name").isNotEmpty(); }
  @Test void anything() { webTestClient.get().uri("/cart").exchange().expectBody().xpath("/a").string(notNullValue()); }
  @Test void gone() { webTestClient.get().uri("/cart").exchange().expectBody().jsonPath("$.id").doesNotExist(); }
  @Test void json() { webTestClient.get().uri("/cart").exchange().expectBody().json("{}"); }
  @Test void header() { webTestClient.get().uri("/cart").exchange().expectHeader().contentType(JSON); }
  @Test void list() { webTestClient.get().uri("/carts").exchange().expectBodyList(Cart.class).hasSize(3).contains(cart); }
  @Test void consumed() { webTestClient.get().uri("/cart").exchange().expectBody(Cart.class).consumeWith(r -> assertThat(r.total()).isEqualTo(3)); }
  @Test void onlyReads() { var seen = webTestClient.get().uri("/cart").exchange().expectBody(Cart.class).returnResult(); }
  @Test void unfinished() { webTestClient.get().uri("/cart").exchange().expectStatus(); }
}""")
    write(tmp_path / "src/test/kotlin/x/CartKtTest.kt", """package x
class CartKtTest {
  @Test fun property() { webTestClient.get().uri("/cart").exchange().expectStatus().isOk }
  @Test fun typed() { webTestClient.get().uri("/cart").exchange().expectBody<Cart>().isEqualTo(cart) }
}""")
    seen, facts = _oracles(tmp_path), _facts(tmp_path)
    assert {n: set(o) for n, (o, _) in seen.items()} == {
        "status": {"STATUS_ONLY"}, "statusNumber": {"STATUS_ONLY"}, "body": {"VALUE"}, "path": {"STATUS_ONLY", "VALUE"}, "oneLine": {"STATUS_ONLY", "VALUE"},
        "there": {"EXISTENCE"}, "anything": {"EXISTENCE"}, "gone": {"VALUE"}, "json": {"VALUE"}, "header": {"VALUE"}, "list": {"VALUE"}, "consumed": {"VALUE"},
        "onlyReads": set(), "unfinished": set(), "property": {"STATUS_ONLY"}, "typed": {"VALUE"}}
    assert {n: seen[n][1] for n in ("status", "statusNumber", "path", "oneLine", "there", "list", "consumed")} == {
        "status": 1, "statusNumber": 1, "path": 3, "oneLine": 2, "there": 2, "list": 2, "consumed": 1}
    assert facts["path"].surfaces == ("RESPONSE_BODY", "RESPONSE_STATUS") and "HTTP" in facts["path"].boundaries


def test_rest_assured(tmp_path):
    write(tmp_path / "src/test/java/x/CartTest.java", """package x;
import static io.restassured.RestAssured.given;
class CartTest {
  @Test void status() { given().when().get("/cart").then().statusCode(200); }
  @Test void body() {
    given().body(cart).when().post("/cart")
      .then()
      .log().ifValidationFails()
      .assertThat()
      .statusCode(201)
      .body("total", equalTo(3), "name", is("a.b(c)"))
      .body("id", notNullValue());
  }
  @Test void header() { get("/cart").then().header("Location", "/cart/1").contentType(JSON); }
  @Test void schema() { get("/cart").then().body(matchesJsonSchemaInClasspath("cart.json")); }
  @Test void there() { get("/cart").then().body("id", notNullValue()); }
  @Test void extracted() { int total = get("/cart").then().statusCode(200).extract().path("total"); assertEquals(3, total); }
  @Test void spec() { get("/cart").then().spec(ok); }
  @Test void old() { given().expect().statusCode(200).body("total", equalTo(3)).when().get("/cart"); }
  @Test void onlyReads() { int total = given().body(cart).post("/cart").then().extract().path("total"); }
  @Test void onlyLogs() { given().body("total", cart).post("/cart").then().log().all(); }
  @Test void reactor() { service.save(cart).then().block(); }
}""")
    write(tmp_path / "src/test/kotlin/x/CartKtTest.kt", """package x
import io.restassured.module.kotlin.extensions.*
class CartKtTest {
  @Test fun blocks() {
    Given { body(cart) } When { post("/cart") } Then {
      statusCode(201)
      body("total", equalTo(3))
    }
  }
  @Test fun blocksOnlyRead() { val total: Int = Given { body(cart) } When { post("/cart") } Extract { path("total") } }
}""")
    seen, facts = _oracles(tmp_path), _facts(tmp_path)
    assert {n: (set(o), count) for n, (o, count) in seen.items()} == {
        "status": ({"STATUS_ONLY"}, 1), "body": ({"STATUS_ONLY", "VALUE", "EXISTENCE"}, 3), "header": ({"VALUE"}, 2), "schema": ({"VALUE"}, 1),
        "there": ({"EXISTENCE"}, 1), "extracted": ({"STATUS_ONLY", "VALUE"}, 2), "spec": ({"HELPER"}, 1), "old": ({"STATUS_ONLY", "VALUE"}, 2),
        "onlyReads": (set(), 0), "onlyLogs": (set(), 0), "reactor": (set(), 0), "blocks": ({"STATUS_ONLY", "VALUE"}, 2), "blocksOnlyRead": (set(), 0)}
    assert "HTTP" in facts["body"].boundaries and "HTTP" not in facts["reactor"].boundaries
    assert facts["body"].surfaces == ("RESPONSE_BODY", "RESPONSE_STATUS")


def test_a_helper_that_checks_with_these_libraries(tmp_path):
    write(tmp_path / "src/test/kotlin/x/CartTest.kt", """package x
class CartTest {
  private fun seesCart() { client.get().exchange().expectStatus().isOk() }
  private fun paid(r: Response) { r.then().statusCode(200) }
  @Test fun one() { seesCart() }
  @Test fun two() { paid(get("/x")) }
}""")
    assert _oracles(tmp_path) == {"one": (("HELPER",), 1), "two": (("HELPER",), 1)}


def test_a_check_inside_an_if_is_still_conditional(tmp_path):
    write(tmp_path / "src/test/java/x/CartTest.java", """package x;
class CartTest {
  @Test void sometimes() { if (ready) { get("/cart").then().statusCode(200); } }
  @Test void always() { if (ready) { assertEquals(3, total); } get("/cart").then().statusCode(200); }
}""")
    assert {n: "CONDITIONAL_ASSERTION" in f.smells for n, f in _facts(tmp_path).items()} == {"sometimes": True, "always": False}
