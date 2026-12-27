"""What the product has and no test looks at: a screen no test compares, a route no test calls, a migration no test runs.

Works for any language, with or without tests: the product side comes from file names, dependency manifests and code
markers at the start of a line; the test side from what test files, API collections and CI steps name. Each kind says
what a test of that kind would answer, so the agent starts from the question and not from a tool, and lists a few
maintained options for the stack as a starting point (references/TEST_KINDS.md has when each one fits).

The result is INFERRED and is not a finding: it changes no status and no gate. NOT_SEEN means that nothing known here
was seen, not that the product is unprotected or that it needs the test: a library of its own, a check outside the
repository or a deliberate choice look the same. SEEN means that a test names the kind, not that it is enough.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .workspace import is_link

MAX_BYTES = 1_000_000
MAX_SHOWN = 3
FILES, DEPENDENCIES = "files", "dependencies"
_M = re.MULTILINE

# not the product's own code, nor its own tests
_ASIDE = frozenset({"node_modules", "vendor", "third_party", "thirdparty", "third-party", "site-packages", "venv", ".venv", "pods", "carthage", "dist",
                    "example", "examples", "sample", "samples", "docs", "doc", "fixtures", "__fixtures__", "testdata", "test-fixtures", "generated"})
_OWN = frozenset({".github", ".circleci", ".maestro"})
_DOCUMENT = re.compile(r"\.(?:md|mdx|rst|adoc|txt|html?|csv|pdf)$|(?:^|/)specs?/.*\.(?:ya?ml|json|jsonl)$", re.I)  # `specs/` may hold the specification
_TEST = re.compile(
    r"(?:^|/)(?:tests?|__tests__|specs?|e2e|cypress|\.maestro|evals?|features|androidtest\w*|[a-z]+test|testfixtures)/"
    r"|(?:^|/)test_[^/]*\.\w+$|(?:^|/)conftest\.py$|[._-](?:test|tests|spec|specs|cy|e2e)\.\w+$|(?:^|/)promptfooconfig\.\w+$"
    r"|\.(?:feature|hurl|bru|bats|robot|tftest\.hcl|tftest\.json|t\.sol)$", re.I)
_TEST_CASED = re.compile(r"(?:Tests?|Spec|IT)\.(?:java|kt|kts|cs|fs|vb|swift|php|scala|groovy|dart|cpp|cc|m|mm)$")
_CI = re.compile(r"^\.github/workflows/[^/]+\.ya?ml$|^\.gitlab-ci\.yml$|^\.circleci/config\.yml$|^azure-pipelines[^/]*\.yml$|^bitbucket-pipelines\.yml$"
                 r"|(?:^|/)(?:Jenkinsfile|Makefile|makefile|justfile|Taskfile\.ya?ml|Rakefile|tox\.ini|noxfile\.py)$")
_DBT_TESTS = re.compile(r"(?:^|/)models/.*\.ya?ml$")
# manifest name -> the stack its dependencies belong to
_MANIFESTS = [(re.compile(pattern), stack) for pattern, stack in (
    (r"^(?:pyproject\.toml|setup\.(?:cfg|py)|Pipfile|environment\.ya?ml|requirements[^/]*\.(?:txt|in))$", "Python"),
    (r"^(?:package|deno)\.jsonc?$", "JavaScript"), (r"^(?:pom\.xml|.*\.gradle(?:\.kts)?|.*\.versions\.toml|build\.sbt)$", "JVM"), (r"^go\.mod$", "Go"),
    (r"^Cargo\.toml$", "Rust"), (r"^(?:.*\.(?:cs|fs|vb)proj|Directory\.(?:Packages|Build)\.props|packages\.config)$", ".NET"),
    (r"^(?:Gemfile|.*\.gemspec)$", "Ruby"), (r"^composer\.json$", "PHP"), (r"^mix\.exs$", "Elixir"), (r"^pubspec\.yaml$", "Flutter"),
    (r"^(?:Package\.swift|Podfile|Cartfile)$", "Apple"), (r"^(?:CMakeLists\.txt|conanfile\.(?:txt|py)|vcpkg\.json|meson\.build)$", "C and C++"),
)]
_CODE = frozenset((".py .js .mjs .cjs .jsx .ts .mts .cts .tsx .java .kt .kts .scala .groovy .cs .fs .vb .go .rs .php .rb .ex .exs .swift .m .mm .dart .c .h .cc .cpp "
         ".hpp .sol .lua .sh .bats .proto .hurl .bru .feature .robot .yaml .yml .json .hcl .toml .xml .txt .ini .cfg .zig .nim .jl .r .hs .ml .clj .erl").split())
_RUST_TESTS = "#[cfg(test)]"
_DOCSTRING = re.compile(r'("""|\'\'\').*?\1', re.S)


@dataclass(frozen=True)
class Kind:
    id: str
    question: str
    # (stack, where, pattern): where is FILES (a path), DEPENDENCIES (a manifest; stack "" is the manifest's own) or
    # the extensions of the source files the pattern is read in
    has: tuple[tuple[str, str, str], ...]
    # names in lower case, found where they start a word ("!": and end one); regular expressions over every test of a
    # large project took minutes
    tools: str  # valid in a test, a CI step or a manifest
    options: dict[str, str]  # stack -> maintained tools to start from
    words: str = ""  # what only means the kind inside a test
    pattern: str | None = None  # the same, when a name is not enough
    languages: bool = False  # the pattern's group is a language: it takes two


_WEB_CODE = ".js .mjs .cjs .ts .mts .cts"
_C_CODE = ".c .cc .cpp .h .hpp"
_SCREENS = (
    ("Android", FILES, r"(?:^|/)res/layout[^/]*/[^/]+\.xml$"),
    ("Android", ".kt", r"^[ \t]*@Composable\b"),
    ("Web", FILES, r"\.(?:vue|svelte|astro|erb|haml|slim|twig|jsp|ftl|heex|leex|cshtml|razor|blade\.php|component\.html)$|(?:^|/)templates/.*\.html?$"),
    ("Web", ".jsx .tsx", r"(?:\breturn|=>)[ \t]*\(?\s{0,80}<[A-Za-z>]"),
    ("Apple", FILES, r"\.(?:storyboard|xib)$"),
    ("Apple", ".swift", r"^[ \t]*(?:\w+ ){0,3}struct \w+[^\n{]{0,120}:[^\n{]{0,80}\bView\b"),
    ("Flutter", ".dart", r"\bextends (?:Stateless|Stateful|Hook|Consumer)\w*Widget\b"),
    (".NET", FILES, r"\.a?xaml$"),
    ("JVM", ".java .kt", r"\bextends (?:JFrame|JPanel|JDialog|javafx\.application\.Application)\b|^import javafx\."),
    ("Qt", FILES, r"\.(?:qml|ui)$"),
    ("Qt", ".py", r"^(?:from|import) (?:PyQt|PySide)\d"),
)
_INPUT = r"(?i:parse(?!_?(?:arg|opt|cli|command))|decode|deseriali[sz]e|unmarshal|tokeni[sz]e)"
_QUEUES = (r"kafka|rabbitmq|\bamqp|\bpika\b|celery|dramatiq|bullmq|sidekiq|\bsqs\b|pubsub|\bnats\b|nats-|masstransit|nservicebus|activemq|pulsar|"
           r"\bmqtt|paho|\bbroadway\b|spring-amqp")

KINDS: tuple[Kind, ...] = (
    Kind("ACCESS_CONTROL", "Is someone without the right refused, and does each role reach only what is its own?",
         (("JVM", ".java .kt", r"^[ \t]*@(?:PreAuthorize|PostAuthorize|Secured|RolesAllowed)\b|\bSecurityFilterChain\b"),
          ("Python", ".py", r"^[ \t]*@(?:login_required|permission_required|user_passes_test|jwt_required|permission_classes|requires_auth)\b"
                            r"|^[ \t]*permission_classes[ \t]*=|\bDepends\([ \t]*(?:get_)?current_"),
          (".NET", ".cs", r"^[ \t]*\[Authorize\b|\.RequireAuthorization\("),
          ("JavaScript", _WEB_CODE, r"^[ \t]*@UseGuards\(|\bpassport\.authenticate\(|\b(?:requireAuth|ensureAuthenticated|isAuthenticated)\b"),
          ("Ruby", ".rb", r"^[ \t]*before_action :(?:authenticate|authorize|require_)|^[ \t]*(?:load_and_authorize_resource|authorize) "),
          ("PHP", ".php", r"middleware\([ \t]*\[?['\"]auth|\$this->authorize\(|\bGate::"),
          ("Go", ".go", r"(?i:\b(?:auth|jwt)middleware|\brequireauth)"),
          ("Elixir", ".ex", r"^[ \t]*plug :(?:require_|ensure_)\w*auth")),
         "withmockuser|authmatrix|autorize!",
         {"Any": "the project's own HTTP test client, one case per role and per owner (OWASP authorization matrix)"},
         "forbidden|unauthorized|unauthorised|unauthenticated|permission denied|permission_denied|permissiondenied|access denied|access_denied|"
         "accessdenied|not authorized|not_authorized|notauthorized|without_permission|without permission|login_url|assertforbidden|isforbidden|403!|"
         "401!"),
    Kind("HTTP_API", "Does a real request get the right status, body and error, through routing, validation and serialization?",
         (("Python", ".py", r"^[ \t]*@\w+(?:\.\w+){0,3}\.(?:get|post|put|patch|delete|route)\([ \t]*(?:['\"]/|$)|^[ \t]*(?:re_)?path\(r?['\"]"),
          ("JVM", ".java .kt", r"^[ \t]*@(?:Get|Post|Put|Patch|Delete|Request)Mapping\b|^[ \t]*@Path\(\"[^\"\n]*\"\)[ \t]*$|^[ \t]*routing[ \t]*\{|\bfun Route\."),
          ("JavaScript", _WEB_CODE, r"^[ \t]*(?:\w+\.){0,2}(?:app|router|server|fastify|api|routes?)\.(?:get|post|put|patch|delete)\([ \t]*['\"`]/|^[ \t]*@(?:Get|Post|Put|Patch|Delete)\("),
          ("JavaScript", FILES, r"(?:^|/)app/.*/route\.[jt]s$|(?:^|/)pages/api/.*\.[jt]s$"),
          ("Go", ".go", r"\.(?:HandleFunc|Handle)\([ \t]*\"|^[ \t]*\w+\.(?:GET|POST|PUT|PATCH|DELETE|Get|Post|Put|Patch|Delete)\([ \t]*\"/"),
          ("Rust", ".rs", r"\.route\([ \t]*\"/|^[ \t]*#\[(?:get|post|put|patch|delete)\(\""),
          (".NET", ".cs", r"^[ \t]*\[Http(?:Get|Post|Put|Patch|Delete)\b|\.Map(?:Get|Post|Put|Patch|Delete)\("),
          ("PHP", ".php", r"^[ \t]*Route::(?:get|post|put|patch|delete|resource|apiResource)\(|^[ \t]*#\[Route\("),
          ("Ruby", FILES, r"(?:^|/)config/routes\.rb$"),
          ("Ruby", ".rb", r"^[ \t]*(?:get|post|put|patch|delete) ['\"]/[^\n]* do\b"),
          ("Elixir", ".ex", r"^[ \t]*(?:get|post|put|patch|delete|resources) \"/"),
          ("Apple", ".swift", r"^[ \t]*(?:app|routes?|api)\.(?:get|post|put|patch|delete)\(")),
         "mockmvc|testresttemplate|webtestclient|resttestclient|restassured|rest-assured|supertest|httptest|webapplicationfactory|rack/test|rack-test|"
         "rack::test|schemathesis|dredd|karate|tavern|newman|postman|axum-test|axum_test|hurl!|bruno!|xctvapor|vaportesting|starlette.testclient|"
         "testapplication",
         {"Python": "FastAPI/Starlette TestClient, Django test Client, Flask test_client, Schemathesis",
          "JVM": "MockMvc, WebTestClient, RestTestClient, REST-assured, Ktor testApplication", "JavaScript": "Supertest, Fastify inject, Playwright APIRequestContext",
          "Go": "net/http/httptest", "Rust": "axum + tower oneshot, actix_web::test, axum-test", ".NET": "WebApplicationFactory (Microsoft.AspNetCore.Mvc.Testing)",
          "PHP": "Laravel HTTP tests, Symfony WebTestCase", "Ruby": "Rails integration tests, RSpec request specs, rack-test", "Elixir": "Phoenix.ConnTest",
          "Apple": "VaporTesting", "Any": "Hurl, Bruno, Schemathesis"},
         "test_client|apiclient|conncase|actix_web::test|webtestcase|spec/requests/|type: :request|request(app|.inject({|oneshot(",
         r"\bTestClient\(|\w*[cC]lient\.(?:get|post|put|patch|delete|request)\(|\brequest\.(?:get|post|put|patch|delete)\(|->(?:get|post|put|patch|delete)(?:Json)?\(|"
         r"^[ \t]*(?:get|post|put|patch|delete)[ (]['\"/:]|\bfetch\(|^(?:GET|POST|PUT|PATCH|DELETE) |\brequests\.(?:get|post|put|patch|delete)\("),
    Kind("API_CONTRACT", "Does the service still answer as its published contract says, and does a change break who calls it?",
         (("Any", FILES, r"(?:^|/)[^/]*(?:openapi|swagger|asyncapi)[^/]*\.(?:ya?ml|json)$|\.(?:graphqls|wsdl)$|(?:^|/)schema\.(?:graphql|gql)$"),
          ("Any", ".proto", r"^[ \t]*service \w+")),
         "schemathesis|dredd|oasdiff|openapi-diff|pact!|pact-|pactum|pactflow|contract-verifier|spring-cloud-contract|specmatic|microcks|buf breaking|"
         "buf lint|graphql-inspector|jest-openapi|chai-openapi|openapi-core|openapi_core|openapi-response|openapi-request|openapi-validator|openapi4j|"
         "swagger-request-validator|assert_schema_conform|assert_response_schema_conform",
         {"Any": "Schemathesis, Specmatic, oasdiff (OpenAPI), Pact, Buf (Protobuf), GraphQL Inspector, Microcks (AsyncAPI)"}),
    Kind("DATABASE", "Do the queries, constraints and transactions work on the same database engine and version as in production?",
         (("", DEPENDENCIES,
           r"(?i:\bpsycopg|asyncpg|pymysql|mysqlclient|sqlalchemy|sqlmodel|pymongo|\"(?:pg|mysql2?|mongoose|mongodb|knex|typeorm|sequelize|prisma|drizzle-orm|better-sqlite3)\"|@prisma/client|"
           r"org\.postgresql|mysql-connector|mariadb-java|hibernate|starter-data-(?:jpa|jdbc|mongodb|r2dbc)|androidx[.-]room|room-runtime|sqldelight|\bjooq\b|mybatis|\bjdbi|"
           r"npgsql|entityframeworkcore|\bdapper\b|['\"](?:pg|mysql2|sqlite3|activerecord|rails|mongoid)['\"]|doctrine/|laravel/framework|lib/pq|jackc/pgx|gorm\.io|go-sql-driver|mongo-driver|"
           r"^sqlx\b|^diesel\b|^sea-orm\b|:ecto_sql|:postgrex|\bGRDB\b|\bsqflite\b|\bdrift:|libpqxx)"),),
         "testcontainers|datajpatest|inmemorydatabasebuilder|embedded-postgres|embeddedpostgres|embedded_postgres|zonky|pytest-postgresql|"
         "pytest_postgresql|pytest-mysql|pytest-docker|dockertest|pglite|sqlx::test|refreshdatabase|databasetransactions|database_cleaner|"
         "databasecleaner|respawn!|pgtap!",
         {"Any": "Testcontainers, a service container in CI", "Python": "Testcontainers, pytest-postgresql, pytest-django with the real engine", "Go": "Testcontainers, dockertest",
          "JVM": "Testcontainers, Spring Boot @DataJpaTest without the replaced database, Room on a device or Robolectric", "JavaScript": "Testcontainers, PGlite",
          "Rust": "Testcontainers, sqlx::test", ".NET": "Testcontainers, Respawn", "Elixir": "Ecto SQL Sandbox", "Flutter": "drift NativeDatabase.memory, sqflite_common_ffi"},
         "django_db|datacase!|transactiontestcase|use_transactional|database_url|postgres://|postgresql://|mysql://|mongodb://|create_engine("),
    Kind("MIGRATION", "Does an existing database reach the new version with its data intact, and come back when that is promised?",
         (("Python", FILES, r"(?:^|/)migrations/\d[^/]*\.py$|(?:^|/)(?:alembic|migrations)/versions/[^/]+\.py$"), ("Ruby", FILES, r"(?:^|/)db/migrate/[^/]+\.rb$"),
          ("JVM", FILES, r"(?:^|/)db/(?:migration|changelog)/.+|(?:^|/)[VU]\d[^/]*__[^/]*\.sql$"),
          ("Android", ".kt .java", r"\bAutoMigration\(|\bMigration\([ \t]*\d+[ \t]*,|\bextends Migration\b"),
          (".NET", FILES, r"(?:^|/)Migrations/\d{8,}_[^/]+\.cs$"), ("PHP", FILES, r"(?:^|/)database/migrations/[^/]+\.php$|(?:^|/)migrations/Version\d+\.php$"),
          ("Elixir", FILES, r"(?:^|/)priv/[^/]+/migrations/[^/]+\.exs$"),
          ("Any", FILES, r"\.(?:up|down)\.sql$|(?:^|/)(?:migrations?|prisma/migrations)/(?:[^/]+/)?[^/]*\d[^/]*\.(?:sql|[jt]s)$|(?:^|/)migrations/\d[^/]*/migration\.sql$")),
         "migrationtesthelper|pytest-alembic|pytest_alembic|alembic_runner|django-test-migrations|django_test_migrations|migratortestcase|"
         "migrationexecutor",
         {"Any": "run every migration on a copy of the previous schema that has rows, on the real engine (Testcontainers)", "Python": "pytest-alembic, django-test-migrations",
          "Android": "Room MigrationTestHelper"},
         "migrat"),
    Kind("MESSAGING", "Is a message published in the agreed format, consumed once, retried and set aside when it cannot be processed?",
         (("", DEPENDENCIES, rf"(?i:{_QUEUES})"),),
         "embeddedkafka|spring-kafka-test|spring-rabbit-test|testharness|localstack|moto!|kafkacontainer|rabbitmqcontainer|rspec-sidekiq",
         {"Any": "Testcontainers with the real broker, Pact message contracts", "JVM": "Testcontainers, EmbeddedKafka (spring-kafka-test)", ".NET": "MassTransit test harness, Testcontainers",
          "Python": "Testcontainers, Celery pytest fixtures"},
         "kafka|rabbitmq|amqp|pika!|celery|dramatiq|bullmq|sidekiq|sqs!|pubsub|nats!|nats-|masstransit|nservicebus|activemq|pulsar|mqtt|paho|consumer|"
         "publish"),
    Kind("UI_BEHAVIOR", "Can a person do the task on the screen, with loading, errors and empty states included?", _SCREENS,
         "createcomposerule|createandroidcomposerule|createemptycomposerule|runcomposeuitest|ui-test-junit4|espresso|uiautomator|testing-library|"
         "playwright|cypress|selenium|webdriver|puppeteer|nightwatch|testcafe|xcuiapplication|viewinspector|testwidgets!|integration_test|patrol!|"
         "capybara|appium|maestro|detox!|flaui|winappdriver|pytest-qt|qtbot!|qtest!|bunit!|laravel/dusk|laravel\\dusk|testfx|@vue/test-utils|enzyme!|"
         "react-test-renderer|liveviewtest|wallaby|assertj-swing",
         {"Android": "Compose UI Test, Espresso, Maestro", "Web": "Playwright, Cypress, Testing Library", "Apple": "XCUITest, ViewInspector",
          "Flutter": "flutter_test widget tests, integration_test, Patrol", ".NET": "FlaUI, Appium, bUnit", "JVM": "AssertJ Swing, TestFX", "Qt": "Qt Test, pytest-qt"},
         "testbed!|render_component|render_inline|type: :system|type: :feature|spec/features/|spec/system/|test/system/",
         r"\brender\([ \t]*<"),
    Kind("ACCESSIBILITY", "Can the screen be used with a screen reader, a keyboard, large text and enough contrast?", _SCREENS,
         "axe-core|axe-playwright|cypress-axe|jest-axe|vitest-axe|axe-selenium|axe-rspec|axebuilder|pa11y|lighthouse|accessibilitychecks|"
         "enableaccessibilitychecks|accessibility-test-framework|performaccessibilityaudit|meetsguideline|accessibility-checker|axe.windows|addon-a11y|"
         "tohavenoviolations|checka11y|guidepup",
         {"Android": "Compose enableAccessibilityChecks, Espresso AccessibilityChecks", "Web": "axe-core (Playwright, Cypress, Jest), Pa11y, Lighthouse",
          "Apple": "XCUITest performAccessibilityAudit", "Flutter": "flutter_test meetsGuideline", ".NET": "Axe.Windows", "Any": "the platform's own accessibility inspector"}),
    Kind("VISUAL", "Does the screen still look right: layout, theme, large text, long words, small and large sizes?", _SCREENS,
         "paparazzi|roborazzi|dropshots|captureroboimage|karumi.shot|com.karumi:shot|testing.screenshot|screenshot-validation|compose.screenshot|"
         "previewtest!|tohavescreenshot|tomatchimagesnapshot|matchimagesnapshot|jest-image-snapshot|percy|chromatic|applitools|backstopjs|"
         "backstop.json|argos-ci|lost-pixel|lostpixel|reg-suit|happo!|matchesgoldenfile|alchemist|golden_toolkit|snapshottesting|"
         "swift-snapshot-testing|assertsnapshot!|snapshotpreviews|fbsnapshottestcase|capybara-screenshot-diff|pixelmatch|creevey|verify.xaml",
         {"Android": "Roborazzi, Paparazzi, Compose Preview Screenshot Testing", "Web": "Playwright toHaveScreenshot, BackstopJS, Storybook + Chromatic",
          "Apple": "swift-snapshot-testing", "Flutter": "flutter_test matchesGoldenFile, Alchemist", ".NET": "Verify", "Any": "a saved image compared on one fixed machine"}),
    Kind("UNTRUSTED_INPUT", "Does code that reads outside data hold for any input, not only for the examples someone thought of?",
         (("Python", ".py", rf"^[ \t]*(?:async )?def \w{{0,40}}{_INPUT}"), ("Go", ".go", rf"^func (?:\([^)\n]{{0,80}}\) )?\w{{0,40}}{_INPUT}"),
          ("Rust", ".rs", rf"^[ \t]*(?:pub(?:\(\w+\))? )?(?:(?:const|async|unsafe) ){{0,3}}fn \w{{0,40}}{_INPUT}"),
          ("JVM", ".kt", rf"^[ \t]*(?:\w+ ){{0,4}}fun (?:[\w<>.?]{{1,60}}\.)?\w{{0,40}}{_INPUT}"),
          ("JVM", ".java", rf"^[ \t]*(?:(?:public|private|protected|static|final) ){{1,4}}[\w<>\[\],.?]{{1,60}} \w{{0,40}}{_INPUT}\w*\("),
          (".NET", ".cs", rf"^[ \t]*(?:(?:public|private|protected|internal|static|override) ){{1,4}}[\w<>\[\],.?]{{1,60}} \w{{0,40}}{_INPUT}\w*\("),
          ("JavaScript", _WEB_CODE, rf"^[ \t]*(?:export )?(?:default )?(?:async )?function \w{{0,40}}{_INPUT}|^[ \t]*(?:export )?const \w{{0,40}}{_INPUT}\w* = (?:async )?\("),
          ("C and C++", _C_CODE, rf"^(?:(?:static|const|unsigned|struct|inline) ){{0,4}}\w[\w:<>]{{0,60}}[ *&]{{1,4}}(?:\w{{1,60}}::)?\w{{0,40}}{_INPUT}\w*\([^;\n]{{0,300}}$"),
          ("Apple", ".swift", rf"^[ \t]*(?:\w+ ){{0,4}}func \w{{0,40}}{_INPUT}"), ("PHP", ".php", rf"^[ \t]*(?:\w+ ){{0,3}}function \w{{0,40}}{_INPUT}"),
          ("Ruby", ".rb", rf"^[ \t]*def (?:self\.)?\w{{0,40}}{_INPUT}"), ("Elixir", ".ex", rf"^[ \t]*def \w{{0,40}}{_INPUT}"),
          ("Flutter", ".dart", rf"^[ \t]*(?:static )?[\w<>?]{{1,60}} \w{{0,40}}{_INPUT}\w*\([^;\n]{{0,200}}\{{")),
         "from hypothesis|import hypothesis|hypothesis=|hypothesis>|hypothesis[|fast-check|jqwik!|kotest-property|kotest.property|proptest!|quickcheck|fscheck|cscheck|hedgehog|testing/quick|gopter!|"
         "pgregory.net/rapid|cargo fuzz|cargo-fuzz|libfuzzer|llvmfuzzertestoneinput|atheris!|jazzer|stream_data|streamdata|propcheck|rantly!|"
         "swiftcheck|scalacheck|glados!|rapidcheck|fuzztest|honggfuzz|afl++|schemathesis",
         {"Python": "Hypothesis, Atheris", "JavaScript": "fast-check", "JVM": "jqwik, Kotest property testing, Jazzer", "Go": "go test -fuzz, rapid", "Rust": "proptest, cargo-fuzz",
          ".NET": "FsCheck, CsCheck", "C and C++": "FuzzTest, libFuzzer, RapidCheck", "PHP": "Eris", "Elixir": "StreamData",
          "Any": "generated inputs with a fixed seed and one rule that always holds, such as write then read gives the same value"},
         pattern=r"^func Fuzz|\btesting\.F\b|@Property\b"),
    Kind("CONCURRENCY", "When two of these run at the same time, is the result still one of the right ones?",
         (("Go", ".go", r"\bsync\.(?:RW)?Mutex\b|\bsync/atomic\b"), ("Rust", ".rs", r"\bArc<(?:\w+::)*(?:Mutex|RwLock|Atomic)|\bthread::spawn\("),
          ("JVM", ".java .kt", r"\bsynchronized[ \t]*[({]|\bReentrant(?:ReadWrite)?Lock\b|\bConcurrentHashMap\b|\bAtomic(?:Integer|Long|Reference|Boolean)\b|\bMutex\(\)"),
          ("Python", ".py", r"\b(?:threading|asyncio)\.(?:R?Lock|Condition|Semaphore)\("),
          (".NET", ".cs", r"\block[ \t]*\(|\bSemaphoreSlim\b|\bInterlocked\.|\bConcurrentDictionary\b"),
          ("C and C++", _C_CODE, r"\bstd::(?:shared_)?(?:mutex|atomic)\b|\bpthread_mutex_"), ("Apple", ".swift", r"^[ \t]*(?:\w+ ){0,2}actor \w+|\bNSLock\(|\bOSAllocatedUnfairLock\b")),
         "-race!|lincheck|jcstress|microsoft.coyote|sanitize=thread|threadsanitizer|testing/synctest|turmoil!|madsim!|loom::|shuttle::",
         {"Go": "go test -race, testing/synctest", "JVM": "Lincheck, jcstress", "Rust": "loom, Shuttle", ".NET": "Coyote", "C and C++": "ThreadSanitizer", "Apple": "Thread Sanitizer",
          "Python": "threads released by one Barrier, repeated, with a check of the final state"},
         "concurren|race!|races!|race_|countdownlatch|cyclicbarrier|barrier(|threading.thread|threadpoolexecutor|newfixedthreadpool|go func|"
         "task.whenall|std::thread|thread::spawn"),
    Kind("COMMAND_LINE", "Does the installed command accept its arguments, print what scripts read and exit with the right code?",
         (("Python", ".py", r"\bargparse\.ArgumentParser\(|^[ \t]*@click\.(?:command|group)|\btyper\.Typer\("), ("JavaScript", "package.json", r"^[ \t]*\"bin\"[ \t]*:"),
          ("Go", ".go", r"\bcobra\.Command\{|\bflag\.Parse\(\)"), ("Rust", ".rs", r"#\[derive\([^)\n]{0,120}\bParser\b"),
          ("JVM", ".java .kt", r"^[ \t]*@(?:CommandLine\.)?Command\(|: (?:Suspending)?CliktCommand\("), (".NET", ".cs", r"\bnew RootCommand\b|\bCommandApp\b"),
          ("Ruby", ".rb", r"\bOptionParser\.new\b|< Thor\b"), ("PHP", ".php", r"^[ \t]*#\[AsCommand\(")),
         "clirunner|assert_cmd|trycmd|execa!|testscript|bats!|aruba!|shellspec|commandtester|script_runner",
         {"Python": "subprocess with the installed command, Click or Typer CliRunner", "JavaScript": "execa, node:child_process", "Go": "testscript", "Rust": "assert_cmd, trycmd",
          "JVM": "the command object with captured output, ProcessBuilder", ".NET": "Verify, Process.Start", "Ruby": "Aruba", "PHP": "Symfony CommandTester", "Any": "Bats, ShellSpec"},
         "subprocess.|child_process|spawn(|spawnsync(|exec.command(|capsys!|main([|main(arg|cli.main(|processbuilder|process.start!|setargs(|sys.argv|try_parse_from|"
         "parse_args(|open3!|commandline("),
    Kind("INFRASTRUCTURE", "Does the definition create what is intended, and refuse what is unsafe, before it reaches a real environment?",
         (("Terraform", FILES, r"\.tf$"), ("Helm and Kubernetes", FILES, r"(?:^|/)(?:Chart|kustomization)\.yaml$"), ("Ansible", FILES, r"(?:^|/)roles/[^/]+/tasks/[^/]+\.ya?ml$"),
          ("Any", FILES, r"\.bicep$|(?:^|/)(?:cdk\.json|Pulumi\.yaml)$")),
         "tftest|terraform test|tofu test|terratest|conftest test|conftest verify|checkov|trivy!|molecule|testinfra|goss!|helm unittest|helm-unittest|"
         "chart-testing|ct lint|ct install|kubeconform|aws-cdk-lib/assertions|serverspec|inspec!|container-structure-test",
         {"Terraform": "terraform test, tofu test (.tftest.hcl), Terratest, Checkov", "Helm and Kubernetes": "helm-unittest, chart-testing, kubeconform", "Ansible": "Molecule, Testinfra",
          "Any": "Conftest, Container Structure Test, the framework's own assertions"}),
    Kind("DATA_PIPELINE", "Does each transformation give the right rows, and is bad or late data stopped before it spreads?",
         (("dbt", FILES, r"(?:^|/)dbt_project\.yml$"), ("", DEPENDENCIES, r"(?i:pyspark|spark-sql|apache-airflow|\bdagster\b|\bprefect\b|apache-beam|\bflink)")),
         "dbt test|dbt build|great-expectations|great_expectations|pandera|soda!|chispa!|dagbag!|deequ|assertdataframeequal|assertschemaequal|"
         "testpipeline!",
         {"dbt": "dbt unit tests, dbt data tests", "Any": "Pandera, Great Expectations, Soda, the engine's own local test mode"},
         pattern=r"^[ \t]*(?:(?:data|unit)_)?tests:"),
    Kind("AI_MODEL", "On a fixed set of cases, is the answer still good enough, safe, and no worse than before the change?",
         (("", DEPENDENCIES, r"(?i:\btorch\b|tensorflow|\bkeras\b|scikit-learn|xgboost|lightgbm|onnxruntime|\btransformers\b|\bopenai\b|\banthropic|langchain|llama[-_]index|litellm|"
                             r"spring-ai|google-genai|coremltools|tflite)"),),
         "promptfoo|deepeval|ragas!|inspect_ai|inspect-ai|deepchecks|giskard|evidently!|lm_eval|lm-eval|langsmith|braintrust",
         {"Any": "promptfoo, DeepEval, Inspect AI (language models); held-out set with a threshold per group (trained models)"},
         "eval!|evals!|accuracy|f1_score|roc_auc|recall!|golden_set|golden set"),
    Kind("FIRMWARE", "Does the logic hold off the board, and does the board start, answer and recover?",
         (("Any", FILES, r"(?:^|/)(?:platformio\.ini|sdkconfig(?:\.defaults)?|prj\.conf|west\.yml|memory\.x)$|\.(?:ino|ioc)$"),),
         "unity.h|ceedling|cmock|twister!|ztest|pytest-embedded|pytest_embedded|wokwi|renode|qemu|pio test|embedded-test|defmt-test|simavr|gtest|"
         "catch2|doctest!|aunit",
         {"Any": "Unity + Ceedling, PlatformIO Unit Testing, Zephyr Ztest + Twister, pytest-embedded, Renode, Wokwi"}),
    Kind("SMART_CONTRACT", "Does every sequence of calls keep the rules of the contract, balances and permissions included?",
         (("Any", ".sol", r"^[ \t]*(?:abstract )?contract \w+"),),
         "echidna|medusa!|halmos|certora|slither|invariant_|testfuzz_|statefulfuzz",
         {"Any": "Foundry (fuzz, invariant), Echidna, Medusa"}),
    Kind("TRANSLATION", "In every language, is each text there, with its placeholders, plurals and room on the screen?",
         (("Any", FILES, r"(?:^|/)res/values(?:-([a-z]{2,3}(?:-r[A-Z]{2})?))?/strings\.xml$|(?:^|/)([a-z]{2}(?:-\w+)?)\.lproj/|(?:^|/)(?:locales?|i18n|translations|lang)/([a-z]{2}(?:[-_]\w{2,4})?)"
                         r"(?:/|\.(?:json|ya?ml|po|php|properties)$)|_([a-z]{2}(?:_[A-Z]{2})?)\.(?:arb|properties)$|\.([a-z]{2}(?:-[A-Z]{2})?)\.resx$"),),
         "i18n-tasks|pseudoloc|pseudo-loc|i18next-parser|check-translations|compilemessages|missingtranslation",
         {"Any": "a test that compares the keys and placeholders of every language, pseudolocales, i18n-tasks (Ruby), Android lint MissingTranslation"},
         "locale|i18n|translat|rtl!", languages=True),
)

HOW = ("Read from file names, dependency manifests and code markers, and from what tests, API collections and CI steps name; nothing was executed, and a "
       "tool that is not known here, a check outside the repository or a deliberate choice are not seen.")
NOTE = ("Leads, not findings: they change no status and no gate. Confirm that the product has it and that no test covers it, weigh what would go wrong "
        "against the cost of keeping the test, check the current documentation of the tool, and ask before adding a dependency.")


def _names(text: str) -> tuple[tuple[str, bool], ...]:
    return tuple((name.rstrip("!"), name.endswith("!")) for name in text.split("|") if name)


def _named(names: tuple[tuple[str, bool], ...], low: str) -> int:
    """Where the first of ``names`` is in the lower-case text; -1 when none is."""
    for name, whole in names:
        at = low.find(name)
        while at >= 0:
            end = at + len(name)
            if not (name[0].isalnum() and at and low[at - 1].isalpha()) and not (whole and end < len(low) and (low[end].isalnum() or low[end] == "_")):
                return at
            at = low.find(name, end)
    return -1


def _compiled():
    names, code, manifests = [], {}, []
    for kind in KINDS:
        for stack, where, pattern in kind.has:
            entry = (kind, stack, re.compile(pattern, _M))
            if where == FILES:
                names.append(entry)
            elif where == DEPENDENCIES:
                manifests.append(entry)
            else:
                for suffix in where.split():
                    code.setdefault(suffix, []).append(entry)
    tests = {kind.id: (_names(kind.tools), _names(kind.words), re.compile(kind.pattern, _M) if kind.pattern else None) for kind in KINDS}
    return names, code, manifests, tests


_NAMES, _BY_SUFFIX, _BY_MANIFEST, _TESTS = _compiled()


def _is_test(rel: str) -> bool:
    return bool(_TEST.search(rel) or _TEST_CASED.search(rel)) and not _DOCUMENT.search(rel)


def _aside(folders: list[str]) -> bool:
    for folder in folders:
        if folder in ("java", "kotlin", "scala", "groovy"):  # below it are packages: org.example.samples is the product
            return False
        if folder.lower() in _ASIDE or (folder.startswith(".") and folder not in _OWN):  # an editor's or an agent's tools
            return True
    return False


def is_aside(rel: str) -> bool:
    """Whether a file is under a folder that is not the product's (packages, samples, fixtures, a tool's own files)."""
    return _aside(rel.split("/")[:-1])


def _suffix(name: str) -> str:
    return "." + name.rsplit(".", 1)[-1].lower() if "." in name else ""


def _text(path: Path) -> str | None:
    """The file's text; None when it is a link, too large or cannot be read."""
    try:
        if is_link(path) or path.stat().st_size > MAX_BYTES:
            return None
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def survey(root: str | Path, files: list[str]) -> dict:
    """``files``: the project's files, relative to ``root``. Every kind the product has something for, with its state:
    SEEN (a test, an API collection or a CI step names it), DECLARED_ONLY (only a manifest does) or NOT_SEEN."""
    root = Path(root)
    where: dict[str, dict[str, str]] = {}  # kind -> file -> stack
    languages: set[str] = set()
    tests: list[str] = []
    pipelines: list[str] = []
    manifests: list[tuple[str, str]] = []
    unread = 0
    for rel in files:
        parts = rel.split("/")
        if _aside(parts[:-1]):
            continue
        name = parts[-1]
        if _CI.search(rel):
            pipelines.append(rel)
            continue
        if _is_test(rel):
            tests.append(rel)
            continue
        if _DBT_TESTS.search(rel):
            tests.append(rel)
        for kind, stack, pattern in _NAMES:
            hit = pattern.search(rel)
            if hit:
                where.setdefault(kind.id, {}).setdefault(rel, stack)
                if kind.languages:
                    languages.add(next((g for g in hit.groups() if g), "default"))
        suffix = _suffix(name)
        manifest = next((s for pattern, s in _MANIFESTS if pattern.search(name)), None)
        markers = [*_BY_SUFFIX.get(suffix, ()), *_BY_SUFFIX.get(name, ())]
        if not manifest and not markers:
            continue
        text = _text(root / rel)
        if text is None:
            unread += 1
            continue
        if manifest:
            manifests.append((rel, text))
            markers += [(kind, stack or manifest, pattern) for kind, stack, pattern in _BY_MANIFEST]
        if suffix == ".py":
            text = _DOCSTRING.sub("", text)
        elif suffix == ".rs" and _RUST_TESTS in text:  # Rust keeps unit tests in the product's own file
            tests.append(rel)
            text = text.split(_RUST_TESTS, 1)[0]
        for kind, stack, pattern in markers:
            if rel not in where.get(kind.id, {}) and pattern.search(text):
                where.setdefault(kind.id, {})[rel] = stack

    if "en" in languages:  # the text without a language is almost always the English one
        languages.discard("default")
    has = [kind for kind in KINDS if where.get(kind.id) and not (kind.languages and len(languages) < 2)]
    seen: dict[str, list[dict]] = {kind.id: [] for kind in has}
    declared: dict[str, list[dict]] = {kind.id: [] for kind in has}

    def look(rel: str, text: str, out: dict[str, list[dict]], in_test: bool) -> None:
        low = text.lower()
        for kind in has:
            if len(out[kind.id]) >= MAX_SHOWN:
                continue
            tools, words, pattern = _TESTS[kind.id]
            at = _named(tools, low)
            if at < 0 and in_test:
                at = _named(words, low)
                if at < 0 and pattern:
                    hit = pattern.search(text)
                    at = hit.start() if hit else -1
            if at >= 0:
                out[kind.id].append({"file": rel, "text": (text[at:at + 80].strip().splitlines() or [""])[0]})

    for rel in [*pipelines, *tests]:
        if all(len(found) >= MAX_SHOWN for found in seen.values()):
            break
        # an image or a recording: only its name says something
        text = _text(root / rel) if rel in pipelines or _suffix(rel) in _CODE else ""
        if text is None:
            unread += 1
            continue
        if rel.endswith(".rs") and not _is_test(rel):
            text = text.partition(_RUST_TESTS)[2]
        look(rel, f"{rel}\n{text}" if rel in tests else text, seen, in_test=rel not in pipelines)
    for rel, text in manifests:
        look(rel, text, declared, in_test=False)

    kinds = []
    for kind in has:
        evidence = seen[kind.id] or declared[kind.id]
        found = where[kind.id]
        kinds.append({
            "kind": kind.id, "status": "SEEN" if seen[kind.id] else "DECLARED_ONLY" if evidence else "NOT_SEEN", "question": kind.question,
            "count": len(found), "where": sorted(found)[:MAX_SHOWN], "evidence": evidence,
            "options": [{"stack": s, "tools": kind.options.get(s) or kind.options.get("Any") or ""} for s in sorted(set(found.values()))]})
    return {"kinds": kinds, "test_files": len(tests), "not_read": unread, "basis": "INFERRED", "how": HOW, "note": NOTE}
