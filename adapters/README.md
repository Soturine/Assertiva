# Adapter Contract

Assertiva adapters translate native project tooling into normalized capabilities and evidence. An adapter may target a test runner, linter, type checker, build/package tool, schema/migration validator, security scanner, hook system, CI/CD provider, deployment environment, artifact format or another verification source.

The core must not ask "is this pytest/GitHub Actions/tool X?" to decide policy. It asks what the adapter can discover, execute, normalize and prove.

## Capability examples

- discover definitions;
- enumerate concrete invocations;
- provide stable IDs;
- filter/run by ID;
- run failed/related tests;
- emit structured result;
- expose retries/attempts;
- emit line/branch/test-specific coverage;
- capture trace/screenshot/log artifacts;
- expose seed/replay data;
- expose concurrency/race diagnostics;
- ingest mutation results.

An adapter returns SUPPORTED, UNSUPPORTED, or UNKNOWN plus version/provenance as appropriate.

Unknown frameworks may still use portable formats such as JUnit XML, TAP, LCOV, Cobertura, JaCoCo-style reports, or project-defined commands. Lack of a first-party adapter must degrade honestly, not disable Assertiva.


## Adapter families

Typical families include:
- test discovery/execution;
- coverage and mutation;
- lint/static/type analysis;
- build/package/artifact;
- schema/migration/generated-code checks;
- localization/i18n validation;
- security/SAST/dependency scanning;
- hook/task runners;
- CI/CD workflow discovery and run evidence;
- container/startup/health/deployment verification;
- portable report formats and custom project commands.

## Runner capabilities (as implemented)

| Adapter | Discovery | Collection | Execution | Per-test outcomes | Coverage | CI parity | Impact selection | Artifact |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| pytest | static (testpaths, python_files) + native | native, collection errors | yes | yes: parameters, markers, skip/xfail/xpass | coverage.py if installed | reproduces CI pytest arguments | file subset | Python wheel |
| unittest | static (`test*.py` / `-p`) | native discovery, load errors | yes | yes: subTest, expectedFailure, unexpected success, fixture errors | coverage.py if installed | declared CI arguments are the default run | no (full suite, stated) | Python wheel |
| Django | static (`test*.py`) | the project's TEST_RUNNER | yes | yes through the runner's result class; none for runners without one | coverage.py if installed | `manage.py test` arguments | no (full suite, stated) | none |
| Jest | config/dependency | Jest `--json` | yes | yes: skips/todo, retries, table cases | istanbul json-summary | `jest`/`npm test` arguments | no | none |
| Vitest (3+) | dependency/config | JSON reporter (Jest format) | yes, writes nothing into the project | yes: skips/todo, table cases by location, pass after retries | the project's v8/istanbul provider | `vitest` arguments (projects, filters) | no | none |
| Playwright | config | JSON reporter | yes | yes: projects, retries, attachments | no | declared/selected/executed projects | no | none |
| Maven | `pom.xml` | Surefire/Failsafe reports | offline only | yes: reruns, parameterized methods | JaCoCo | goal-level (`test` vs `verify`) | by method | none |
| Gradle (Java, Kotlin/JVM, Android local, KMP JVM targets) | settings and build scripts, version-catalog aliases, convention plugins of included builds, source sets; tasks confirmed by Gradle's own task list | JUnit XML per test task | yes, through a provisioned Gradle (never the wrapper jar); offline unless provisioned | yes; a parameterized case reported by display name only keeps an UNKNOWN declaration | JaCoCo / Kover the build already applies | test-task arguments | no (full suite, stated) | none |
| Go | every `go.mod` with tests | `go test -json` events | `./...` in every module; nothing is downloaded | yes: subtests, examples, fuzz seeds, repeats; a build failure, panic, timeout or lost output is never a pass | statements, from the Go profile | `go test` arguments | by package and module | none |
| .NET | test projects (`Microsoft.NET.Test.Sdk`, `IsTestProject`, xUnit v3, TUnit, MSTest.Sdk) | TRX report | each project; NuGet has no source to download from | yes: theory rows, several target frameworks | coverlet, one project | `dotnet test` arguments | yes, by test project | none |
| Cargo | packages with tests | libtest text | each target of each package, offline, default features | yes: doc tests; a process that ends before its tests is a failure | no | `cargo test` arguments | yes, by package and test target | none |
| CTest | a CMake project that declares tests | CTest's JUnit report (CMake 3.21+) | configured and built outside the project | one per `add_test`; disabled and missing programs apart | no | `ctest` arguments | no (full suite, stated) | none |
| PHPUnit | `phpunit.xml` or `composer.json` that names it | JUnit log | the project's `vendor/bin/phpunit`, else PATH | yes: data sets; passes without an assertion are said | no | `phpunit` arguments | yes, by the names in the code; with a framework or `.phpt`, only changed test files | none |
| RSpec | `spec/**/*_spec.rb` | JSON report | through Bundler when there is a lockfile | yes; errors outside the examples | no | `rspec` arguments | only changed test files (otherwise the full suite, stated) | none |
| Pest | a PHPUnit configuration and `pestphp/pest` in `composer.json` | JUnit log | the project's `vendor/bin/pest`; a PHPUnit class it runs keeps its class and method | yes; an error that leaves no log | no | `pest` arguments | as PHPUnit | none |
| Minitest | `test/**/*_test.rb`, `test/**/test_*.rb`, `spec/` when it loads Minitest | a listener on Minitest's own reporter | all files in one process, as Rake; through Bundler when there is a lockfile | yes; files that did not load, a process that ended early | no | `rake test`, `rails test` | as RSpec | none |
| Dart and Flutter | `pubspec.yaml` with `test/**/*_test.dart` | JSON reporter of `package:test` | every package; started without `pub`, so nothing is downloaded | yes; files that did not load, `setUpAll` that failed | no (LCOV imported) | `dart test`, `flutter test` arguments | no (full suite, stated) | none |
| ExUnit | `mix.exs` with `*_test.exs`; an umbrella is one unit | a formatter loaded beside the project's | every Mix project | yes; `setup_all` that failed | no | `mix test` arguments | no (full suite, stated) | none |
| Swift | `Package.swift` with a test target | text of XCTest, JUnit file of Swift Testing | every package; Git kept from the network | yes; a build that failed, a process that ended in a test | no (LCOV imported) | `swift test` arguments | no (full suite, stated) | none |
| sbt | `build.sbt` | the JUnit files of this run | the whole build, offline | yes; a build that failed, a suite with no file | no (Cobertura imported) | `sbt test`, `project/test` | no (full suite, stated) | none |

Instrumented Android tests, iOS, JS, Wasm and Native targets are listed per module as NOT_RUN with the host they need; Android local tests without an SDK are BLOCKED; custom test tasks are listed as AVAILABLE and run only when named.

Test effectiveness (every audit) reads tests in Python (syntax tree), JavaScript/TypeScript, Kotlin/Java, Lua, Go, C# and Rust (lexically) into one shared model; the extractors' limits are stated in each report.

API collections (v1.3, AS-API-01/02): `.hurl` files are read into the same model (`assertiva/adapters/hurl.py`): one test per file, each entry's operation and line, a status as STATUS_ONLY, a presence/type predicate as EXISTENCE, a compared value or an implicit header/body check as VALUE, a capture compared with itself as TAUTOLOGY, no check at all as NO_ASSERTION. `target_policy` says before anything runs whether a file only reaches loopback (ALLOWED), names an outside host (REFUSED) or lets a variable decide (UNKNOWN). Assertiva does not run Hurl: its JUnit output (`hurl --test --report-junit DIR`) is read with `--test-results`. `hurl`, `bru run`, `newman run`, `postman collection` and `inso run` are recognized as test checks in CI; reproducing one with `--run-check` needs consent for the exact command, because its requests leave the disposable copy. Bruno (`.bru`: the `assert` block, `eq` by default and `~` disabled, and the `tests` script) and Postman collections (v2.x: one test per request, with the test scripts of its folders and collection) are read the same way (`assertiva/adapters/api_collections.py`); scripts are read as text: an assertion inside a function counts for the scripts that use the function (in Bruno also when `require` takes it from a file of the project), one in a package or in an object's method is not attributed. Insomnia collections are read the same way: the v5 YAML file (`type: collection.insomnia.rest/5.x`, folders under `children`) and the v4 export (`__export_format: 4`, resources by `parentId`, legacy `unit_test` resources tied to their request), with the `afterResponse` scripts of the request, its folders and the collection; an Inso run report (`inso run collection --output FILE`) is read with `--test-results`, each script test tied to the Insomnia file declaring its request by collection and request name (none when two share it), and the request, response and environment it may carry (`--includeFullData`) are never copied; an Inso result is matched only against Insomnia files, a Newman one only against Postman collections. Requests a Bruno, Postman or Insomnia script sends (`bru.sendRequest`, `pm.sendRequest`, `insomnia.sendRequest`) count as calls, with the URL read from a string, a sum of strings or a variable given one value. `assertiva/api_surface.py` compares the operations of the project's OpenAPI/Swagger documents with the literal requests of its tests and collections and reports the ones no test calls; the same path in documents with different titles is an operation of each service (`API_OPERATION_NOT_EXERCISED`, INFERRED, emitted only when at least one literal request was seen). [`examples/api-false-green`](../examples/api-false-green/README.md) shows a status-only check staying green over a service that no longer persists a transfer.

## Mutation tools (run by the engine)

| Tool | Applies when | Needs | Detecting tests |
| --- | --- | --- | --- |
| Cosmic Ray (`adapters/cosmic_ray.py`) | Python tests under a declared pytest, unittest or Django runner | `cosmic-ray` in the project's interpreter | not recorded |
| StrykerJS (`adapters/stryker.py`) | a `package.json` project tested with Jest or Vitest | `@stryker-mutator/core` and its runner plugin in `node_modules` | every one |
| PIT (`adapters/pit.py`) | a Maven build that declares `pitest-maven` | the plugin in the local Maven repository (Maven runs offline) | every one |
| Gremlins (`adapters/gremlins.py`) | Go modules with tests | `gremlins` on PATH or ASSERTIVA_GREMLINS | the first that fails in each package (a lower bound) |
| Stryker.NET (`adapters/stryker_net.py`) | C# test projects that reference the project of the file | the project's `.config/dotnet-tools.json`, or `dotnet-stryker` on PATH or in ASSERTIVA_STRYKER_NET | every one. xUnit v3 runs through Microsoft.Testing.Platform: under VSTest every mutant seems to survive. A run in which no test was seen to reach the code is refused |
| cargo-mutants (`adapters/cargo_mutants.py`) | Cargo packages with tests | `cargo-mutants` on PATH or in ASSERTIVA_CARGO_MUTANTS; the crates on the machine | every one in the mutated package. It does not try `>` for `>=` |
| Infection (`adapters/infection.py`) | a PHPUnit configuration (not Pest) | `vendor/bin/infection`, PATH or ASSERTIVA_INFECTION, and PCOV or Xdebug | the first that fails (a lower bound). The project's own loggers do not run: one of them uploads |

A mutation adapter is one module with a `KEY` and `TOOL`, `describe(root, python, origin)` (does it apply, can it run here, with which runner, and why) and `execute(...)` (run on a disposable copy, return a `MutationRun`), listed in `MUTATION_ADAPTERS` in `assertiva/adapters/mutation.py`. Selection, evidence, the protection comparison and the report do not change when one is added; the core modules name no tool (a contract test enforces it). The user picks with `--mutation-tool` when several apply; a missing tool is BLOCKED with the reason, never a pass.

Absent support is a limitation of Assertiva, not a failure of the audited project: it is reported as UNKNOWN or NOT_RUN.

Executable reference adapters today: pytest (native + static), unittest, Django, Jest, Vitest, `node --test`, Playwright, Busted, Go, .NET, Cargo, CTest, PHPUnit, Pest, RSpec, Minitest, ExUnit, Dart and Flutter, Swift, sbt, Maven (Surefire/Failsafe, JaCoCo, build surface), Gradle (JUnit XML, JaCoCo/Kover), Python packaging, GitHub Actions, Azure Pipelines, GitLab CI, Jenkins (through one shared CI normalization in `ci_common.py`), pre-commit, package.json scripts, mutation reports (mutation-testing-elements, PIT, mutmut stats, Cosmic Ray dump), JUnit XML, CTRF, Allure, Pact contracts and verifications, oasdiff API document diffs (JSON, or its JUnit report), axe-core results, and the mutation tools the engine runs (above). See `STATUS.md` for their exact claim boundaries.

First-party support is incremental. The absence of a dedicated adapter does not make a project unsupported: preserve observed commands and declared checks generically, mark unknown capabilities honestly, and avoid guessing semantics.
