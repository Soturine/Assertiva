"""What the product has and no test looks at: any language, read from file names, manifests and anchored code markers.
Every project here is synthetic."""

import re

import pytest

from assertiva.kinds_of_test import KINDS, survey


def project(tmp_path, files):
    for rel, text in files.items():
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return {k["kind"]: k for k in survey(tmp_path, sorted(files))["kinds"]}


SCREEN = "package app\n\n@Composable\nfun CartScreen(cart: Cart) {\n    Text(cart.total)\n}\n"


def test_a_screen_no_test_looks_at_is_shown_with_the_question_and_options_of_its_stack(tmp_path):
    kinds = project(tmp_path, {"app/src/main/kotlin/CartScreen.kt": SCREEN,
                               "app/src/test/kotlin/CartTest.kt": "class CartTest {\n  @Test fun adds() { assertEquals(3, total) }\n}\n"})
    visual = kinds["VISUAL"]
    assert visual["status"] == "NOT_SEEN"
    assert (visual["count"], visual["where"]) == (1, ["app/src/main/kotlin/CartScreen.kt"])
    assert [o["stack"] for o in visual["options"]] == ["Android"]
    assert "Roborazzi" in visual["options"][0]["tools"] and "Paparazzi" in visual["options"][0]["tools"]
    assert visual["question"].endswith("?")
    assert {"UI_BEHAVIOR", "ACCESSIBILITY"} <= set(kinds)


@pytest.mark.parametrize("where, status", [
    ("app/src/test/kotlin/CartShotTest.kt", "SEEN"),
    ("app/build.gradle.kts", "DECLARED_ONLY"),
])
def test_a_tool_a_test_uses_is_not_the_same_as_one_only_declared(tmp_path, where, status):
    text = {"SEEN": "class CartShotTest {\n  @Test fun looks() { composeRule.onRoot().captureRoboImage() }\n}\n",
            "DECLARED_ONLY": 'plugins { id("io.github.takahirom.roborazzi") }\n'}[status]
    visual = project(tmp_path, {"app/src/main/kotlin/CartScreen.kt": SCREEN, where: text})["VISUAL"]
    assert visual["status"] == status
    assert visual["evidence"][0]["file"] == where


# one product per stack: what it has, and the kind it must raise
HAS = [
    ("VISUAL", "Web", {"src/Cart.tsx": "export function Cart() {\n  return <p>total</p>\n}\n"}),
    ("VISUAL", "Web", {"shop/templates/cart.html": "<p>{{ total }}</p>\n"}),
    ("VISUAL", "Apple", {"Sources/CartView.swift": "struct CartView: View {\n  var body: some View { Text(\"a\") }\n}\n"}),
    ("ACCESSIBILITY", "Flutter", {"lib/cart.dart": "class Cart extends StatelessWidget {\n}\n"}),
    ("UI_BEHAVIOR", ".NET", {"Views/Cart.xaml": "<Window/>\n"}),
    ("HTTP_API", "Python", {"shop/api.py": "@router.post(\"/orders\")\ndef create(order): ...\n"}),
    ("HTTP_API", "JVM", {"src/main/java/Orders.java": "class Orders {\n  @PostMapping(\"/orders\")\n  Order create() { return null; }\n}\n"}),
    ("HTTP_API", "JavaScript", {"src/server.js": "app.get('/orders', list)\n"}),
    ("HTTP_API", "Go", {"main.go": "func main() {\n\tmux.HandleFunc(\"/orders\", list)\n}\n"}),
    ("HTTP_API", "Rust", {"src/main.rs": "let app = Router::new()\n    .route(\"/orders\", get(list));\n"}),
    ("HTTP_API", ".NET", {"Orders.cs": "class Orders {\n  [HttpGet(\"orders\")]\n  public string List() => \"\";\n}\n"}),
    ("HTTP_API", "PHP", {"routes/web.php": "<?php\nRoute::get('/orders', [Orders::class, 'index']);\n"}),
    ("HTTP_API", "Ruby", {"config/routes.rb": "Rails.application.routes.draw do\n  resources :orders\nend\n"}),
    ("HTTP_API", "Elixir", {"lib/shop_web/router.ex": "scope \"/\" do\n  get \"/orders\", OrderController, :index\nend\n"}),
    ("API_CONTRACT", "Any", {"api/openapi.yaml": "openapi: 3.1.0\n"}),
    ("API_CONTRACT", "Any", {"proto/orders.proto": "service Orders {\n}\n"}),
    ("DATABASE", "Go", {"go.mod": "module shop\n\nrequire github.com/jackc/pgx/v5 v5.7.0\n", "main.go": "package main\n"}),
    ("DATABASE", "Python", {"pyproject.toml": "[project]\nname = \"shop\"\ndependencies = [\"psycopg[binary]>=3\"]\n"}),
    ("MIGRATION", "Python", {"shop/migrations/0002_total.py": "class Migration: ...\n"}),
    ("MIGRATION", "JVM", {"src/main/resources/db/migration/V2__total.sql": "ALTER TABLE orders ADD total int;\n"}),
    ("MESSAGING", "JVM", {"pom.xml": "<artifactId>spring-kafka</artifactId>\n"}),
    ("ACCESS_CONTROL", "JVM", {"src/main/java/Admin.java": "class Admin {\n  @PreAuthorize(\"hasRole('ADMIN')\")\n  void wipe() {}\n}\n"}),
    ("ACCESS_CONTROL", "Ruby", {"app/controllers/orders_controller.rb": "class OrdersController\n  before_action :authenticate_user!\nend\n"}),
    ("UNTRUSTED_INPUT", "C and C++", {"src/packet.c": "int packet_decode(const uint8_t *data, size_t size)\n{\n  return 0;\n}\n"}),
    ("UNTRUSTED_INPUT", "Rust", {"src/lib.rs": "pub fn parse_header(input: &[u8]) -> Header {\n}\n"}),
    ("CONCURRENCY", "Go", {"cache.go": "type Cache struct {\n\tmu sync.RWMutex\n}\n"}),
    ("COMMAND_LINE", "Python", {"shop/cli.py": "parser = argparse.ArgumentParser()\n"}),
    ("COMMAND_LINE", "Rust", {"src/main.rs": "#[derive(Debug, Parser)]\nstruct Args {}\n"}),
    ("INFRASTRUCTURE", "Terraform", {"infra/main.tf": "resource \"aws_s3_bucket\" \"a\" {}\n"}),
    ("INFRASTRUCTURE", "Helm and Kubernetes", {"charts/shop/Chart.yaml": "name: shop\n"}),
    ("DATA_PIPELINE", "dbt", {"dbt_project.yml": "name: shop\n"}),
    ("AI_MODEL", "Python", {"requirements.txt": "scikit-learn==1.7\n"}),
    ("FIRMWARE", "Any", {"platformio.ini": "[env:uno]\n", "src/main.cpp": "void loop() {}\n"}),
    ("SMART_CONTRACT", "Any", {"contracts/Shop.sol": "contract Shop {\n}\n"}),
    ("TRANSLATION", "Any", {"app/src/main/res/values-pt/strings.xml": "<resources/>\n", "app/src/main/res/values/strings.xml": "<resources/>\n"}),
]


@pytest.mark.parametrize("kind, stack, files", HAS, ids=[f"{k}-{s}-{next(iter(f))}" for k, s, f in HAS])
def test_what_a_product_has_is_seen_in_any_language(tmp_path, kind, stack, files):
    found = project(tmp_path, files)[kind]
    assert found["status"] == "NOT_SEEN" and found["where"]
    assert stack in [o["stack"] for o in found["options"]] and all(o["tools"] for o in found["options"])


# the same kinds, each with a test that looks at it
SEEN = [
    ("HTTP_API", "tests/test_orders.py", "def test_it(client):\n    assert client.post('/orders').status_code == 201\n"),
    ("HTTP_API", "orders_test.go", "rec := httptest.NewRecorder()\n"),
    ("HTTP_API", "spec/requests/orders_spec.rb", "RSpec.describe 'orders', type: :request do\n  get '/orders'\nend\n"),
    ("ACCESS_CONTROL", "tests/AdminTest.php", "$this->get('/admin')->assertForbidden();\n"),
    ("ACCESS_CONTROL", "tests/admin.test.ts", "expect(res.status).toBe(403)\n"),
    ("DATABASE", "src/test/java/OrdersIT.java", "@Container PostgreSQLContainer<?> db;\nimport org.testcontainers.containers.*;\n"),
    ("MIGRATION", "tests/test_migrations.py", "def test_total_is_kept(alembic_runner):\n    alembic_runner.migrate_up_to('2')\n"),
    ("UNTRUSTED_INPUT", "parser_test.go", "func FuzzParse(f *testing.F) {}\n"),
    ("UNTRUSTED_INPUT", "tests/test_parser.py", "from hypothesis import given\n"),
    ("CONCURRENCY", ".github/workflows/ci.yml", "      - run: go test -race ./...\n"),
    ("COMMAND_LINE", "tests/cli.rs", "let mut cmd = assert_cmd::Command::cargo_bin(\"shop\");\n"),
    ("INFRASTRUCTURE", "tests/bucket.tftest.hcl", "run \"plan\" {}\n"),
    ("AI_MODEL", "evals/promptfooconfig.yaml", "description: promptfoo\n"),
    ("ACCESSIBILITY", "e2e/cart.spec.ts", "import AxeBuilder from '@axe-core/playwright'\n"),
    ("VISUAL", "test/cart_test.dart", "await expectLater(find.byType(Cart), matchesGoldenFile('cart.png'));\n"),
    ("UI_BEHAVIOR", ".maestro/cart.yaml", "appId: shop\n---\n- tapOn: Buy\n"),
]


@pytest.mark.parametrize("kind, test_file, text", SEEN, ids=[f"{k}-{f}" for k, f, _ in SEEN])
def test_a_test_of_the_kind_is_seen_in_any_language(tmp_path, kind, test_file, text):
    has = {rel: body for k, _, files in HAS if k == kind for rel, body in files.items()}
    found = project(tmp_path, {**has, test_file: text})[kind]
    assert found["status"] == "SEEN", found
    assert found["evidence"][0]["file"] == test_file


@pytest.mark.parametrize("files", [
    {"src/sum.py": "def total(items):\n    return sum(items)\n", "tests/test_sum.py": "def test_sum():\n    assert total([1]) == 1\n"},
    # in a comment, a string, a test, an example or a vendored copy: not something this product has
    {"src/doc.py": '"""\n@router.post("/orders")\n"""\nTEXT = "@router.post(\'/orders\')"\n# @router.post("/orders")\n'},
    {"tests/fake_server.py": "@app.get('/orders')\ndef orders(): ...\n"},
    {"examples/web/src/Cart.tsx": "export function Cart() {\n  return <p>total</p>\n}\n"},
    {"vendor/lib/server.go": "mux.HandleFunc(\"/a\", b)\n"},
    {"tests/fixtures/app/package.json": '{"dependencies": {"pg": "8"}}'},
    # a client of someone else's API declares no route (Retrofit)
    {"src/main/kotlin/Api.kt": "interface Api {\n  @GET(\"orders\")\n  suspend fun orders(): List<Order>\n}\n"},
    {"src/main/kotlin/Api.kt": "interface Api {\n  @GET\n  suspend fun orders(@Url url: String): Order\n}\n"},
    # a message format is not a service; one language is not a translation
    {"proto/settings.proto": "message Settings {\n}\n"},
    {"app/src/main/res/values/strings.xml": "<resources/>\n"},
    {"app/src/main/res/values/strings.xml": "<resources/>\n", "lib/l10n/app_en.arb": "{}"},
], ids=["plain", "text", "test double", "example", "vendored", "fixture", "client", "client with a computed address", "message", "one language", "English twice"])
def test_what_the_product_does_not_have_is_not_raised(tmp_path, files):
    assert project(tmp_path, files) == {}


def test_a_java_package_called_samples_is_the_product(tmp_path):
    kinds = project(tmp_path, {"src/main/java/org/example/samples/Orders.java": "class Orders {\n  @GetMapping(\"/orders\")\n  void list() {}\n}\n",
                               "src/test/java/org/example/samples/OrdersTests.java": "@Autowired MockMvc mvc;\n"})
    assert kinds["HTTP_API"]["status"] == "SEEN"


def test_a_word_in_the_product_is_not_a_test(tmp_path):
    kinds = project(tmp_path, {"shop/api.py": "@router.post(\"/orders\")\ndef create(order):\n    raise HTTPException(403)\n",
                               "shop/deps.py": "permission_classes = [IsAdmin]\n"})
    assert kinds["ACCESS_CONTROL"]["status"] == "NOT_SEEN"


def test_a_workflow_or_an_agent_tool_named_like_a_test_is_not_one(tmp_path):
    kinds = project(tmp_path, {"cache.go": "type Cache struct {\n\tmu sync.Mutex\n}\n", "web/Cart.tsx": "export const Cart = () => <p>total</p>\n",
                               ".github/workflows/run_tests.yml": "concurrency:\n  group: ci\n",
                               ".claude/skills/browser/tests/page.md": "npx playwright test\n"})
    assert kinds["CONCURRENCY"]["status"] == kinds["UI_BEHAVIOR"]["status"] == "NOT_SEEN"


def test_a_specification_or_a_word_in_the_text_is_not_a_test(tmp_path):
    kinds = project(tmp_path, {"shop/parser.py": "def parse_order(text): ...\n", "specs/orders/openapi.yaml": "openapi: 3.1.0\n",
                               "specs/orders/plan.md": "schemathesis run\n", "tests/cases/first.json": '{"hypothesis": "the total is wrong"}'})
    assert kinds["UNTRUSTED_INPUT"]["status"] == kinds["API_CONTRACT"]["status"] == "NOT_SEEN"


@pytest.mark.parametrize("text, status", [("trace the brace", "NOT_SEEN"), ("ConcurrentAccess", "SEEN"), ("-race", "SEEN")])
def test_a_name_counts_where_a_word_starts(tmp_path, text, status):
    kinds = project(tmp_path, {"cache.go": "type Cache struct {\n\tmu sync.Mutex\n}\n", "cache_test.go": f"// {text}\n"})
    assert kinds["CONCURRENCY"]["status"] == status


def test_a_project_without_tests_still_gets_an_answer(tmp_path):
    files = {"main.go": "func main() {\n\tmux.HandleFunc(\"/orders\", list)\n}\n"}
    (tmp_path / "main.go").write_text(files["main.go"], encoding="utf-8")
    view = survey(tmp_path, ["main.go", "gone.go"])
    assert view["test_files"] == 0 and [k["kind"] for k in view["kinds"]] == ["HTTP_API"]
    assert view["not_read"] == 1  # listed and not there: counted, never silent


def test_rust_tests_inside_the_product_file_count(tmp_path):
    kinds = project(tmp_path, {"src/lib.rs": "pub fn parse_header(input: &[u8]) -> Header {\n}\n\n#[cfg(test)]\nmod tests {\n  proptest! { }\n}\n"})
    assert kinds["UNTRUSTED_INPUT"]["status"] == "SEEN"


def test_long_lines_and_deep_nesting_end_quickly(tmp_path):
    files = {f"src/f{i}.{ext}": text for i, (ext, text) in enumerate(
        (ext, body) for ext in ("java", "c", "tsx", "py", "go", "kt", "cs", "rs", "swift", "php", "rb", "sol")
        for body in ("public static " * 20_000, "a" * 200_000, " " * 200_000, "((" * 100_000, "x, " * 60_000 + "\n" * 60_000))}
    import time

    started = time.perf_counter()
    project(tmp_path, files)
    assert time.perf_counter() - started < 20


def test_every_kind_has_a_question_and_options_and_no_dead_pattern():
    assert len({k.id for k in KINDS}) == len(KINDS) >= 15
    for kind in KINDS:
        assert kind.question.endswith("?") and kind.has and kind.options
        names = [*kind.tools.split("|"), *(kind.words.split("|") if kind.words else ())]
        assert all(name.strip("! ") and name == name.lower() for name in names), kind.id
        assert kind.pattern is None or not re.search(kind.pattern, "")
    raised = {k for k, _, _ in HAS}
    assert raised == {k.id for k in KINDS}  # a kind nobody exercises here is one nobody checked


# --- in the audit and its report ----------------------------------------------------------------

def _audited(tmp_path):
    from assertiva.audit import run_audit

    root = tmp_path / "shop"
    (root / "shop").mkdir(parents=True)
    (root / "tests").mkdir()
    (root / "shop" / "cli.py").write_text("import argparse\n\nparser = argparse.ArgumentParser()\n", encoding="utf-8")
    (root / "shop" / "api.py").write_text("@router.post('/orders')\ndef create(order): ...\n", encoding="utf-8")
    (root / "tests" / "test_api.py").write_text("def test_it(client):\n    assert client.post('/orders').json() == {}\n", encoding="utf-8")
    return run_audit(root)


def test_the_audit_carries_the_survey_without_a_finding_or_a_status(tmp_path):
    report = _audited(tmp_path)
    assert {k["kind"]: k["status"] for k in report["test_kinds"]["kinds"]} == {"HTTP_API": "SEEN", "COMMAND_LINE": "NOT_SEEN"}
    assert not [f for f in report["findings"] if "KIND" in f["code"] or "COMMAND_LINE" in str(f)]


def test_the_page_suggests_the_kinds_not_seen_and_names_the_others(tmp_path):
    from assertiva.report_html import _R, _test_kinds

    page = _test_kinds(_R(_audited(tmp_path), "pt-BR"))
    assert "raw-text" not in page  # every engine sentence has its translation
    assert "O comando instalado aceita" in page and "shop/cli.py" in page and "CliRunner" in page
    assert page.count('class="run"') == 1  # the kind a test already looks at is named, not suggested
    assert "Requisições HTTP" in page
    assert _test_kinds(_R({"test_kinds": {"kinds": []}}, "pt-BR")) == _test_kinds(_R({}, "pt-BR")) == ""


def test_every_question_and_note_is_translated():
    from assertiva.kinds_of_test import HOW, NOTE
    from assertiva.report_html import narrate
    from assertiva.report_i18n import UI

    for text in (HOW, NOTE, *(k.question for k in KINDS)):
        pair = narrate(text)
        assert pair and pair[0] == text and pair[1] != text, text
    assert {"test-kind." + k.id for k in KINDS} <= set(UI)
    prose = re.compile(r"(?<![\w-])(?:the|an?|or|with|and|of|by|that|one|own|on|in|without)(?![\w-])")
    assert not [t for k in KINDS for t in k.options.values() if prose.search(t) and not narrate(t)]  # names stay as they are
