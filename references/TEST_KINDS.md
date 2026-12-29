# Kinds of test a product may be missing

## Contents
- How to use this
- From what the product has to the question
- Tools to start from, by stack
- When it does not pay
- Proposing one
- Sources

## How to use this

This is a map from what a product has to the questions its tests may leave open. It is not a checklist: no product needs every row, and the rows do not cover every product. The engine's `test_kinds` recognizes some of them by names and markers; you recognize the rest by understanding what the product does.

Ask three things, in this order: what could break here without any test noticing, who would be hurt and how, and what is the cheapest check that would notice. A tool answers none of them.

## From what the product has to the question

| The product has | What a test of this kind answers | What it still does not prove |
| --- | --- | --- |
| Roles, owners, tenants | Is someone without the right refused, and does each role reach only its own? One case per role and per owner, denials included. | That the policy itself is right |
| HTTP, RPC or GraphQL endpoints | Does a real request get the right status, body and error, through routing, validation and serialization? | The behavior of a client you did not run |
| A published contract, or clients you do not control | Does the service still answer as the contract says; does a change break who calls it? | That the contract is what the clients need |
| Calls to someone else's service | Does our code handle the real answers, slowness, errors and limits of that service? | That the provider will not change; recorded answers get old |
| A database | Do queries, constraints and transactions work on the engine and version of production? | Behavior with production's volume |
| Migrations | Does a database with rows in it reach the new version intact, and come back when that is promised? | How long it takes on a large table |
| Queues, events, scheduled jobs | Is a message in the agreed format, handled once or safely twice, retried, set aside when it cannot be? | Order and delay under real load |
| Screens | Can a person do the task, with loading, empty and error states? | That it looks right |
| Screens, again | Does it look right: layout, themes, large text, long words, sizes, right to left? | That it works: an image does not click |
| Screens, again | Can it be used with a screen reader, a keyboard, large text, enough contrast? | Accessibility: automated checks find only part of the problems, a person finds the rest |
| Several languages, regions, time zones | Is each text there with its placeholders and plurals; do dates, numbers and sorting follow the region? | That the translation is good |
| Parsers, decoders, importers, calculations with rules | Does a rule hold for any input: write then read gives the same value, no input crashes it, order does not matter? | Rules nobody stated |
| Shared state, locks, parallel work | Is the result still one of the right ones when two run at the same time? | Absence of races; it only shows the ones it reached |
| A command line or scripts | Does the installed command accept its arguments, print what others read, exit with the right code? | Use inside a shell or system you did not try |
| A library or a plugin interface | Does the public surface stay compatible with the version it claims; does it work in the oldest and newest supported runtime? | That callers use it as intended |
| A package, installer, image or binary | Does what is delivered install, start and work on a clean machine, and upgrade from the previous version? | Machines you did not try |
| Infrastructure definitions | Does it create what is intended and refuse what is unsafe, before a real environment? | That the provider accepts it with real quotas |
| Data transformations | Does each step give the right rows; is bad or late data stopped? | That the source tells the truth |
| A trained model, or calls to a language model | On a fixed set of cases, is it still good enough, safe, no worse than before, also per group of people? | Cases outside the set; run it more than once when answers vary |
| Firmware, robots, devices | Does the logic hold off the board; does the board start, answer, lose power and recover? | Hardware tolerance and wear |
| Smart contracts | Does every sequence of calls keep balances and permissions? | The economics around it |
| Games, simulations, graphics | Is the same seed the same result; do rules hold over thousands of steps; is a frame still right? | That it is fun |
| A stated goal for speed, size, memory or battery | Is it still inside the goal, on a named machine and workload? | Production speed |
| Dependence on things that fail (network, disk, another service) | Does it degrade, retry and recover as promised when that thing fails? | Failures nobody imagined |
| Layers or modules with rules between them | Does a change break the rule: who may import whom, no cycles? | That the design is good |
| Old code nobody dares to change | What does it do today? Pin it before a refactor, then replace the pins with rules. | That what it does is right |

One question often has a cheaper answer than a new kind of test: a type, a constraint in the database, a linter rule, or one more case in a test that exists.

## Tools to start from, by stack

Names to look up, not recommendations of a version. Most were checked on 2026-12-26 as public and maintained; check again, and prefer what the project already uses. A stack that is not here needs the same three questions and a search (ADAPTIVE_TOOLS.md).

- **How a screen looks** — Android: Roborazzi (runs with Robolectric, also after interactions), Paparazzi (renders on the JVM), Compose Preview Screenshot Testing (Google's; still experimental, confirm its state). iOS and macOS: swift-snapshot-testing. Flutter: `matchesGoldenFile`, Alchemist. Web: Playwright `toHaveScreenshot`, BackstopJS, Storybook with a visual service. .NET: Verify. Anywhere: save an image and compare it on one fixed machine, because fonts and rendering change between systems.
- **Accessibility** — Web: axe-core through the project's browser tests, Pa11y, Lighthouse. Android: accessibility checks of Compose and Espresso. iOS: `performAccessibilityAudit` in XCUITest. Flutter: `meetsGuideline`. Windows: Axe.Windows.
- **Using a screen** — Web: Playwright, Cypress, Testing Library. Mobile: Compose UI Test, Espresso, XCUITest, Flutter widget and integration tests, Patrol, Maestro, Appium, Detox. Desktop: FlaUI, Qt Test, pytest-qt. Server pages: Capybara, Phoenix LiveViewTest, bUnit.
- **HTTP and contracts** — the framework's own test client first (MockMvc, RestTestClient, FastAPI TestClient, Supertest, httptest, WebApplicationFactory, request specs, ConnTest, …). Contracts: Schemathesis and Specmatic (against OpenAPI), oasdiff (breaking changes), Pact (what consumers rely on), Buf (Protobuf), GraphQL Inspector, Microcks (also AsyncAPI).
- **Database, queues and other services** — Testcontainers (many languages), a service container in CI, pytest-postgresql, `sqlx::test`, Ecto's sandbox, PGlite. Migrations: Room `MigrationTestHelper`, pytest-alembic, django-test-migrations; elsewhere, load the previous schema with rows and run the migration. Failures of a dependency: Toxiproxy.
- **Any input** — Hypothesis, fast-check, jqwik, Kotest, proptest, FsCheck, CsCheck, rapid, StreamData, RapidCheck, Eris. Fuzzing: `go test -fuzz` (`audit --execute --fuzz` runs it), cargo-fuzz, Jazzer, Atheris, libFuzzer, FuzzTest.
- **At the same time** — `go test -race` (`audit --execute --race` runs it), Lincheck and jcstress (JVM), loom and Shuttle (Rust), Coyote (.NET), ThreadSanitizer (C, C++, Swift).
- **Commands and scripts** — run the installed command; assert_cmd, trycmd, testscript, Click's `CliRunner`, Bats, ShellSpec.
- **Libraries and rules between modules** — compatibility: cargo-semver-checks, japicmp, griffe, Roave BackwardCompatibilityCheck, .NET package validation. Modules: ArchUnit, Konsist, import-linter, dependency-cruiser, Deptrac.
- **Infrastructure** — `terraform test` or `tofu test`, Terratest, Conftest, Checkov, Molecule, helm-unittest, kubeconform, Container Structure Test.
- **Data and models** — dbt data and unit tests, Pandera, Great Expectations, Soda; promptfoo, DeepEval, Inspect AI for language models, whose graders are models too: check them against a person.
- **Devices** — Unity with Ceedling, PlatformIO, Zephyr Ztest and Twister, pytest-embedded; Renode or Wokwi to simulate the board.
- **Smart contracts** — Foundry fuzz and invariant tests, Echidna, Medusa.
- **Speed and load** — k6, Locust, Gatling, Artillery; JMH, BenchmarkDotNet, Criterion, `go test -bench`. Never against a real service without permission.
- **Do the tests notice?** — mutation testing, once a kind exists: Stryker, PIT, mutmut, Cosmic Ray, cargo-mutants, Infection.

## When it does not pay

- The failure would be cheap, seen at once and easy to undo.
- The screen, format or interface changes every week: a saved image or snapshot is then approved without being read. Keep these few, on shared components and the screens that matter; Android's own guide advises a small number.
- The check would run on a double of the very thing in question.
- Nobody will look at its failures, or it is not stable enough to be believed.
- There is no goal to compare with (speed), no stated rule (property) or no baseline somebody reviewed (image).
- A project with almost no tests: begin with the behavior that would hurt most, in the plainest runner of its language, before any special tool.

## Proposing one

Write it for the person who decides, in this shape:

> - **What is not protected:** the 12 checkout screens; a broken layout would reach customers with every test green (`test_kinds` VISUAL; read `CheckoutScreen.kt` and the UI tests, which only click).
> - **First tests:** checkout with an empty cart, with a long product name at 200% text, and in the dark theme.
> - **With what:** Roborazzi, because the project already runs Robolectric; Paparazzi would need a second setup.
> - **Cost:** one more plugin, about 12 images to review when the design changes, one fixed CI image.
> - **Still not proven:** that the screen can be used with a screen reader.

Say how you know (`INFERRED` until you read the code), propose at most a handful, and mark what you did not check. In an audit it stays a proposal. In `improve`, a kind that needs no new dependency can be written in the candidate workspace; one that does waits for the user's yes. While someone is building the product, the same questions apply earlier and cost less: ask them when the screen, route or table is designed.

## Sources

Read on 2026-12-26 through search results; confirm the page for the version in use.

- Android: [testing strategies](https://developer.android.com/training/testing/fundamentals/strategies), [screenshot tests](https://developer.android.com/training/testing/ui-tests/screenshot), [Compose Preview Screenshot Testing](https://developer.android.com/studio/preview/compose-screenshot-testing), [Room migrations](https://developer.android.com/training/data-storage/room/migrating-db-versions)
- Web: [Playwright visual comparisons](https://playwright.dev/docs/test-snapshots); [what automated accessibility checks cover, a vendor's study](https://www.deque.com/automated-accessibility-coverage-report/)
- Apple: [swift-snapshot-testing](https://github.com/pointfreeco/swift-snapshot-testing), [accessibility audits in UI tests](https://developer.apple.com/videos/play/wwdc2023/10035/). Flutter: [`matchesGoldenFile`](https://api.flutter.dev/flutter/flutter_test/matchesGoldenFile.html), [`meetsGuideline`](https://api.flutter.dev/flutter/flutter_test/meetsGuideline.html)
- Services: [Spring `RestTestClient`](https://docs.spring.io/spring-framework/reference/7.1/testing/resttestclient.html), [replacing H2 with a real database](https://docs.docker.com/guides/testcontainers-java-replace-h2/), [pytest-alembic](https://pytest-alembic.readthedocs.io/en/latest/quickstart.html)
- Access: [OWASP authorization testing automation](https://cheatsheetseries.owasp.org/cheatsheets/Authorization_Testing_Automation_Cheat_Sheet.html)
- Inputs: [Go fuzzing](https://go.dev/doc/security/fuzz/), [Jazzer](https://github.com/CodeIntelligenceTesting/jazzer), [Atheris](https://github.com/google/atheris)
- Infrastructure, data, devices: [Terraform tests](https://developer.hashicorp.com/terraform/language/tests), [dbt unit tests](https://docs.getdbt.com/docs/build/unit-tests), [Zephyr Ztest](https://docs.zephyrproject.org/latest/develop/test/ztest.html)
