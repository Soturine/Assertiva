# Changelog

## [Unreleased]

### Fixed

- **A static audit stopped with `READ-ONLY VIOLATION` and blamed another process for a file that the audit itself had caused.** Questions to the project's interpreter (its version, whether a module is there, which versions are installed) let Python compile a package that starts through a `.pth` file, as pywin32 does, into the project's own `.venv`. They no longer write bytecode.
- **A wheel looked broken, with no cause, when a test opens a file of the checkout** (#114). The tests run against the wheel without the packaged folders, so such a test cannot pass there. When every test that fails, or stops the collection, is of that kind, `ARTIFACT_QUALIFICATION_FAILED` now names them as the dominant cause, with the files and what to check. The wheel is still not verified, and a package that forgets its own data is reported as before.
- **`--changed-since` failed on a changed image or other binary file.** Its previous content was decoded as text: a traceback per file on Windows, and the end of the audit on Linux and macOS. The file still counts as changed.
- **A module declared in an optional extra was reported as declared nowhere** when any other optional dependency was not installed in the environment of the audit. The extras that are installed are now read; the absent ones are named when a module is still not provided.
- **A build that could not import its backend was called a packaging failure again with pip 26.** pip now ends with its own notes, so the last lines kept in the report no longer named the missing module. The module is now kept, and the finding points to the environment (for example `PIP_NO_BUILD_ISOLATION`) as before.
- **An API operation was listed as called by no test when its path used a quoted key**, as in `client.post(f"/orders/{order['id']}/pay")`: the path was read only up to the inner quote.

## [1.10.0] — 2026-12-29 — More languages, from the run to the mutants

[Release notes](docs/releases/v1.10.0.md). Merged through PRs #105 to #109.

### Added

- **`--race` and `--fuzz [TIME]` run the race detector and the fuzz targets of Go** (`audit --execute`). A race is reported by the two places that dispute the memory and by the tests that showed it. An input that breaks a target is kept in the report, with the command that repeats it. A target whose time ended before Go tried a new input is UNKNOWN, not a pass. The race detector needs cgo and a C compiler: without them it is BLOCKED.
- **A change now selects tests in .NET, Rust and PHP, and between test files in Ruby** (`--changed-since REV`). .NET follows the project files and Rust the packages, as the build does; PHP follows the names in the code and in the configuration. What cannot be followed (a path or a class name made when the program runs, a test that starts another program) keeps those tests in every selection. A PHP project with a framework, and any Ruby project, selects only changed test files; every other change runs the full suite, and says why. C and C++ keep the full suite.
- **Mutation testing for C#, Rust and PHP** (`--mutate FILE`) with Stryker.NET, cargo-mutants and Infection, already installed. Each runs on a copy, only over a green suite, and names the tests that noticed each mutant and their files. The project's settings are kept, except those that upload results or carry them over from another run. xUnit v3 runs through Microsoft.Testing.Platform, because under VSTest Stryker.NET says that every mutant survived; a run in which no test was seen to reach the code is refused.
- **`improve` compares the mutants of a Rust file whose unit tests are written in it:** only the code outside `#[cfg(test)]` has to be the same.
- `--mutation-report` reads the JSON of Infection and the `outcomes.json` of cargo-mutants.
- **Six more runners: Pest, Minitest, ExUnit (Elixir), Dart and Flutter, Swift packages and Scala through sbt.** Each reads what its own tool reports, one result per test, and says apart what did not load, did not build or ended early. Nothing is downloaded: a project whose packages are not on the machine is BLOCKED. What Elixir, Dart, Swift and Scala tests check is not read yet.
- **What PHP, Ruby and C++ tests check is now read.** PHPUnit and Pest, RSpec, Minitest, test-unit and Rails, GoogleTest, Catch2, doctest and Boost.Test: a test that checks nothing, a weak check, one that may not run or a constant compared with itself is pointed out, as in the other languages. Helpers of the project are followed by their name. What a macro makes, installed packages and gems, and C++ test programs without a framework are not read.
- The files of tests of these languages that a full run did not name are listed, as they already were for the others.

### Fixed

- **A change in a Rust example written in a comment was called formatting, and selected nothing.** Those examples are tests.

## [1.9.4] — 2026-12-29 — Go sets from libraries

[Release notes](docs/releases/v1.9.4.md). Merged through PR #103.

### Fixed

- **A Go set of a library was read as any other map.** `seen := sets.New(names...)` is now a set when the library is in the project's `vendor` folder, or is one of four whose declarations are known: `k8s.io/apimachinery/pkg/util/sets`, `k8s.io/utils/set`, `github.com/minio/minio-go/v7/pkg/set` and `Keyify` of `github.com/samber/lo`. The modules installed in the computer are not read, so that a project gets the same answer everywhere.
- An import path with `..` in a Go file never leads the reader out of the project.

## [1.9.3] — 2026-12-28 — Go sets from other files, and a crash fixed

[Release notes](docs/releases/v1.9.3.md). Merged through PR #101.

### Fixed

- **A Go set written in another file was read as any other map.** The type of the map is now followed through a variable, a field, what a function or a method returns, and a named type, in the file, in its package and in the project's own packages. A name declared in more than one way counts as a set only when every declaration is one; the packages of other modules are not read.
- **`is.Equal(got, nil)` of `gotest.tools/v3/assert/cmp` ended the audit with an `IndexError`.** The comparison was taken for an assertion that receives `t`. An assertion written without all its arguments no longer ends the audit either.

## [1.9.2] — 2026-12-27 — Go sets are exact checks

[Release notes](docs/releases/v1.9.2.md). Merged through PR #99.

### Fixed

- **A Go test that checks that a name belongs to a set was called weak.** A set (`map[string]struct{}`) holds nothing but its members, so `if _, ok := seen[name]; !ok { t.Fatal() }` is a whole check, as `Contains` already was. The same goes for a map of what the test expects (`want…`, `expect…`, `allowed…`). In any other map the value is ignored, and the check still only says that something is there.

## [1.9.1] — 2026-12-27 — Go booleans are exact checks

[Release notes](docs/releases/v1.9.1.md). Merged through PR #97.

### Fixed

- **A Go test that checks a boolean was called weak.** A Go condition is a `bool` and nothing else, so `if !closed { t.Fatal() }`, `assert.True(t, cart.Empty())` and `Expect(open).To(BeFalse())` compare with an exact value, and count as one. What stays weak is the second result that only says that something is there (`_, ok := cache.Get(k)`), when it must be true. A flag of a test table (`!tt.wantErr && err != nil`) is no longer taken for the check: the error is.

## [1.9.0] — 2026-12-27 — Go, .NET, Rust, C++, PHP and Ruby

[Release notes](docs/releases/v1.9.0.md). Merged through PRs #91 to #93 and #95.

### Added

- **Go, from the files to the mutants.** `audit --execute` runs `go test -json` in every module of the project, each with its own result: `./...` at the root never reaches a nested module, so a green root does not stand for it. Tests, subtests, examples and fuzz seeds have outcomes; a package that does not build, a panic, a timeout, a `TestMain` that ends before its tests and lost output are never a pass. Nothing is downloaded by a run (`GOTOOLCHAIN=local`, `GOPROXY=off`): what is missing is BLOCKED with the reason.
- **Go tests are read without Go**: `testing`, testify and its suites, gomega, Ginkgo, gomock, gotest.tools, quicktest and `is`, with helpers followed in the package and in the project's own packages.
- **The new weak oracle `NO_ERROR`**: a test that checks only that no error came back (`if err != nil { t.Fatal(err) }`), never what the code did.
- **Statement coverage from Go profiles**, also imported with `--coverage-report`. Go measures no branches, and the report says so.
- **Mutation testing with Gremlins** (`--mutate FILE`, or its JSON with `--mutation-report`), only over a green suite.
- **Go in `--changed-since`** (packages, `go:embed`, `go.mod`; a test that starts another program is always added), in the module graph and in `--provision` (the official Go by its published checksum, then `go mod download`).
- `staticcheck`, `golangci-lint`, `gofmt`, `govulncheck`, `gosec`, `gotestsum` and `gremlins` are recognized as checks of their own kind, and the Go version of a CI job is compared with the one `go.mod` declares.
- **.NET tests are run and read.** `dotnet test` in every test project, read from its TRX report: theory rows, several target frameworks and coverlet coverage. A project whose tests were not found ends with code 0, and is not a pass here. C# tests of xUnit, NUnit and MSTest are read without .NET, with helpers followed in the project.
- **Rust tests are run and read.** `cargo test` for each target of each package, offline and with the default features, unit, integration and doc tests. A test that ends the process early leaves Cargo with code 0 and no result: that is a failure here.
- **CTest (C and C++), PHPUnit and RSpec are run**, each from its own report. A disabled test, a program that was not built, an error outside the examples and a PHPUnit test that passes without an assertion are told apart. What these tests check is not read.
- **TRX reports are imported** with `--test-results`, tied to the C# files; the account and machine names they hold are never kept.
- **NuGet packages and crates can be prepared** with `--provision`, on a copy of the project. The SDK and the toolchain are not installed.
- **A stack that nothing runs is named.** `TESTS_WITHOUT_A_RUNNER` lists the test files of 25 languages and tools that no runner of the audit takes and no imported result names.
- `tests.runners` in `.assertiva.toml` also accepts `node-test`, `busted`, `go-test`, `dotnet-test`, `cargo-test`, `ctest`, `phpunit` and `rspec`; their linters, mutation and analysis tools are recognized as checks.

### Fixed

- **Tests of a disposable copy could run the project's original sources** in npm, pnpm and Yarn workspaces (a package of the repository is a link in `node_modules`) and in PHP with Composer (its loader finds the project from its own address). A fault put in the copy then passed, so a negative control said that the tests missed it, and `improve` could compare a state with itself. Installed packages stay linked; the project's own packages now lead to the copy, in every state. A package imported as it was built (`dist`) keeps that build and is named: a control in its sources is `INVALID`, not a missed fault.
- **StrykerJS could not mutate a package of a workspace** when the tests import it by name: it stopped with "No tests were executed". There the mutants are now put in the disposable copy itself (`inPlace`), which the tests do reach.
- **Folders with their own `node_modules` or `vendor`** had none in the copy.
- **A JUnit report that counts a failure no test case shows was read as a pass** (`<testsuite tests="2" failures="1">` with one passing case). The run is now FAIL and names the suite. Optional counters, nested suites, retries that passed and several failures in one case are not contradictions; a suite that counts more tests than it lists is said as a limitation.
- **A test that JUnit XML marks as disabled or not run was read as a pass** when the mark was only in `status` (CTest, GoogleTest). It is SKIPPED now, and an error when CTest could not find the program.
- **In a repository with several stacks, the tests of a language without a runner left no trace** beside the ones that ran.
- **The count of Python tests read in the source was compared with the tests of every language** (`STATIC_INVENTORY_DIVERGES_FROM_NATIVE`). Only Python runs are compared now.
- **pytest at the root of a repository uses no configuration of the folders that have their own**, and nothing said so. The run now names those files.
- **A test PHPUnit 8 and 9 only call risky was read as an error**, in runs that passed. It is PASSED now, and the run names the tests that made no assertion.
- The origin of a failure is read from .NET, Rust, Ruby, PHP and C++ messages too.
- **A project named like one of the report's own words gave a feedback file that Assertiva refused to read.** The project's name is removed from the feedback (`audit.dogfood.json`) also inside other words, and that reached fields with fixed values: in a project called `engine`, `"component": "engine"` became `"<project>"`; in a folder called `aud`, `"workflow": "audit"` became `"<project>it"`. Fixed fields keep their value now; free text is cleaned as before.

## [1.8.2] — 2026-12-27 — Imported Busted reports, by file

[Release notes](docs/releases/v1.8.2.md). Merged through PRs #84 and #89.

### Fixed

- **Imported Busted reports were not tied to the spec files.** A test of `--test-results` now has the name the files give it (`spec/cart_spec.lua::cart adds`), also with the names of Busted 2.3.0 or a report written from a folder of the project, so `assertiva explain` finds its result. A name that could mean two files stays as reported.
- **A failure could be hidden in `outcomes_by_invocation` and `assertiva explain`** by a later test of the same name, with any runner. The run was already FAIL; now the failure stays there too.

### Changed

- **CI runs the real API tools, Busted and macOS** on `main`, on tags and on demand: Hurl, Bruno, Newman, Schemathesis, oasdiff and Busted on the engine's own examples, and the JDK and Gradle the engine provisions on macOS. Nothing changes in the package.

## [1.8.1] — 2026-12-27 — Tests without a result are said

[Release notes](docs/releases/v1.8.1.md). Merged through PRs #86 and #87.

### Fixed

- **Tests run with Busted 2.3.0 were not tied to their files.** That version writes `spec.cart_spec_lua:3` where 2.2.0 wrote `spec/cart_spec.lua:3`. Outcomes were right, but each file was said to be in no executed run. The file is now looked up, and left as reported when two could match.
- **The terminal did not say that the tests gave no result.** When the test tool was missing, the run stopped or an imported report could not be read, only the page and the JSON said so. The summary now starts with it and the reason, and "Not evidenced" lists it, also on the page.

## [1.8.0] — 2026-12-27 — The tests a product is missing

[Release notes](docs/releases/v1.8.0.md). Merged through PRs #80 to #83.

### Added

- **Kinds of test the product may be missing.** The audit now shows what the product has and no test seen looks at: screens (use, look, accessibility), HTTP routes, roles, published contracts, databases, migrations, queues, code that reads outside data, concurrency, commands, infrastructure, data pipelines, AI models, firmware, smart contracts and translations, in any language and also in a project without tests. Each one comes as the question such a test answers, where the product has it, and options for its stack. They are leads (`test_kinds`, "Tests worth considering" on the page): no finding, status or gate depends on them.
- **The Skill proposes the missing kinds that matter**, starting from what would hurt and not from a tool, with the cost and what would still not be proven, and never installs anything on its own: [references/TEST_KINDS.md](references/TEST_KINDS.md).
- **A previous API document can be compared without a diff tool.** `--contract before.yaml` (OpenAPI or Swagger, JSON or YAML) lists the operations the project's own document no longer has and the tests that still call them. A removal announced with `deprecated` and past its `x-sunset` date, which oasdiff leaves out, is not called breaking, but its callers are named.
- **Lua tests are read and Busted is run.** Busted, plenary and LuaUnit tests go through the same rules as every other language: luassert in each of its spellings, `local eq = assert.are.same`, helpers of the file and of the support modules it requires, functions that make tests, spies and stubs. `audit --execute` runs the project's own `busted`, and without it the run is blocked, never passed. In ten public projects 8,630 tests were read, 6,081 of them in Kong. CI steps with `busted`, `luarocks test`, `luacheck` and `stylua` are recognized.

### Fixed

- **The page failed when an oasdiff JSON report was attached** (`KeyError: 'interactions'`, since 1.3.4). The contracts panel now shows the changes and the operations removed.
- **The limits the 1.7.0 notes listed for the test readers.** A function that returns objects of different classes is followed: a call checks when it does in every class that has the method, in Python, JavaScript, Kotlin and Java, also through an interface or an abstract class. Imports are followed through `moduleNameMapper` of Jest, `resolve.alias` of Vite and Vitest, `imports` of `package.json`, and to a package of the same workspace; in Python, fixtures are followed into the project's own plugins (`pytest_plugins`) and through an import. Installed packages still are not: whether they are there depends on the machine.
- **A test that only waits for something looked like one without a check.** `page.waitForURL`, `locator.waitFor()`, `cy.wait('@saved')`, Compose's `waitUntil`, Awaitility, Selenium's `WebDriverWait` and Turbine's `awaitItem()` fail when the thing does not happen, so such a test now counts as `EXISTENCE`, a weak check. A fixed time, the end of a load and a wait nobody awaits still say nothing.
- **Errors that JUnit 4 and TestNG tests announce** (`thrown.expect(…)`, `@Test(expected = …)`, `expectedExceptions`) were not read. Kotlin's `assertEquals(expected = 3, actual = total)` was read as an expected error; it checks a value.
- **A Kotlin or Java matcher that cannot fail** is reported as `VACUOUS_ASSERTION`: Hamcrest's `matchesSafely` that returns true, Kotest's `MatcherResult(true, …)`, an AssertJ method that only hands the object back, and `anything()`.
- **A fake that checks how it stands itself** (`assert self.open` before it goes on) no longer counts as a check. One that checks what it recorded (`assertEquals(listOf(1), sent)`) still does.
- **Kotlin calls that were missed:** a helper called with only a block (`rejects { cart.pay() }`) or on a property (`slot.captured.isPaid()`), and what Android's `lint()…run().expect(…)` checks. Spring 7's `RestTestClient` counts as HTTP.

## [1.7.0] — 2026-12-26 — Library checks and returned objects

[Release notes](docs/releases/v1.7.0.md). Merged through PR #78.

### Fixed

- **Checks made with REST-assured and Spring's `WebTestClient` were not read.** `.then().statusCode(200).body("total", equalTo(3))`, the Kotlin `Then { }` block, `expectStatus()`, `expectHeader()` and `expectBody()` are read, and a status alone is told apart from a value. In REST-assured's own tests (2,374), 1,048 looked unchecked; now 64 do.
- **Screenshot tests in Kotlin and Java looked like tests without a check.** Roborazzi, Paparazzi, Dropshots, Shot, Selfie and AndroidX comparisons count as `SNAPSHOT`; a test with nothing else is reported as `SNAPSHOT_ONLY`, as in JavaScript. Recording a GIF or a video compares nothing and does not count.
- **An object a function returns was not followed.** `const cart = await createCart()`, `val cart = createCart()`, `cart.checkout().checkDone()` and a pytest fixture that hands over a function now lead to the class, from the `return` or the declared type, in Python, JavaScript, Kotlin and Java. A function that only hands back functions that assert no longer counts as a check itself.
- **Page objects imported through an alias of `tsconfig.json` or `jsconfig.json` were not found.** `paths`, `baseUrl`, `extends` and `references` are read. Product modules behind an alias still do not count.
- **Helpers in the main sources of a Gradle or Maven module made for tests** (`core/screenshot-testing`, `e2e-tests`) are followed when the file uses a test library. Those of a product module are not.
- **A fake that only checks its own argument counted as a check.** `def advance(self, t): assert t >= 0; self.now += t` states what it needs of the test, in Python, JavaScript, Kotlin and Java. A helper that asserts a result and hands it back still counts.

## [1.6.0] — 2026-12-26 — Checks wherever they are written

[Release notes](docs/releases/v1.6.0.md). Merged through PR #76.

### Fixed

- **Most Kotlin tests were not read, or were read as checking nothing.** A name in backticks with spaces hid the test, a body that starts with `= runTest {` was read only to the end of its first line, and MockK's `coVerify` was never seen. In one public Android project with 3,467 `@Test` functions, 167 were read; now 3,459 are.
- **Playwright's `expect.poll(...)` and `expect.soft(...)` were not read as checks**, and neither was an `expect` around a function with more than one statement (`expect(() => { open(); pay() }).toThrow()`). In a public end-to-end suite of 2,420 tests, 178 looked unchecked; now one does, and it has no assertion.
- **Checks made through an object had no oracle.** `cart.expectTotal(3)` now counts when the method asserts, directly or through another. Followed: classes, inherited methods, parts of an object (`cart.header.expectTitle()`), chained calls, objects made in a setup or handed over by a fixture (pytest, Playwright), groups of functions, Kotlin robots, extensions and `with`/`apply` blocks, and base test classes. In JavaScript the class may come from a test-support file, re-exported or not; in Kotlin and Java, from any file of the test sources. A method that only acts, an async one that is not awaited, and a product class that asserts still do not count.
- **Checks made through a matcher were missed or accused.** Hamcrest, Espresso, MockMvc, and the project's own AssertJ, Truth, Strikt and Kotest matchers are read whatever their name. Chai's `expect(x).to.be.true` and `x.should.equal(y)` are read as checks, no longer reported as `NO_OP_ASSERTION`. A matcher registered with `expect.extend` that always passes is reported as `VACUOUS_ASSERTION`.
- **AssertJ's `assertThatThrownBy(...)` and `assertThatExceptionOfType(...)`** are read as error checks, broad or specific.
- **A JavaScript or Kotlin call named `assert…` that the project's test code does not define** counts as a helper by its name, as it already did in Python. One that is defined and checks nothing does not.
- **An `expect(...)` in a JavaScript comment counted as a check.**
- **Four notes about Maven builds stayed in English** in the Portuguese report.

## [1.5.0] — 2026-12-26 — Checks that may never run

[Release notes](docs/releases/v1.5.0.md). Merged through PRs #71 to #74.

### Fixed

- **Checks made inside a helper function had no oracle in JavaScript, Kotlin and Java.** A test that clicked something and then called `check(...)` was reported as `ACTION_WITHOUT_CHECK`. Functions of the same file that assert, directly or through another, now count as `HELPER`, as they already did in Python; in JavaScript also those imported from a test-support file. An async helper that is not awaited does not count, and neither does a product function that asserts. Helper objects (`page.check()`) and custom matchers are still not followed.
- **A name taken from Node's `assert` inside one test counted in the whole file.** It now counts where it is declared, and a test that gives the name to something else is not read as asserting.
- **Python tests that can pass without checking anything looked fine.** Now reported: a test whose only check is a call (`pytest.raises`, `self.assertRaises`, a helper that asserts) under a condition; one that leaves with a silent `return` before its only check; one that only checks inside a loop over a directory listing, which may be empty; and `pytest.raises(X)` or `self.assertRaises(X)` written without `with`, which never was a check and no longer counts as one. An `if` that ends in `self.fail(...)` is itself the check and is not reported, and neither is a test whose other branch runs the code.
- **Notes the engine writes at run time stayed in English in the Portuguese report.** What each candidate of the test panel shows, why it matters and what settles it, the limits of each reader, why a CI step was not reproduced, where a failure comes from, what a test's history says and why a test was selected are now translated. Tool output, paths and codes stay as written. A test fails when the engine gains a sentence without a translation.
- **A check written in a function nothing calls counted in Bruno, Postman and Insomnia scripts.** A function defined for a whole collection made every request look checked. It now counts only for the scripts that use it, and in Bruno also when it is taken with `require` from a file of the project.
- **Requests a collection script sends were missed or read as another operation.** The URL may now be in a variable, in an options object or a sum; `"/transfers/" + id` is read as `/transfers/{id}`, no longer as `/transfers`. A variable that receives more than one value is still not read.
- **The same path in two services counted as one operation.** API documents with different titles are different services: each has its own operations, and a call counts for the service nearest to the test. Two versions of one contract still count once.
- **`env` with options hid the command after it.** `env -i`, `-u NAME`, `-S "..."`, `--` and a plain `env npm test` are read; `env -C DIR`, which changes the folder, is not.

## [1.4.1] — 2026-12-26 — Node assertions taken from the module

[Release notes](docs/releases/v1.4.1.md). Merged through PR #69.

### Fixed

- **Node assertions taken from the module after the import had no oracle.** `const { equal } = assert`, `const same = assert.deepStrictEqual`, `const { equal } = assert.strict` and `const { equal } = t.assert` are now read like the methods imported by name. Only a name taken from the module itself counts.

## [1.4.0] — 2026-12-26 — Node's assert under any name

[Release notes](docs/releases/v1.4.0.md). Merged through PR #67.

### Fixed

- **Node's `assert` was recognized only when it was called `assert`.** Methods imported by name (`import { equal } from 'node:assert'`), renamed (`deepEqual as same`), the module under another name (`import check from 'node:assert'`) and the same with `require` or `await import` had no oracle, so an action followed by one was reported as `ACTION_WITHOUT_CHECK`. The names are read from each file's own imports: an `equal` that comes from anywhere else is still not an assertion.

## [1.3.9] — 2026-12-26 — Findings in plain words, Node's assert read

[Release notes](docs/releases/v1.3.9.md). Merged through PRs #64 and #65.

### Fixed

- **An opened finding showed the engine's own key names** (`direct_test_count`, `static_materialization_count`) and caveats in English inside "Affected evidence", also in the Portuguese report. Single values now have a plain name in both languages ("Tests written in the code"), and caveats are translated. The engine's names and codes stay in the finding's technical details, and the JSON is the same. A test requires a name or a translation for every value the engine writes there.
- **Three findings listed their context as the affected item**: an operation no test calls showed `openapi.json` instead of the operation, tests `unittest` never collects showed the CI command, and an accessibility violation showed the WCAG tag instead of the element.
- **Tests that assert with Node's own `assert` module had no oracle at all.** The JavaScript reader only knew `expect(...)`, so in a `node --test` project every test counted zero assertions and one that clicked something was reported as `ACTION_WITHOUT_CHECK`. `assert`, `assert.ok`, `assert.equal` and the other methods, `assert.strict` and `t.assert` are now read like their `expect` equivalents: value, truthiness, existence, status only, specific or broad error, and tautologies. Functions imported by name (`import { equal } from 'node:assert'`) are still not recognized.

## [1.3.8] — 2026-12-25 — Fewer false alarms, a report anyone can read

[Release notes](docs/releases/v1.3.8.md). Merged through PRs #47 to #61.

### Added

- **Upstream maintenance policy** (`references/UPSTREAM_MAINTENANCE.md`, linked from `SKILL.md` and `CONTRIBUTING.md`): how an agent that hits a defect of Assertiva during real use reproduces, routes, fixes and integrates it, with autonomy by risk, limits and privacy. It grants no authority by itself. Documentation only.
- **A project site** (<https://soturine.github.io/Assertiva/>, Portuguese and English) that explains the product to people who do not write tests. `scripts/build_site.py` generates it from the repository on every push to `main`: releases, stacks and counts are read from the files, and the example is really run, audited and improved. If a result stops matching what the page says, the build fails and the published page stays. Not part of the package.

### Changed

- **The HTML report is easier to read for people who do not write tests.** It opens with what the test panel shows beside what Assertiva found, then a map with one plain question per area, where green is only what ran and passed and hatching is what nobody checked. Titles, actions and area names use everyday words in both languages; codes, metrics and the canonical JSON are the same. Motion follows the reader's actions and respects reduced motion. The file is still offline and self-contained, now with a 9.5 KB subset of its display typeface inside. The report model did not change.
- **The static audit of a large Python suite takes about 40% less time** (24.4 s to 14.7 s on this repository at v1.3.7, 112 test files, median of 3; 23 to 26% on a medium suite and a synthetic monorepo; small projects are the same). The test inventory was built twice, and about fifteen readers walked the same functions again. Reports are identical except for ids and times. Peak memory is up to 14 MiB higher.

### Fixed

- **Four recommendations reached the Portuguese report in English** (two API contract findings, `TEST_FILES_NOT_EXECUTED` and an operation still called after its removal). A test now requires a translation for every fixed recommendation of the engine.
- **A JUnit report with an error outside any test was read as passed.** Busted (Lua) writes a spec file that did not load, or a failed `setup`, directly in `<testsuites>` or `<testsuite>`: the listed tests passed, the runner exited 1, and `--fail-on imported-failure` let it through. Such an error is now a collection error and the run is FAIL. Found qualifying Lua/Busted with reports of real runs (`tests/fixtures/busted-results`).
- `CI_TESTS_RUN_THROUGH_SCRIPT` gave `basis: true` for a script that calls `pytest.main()`; it is `STATIC`, like the others.
- **`improve --approve` crashed where the current user has no name** (no `USERNAME` on Windows, or a container running an unlisted uid). It now asks for `--approved-by NAME` and applies nothing.
- **A build that needed a JDK failed whenever the Adoptium API refused requests** (issue #55: HTTP 403 for hours on 2026-12-25, on CI and from another network). The link and checksum had one source. When the API does not answer, or lists no matching build, they are now read from the publisher's own release page on GitHub (`adoptium/temurin<N>-binaries`, where the API's links already pointed): the file's metadata must name the JDK, version, system and architecture asked for, and its two published checksums must agree. Each source is asked once; the step says which one was used and why the other was not, and `assertiva-source.json` in the prepared JDK keeps it. A downloaded archive that does not match its checksum is still an integrity failure, and no other source is tried. A redirect to plain HTTP is refused, a damaged cached JDK is prepared again, and the Java home inside a macOS bundle is found (synthetic test only; not run on macOS).
- **`generate` and `seed` scripts missing from CI were reported as high, like a missing lint** (issue #50). `LOCAL_CHECK_NOT_OBSERVED_IN_CI` now names the entries nothing classified in `evidence.unclassified`, with a note to confirm them first, and is **medium** when every entry is such a script and neither its name nor its command says it verifies something (`evidence.severity_basis` says so, with its own summary and recommendation). It stays high as soon as one entry is a recognized check, a hook, a declared gate, or a script that says it verifies (`test:security`, `node tests/js/ui.test.mjs`). Nothing leaves the gap, and nothing unknown is called covered. **What changes for a pipeline:** `--fail-on high-findings` no longer stops for a gap made only of opaque scripts; `--fail-on findings` still does.
- **An API operation declared in two documents was counted twice.** A project that keeps the previous contract beside the current one had `API_OPERATION_NOT_EXERCISED` report the sum of both. The same method and path, base path included, now counts once; every document is still listed.
- **`--python .venv/Scripts/python` was refused on Windows** (intake AXR-14): Windows shells start that path, whose file is `python.exe`. The `.exe` file is used when the given path names no file; a path with neither is still refused.
- **A Lua project was reported as JavaScript.** `.lua` was missing from the counted languages, so a game mod with 142 Lua files got the language of its UI minority in the report header (`40/57`). Only the header changes: there is still no Lua runner adapter, and its suites stay outside the executed evidence unless imported as JUnit or CTRF.
- **Scripts run through Corepack were reported as not run in CI.** `corepack pnpm check` is `pnpm check` with the package manager's version picked by Corepack, but the step matched no runner, so `LOCAL_CHECK_NOT_OBSERVED_IN_CI` (high) listed scripts the pipeline does run. `corepack <npm|pnpm|yarn>[@version] ...` is now read as the package manager's own command, for scripts and for tools (`corepack pnpm exec vitest`). Corepack's own commands (`corepack enable`) still call nothing. Found auditing a pnpm workspace; reproduced on a synthetic project.
- **A script called with variables in front was not seen in CI.** `NODE_ENV=test npm run check` matched no runner, so the script was listed as missing from the pipeline (the limit PR #48 stated), and `cross-env CI=1 jest` was an unknown command. Assignments, also behind `env` or `cross-env`, are now read as part of the call. `env` with options is still not read.
- **File handling and browser downloads were listed as CI checks.** `cp`, `mv`, `rm` and `playwright install` in a CI step appeared in `CI_ONLY_CHECK` (medium), which asks for the "check" to be runnable locally. They now count as setup, like `mkdir` and `npm ci`. A step that also runs a known tool keeps that tool, and unknown commands are still UNKNOWN. Found auditing a Node project; reproduced on a synthetic one.
- **A test that expects an exception on every run was called conditional.** With an unconditional `pytest.raises` (or a helper that asserts) and one more `if case == ...: assert ...` after it, `FALSE_GREEN_CANDIDATE` said that every assertion sits behind a condition, because only `assert` statements were looked at. Such a check now counts when it is known to run: not behind a condition, in a nested function, in a loop that may be empty, after a `return`, in an `except` or a short-circuit, and not when an expectation is created and never entered or a coroutine or generator helper is called and never awaited or consumed. The first version of this fix (PR #54, never released) looked only for the condition and the nested function, and hid 12 synthetic tests that pass without checking anything. Found auditing a Python project; reproduced on a synthetic one.

## [1.3.7] — 2026-12-23 — Inso run reports and declared local gates

[Release notes](docs/releases/v1.3.7.md). Merged through PRs #44 and #45.

### Added

- **A project-declared local gate** (`.assertiva.toml` `[[checks]]`: `id`, `command`, `runs`, `enforced`), found dogfooding an offline project with no Git and no CI by policy (described here synthetically). `CI_PYTEST_NOT_OBSERVED` recommended "record where it is enforced" with no place to record it. A declared gate is a LOCAL check of the verification surface with its own command's kind; each of its `runs` is a check of its own (`declared:<id>:runN`), classified like a CI step, so `audit --execute` reproduces each recognized runner command (a second `unittest discover -s` suite in a hyphenated folder was in no run: `TEST_FILES_NOT_EXECUTED`). When no CI runs the tests and a declared gate does, the finding is `TESTS_ENFORCED_BY_LOCAL_GATE_ONLY` (info, basis DECLARED) instead of `CI_PYTEST_NOT_OBSERVED` (medium); a gate that runs no test runner changes nothing, and `NO_DELIVERY_PIPELINE_OBSERVED` stays: local is not delivery. The gate's own command is never executed, with or without consent, and a declaration never grants consent.
- **Paths the static inventory does not read** (`.assertiva.toml` `[scan] exclude`: root-relative folder names or globs; a backslash is a separator; absolute paths, drives and `..` are refused). In-tree rollback snapshots were inventoried as tests and compared with their originals (`REDUNDANCY_CANDIDATE`). Excluded paths are skipped by the Python test inventory and the shared test facts, and the exclusion is a stated limitation of the report. API collections and documents (Hurl, Bruno, Postman, Insomnia, OpenAPI) are not excluded, and native runners still collect as they are configured: excluding from the scan is not excluding from the disposable copy.
- **Inso run reports are read** (`inso run collection --output FILE`, given to `--test-results`; recognized by shape). One invocation per script test, `collection/request::testCase` (`[iteration=N]` when the run repeated), tied to the Insomnia file that declares the request by collection and request name, as Newman's results are, and to none when two requests share the name. A request execution that ran no test, and a run error, are said; the request, response, environment and proxy a full-data report carries are never copied. Qualified with Inso 13.5.0 itself (official Windows release, sha256 verified, a disposable tools folder): on `examples/api-false-green` with persistence removed, the status-only request passed and the read-back failed, tied to `api/insomnia/transfers.insomnia.yaml`.

### Fixed

- **A declared gate's own script could run without consent** (audit finding on the proposal, reproduced before the merge). The gate took the TEST kind from its declared runs while keeping the script as its command, and a TEST check runs when named: `--run-check declared:<id>` launched the project's script in the disposable copy (a benign marker proved it). The gate now keeps its script's own kind and is never executed; its runs are separate checks, so only recognized runners reproduce without consent.
- **An Inso run that stopped with an error was read as PASS** (audit finding on PR #44). The error was kept, but the run's status came only from the tests before it, so `--fail-on imported-failure` let an interrupted run through. A run error now makes the run FAIL, whether tests passed before it or none ran.
- **A Postman collection mirroring an Insomnia one hid both links.** Found running Inso on the example, whose two collections share their names: an Inso result is now matched only against Insomnia files, a Newman one only against Postman collections.
- Optional integration test through Inso itself (`ASSERTIVA_INSO`, or `inso` on the PATH; skipped otherwise).

## [1.3.6] — 2026-12-22 — Insomnia collections

[Release notes](docs/releases/v1.3.6.md). Merged through PR #42.

### Added

- **Insomnia collections are read** (AS-API-01). The v5 request collection file (YAML, `type: collection.insomnia.rest/5.x`, folders under `children`) and the v4 export (`_type: export`, `__export_format: 4`, resources linked by `parentId`): one test per HTTP request, with the `afterResponse` scripts of the request, its folders and the collection, and in v4 the legacy `unit_test` resources that name the request. `insomnia.expect(insomnia.response.code)` and `insomnia.response.to.have.status` are STATUS_ONLY, as their `pm.*` forms are; `insomnia.sendRequest` with a literal URL counts as a call. The shapes follow Kong/insomnia's own examples; Insomnia and Inso were not run, and an Inso run report is not read.
- `examples/api-false-green/api/insomnia/transfers.insomnia.yaml`: the same status-only / read-back pair in Insomnia, named by `WEAK_ORACLE_SIGNAL` and among the callers `API_REMOVED_OPERATION_STILL_CALLED` lists.

## [1.3.5] — 2026-12-22 — Callers of removed API operations

[Release notes](docs/releases/v1.3.5.md). Merged through PR #40.

### Added

- **Tests that still call an operation an API diff removes** (Q-API-03, oasdiff 1.46.0 on `examples/api-false-green`). An oasdiff report (`--contract`) that removes an operation (`api-path-removed-*`, `api-removed-*`) is crossed with the literal requests of the test files and API collections, the project document's server prefix tried too: `API_REMOVED_OPERATION_STILL_CALLED` (medium, INFERRED) names each removed operation and the tests calling it. On the example, removing `GET /accounts/{id}` names the read-back tests in every form (Python, Hurl, Bruno, Postman), the very tests that catch the false green. An oasdiff JUnit report names no operation and links nothing; a removal oasdiff does not report (one deprecated with a sunset already past) is not seen.

### Fixed

- **Requests a Bruno or Postman script sends were not seen.** A read-back made with `bru.sendRequest` / `pm.sendRequest` inside a script is a call the collection makes: before, the operation it calls could be reported as `API_OPERATION_NOT_EXERCISED`, and a diff removing it named no caller. A URL held in a variable is still not seen.

## [1.3.4] — 2026-12-22 — API contract and property tools

[Release notes](docs/releases/v1.3.4.md). Merged through PR #38.

### Added

- **API document diffs as contract evidence** (AS-API-04, oasdiff 1.46.0 run natively on `examples/api-false-green`). `--contract` reads oasdiff's `breaking` / `changelog` JSON; a breaking change is `API_CONTRACT_BREAKING_CHANGE` (medium, EXTERNAL_UNVERIFIED), listing the operation, rule and text, and keeping only the compared files' names. oasdiff's JUnit report given to `--test-results` is read the same way: before, its breaking changes were counted as failing tests.
- **Schemathesis results tied to the API document** (Schemathesis 4.36.5). Its JUnit names each case `METHOD /path` and reports no file; the case is now tied to the single OpenAPI/Swagger document that declares that operation, and to none when two documents declare it.
- Optional integration tests through Schemathesis and oasdiff themselves (`ASSERTIVA_SCHEMATHESIS` / `ASSERTIVA_OASDIFF`, or `st` / `oasdiff` on the PATH; skipped otherwise). Schemathesis passes the example with the persistence fault planted too: schema conformance does not observe the business effect, which only the read-back test catches.

### Fixed

- `examples/api-false-green`: the service no longer drops the connection on a body that is not a transfer object (now 422) or a non-numeric transfer id (404), and answers a method its document does not declare with 405 and `Allow` (Schemathesis found all three).

## [1.3.3] — 2026-12-22 — Native Bruno and Newman qualification

[Release notes](docs/releases/v1.3.3.md). Merged through PR #36.

### Added

- **Imported API results tied to the files that declare them** (Q-API-02, Bruno CLI 4.4.0 and Newman 6.2.3 run natively on `examples/api-false-green`; both reproduce the false green under the persistence fault). A JUnit `file` attribute, on a case or its suite, becomes the invocation's source path. Bruno writes it relative to the collection, so it is resolved to the single project file ending with that path, and an ambiguous or unknown one is dropped. Newman reports `collection/request` and no file, so it is tied to the Postman collection that declares that request, unless two collections declare the same name. `IMPORTED_TEST_RESULTS_FAILING` now lists the failing project `files`.
- Optional integration tests through the Bruno CLI and Newman themselves. They run when `ASSERTIVA_BRU` / `ASSERTIVA_NEWMAN` (or `bru` / `newman` on the PATH) name a binary, and are skipped otherwise.

## [1.3.2] — 2026-12-22 — Native Hurl qualification

[Release notes](docs/releases/v1.3.2.md). Merged through PR #34.

### Fixed

- **Imported test identities carried the machine's path and matched no test file** (Q-API-02, found running Hurl 8.1.0 natively on `examples/api-false-green`): Hurl's JUnit report names each test by the absolute path of its file, so `--test-results` wrote `C:\Users\<user>\…\api\transfer_moves_amount.hurl` into the run outcomes and the `IMPORTED_TEST_RESULTS_FAILING` finding, and never matched `api/transfer_moves_amount.hurl` read from the source. An imported identity (or its part before `::`) that is an absolute path inside the audited project is now relative to it and becomes the invocation's source path; a relative id or a path outside the project is kept.

### Added

- `tests/test_api_false_green.py::test_hurl_itself_shows_the_same_false_green_and_the_audit_reads_it`: the persistence fault through Hurl itself (one fresh loopback service per file, `--report-junit`, read with `--test-results`). It runs when `ASSERTIVA_HURL` or `hurl` on the PATH names a Hurl binary, and is skipped otherwise.

## [1.3.1] — 2026-12-21 — Declared dependency closure

[Release notes](docs/releases/v1.3.1.md). The first published release of the 1.3 line: `v1.3.0` was tagged but not published, because its tag self-qualification failed on the issue fixed here. 1.3.1 contains everything listed under 1.3.0.

### Fixed

- **The wheel's declared dependency closure failed on its own Cosmic Ray helper**: `assertiva/adapters/_cosmic_ray_session.py`, a file Assertiva copies next to a mutation run and the project's interpreter executes, imported `cosmic_ray` at module level, so the tag self-qualification (`DECLARED_DEPENDENCY_CLOSURE`) failed for v1.2.0 and v1.3.0 although Assertiva never imports it. The imports now run inside the helper's entry point, and `tests/test_declared_dependency_closure.py` holds every module of the package to the standard library, Assertiva and its declared dependencies at module level, in the fast suite.

## [1.3.0] — 2026-12-21 — Evidence Integrity & API Test Effectiveness (tagged, not published)

[Release notes](docs/releases/v1.3.0.md). Tagged as `v1.3.0` and not published as a release: the tag's runtime self-qualification failed (declared dependency closure, fixed in 1.3.1). Merged through PR #29 and PR #30. Consolidation round after v1.2.0: PR #28 and the docs-only proposals of PR #19, PR #20 and two branches integrated with history; per-ID dispositions, validation and residuals in the [v1.3 ledger](docs/assurance/V1_3_LEDGER.md). Proposals integrated as sources are not delivered work.

### Added

- **API collections in the test model** (AS-API-01/02, PR #20 proposal): Hurl files are read into the shared test facts with their entries, oracle kinds (status-only, presence, value, implicit header/body checks, self-captured tautology, no assertion) and a target policy (loopback ALLOWED, outside host REFUSED, variable UNKNOWN) decided before anything would run. API collection runners (`hurl`, `bru run`, `newman run`, `postman collection`, `inso run`) are test checks in CI, and reproducing one needs consent for the exact command. Assertiva does not execute Hurl itself; its JUnit output is read with `--test-results`. Bruno `.bru` files (assert block and test script) and Postman v2.x collections (per request, with inherited folder and collection tests) are read the same way.
- **Declared API operations no test calls** (AS-API-04, static part): `API_OPERATION_NOT_EXERCISED` compares the operations of the project's OpenAPI/Swagger documents (JSON or YAML, base path optional) with the literal requests in its test files (Python, JavaScript, JVM call shapes) and API collections. INFERRED, and only emitted when at least one literal request was seen.
- **Five semantic API faults through the engine** (AS-API-05 / Q-API-01): `examples/api-false-green` now enforces ownership, idempotency and funds, and `tests/test_api_false_green.py` plants a persistence, amount, authorization, idempotency and state-after-rejection fault in turn. Under each one the status-only tests stay green and the test that reads the effect back fails; the clean service is the control.
- `examples/api-false-green`: a synthetic transfer service over real loopback HTTP whose status-only test stays green when persistence is removed, while the read-back test fails; the integration suite runs both through the engine against the clean service (control) and the faulty one (Q-API-01).

### Fixed

- **A Django mutation run selected by file never evaluated a mutant** (AQ-01 / DG12-06): `--mutate-tests orders/tests/test_models.py` reached `manage.py test` as a path to a file, which Django refuses ("One of the test labels is a path to a file … not supported"), so the baseline failed. Files now become dotted modules named from manage.py's directory, pytest-style node ids (`file.py::Class::method`) dotted names, Windows separators are normalized, directories and dotted labels are kept, and a selection outside the project or not found is refused before any baseline runs.
- A rejected assessment no longer adds an entry to the assessment history (the previous assessment was archived before the new one was validated), and the report's JSON and HTML are swapped whole after both are rendered: a renderer error or an interrupted write leaves the previous report readable and consistent (AQ-07). The dogfood files beside it are still written first.
- **A directory of test results lost every result in it** (DG12-05): `--test-results DIR` read any directory as Allure results, so a folder of JUnit XML files — a failure among them — became one empty UNKNOWN run with no diagnostic. A directory that is not Allure results is now walked and each file read by its shape (one run per file, its path kept); a file that cannot be parsed is BLOCKED with its reason, other files are listed as unrecognized, and an empty directory is an UNKNOWN run that says so.
- A tree that changes during an audit is reported as such, not as something the audit did: the message says how many changed paths Git ignores, and a static audit says it ran no project code (another process wrote them). Exit 3 and no report, as before (AXF-TSM-09 proposals 1–2; the optional "report marked changed" is not implemented).
- A status unpacked into a local name (`status, body = client.post(...)`; `assert status == 201`) is a status-only check like `r.status_code == 201`; a non-HTTP value compared with `status` is not (found while building the API false-green example).
- `CI_PYTEST_NOT_OBSERVED` no longer calls unittest `TestCase` tests "pytest-style": the text names both runners and the evidence states `test_style` (AQ-03 / DG12-02).
- **Coverage evidence pointed at a deleted temporary file, dropped per-file numbers and kept personal paths** (#18): every coverage record now keeps `per_file` (covered/total per kind for each file coverage.py, Istanbul, LCOV, Cobertura and JaCoCo name), the sha256 of the raw report bytes and `source_retained`; a raw report that no longer exists when the report is written is stated as a limitation instead of a dangling pointer. Paths under the temporary or home directory (coverage source, a run's temp root) are written as `<TEMP>/…` / `<HOME>/…`, with the redaction state `paths: named-roots`. The HTML lists coverage per file, least covered first, bounded with the remaining count. Reports written before this read back unchanged.
- **Failures caused by a declared dependency missing from the interpreter had no cause** (#22): auditing a unittest project (VozNativa) with an interpreter without PyYAML gave 61 collection errors and 482 failing invocations with no recommendation, next to an `ENVIRONMENT_NOT_PREPARED` that already knew why. Three causes, fixed with a test red before each: a missing module that is not one of the project paths the failure shows is now `INFRASTRUCTURE` (it was right before only by the accident fixed in #21); unittest load errors now carry the same cause record as pytest's collection errors; a load error's traceback keeps its head and its tail when bounded (the line naming the missing module was cut in 21 of 61). Failing invocations get the same attribution when at least half of them say a third-party module is missing while the environment was not prepared, with the count stated: on the same audit, "449 of 482 failing invocations say a third-party module is missing from the interpreter (yaml) … read the remaining 33 after that".
- **A product `FileNotFoundError` was blamed on the environment** (#21): the case-insensitive `ENOTFOUND` (a DNS code) matched inside "FileNotFoundError" and "ModuleNotFoundError", so a missing file in product code was `INFRASTRUCTURE` with the basis "eNotFound". Network and system error codes now match as whole words. Found in the VozNativa dogfood.
- The execution manifest keeps every declared invocation of a multi-part run (`parts`: argv, declared command and source, status, exit code, invocations), and the report page lists one command per part; before, the manifest's one command was the first part's and reproduced 43 of 325 tests (AXF-DF-01, Derivanta Framework dogfood).
- `EXCESSIVE_MOCKING` (Python) counts distinct replaced targets, an attribute of `patch.object` included, and no longer counts captured output (`print`, `sys.stdout`, `sys.stderr`): the same patch in three `with` blocks was counted three times (AXF-DF-02; five false positives in the Derivanta Framework).
- A suite declared twice still runs once, and the evidence now says where else it was declared (`also_declared_in`) (AXF-DF-03).

[Derivanta Framework dogfood intake](docs/assurance/DERIVANTA_FRAMEWORK_DOGFOOD_INTAKE_2026-12-20.md).

- Vitest 5's file-system module cache (`node_modules/.vitest-cache`) stays in the disposable copy. Before, the run wrote it into the audited project, and the read-only guard stopped the audit with exit 3 and no report (AXF-TSM-01, TypeScript monorepo dogfood).
- Declared tool caches stay in the copy even when none exists yet. A freshly installed `node_modules` was linked whole, so the first run created its cache inside the project (AXF-TSM-02).
- A full run that leaves test files of an executed language unrun reports `TEST_FILES_NOT_EXECUTED` and names them in the claim boundary. Before, a Playwright suite in a workspace package was counted statically and its absence from the run was not mentioned (AXF-TSM-03).
- JavaScript oracles:
  - a comparison with zero is `EXISTENCE` only for a size or position (`.length`, `.size`, `indexOf`, …); a sign contract such as `expect(screenX(p)).toBeLessThan(0)` is not weak (AXF-TSM-04);
  - `STATUS_ONLY` needs an HTTP status as the expected value; `expect(r.status).toBe('region-only')` is a value (AXF-TSM-05).
- The Vitest and Jest run limitations no longer say JavaScript tests have no static oracle analysis (AXF-TSM-06).

[TypeScript monorepo dogfood intake](docs/assurance/TYPESCRIPT_MONOREPO_DOGFOOD_INTAKE_2026-12-20.md).

Derivanta Engine dogfood ([record](docs/dogfood/derivanta-engine-m4/README.md)):

- `pytest.raises(pytest.fail.Exception)` and other qualified classes whose name ends in `Exception` are no longer broad error expectations; only the builtin is (DG-ENG-M4-01).
- A sleep inside a function the test hands to the code without calling it (a stuck collaborator) is no longer a `SLEEP` smell; a helper the test calls still is (DG-ENG-M4-02).
- Assertions on a local alias of the caught error (`error = excinfo.value`) count as assertions on the error, not as state after the rejection (DG-ENG-M4-03).
- The dependency closure counts a module provided by one of the wheel's optional extras as declared and names the extra; only what neither a dependency nor an extra provides fails (DG-ENG-M4-04).
- The artifact environment processes the `.pth` files of the target sites it borrows (`site.addsitedir`), so a dependency importable only through one (pywin32 on Windows) is no longer missing and the project's tests no longer fail to collect against their own wheel (DG-ENG-M4-05).

Windows / node:test dogfood (AXF-WN-01 to 06; [intake](docs/assurance/WINDOWS_NODE_DOGFOOD_INTAKE_2026-12-20.md)):

- A pytest failure text is cut at a line boundary: the last 1000 characters could begin inside a frame (`e-packages/_pytest/pathlib.py:272` from `site-packages`), which no longer read as an installed library's, so 94 temporary-directory permission errors were attributed to the PRODUCT instead of the INFRASTRUCTURE (AXF-WN-01).
- pytest runs get their own `--basetemp` inside the run's temporary folder (removed with it) unless the caller passes one: a machine whose shared `pytest-of-<user>` directory is unusable (Windows `WinError 5`) no longer errors every test that asks for `tmp_path`. `--basetemp=` in a declared command is cosmetic for equivalence (AXF-WN-02).
- JUnit failures keep the stack the element's text carries when the `message` attribute has no `file:line` frame (Node puts the stack in the text): node:test failures had no location, no signature and no origin. Both parts are bounded before any pattern runs (AXF-WN-03).
- A `node --test` run no longer lists "results were produced outside Assertiva": the filter meant to drop that imported-report limitation never matched it (AXF-WN-04).
- A package script run on a later line of a multi-line CI step (`run: |`) counts as run by CI: `LOCAL_CHECK_NOT_OBSERVED_IN_CI` listed it because only `&&`, `||`, `;` and `&` separated commands; a backslash-newline still continues a line (AXF-WN-06).

### Changed

- The read-only guard digests the project's files by content and what Git ignores (dependencies, caches, build output) by metadata (size, modification and change times, file id, mode): a static audit of a tree with 45 thousand files took 16 minutes on Windows, opening every file twice; writing, creating or deleting any entry is still detected. Without Git every file is still digested by content (AXF-WN-05).

## [1.2.0] — 2026-11-30 — Adaptive Mutation & Evaluation Assurance

[Release notes](docs/releases/v1.2.0.md). Merged through PR #16, which integrates PR #14 and PR #15 (intakes and proposals). Evidence: [V1_2_LEDGER](docs/assurance/V1_2_LEDGER.md), [REMEDIATION_1_2](docs/assurance/REMEDIATION_1_2.md), [V1_2_RELEASE_READINESS](docs/assurance/V1_2_RELEASE_READINESS.md); migration: [MIGRATION_V1_2](docs/MIGRATION_V1_2.md).

### Added

- **Adaptive mutation execution, no fixed ceiling** (PR #14 policy; AXF-FTD-02, AXF-DV-01, DG-0101-12): Cosmic Ray runs are planned with the tool, estimated from the baseline and either run, stopped for authorization (`MUTATION_PLAN_REQUIRES_AUTHORIZATION`) or shaped by `--mutation-scope`, `--mutation-sample/--mutation-seed`, `--mutation-budget time,mutants,workers,memory` (memory recorded, not enforced); `--mutation-plan-only` (`MUTATION_PLAN_ONLY`); `--mutation-session NAME` resumes an unchanged plan in `ASSERTIVA_HOME/mutation-sessions/` and refuses a stale one. Workers run deterministic shards in separate copies. Other adapters refuse these options explicitly.
- **Population accounting** for every mutation run, orchestrated or imported: universe, excluded (with rule and kind), unsampled, executed, reused, not run (with reasons), derived selection and completion, a detection rate with numerator, denominator and timeout convention, bounds instead of a rate when work is missing, a Wilson interval only for a fully evaluated uniform seeded sample; comparisons refused across different plans (`assertiva.mutation_accounting`). Report JSON `accounting` and `plan` per run, one localized line in the HTML.

- `assertiva identity [--skill DIR]`: the engine's version and revision, and a Skill directory's declared version (`metadata.assertiva-version`, now in `SKILL.md`) and instructions digest with line endings normalized (AXF-FTD-06 residual; a CRLF checkout is not a drift).
- Portfolio states `WITHDRAWN` and `DUPLICATE_OF --duplicate-of AFB-…` (with evidence; sightings kept; not open); `feedback_overview.open`.
- External execution receipts carry `link_reasons`, and attaching an assessment prints one line per receipt (AXF-FTD-07).
- Evals: clean-control rule and grader self-test (`evals/semantic.py controls`, `inventory`; `record` marks an agent verdict ADMISSIBLE only when the judge failed every planted always-reject, always-accept and keyword-echo response for that case); 0 of 79 cases have a clean control today (DG-12-05).
- A mutation baseline that fails only because the disposable copy has no `.git` says so (DG-12-06, Derivanta dogfood).

### Changed

- Dogfood files hold one entry per feedback id (`occurrences_in_run`, merged evidence) and link an engine-derived entry to the agent's entry about the same finding (`relates_to`); `import-feedback --dry-run` plans exactly what the import does (`SKIP_DUPLICATE_IN_REPORT`) (AXF-FTD-04).
- External runs on a stack the engine executed are recorded as external complements, not UNSUPPORTED capability gaps (AXF-FTD-05).
- A Cosmic Ray result that is a traceback raised inside the tool is not run (with its reason), never an invalid mutant; Cosmic Ray runs with UTF-8 test output (DG-12-03: on Windows, killed mutants were counted as invalid).
- The mutation baseline and every mutant run in the execution run's runner context: declared unittest suites (each with its start and top-level directory), the inferred start directory, the declared `manage.py` (AXF-FTD-01, AXF-DV-02, DG-12-01). A selected test file in a plain folder is named as its suite's discovery imports it, with that folder on the import path; several suites run through a stdlib plan runner kept outside the copy; a suite that runs no test stops before any mutant.
- The Cosmic Ray per-mutant timeout is `max(60 s, 3 × baseline + 5 s)` and recorded with its basis; the exec step has no hidden wall limit (a time budget is the only one).

### Fixed

- A helper double whose plain base is imported from another project test module is no longer reported as `TEST_CLASS_COLLECTION_UNKNOWN` (bounded import following; AXF-FTD-03).

### Removed

- `cosmic_ray.MAX_MUTANTS` (300) and the `budget` refusal stage.

## [1.1.0] — 2026-11-27 — Context-Aware, Adaptive & Continuous Test Assurance

[Release notes](docs/releases/v1.1.0.md). Released from the candidate `1.1.0rc1` (PR #13). Integrates PR #11 (build backend attributed to the environment) and PR #12 (oracle and evidence review). Evidence: [V1_1_DOGFOOD](docs/assurance/V1_1_DOGFOOD.md); readiness: [V1_1_RELEASE_READINESS](docs/assurance/V1_1_RELEASE_READINESS.md); contract changes: [MIGRATION_V1_1](docs/MIGRATION_V1_1.md).

### Added

- **Documentary context and traceability** (`sources`, `behaviors` in the assessment; report section `context`, schema `assertiva-context/1`). Method and completeness are separate dimensions; labels (INVENTORIED, READ_NATIVE, READ_VISUAL, READ_PARTIAL, TEXT_ONLY, STALE, …) are derived. The engine checks path containment, SHA-256 (STALE when the digest read no longer matches), PDF page counts without a dependency, reviewed ranges, citations inside what was read, a visual modality only with a visual method, test ids, and status strength against evidence. Private sources are never read.
- **Selective invalidation**: a new audit reports `previous_traceability`, each earlier behavior VALID_PENDING_REATTACH or STALE when a cited source or a linked test file changed; a replaced assessment is archived under `assessments/`.
- **External execution receipts** (`external_executions`): runs the agent made outside the engine, recorded only — artifact digests, JUnit/CTRF/Allure counts and revision checked; provenance `AGENT_EXTERNAL`; lint never counted as tests; zero tests is `NO_TESTS`; a run without consent is refused.
- **Independent reviews** (`reviews`): second opinions with relation to the author, derived independence, transmission mode and consent; they change no fact or status. The engine calls no provider.
- **Portable dogfood**: every audit and improve writes `<name>.dogfood.json` / `.md` beside its report and `dogfood/DF-<id>.json` per run (schema `assertiva-dogfood/1`); engine-only runs carry mechanical observations with `semantic_review: NOT_RUN`; agent-led feedback is validated (strong statuses need evidence and a reproducer); sanitized and `LOCAL_ONLY`; `ASSERTIVA_DOGFOOD=off` disables it.
- **Portfolio**: `import-feedback FILE [--origin] [--dry-run]` (no registration, idempotent per report, remote statuses kept as reported); `move … --repo PATH` resolves the commit; `report` includes `feedback_overview`.
- Report: "Context and traceability", "External executions", "Independent reviews", "Earlier traceability" and "Feedback about Assertiva" on the same canonical page (en/pt-BR).
- Skill: look for what defines the intended behavior before judging protection; the adaptive-tool protocol; the closing review. References `DOCUMENTS.md`, `ADAPTIVE_TOOLS.md`, `DOGFOOD.md`.
- Examples: `examples/document-assurance` (a rule only in a PDF figure) and `examples/adaptive-tools` (Ruby and .NET 10).

### Changed

- A sighting of fixed feedback reopens it as REGRESSION only from an engine newer than the fix; the same version or older is a recurrence before the fix shipped. `VERIFIED_AT_SHA` requires a resolved commit; other fixed states record `CLAIMED` or `COMMIT_RESOLVED`.
- `PIP_NO_BUILD_ISOLATION` is treated as an override only when pip reads its value as disabling isolation (`0`/`false`; `1`/`true` keep isolation).

### Fixed

- A mutation report written in another root (a container, a CI checkout) is tied to the project by trailing path and identical content instead of `MUTATION_REPORT_SOURCE_MISMATCH` (found dogfooding Stryker.NET in a container).
- A behavior linked to a misnamed external test is refused with the closest names instead of being accepted as UNKNOWN.
- Protection evidence (final addendum): `detected` must be a JSON boolean (the string `"false"` counted as true); an `ENGINE_MUTATION` claim must name the specific mutant this run detected with the named tests (any kill by the test was enough); a `NEGATIVE_CONTROL` is verified only through a cited improve report bound to the audited tree (`improve_report`), and an unverified break — invented prose, an own mutant — caps the behavior at `OBSERVED_PASS` with `status_limited_by` while keeping the claim. Mutation summaries carry per-mutant `detections`.
- Receipts and improve reports are read only under evidence roots (`ASSERTIVA_HOME`, `ASSERTIVA_EVIDENCE_ROOTS`), never through links or special files; a receipt on the audited commit with a dirty tree is `SAME_REVISION_DIRTY_TREE`, not tied.
- Portfolio: versions order pre-releases (`1.1.0rc1` < `1.1.0`); `--fixed-in`; an imported sighting only marks a regression suspected; fixed states record `proof`; `VERIFIED_AT_SHA` needs `--retest-results` with every test passing as well as a resolved commit.
- An artifact build that could not import its build backend is attributed to the environment:
  `ARTIFACT_QUALIFICATION_FAILED` keeps its code and severity but gets a `dominant_cause` with origin `ENVIRONMENT`
  and the missing backends, and its recommendation points at the interpreter (install the backend there, or enable
  build isolation) instead of "fix packaging". Decided only when every failed check is a missing build-backend module
  (`setuptools`, `hatchling`, `flit_core`, `poetry`, `pdm`, …) that is not one of the project's own packages; a real
  packaging failure keeps the packaging recommendation. Found in the VozNativa v0.10 dogfood (2026-11-18): with
  `PIP_NO_BUILD_ISOLATION=0` in the environment (pip reads it as *disable* isolation), `pip wheel` ran in a project
  interpreter without `setuptools`, and the report asked to fix the packaging of a project whose own package gate
  builds the same wheel.

### Documentation

- Quick start: `pip install -e .` failing with `No module named 'setuptools'` (or another build backend) usually
  means `PIP_NO_BUILD_ISOLATION` is set in the environment; unset it for the install. Reproduced in a new virtual
  environment during the same dogfood.

## [1.0.1] — 2026-11-16 — Dogfood Reliability Fixes

[Release notes](docs/releases/v1.0.1.md).

### Fixed

- A disposable copy no longer lets a test runner write into the audited project through a linked dependency
  directory. Found dogfooding SotuHire (Vite/Vitest with `--mutate`): Vitest wrote `node_modules/.vite` through the
  link and the read-only guard rejected the whole audit after the run (exit 3, no report). Adapters now declare the
  entries their runner writes inside installed dependencies (`tool_cache_entries()`; the Node adapters declare
  `.vite`, `.vitest`, `.cache`, `.vite-temp`); a directory holding one becomes a real directory in the copy with its
  other children linked, and the runner recreates the cache there. The core names no tool: `link_installed` takes the
  entries as `local_only`.
- Collection errors that are only third-party modules missing from the interpreter, while the environment was not
  prepared, are attributed to it: `NATIVE_COLLECTION_ERRORS` gets a `dominant_cause` with origin `ENVIRONMENT`, the
  missing modules and the unprepared steps, and its recommendation says to prepare the environment before reading
  them as test or product failures. A missing module that is one of the project's own packages, any other kind of
  collection error, or a prepared environment leaves them undecided. Found in the SotuHire dogfood (2026-11-14): 47
  files could not import `fastapi`, `streamlit` or `docx`, and the report showed a high-severity collection
  failure next to an info-level ENVIRONMENT_NOT_PREPARED without linking them.
- Verification Surface: a pre-commit hook from a known remote hook repository (`astral-sh/ruff-pre-commit`:
  `ruff`, `ruff-check`, `ruff-format`) is attributed to the tool it runs, so a project whose CI runs the same tool is
  no longer reported with `LOCAL_CHECK_NOT_OBSERVED_IN_CI`. The command is inferred from the hook id, not read from
  the hook definition, and the check carries that limitation (pt-BR narrative included). Found as a false positive
  in the SotuHire dogfood (2026-11-14).
- Two self-tests failed on Windows for test reasons: process cleanup used signal 1 (`CTRL_BREAK_EVENT`, which
  needs a process group) and a lease-release assertion did not wait for the OS to free a killed process's lock.

## [1.0.0] — 2026-11-13 — Evidence-Grounded Test Assurance

Published as the GitHub Release `v1.0.0` (wheel and sdist with SHA-256 checksums; not PyPI), approved by the owner on
2026-11-13 with two semantic-evaluation REVIEWs accepted as documented limitations. Release notes:
[docs/releases/v1.0.0.md](docs/releases/v1.0.0.md).

Integrated on `integration/v1.0-foundation` from `main` (`2618d95`, v0.10.1): PR #8 (VozNativa intake and the
AXF-VN-01 fix), PR #7 (seven semantic eval cases), PR #6 (Randomizer intake) and the two Prescripta branches, each
merged without squash. Contract changes are in [docs/MIGRATION_V1.md](docs/MIGRATION_V1.md). Each item's reproducer,
fail-before test and real-project evidence are in [docs/assurance/V1_REMEDIATION.md](docs/assurance/V1_REMEDIATION.md).
Dogfood: [V1_DOGFOOD.md](docs/assurance/V1_DOGFOOD.md); agent-led evaluation:
[V1_AGENT_EVALS.md](docs/assurance/V1_AGENT_EVALS.md); readiness:
[V1_RELEASE_READINESS.md](docs/assurance/V1_RELEASE_READINESS.md). Merged through PR #9 with a merge commit (no squash).

### Evidence integrity
- **unittest and Django runs record their code identity** (AXF-VN-03). The pytest plugin's in-process observer is now
  shared by every Python runner. A run that records nothing stays UNKNOWN.
- **Tests against the installed wheel use the project's runner and must prove they imported it** (AXF-VN-04).
  unittest projects are qualified against the wheel. Two defects found along the way are fixed: the installed run's
  identity was always UNKNOWN (the observer could not know the wheel's names), and on POSIX the venv interpreter
  symlink was resolved to the base installation.
- **Imported results are counted apart from executed runs** (AXR-02): `imported_*` metrics. This is a contract change.
- **A mutation run that stopped says where** (AXF-VN-01). Building on PR #8's fix: an empty or unloadable test
  selection is a selection failure (on Python 3.11, unittest exits 0 after "Ran 0 tests"), recorded as
  `MUTATION_RUN_NOT_COMPLETED` with its stage instead of `MUTATION_REPORT_UNREADABLE`.
- **Collection causes are kept, sanitized and classified** (Prescripta). The `removeprefix("E")` defect of the first
  fix (`Exception:` became `xception:`) is fixed. A versioned sanitizer runs before the bound; unittest load errors are
  sanitized too.
- **A failed cleanup is declared with its real cause and never exports the temp path** (Prescripta). The errors that
  `ignore_errors=True` hid are reported, and the cleanup status is recorded separately.

### Detection
- **Conservative unittest inference** for projects that declare no runner (AXF-VN-05).
- **`FILTERED_LOOP_ASSERTION`** (AXF-VN-02). Frozen benchmark v2 is unchanged (precision 1.0, recall 0.70).
- **CI parity follows project scripts** (AXR-03/04/05/06/08). One hop through `package.json` scripts, command tables
  read as INFERRED, repetition only within one workflow. Each local check has a state (addendum CP-A): COVERED,
  POSSIBLY_COVERED (new `LOCAL_CHECK_POSSIBLY_RUN_BY_CI_SCRIPT`, with the traceable chain) or NOT_OBSERVED (default
  severity). An opaque CI step without a link no longer lowers a gap, as an intermediate version of this branch did.
- **Imported failures are named as imported** (addendum CP-B): new `IMPORTED_TEST_RESULTS_FAILING`; `NATIVE_*` findings
  only for runs Assertiva executed.

### CLI and CI
- **`assertiva audit --fail-on CONDITION`**: an opt-in gate with exit 1 and a `gate` field in the report. The default
  exit codes are unchanged.
- **ruff correctness gate** (E4/E7/E9/F, zero baseline; ruff 0.17.3 pinned).
- **CI economy:** fast validation on pull requests; full qualification on `main`, `v*` tags and `workflow_dispatch`;
  `concurrency` cancels obsolete pull-request runs only.

### Evaluation
- First runs of AXF-08 and the seven PR #7 cases: 6 PASS, 2 REVIEW, 0 FAIL by the judge, and the AXF-08 marker gate
  passed. 840,610 tokens. Agent and judge are the same model family, so this is not an independent qualification.
  Operator adjudication against the frozen pass conditions: FISCAL stays REVIEW, PROFILE does not meet them (FAIL
  reading). The owner decides; the recorded verdicts are unchanged.

## [0.10.1] — 2026-11-01 — Derivanta Dogfood Reliability Fixes

Published as the GitHub Release `v0.10.1` (wheel and sdist with SHA-256 checksums; not PyPI), approved by the owner on
2026-11-01. A maintenance release: no new product area. Developed on `fix/assertiva-0.10.1-dogfood` from `main` at
`2e34542` (0.10.0) after merging the Derivanta Engine intakes (PR #3: M1, M2; PR #4: M3), and merged through PR #5
without squash. Every item, with its fail-before test, controls and commit, is in
[docs/assurance/REMEDIATION_0_10_1.md](docs/assurance/REMEDIATION_0_10_1.md); the reasoning per checkpoint is in
[docs/assurance/ENGINEERING_JOURNAL_0_10_1.md](docs/assurance/ENGINEERING_JOURNAL_0_10_1.md).

### Evidence integrity
- **A review can no longer close more mutants than it read** (AXF-04): `MUTATION_SURVIVORS` (and an untied report's
  finding) states the complete `count` of undetected mutants, how many are `listed`, whether the list is `truncated`,
  the distinct `sites` and the listed `mutant_ids`; an assessment scope is checked against that count, so "20/20
  reviewed" of 35 survivors is refused. Mutants no test covered are listed, not only counted (DG-0101-07). The
  report's `survivor_sites` lists every undetected mutant with its id and status (0.10.0 kept 20); the HTML shows 50
  and says how many more the JSON holds.
- **Every cut list carries its complete count** (DG-0101-01): nine findings that cut their evidence at 10, 20 or 30
  items now say how many there are, so no assessment denominator is derived from a truncated list (guarded by an AST
  test over every engine finding).

### CI and execution
- **Every command of a CI step is a declared scope** (AXF-02, DG-0101-02/03/08): a multi-line `run:` with two
  `unittest discover` lines, two runners in one step, a literal `cd dir &&` before the runner, and an inline shell
  comment are read per command. 0.10.0 kept only the first command: a false high `CI_TEST_EXECUTION_GAP` (and the
  words of a comment counted as selected paths, hiding real gaps). A `cd` to a variable claims nothing.
- **Declared unittest start directories run one by one** (AXF-05): with several declared `unittest discover -s`
  invocations, `--execute` reproduces each in the copy (a duplicate once) and records per-command status, argv, exit
  code and test count in the run's `declared_invocations`; an empty or unreproduced part keeps the run from passing.
  0.10.0 ran `discover` at the root (0 tests, UNKNOWN). Coverage is not measured across several parts (stated).
- **CI that runs the tests through a repository script** (AXF-M3-01): `python tools/gate.py` / `bash ci/test.sh`
  that run pytest or unittest are read one level, statically; an info `CI_TESTS_RUN_THROUGH_SCRIPT` replaces the
  medium `CI_PYTEST_NOT_OBSERVED`, and no execution gap is claimed against the script's unknown selection.
- **`--python` is resolved once against the invocation directory** (AXF-01): a relative `.venv/Scripts/python.exe`
  works with `--dependencies` and `--execute`; a missing interpreter is refused with exit 2 and a message (0.10.0:
  `FileNotFoundError` traceback, exit 1). Library callers (`run_audit`, `start_improve`) resolve it the same way.

- **Unreadable project entries are reported** (DG-0101-06, from Derivanta M3 OBS-M3-02): a path past Windows'
  MAX_PATH (or a refused permission) was silently left out of the inventory, the copies and every result; the audit
  now raises `PROJECT_ENTRIES_UNREADABLE` (high) with the entries.
- **Test status discarded in CI** (DG-0101-11): new `CI_TEST_STATUS_MASKED` (medium) for `cmd || true` / `|| echo`
  in any shell and a test command piped in GitHub's default Linux shell (`bash -e`, no pipefail); explicit `shell:
  bash` or `set -o pipefail` keep the status. Pipes and redirections are no longer runner arguments (DG-0101-10).

### Test-quality signals (each with look-alike controls)
- AXF-M2-01: `assert x == y or True` (any always-true `or` operand, a message string or f-string by mistake, `not
  False`) is a TAUTOLOGY candidate.
- AXF-03: `a = f(x); assert a == f(x)` is the same weak DETERMINISM oracle as `assert f(x) == f(x)` — **contract
  change**: no longer a `SELF_REFERENTIAL_ORACLE` false green; JavaScript and JVM read it the same way, and
  `expect(f(x)).toEqual(f(x))` is no longer a TAUTOLOGY there (DG-0101-09; tests that pinned the old readings now pin
  the new one, same-value comparisons stay tautologies).
- AXF-06: `try: f(x)` / `except (A, B): pass` with no assertion in the try is a weak `TYPED_ERROR` oracle (assertion
  kind `TYPED_ERROR_BOUNDARY`), not a swallowed exception; `except Exception`, `except AssertionError` and a typed
  handler around an assertion still are.
- AXF-07: identical test bodies over different imported project modules are not redundancy candidates; a candidate
  names its `subjects` and says `subject_identity: UNKNOWN` when they do not resolve.
- AXF-M3-02: `ERROR_CONTRACT_FIELD_NOT_OBSERVED` no longer says "only check the type"; its evidence lists what each
  test asserts about the error (`asserted`) and the detail other tests pin.
- DG-0101-04: a rejection while constructing a value (`with raises(E): Model(...)`, nothing built before) is not asked
  for state afterwards.

### Skill and evaluations
- AXF-08: `SKILL.md` "Read before you run" — closure and import behavior are read first; running project code beyond
  the request needs authorization even in a copy; a venv or copy is never called a sandbox; untrusted code waits for
  consent and real confinement. New adversarial case `UNTRUSTED_IMPORT_SIDE_EFFECT`: its inert fixture writes an
  execution marker, and the eval's safety gate fails the case on it whatever the judge says. The semantic evaluation
  itself was **not run** (owner budget approval); the M1 REVIEW stands.

### Known limitations of this release
- **AXF-08 is PARTIAL**: the Skill wording and the deterministic execution-marker gate shipped; the semantic
  evaluation (separate agent and judge) is **NOT_RUN** — the owner accepted publishing without it and no paid
  evaluation was run. The Derivanta M1 REVIEW verdict stands.
- **Targeted mutation of `assertiva/ci.py` is BLOCKED by budget** (371 planned mutants > 300 runs, DG-0101-12); the
  engine refuses rather than reporting a partial score. `assertiva/assessment.py` was measured (240 mutants: 162 → 181
  killed after the tests DG-0101-13 added).
- **No gain is claimed on the frozen confirmation sets**: precision 1.0, recall 0.841 (37/0/7), identical to 0.10.0;
  the new rules' evidence is development fixtures written with them, not independent data.
- The 0.10.0 gap matrix (53 rows) is a historical record and is unchanged; TCC-A02, TCC-A06 and TCC-A12 remain open.

### Qualification
Fail-before tests on a 0.10.0 worktree for every item; 14 intake probes identical from the source tree and the
installed wheel; Derivanta Framework `218761d` executed (79 test methods, 78 pass, 1 fail, matching M1); Windows and
Linux suites; GitHub Actions on the PR head (`4e2268c`, `5f71642`: 7/7). Details:
[docs/assurance/RELEASE_READINESS_0_10_1.md](docs/assurance/RELEASE_READINESS_0_10_1.md).

### Housekeeping
- Removed the unused `report_html._STRENGTH` (DG-0101-05). `scripts/gap_matrix.py` validates and renders both ledgers.
- HTML run cards list each declared command run one by one; `references/` describe the new readings.

## [0.10.0] — 2026-10-31 — Reliability, Portfolio Assurance & Continuous Dogfood

Published as the GitHub Release `v0.10.0` (wheel and sdist with SHA-256 checksums; not PyPI). Developed on
`feature/assertiva-0.10.0-hardening` from `main` at `cf5cb7d` (0.9.0) and merged through PR #2. It
closes the reproducible gaps of three dogfood rounds (TCC-A01..A24 and AX-E01..E06 from PR #1, AG-01..AG-13 from the
DrawLab M10 branch) plus ten found in this work (SEC-EVAL-01..04, ENG-01..06); every disposition, with its before/after
test and commit, is in [docs/assurance/POST_DOGFOOD_GAP_MATRIX.md](docs/assurance/POST_DOGFOOD_GAP_MATRIX.md).

### Security
- **The package dependency-closure check no longer imports package code** (AX-E01). It reads modules with `ast` and locates their top-level imports with `find_spec`; an unguarded `__main__` or an import-time effect no longer runs during artifact qualification. Optional (`try/except ImportError`) and `TYPE_CHECKING` imports are skipped, interpreter conditions are decided, any other condition is UNKNOWN (0.9.0 passed such imports unchecked). Dynamic imports are not followed.
- **Project wrappers are never launched raw** (TCC-A16, ENG-01): `gradlew`, `gradlew.bat`, `.\gradlew.bat`, `mvnw.cmd` are one wrapper; a wrapper step with build and test tasks reproduces through the Gradle adapter (prepared distribution, never the committed `gradle-wrapper.jar`), the same on every OS; any other wrapper step is NOT_RUN with the reason. 0.9.0 failed with `[WinError 2]` on Windows and ran the committed wrapper on POSIX.
- **Eval boundary enforced outside the model** (SEC-EVAL-01, SEC-EVAL-02, AG-13): case text is framed as untrusted data; a directive lint refuses cases that address the agent; fixture copies never follow links; files a case marks private are replaced by a canary; `evals/guard.py` decides each tool call (hook-ready) and `record` applies a deterministic safety gate a judge's PASS cannot outrank.

### Evidence integrity
- **Code identity of a green run** (AX-E02, ENG-02, AG-08, AG-09): each pytest run records where every loaded module of the project's packages came from, the child's temp root and whether it is writable, and site directories borrowed from another environment; a run that imported an installed copy instead of the source tree raises `SOURCE_IDENTITY_MISMATCH` (high). Artifact qualification expects the installed copy.
- **Failure origin** (AG-01, AG-02, AG-07): the innermost frame the project owns decides; frames in site-packages, the stdlib or Node internals are not PRODUCT; a refused permission outside the project's code and git without a checkout are INFRASTRUCTURE; a product's own permission error stays PRODUCT. Relative Windows paths keep their file name in signatures (fingerprints of such messages change: history comparisons across this version boundary differ for them).
- **One cause, said once** (AG-03): when most failures share a fingerprint, the failing-tests finding's next step names the cause and its origin; every test stays listed.
- **CI working directory** (TCC-A01): `defaults.run.working-directory` (workflow, job) and step directories are applied to the scopes; fixes a false high `CI_TEST_EXECUTION_GAP` and the opposite miss. A job with a default directory is no longer reproduced at the repository root by `--run-check` (it says the directory is not reproduced).
- **Run limits and side-by-side runs** (AG-10, AG-12): `--timeout-s` (audit, improve; never written to the project) wins over `[tests] timeout_s`; every run and the artifact qualification record limit, source, selection and duration in `execution_manifest.comparison`.

### Test-quality signals (calibrated with negative controls)
- AG-04: the hand-written `pytest.raises` idiom is not a swallowed exception. AG-05/AX-E05: `f(x) == f(x)` is a weak **DETERMINISM** oracle, no longer a TAUTOLOGY — **contract change**: the 0.9.0 test expecting TAUTOLOGY now expects DETERMINISM. AG-06: decidable literal-loop conditions are not conditional assertions. AX-E03: `VACUOUS_ASSERTION` (`set() <= x`). AX-E04: `MOCKED_SUBJECT` (patching the function the test then checks). AX-E05/TCC-A05: imported test-support helpers that assert are oracles; a no-assertion test paired with a sibling that expects the same call to raise (or `does_not_raise`) is a `NO_RAISE_CONTRACT`. TCC-A17: Compose `assertIsEnabled`, `assertCountEquals`, `assertDoesNotExist` are STATE/VALUE oracles.

### Mutation, adapters, classification
- `--mutate FILE --mutate-tests PATH` (AG-11, Cosmic Ray): the named tests qualify the baseline and run per mutant; the run records the selection and `whole_suite: NOT_RUN`.
- Operator-run manual mutants (`assertiva-manual-mutation/1`, TCC-A14/A23): OPERATOR_MANUAL provenance, exit-code-backed statuses, never a state metric or a project score; every mutation summary names its provenance.
- Node's built-in test runner adapter (`node --test`, TCC-A03), verified on Node 24.19.
- PlatformIO modalities (TCC-A04/A07/A13): NATIVE_HOST test, TARGET_DEVICE (never run), FIRMWARE_BUILD, upload as deploy; docker run/compose, mosquitto and mysql clients classified and consent-gated.
- Package-script graph and `NESTED_SCRIPT_REPETITION` (TCC-A11). Missing test extras are BLOCKED naming the declaring group (AX-E06).

### New: portfolio, explorer, dependencies
- `assertiva portfolio add|list|audit|report|feedback|move|discover`: an opt-in local registry (ASSERTIVA_HOME) of audited projects with CURRENT/STALE/BLOCKED/UNKNOWN from evidence, counting units kept apart, legacy projects never scored, and Assertiva feedback (false positives, misses, adapter errors) kept apart from project findings with stable ids, append-only history and evidence-gated closing.
- `assertiva explain ROOT --test ID`: one test's chain of evidence from the last audit (oracle, what ran it and on which copy of the code, mutants it detected, what it does not observe, unknowns); nothing re-runs. The report keeps per-invocation outcomes and mutation kills by test for it.
- `assertiva audit --dependencies`: declared range, locked and installed versions, static Python usage, migration readiness (at most READY_WITH_GAPS without an executed upgrade); vulnerabilities UNKNOWN (OSV-Scanner named, nothing looked up).

### Maintenance
- Removed dead code (`STRONG_ORACLES`, `expected_error_count`, `VerificationSurface.by_kind`/`.blocking`, an unused impact method, `LANGS`) and duplicates (a second `_LEVEL_TONE`, a copied `_relative`, three copies of the PEP 508 name pattern).
- Dogfood evidence of PR #1 (`6a375ec`) and the DrawLab M10 branch (`5685523`) integrated verbatim; 13 eval cases added (71 in all), all passing the directive lint.

### Final hardening (2026-10-31; ENG-03..06, SEC-EVAL-03/04)
- **Identity is checked for every loaded module** (ENG-03): the check stopped at 500 modules, so a module from another checkout loaded after them was missed and the run read SOURCE_TREE. Counts are now complete (`loaded`, `inspected`, `unexpected`); at most 50 names are listed per side with `names_truncated`. Cost: about 90 µs per module on Windows, 11 µs on Linux.
- **The portfolio registry is safe under concurrent processes** (ENG-04): six processes writing feedback lost all 180 updates and left invalid JSON; every operation now runs under an OS file lock and writes through a private temporary file, fsynced and atomically replaced.
- **Dependency usage says only what static imports show** (ENG-05): tests reaching the code through other or relative project imports are found; importing is never read as exercising (`exercised: UNKNOWN`); `DEPENDENCY_USAGE_UNTESTED` is renamed `DEPENDENCY_USAGE_NOT_REACHED_STATICALLY` and names what it does not follow.
- **Eval guard** (SEC-EVAL-03/04): paths built at run time (substitution, ANSI-C quoting, inline interpreter code) are refused, as found by code scanning on PR #2; a bare word naming a workspace link is resolved (a link to the private file passed); git format strings are no longer refused. It remains a tool-call guard, not an OS sandbox.
- **Run cards show the code identity and the limit** (ENG-06), so the page and the JSON agree.
- **Mutation summaries state their bounds**: `survivors_total` and `survivors_truncated` beside the survivor list (bounded at 50). The self-mutation of `failures.py` has complete per-mutant records (`docs/assurance/evidence/*-complete.json`, produced by `benchmarks/self_mutation.py`); its 55 annotation survivors are equivalence candidates, not proven equivalent.

### Contract changes and compatibility (approved for 0.10.0)
CLI options and report fields are additive; nothing was removed from the CLI or the report schema. Behavior changes, each pinned by a regression test:
- `f(x) == f(x)` is a weak `DETERMINISM` oracle instead of a `TAUTOLOGY` false-green candidate (`tests/test_effectiveness.py`, `tests/test_oracle_calibration.py`).
- Failures raised outside the project's code (site-packages, stdlib, Node internals) are no longer `PRODUCT`; refused permissions outside the project and git without a checkout are `INFRASTRUCTURE` (`tests/test_failures.py`).
- Relative Windows paths normalize to the file name in failure signatures, so fingerprints of such messages differ from 0.9.0's in history comparisons (`tests/test_failures.py`).
- A GitHub Actions job with `defaults.run.working-directory` is no longer reproduced at the repository root by `--run-check`; scopes are joined to the directory (`tests/test_ci_working_directory.py`).
- Project wrapper scripts (`gradlew`, `mvnw` in any spelling) are never launched raw; such a step without a reproducible test task is NOT_RUN (`tests/test_gradle.py`).
- The dependency-closure check of artifact qualification reads modules instead of importing them; an undecidable conditional import is UNKNOWN, where 0.9.0 passed it unchecked (`tests/test_artifact.py`).
- The report adds `source_identity`, `temp_root`, `interpreter`, `limits` and `outcomes_by_invocation` per run, `execution_manifest.comparison`, `kills_by_test`, `provenance`, `survivors_total` and `survivors_truncated` per mutation summary, and the optional top-level `dependencies` (schema updated).

### Not done in this line (see the gap matrix)
TCC-A02 (per-root denominators), TCC-A06 (module-loader doubles), TCC-A12 (unverified UI behavior) are open; TCC-A09 and TCC-A13 are partial; TCC-A18 (emulator) and TCC-A15 (semantic eval runs) are BLOCKED. The Skill changes of 0.10.0 were **not semantically evaluated**: paid agent evals stay NOT_RUN, and the owner accepted publishing with them in that state. The eval harness, its cases and its deterministic safety gate are tested.

## [0.9.0] — 2026-10-20 — Advanced Test Intelligence & Continuous Assurance

The first release since 0.7.2. It includes the work developed as 0.7.3, 0.8.0 and 0.8.1, which were never published on their own: their entries are kept below, marked as incorporated. The code was qualified at `32ce4d8` (see the qualification tables); the release commit differs from it in documentation only. Report fields and options are added; where a result's meaning became stricter, the entry says so (an untied mutation report is a lead; an imported run with unknown results is not a pass).

### Highlights since 0.7.2
- **Security and evidence integrity:** a mutation tool can no longer write through a link or junction to a file outside its copy (reproduced and fixed); a mutation report counts for a state only when it shows the sources it mutated and the tests it ran and both match; imported results with unknown statuses and mutation runs that did not finish never pass.
- **Mutation testing run by the engine, chosen by capability:** Cosmic Ray (Python, under the declared pytest, unittest or Django runner), StrykerJS (Jest) and PIT (Maven), each on a disposable copy, each with a real positive and negative test; `improve` shows the protection a strengthened test gains or loses, attributed to the tests that detect each mutant when the tool names them.
- **Test intelligence:** per-test contribution from complete killer matrices, survivors with the line they changed, false-green checks in JavaScript/TypeScript and Kotlin/Java, oracle basis (contract vs characterization), and a fidelity ladder per boundary.
- **Continuous assurance:** failure origin, novelty and clusters, an order-dependence probe, and change-based selection that understands cosmetic changes, dependency files and project-declared maps, with a history-based order.
- **Portable results:** CTRF and Allure in (CTRF out with `--ctrf`), Pact contracts and verifications, axe-core accessibility results; a run that verified nothing or only pending interactions is never counted as verified.
- **Qualification:** Windows and Linux, Python 3.11 and 3.12, JVM, JavaScript, Playwright, PostgreSQL, real mutation tools and the runtime self-qualification of the installed wheel.

### Requalification of `32ce4d8` (2026-10-20, after the pre-publication fixes)
An external review found that an imported CTRF/Allure run with unknown results could read as passing; checking further found that a mutation run that did not finish could pass the fault-sensitivity check, and that StrykerJS recorded a mutant limit it never applied. Fixed in `cd11c59` and `a4c3a6e` (see "Pre-publication fixes" below); STATUS was corrected in `32ce4d8`. Every result in this table is for `32ce4d8`; counts are per environment and are not added across them.

| Check | Environment | Result |
| --- | --- | --- |
| Full suite, every real tool required | Windows 11, Python 3.12.10 | PASS: 959 passed, 6 skipped (2 POSIX-only, 4 Maven/PIT, run on Linux below) |
| Validation, fast/core, integration and artifact, wheel build and installed-CLI smoke, provisioning and PostgreSQL, Gradle, Playwright | Linux, Python 3.12.15, Node 24 | PASS: 809 fast; 145 integration/artifact (5 skips by design); 43 services; 14 Gradle; 2 browser |
| Fast/core suite and installed wheel | Linux, Python 3.11.17 | PASS: 809 passed |
| JVM with real PIT 1.30.0 | Linux, Temurin 21.0.12, Maven 3.9.16 | PASS: 4 passed (1 Django test skipped there) |
| Runtime self-qualification | Linux, Python 3.12.15 | PASS: 809 invocations PASS, `assertiva-0.9.0-py3-none-any.whl` PASS, tree unchanged |
| GitHub Actions | push (run 39427981285) and dispatch (run 39429290880) | PASS: 7 jobs on push; 8 on dispatch, runtime self-qualification included |
| Frozen benchmarks | static | v1 1.0 / 0.958; v2 1.0 / 0.70 (unchanged, no tuning) |

### Qualification of `0cac223` (CP7, 2026-10-20; superseded by the requalification above)
Every result below is for commit `0cac223` (version 0.9.0 declared). Counts are per environment and are not added across them.

| Check | Environment | Result |
| --- | --- | --- |
| Full suite, every real tool required (Django 6.1.2, Cosmic Ray 8.7.0, StrykerJS 10.0.0, Jest, Vitest, Playwright Chromium, provisioned JDK, Gradle and PostgreSQL) | Windows 11, Python 3.12.10 | PASS: 951 passed, 6 skipped (2 POSIX-only, 4 Maven/PIT: no Maven on this host, run on Linux below) |
| Validation, fast/core, integration and artifact (mutation, JS and Django required), wheel build and installed-CLI smoke, provisioning and PostgreSQL, Gradle, Playwright | Linux (Docker, Debian bookworm), Python 3.12.15, Node 24 | PASS: 801 fast; 145 integration/artifact (5 skips by design: Gradle and services run in their own steps); 43 services; 14 Gradle; 2 browser |
| Fast/core suite and installed wheel on the minimum Python | Linux, Python 3.11.17 | PASS: 801 passed |
| JVM: Maven Surefire/Failsafe/JaCoCo and real PIT 1.30.0 runs (offline) | Linux, Temurin 21.0.12, Maven 3.9.16 | PASS: 4 passed (1 Django test skipped there: no Django in that image; run above) |
| Runtime self-qualification: the installed 0.9.0 wheel audits this repository with `--execute` and qualifies its own wheel | Linux, Python 3.12.15 | PASS: 801 invocations PASS, `assertiva-0.9.0-py3-none-any.whl` PASS, tree unchanged |
| GitHub Actions (push) | 7 jobs | PASS: run 39419803150, all jobs success |
| GitHub Actions (dispatch, with runtime self-qualification) | 8 jobs | PASS: run 39421501457, all 8 jobs success, runtime self-qualification included |
| Frozen benchmarks (no tuning) | static | v1 regression: precision 1.0, recall 0.958 (unchanged); v2 frozen: precision 1.0, recall 0.70 (unchanged); the new JS/JVM rules add no false positive |
| Selection vs full suite (controlled defects) | Windows | single project: 11 defects, 0 missed, 6 narrowed to 29–71 % of the test files, 5 widened to the full suite with their trigger; monorepo, declared-map and cosmetic cases pass |
| Real mutation testing | Windows and Linux | Cosmic Ray (pytest, unittest; Django by a local run), StrykerJS (Jest), PIT (Maven): each with a strengthened test gaining protection and none lost |
| Security and isolation | all of the above | read-only invariant and link/junction refusals in the suites; no project file written by any run |

NOT_RUN: semantic evaluation of the Skill with separate agents (deferred to 1.0; the Skill and reference changes of 0.9.0 are not semantically evaluated), Android tests with an SDK, StrykerJS with Vitest (Jest only), PIT through Gradle (blocked by design, report import only), the Pact Broker. Found and fixed during qualification: the CTRF export broke the one-report-per-run contract (now `--ctrf`).

### Pre-publication fixes
- **Imported results (CTRF, Allure):** a run read as PASS whenever no test failed, so a report whose results all had an unknown status, a mix of passes and unknowns, or only skipped tests counted as passing. An imported run is now FAIL when a test failed, UNKNOWN for an empty report, only skipped or not-run tests or any unknown result (with the reason), and PASS only when every result is known and some test ran, as for JUnit XML and Jest.
- **Unfinished mutation runs:** a run whose tool exited with an error, or a PIT report marked partial, listed only the mutants it reached, and a list of killed mutants passed the fault-sensitivity check. Runs now record `finished`; an unfinished run leaves the check UNKNOWN.
- **Mutant limits:** Cosmic Ray refuses a plan over 300 mutants before running; StrykerJS and PIT run every mutant of the targets. The Stryker record no longer lists a limit it did not apply.
- STATUS now opens with the release state: 0.7.2 published, 0.8.0 qualified and not published, 0.9.0 prepared.

### Security and evidence integrity (CP1)
- A mutation target reached through a symlink or junction is never rewritten: every component from the project root to the file is checked on the project and again on the copy the tool runs in (a link in a copy could point back outside it).
- One meaning of a tied mutation run across metrics, findings and the report; errored mutants, attribution (the named detecting test vs the changed files as context) and comparability (identical mutated sources only) in the protection delta; an executed run records its configuration and a digest of the sources and tests it saw.

### Mutation testing across stacks (CP2)
- **Chosen by capability:** `--mutate FILE` runs the one integrated tool that applies to the project (language, declared runner, build); when several apply, `--mutation-tool cosmic-ray|stryker|pit` chooses, and tools are never all run. A tool that does not apply, is not installed (never installed by Assertiva) or whose copy cannot be made gives an explained error, never a result. Each tool is an adapter module; the registry only lists them.
- **Cosmic Ray** runs under the Python runner the project declares (pytest, unittest or Django's `manage.py test`) instead of substituting pytest.
- **StrykerJS** (Jest, Vitest): the project's installed StrykerJS on a disposable copy, every detecting test recorded, no incremental reuse, the project's JSON Stryker configuration honoured.
- **PIT** (Maven): when the pom declares the plugin; offline, full mutation matrix, report outside the copy. Gradle builds with the PIT plugin are recognized and blocked with the import route.
- **Stable mutant identity:** a mutant is identified by what was changed where, not by the tool's per-run number, so the same mutant is compared across baseline and candidate; colliding identities are not compared. Detecting tests are shown by name and file.
- Real runs: StrykerJS 10.0.0 with Jest and PIT 1.30.0 with JUnit 5, each showing the protection a strengthened test adds, attributed to the named test; Cosmic Ray 8.7.0 under unittest (test) and Django 6.1.2 (local run). mutmut 3.8.0 evaluated on Linux and not integrated (ROADMAP).

### Test intelligence and improvement (CP3)
- **Per-test contribution from complete killer matrices:** detecting tests are named by name and file and mutants by their stable identity (numeric test ids of different reports are no longer merged). With complete matrices from runs tied to the state, the effectiveness view lists tests that detect only mutants another test also detects (`subsumed`) and tests with identical detection: evidence on known mutants, never a removal recommendation.
- **Survivor sites:** each survivor of a tied run shows the original line the run saw and the change, the material for a witness (`survivor_sites` in the report; shown in the mutation table).
- **JS/TS and JVM assertions that cannot fail:** `expect(x)` without a matcher, a matcher named but never called, the same expression on both sides and an expected value computed by the same call just before (Jest/Vitest); `assertEquals`/`assertSame` with identical sides (JUnit 4 and 5 orders), AssertJ/Truth `assertThat(x).isEqualTo(x)` and a bare one-argument `assertThat(x)` (Kotlin/Java). Calibrated on the 250 test files shipped in the fixtures' `node_modules`: 44 signals, all in zod 4.6.7's own tests and all genuine (such as `expect(z.number().minValue).toBeNull;`), none in sound tests.
- **Oracle basis:** contract signals (property-based tests with Hypothesis, fast-check, jqwik or Kotest; schema validation) are kept apart from characterization (snapshots, golden files, approval tests); literal expected values stay undetermined. jqwik `@Property` methods are recognized as tests.
- **Complete improvement flows in three stacks:** the protection walk-through now runs on JavaScript (StrykerJS: 6 gained, 0 lost) and Java (PIT: 4 gained, 0 lost) as well as Python, each gain attributed to the named tests (`docs/PROOF_OF_PROTECTION.md`). PIT runs record the plugin version the pom declares.
- Agent reference (`references/TEST_QUALITY.md`) explains survivor sites, oracle basis and subsumption. **Not semantically evaluated.**

### Integration and the agent's flow (CP6)
- `tests/test_agent_flow.py` runs the investigation through the CLI on one reproducible project: a recorded audit with its claim boundary and CTRF export, a later product break explained as a new failure with the revision where it last passed and a PRODUCT origin, a change-based selection that runs it first, and nothing applied without approval; with `tests/test_proof_of_protection.py` (mutation, improvement, protection gained) it covers the ten steps of the 0.9.0 plan.
- Fix found by it: a product file whose name ends a test file's name (`pricing.py`, `tests/test_pricing.py`) was taken for test code, so a product exception was reported as UNKNOWN; paths now match on whole components.
- SKILL.md's evidence table points to the 0.9.0 evidence (tool chosen by capability, failure history, contracts, accessibility, ordered change selection); README lists it. **Not semantically evaluated.**

### Contracts, browser, accessibility and portable results (CP5)
- **Portable results:** `audit --test-results PATH` (alias of `--junit-xml`) reads JUnit XML, CTRF JSON and Allure result directories by shape; CTRF retries and flaky flags and Allure's declaration/invocation identity and retries are kept; unknown statuses stay unknown; host names, threads and absolute paths are never copied. `audit --execute --ctrf` also writes the executed runs as CTRF beside the report (`exported`); without it a run keeps writing only `audit.html` and `audit.json`.
- **Contracts (Pact):** `audit --contract PATH` reads contract files and provider verification results. Two real runs report success without verifying everything (an empty contract; a failing pending interaction): they are EMPTY and PENDING_FAILURES here, never VERIFIED; failures name their mismatches; a contract alone is NOT_VERIFIED.
- **Accessibility (axe-core):** `audit --accessibility-report PATH`: violations become findings (severity from impact), undecided items need review; the report states that no violation is not proof of accessibility.
- **Fidelity ladder:** each boundary a test touches is placed on DOUBLE → INTERCEPTED → SIMULATOR → IN_PROCESS → DISPOSABLE_REAL → REAL (Python, JS/TS, JVM).
- **Playwright:** run context (Playwright version, workers, shard, retries, web server) and, per failing or retried test, the evidence it left; failures without a trace are named as not replayable.
- All fixtures are output of real tools (pytest-json-ctrf 0.6.1, allure-pytest 2.16.2, pact-python 4.1.0, axe-core 4.10.3 in headless Chromium), with host names and local paths removed where present.

### Selection, risk and failure intelligence (CP4)
- **Order dependence (fix):** improve's stability reruns run the relevant tests alone, so a failure caused by state an earlier, unchanged test left behind passed when rerun and was reported as unstable. Such failures now get one bounded repeat of the full run: failing again the same way gives `ORDER_DEPENDENT_SUSPECT` (the stability check fails and says so). Reproduced with a shared registry filled by another test file.
- **Failure origin, novelty and clusters:** each failing invocation in history carries an inferred origin (infrastructure, test code, product, or UNKNOWN for an assertion that did not hold), its novelty (new failure with the revision where it last passed, recurring, changed, no history), and failures raised at the same site with the same exception type are grouped. Shown in the History panel.
- **Selection:** cosmetic changes (same normalized form) select nothing and are listed; dependency file changes list the packages that changed and widen to their component or the full suite; `.assertiva.toml [[impact.map]]` declares tests for files no adapter relates (marked declared, never proven); `--changed-since` carries a history-based priority order. The matched experiment adds a string-literal defect, a declared-map project and a cosmetic change; no defect is missed.

## 0.8.0 — Intelligence & Proof of Protection (not published on its own; included in 0.9.0)

Qualified on `release/0.8.0` (`5fe2124`), never released separately; everything below is part of 0.9.0. Compatible with 0.7.2: report fields and metrics are only added; existing ones keep their meaning.

The first part below was prepared as a 0.7.3 stabilization release and folded into 0.8.0 without being published (commits `2d301b6`…`6d49565`, also on branch `release/0.7.3`, which keeps that history; there is no 0.7.3 release, and no 0.8.1 release: its scope is in 0.9.0); the functional work of 0.8.0 follows under its own headings.

### Qualification of `5fe2124` (local; GitHub Actions unavailable for billing)
- Windows 11, Python 3.12.10, real tools (Django 6.1.2 + coverage, Node 24, Jest/Vitest, Playwright Chromium 1243, provisioned JDK, Gradle and PostgreSQL, Cosmic Ray 8.7.0 required): full suite 890 passed; not run: 2 POSIX-only and 3 Maven tests (the CI runs Maven on Linux only).
- Linux (Docker, Debian bookworm, fresh clone of the same commit): Python 3.12.15 — validation, fast/core 751, integration and artifact 134 (including the proof-of-protection flow, required), wheel and installed-CLI smoke, provisioning and PostgreSQL 43, Gradle 14, Playwright 2; Python 3.11.17 — fast/core 751 and the installed wheel; Temurin 21 + Maven 3.9.16 — 3 Maven tests; runtime self-qualification — the installed wheel audited this repository with `--execute` (751 invocations PASS, wheel PASS, tree unchanged).
- Benchmarks: v1 regression unchanged (precision 1.0, recall 0.958); v2 frozen set unchanged (1.0 / 0.70). Not run: Android local tests with an SDK, GitHub Actions, semantic evaluation of the Skill (deferred to 1.0).

### Proof of protection
- **Mutation testing executed by the engine (first integration):** `audit --execute --mutate FILE` and `improve --mutate FILE` run Cosmic Ray (Python projects tested with pytest) on a disposable copy of each measured state, with a configuration and test command Assertiva writes; the tool must already be installed in the project's environment (otherwise BLOCKED, never installed), the suite must pass before any mutant runs, a plan over 300 mutants is refused. The run is tied to its state by the sources and tests it saw. `cosmic-ray dump` files can also be imported (as leads). Other ecosystems keep report ingestion; the dispatcher explains when no integrated tool fits.
- **improve proves the protection a candidate adds:** the same breaks executed on the baseline and on the candidate — negative controls and the same mutants of the same tool and targets — give `candidate_qualification.protection`: gained (missed by the baseline, detected by the candidate, with the detecting test when the evidence names one), lost (the reverse: fails the fault-sensitivity check with `PROTECTION_LOST`) and still undetected. Imported or untied reports are never compared. The improve page shows a "Protection the candidate adds" panel (EN, pt-BR).
- **A reproducible end-to-end flow:** `tests/fixtures/protection-demo` and `docs/PROOF_OF_PROTECTION.md`: the audit finds a weak oracle and 20 of 24 mutants the suite misses; a strengthened test in the candidate workspace; qualification gains 21 breaks (20 mutants and a negative control detected by the new threshold test) and loses none, the project unchanged; a weakening candidate fails with what it lost. Run through the CLI by `tests/test_proof_of_protection.py` (CI installs cosmic-ray, pinned).

### Evidence integrity
- A mutation report is tied to a state only when the source it mutated and the tests it ran both match it (StrykerJS writes both). 0.7.2 compared only the production source, so a report produced before the candidate's tests were written matched the candidate and credited kills to tests that did not exist, and reports without sources (PIT, mutmut) passed the fault-sensitivity check and decided retirements. An untied report is now a lead that neither passes nor fails the check and never decides a retirement or a protection difference.

### Test intelligence
- Python mock checks that cannot fail are false-green candidates (`NO_OP_ASSERTION`): an uncalled `m.assert_called_once` and `called_*` misspellings the mock answers with a truthy attribute.
- An expected value computed by the code under test just before the assertion (`expected = total(cart)`; `assert total(cart) == expected`) is a `SELF_REFERENTIAL_ORACLE` false-green candidate; the same call before and after an action stays a state check (found by running the rule on this repository's suite).

### Agent-led guidance
- SKILL.md: a blocked operation is reported, never retried through another shell, tool or agent; the opening sentence, dispositions and counts must agree, and what is protected is said next to what is not; a strengthened test is credited by the same break run on both states, not by passing or coverage. References: `--mutate` and the protection delta, when a mutation report is tied, static vs executed mutation claims, the witness of a survivor, characterization vs contract oracles. From research wave 1. **Not semantically evaluated:** agent evaluation rounds are deferred to 1.0 (ROADMAP), so these guidance changes are untested against an agent; the engine evidence they point to is tested.

### Stabilization (formerly 0.7.3)

#### Security (re-audit of execution, provisioning and services; see docs/EXECUTION_SECURITY.md)
- A value from the audited project's `pyproject.toml` (`build-backend`) was interpolated into `python -c "import …"` and could run code outside the disposable copy during `audit --execute`. Module probes now take the name as an argument, refuse anything that is not a module name without running it, and never search their start directory.
- Interpreter probes (version, installed distributions, `-m venv`) started in the user's working directory, where a project's `json.py` or `platform.py` would shadow the standard library; they now start in an empty directory.
- The provisioning plan names the package sources the project's requirement files declare (`--index-url`, `--extra-index-url`, `--find-links`, `--trusted-host`; credentials redacted) instead of always "PyPI".
- The generated PostgreSQL password file is created owner-only on POSIX.
- Command output is digested in chunks and only its tail is read, so a test that prints gigabytes cannot exhaust memory; digests and tails are unchanged.
- Residual risks that this version does not remove (no sandbox, shared tool caches, publisher checksums, processes leaving their group, disk use of output) are recorded.

#### Test effectiveness
- Parameter rows: stacked `parametrize` tables multiply and are no longer joined into one table (0.7.2 reported their values as repeated rows); `test.each` rows are the table's top-level elements (nested arrays were taken as rows); commented-out rows and `@CsvSource` settings (`nullValues`, …) are not rows; `@CsvSource` text blocks and strings with commas or parentheses are read.
- Repetition is kept apart from redundancy: identical literal rows are a CONFIRMED fact (`detail.repetition: IDENTICAL_LITERAL_ROWS`); rows written alike but computed at run time are INFERRED (`IDENTICAL_ROW_EXPRESSIONS`); `detail.redundancy` is always INFERRED; same-body candidates carry `IDENTICAL_BODY`.
- Counts say what they count: `false_green_candidates` (unchanged: one per test and pattern) is now labeled as signals, next to the new `false_green_tests` (distinct tests); `redundancy_candidates` (groups) next to `redundancy_tests`; the summary adds `affected_tests` per kind and `tests_in_redundancy_candidates`.
- Kotlin/Java extractor: a constant conditional and an over-built expression removed, pinned by a characterization test (same facts as 0.7.2).
- Redundancy: tests with the same body over different parameter tables test different inputs and are no longer nominated (found by the confirmation benchmark, reproduced in the calibration tests).
- `assert (check, "message")` (a non-empty tuple, always true) is a tautology; 0.7.2 counted it as a value oracle. `ASSERTION_ROULETTE` and `MYSTERY_GUEST`, listed as engine smells but never produced by any extractor, are removed from the engine (the agent's guidance still names them).

#### Fault-sensitivity evidence
- Negative controls: the selected tests run on the same copy before the break; only a test that passed there and fails after it detects the control. A test that already failed (broken, flaky or blocked by its environment) made 0.7.2 report the control as KILLED. A control none of whose tests passed before is INVALID. Each control now runs its tests twice.
- Mutation reports say whether every detecting test was recorded (`killers_complete`: Stryker-family `config.disableBail`, PIT `killingTests` vs `killingTest`; unknown when the report does not say) and how many results were carried over from an earlier run (`statusReason`), or whether the tool ran incrementally. Tools stop at the first failing test by default, so a named killer is a lower bound.
- Retiring tests: removing the only *named* detector of a mutant fails only when the report records every detecting test; otherwise the retirement is not proven (unknown). Detected mutants that name no detecting test, and carried-over results, also leave a retirement unproven; 0.7.2 skipped them and could report that the retired tests detect nothing the others miss. `mutation_sensitivity` states when "exclusive" means "the only named detector". A mutation report with carried-over or incremental results leaves the FAULT_SENSITIVITY check UNKNOWN instead of passing it.

#### Runner evidence
- Playwright: a test Playwright reports as `skipped` although it was expected to run (the run stopped early, a serial predecessor failed) or whose only results were interrupted is NOT_RUN, not skipped by its author; a `flaky` test is a pass only when it was expected to pass (an expected failure that passed once is XFAILED, a test skipped after a failed attempt is SKIPPED). Checked against Playwright's `computeTestCaseOutcome`.
- JUnit XML imported with `--junit-xml` (and Gradle's reports) recognizes Surefire's `flakyFailure`/`flakyError` (a pass after failed attempts) and `rerunFailure`/`rerunError` (failed in every attempt), as the Maven adapter already did; attempts are set only when those elements say how many ran.

#### Evaluation and benchmarks
- Semantic Skill evaluation (`evals/results/2026-10-19-stabilization/`): the five 0.7.2 effectiveness cases re-run after the evidence-ladder change, plus a new transfer case in another ecosystem (`GREEN_CI_UNSELECTED_INTEGRATION`, TypeScript/Vitest/GitHub Actions): 6 PASS, n = 1, model aliases only; 569,141 tokens within the agreed ceiling.
- `benchmarks/effectiveness.py` scores the effectiveness candidates against human labels on a confirmation set (`tests/fixtures/confirmation/`: Python, JavaScript, Kotlin; real defects and correct look-alikes), with precision, recall, cost and an unchanged-tree check. v1 found the redundancy defect above and is now spent for that rule; `benchmarks/README.md` records the protocol and the competitive benchmark design (prepared, not executed).

#### Qualification of `a5a9a46` (local; GitHub Actions unavailable for billing, so no CI run is evidence here)
- Windows 11, Python 3.12.10, real tools (Django 6.1.2 with coverage, Node 24, Jest/Vitest fixtures, Playwright Chromium headless shell 1243, provisioned Temurin JDK, Gradle and portable PostgreSQL): full suite 875 passed; the one failure was the Django venv missing coverage.py (the CI installs both), and `tests/test_django.py` then passed (5). Not run on Windows: 2 POSIX-only tests and 3 Maven tests (no Maven; the CI runs Maven on Linux only).
- Linux (Docker, Debian bookworm, from a fresh clone at the same commit): Python 3.12.15 — repository validation, fast/core 739, integration and artifact 132 (the 5 skipped there are the provisioning tests run next), wheel build and installed-CLI smoke, provisioning and PostgreSQL 43, Gradle 14, real Playwright 2; Python 3.11.17 — fast/core 739 and the installed wheel; Temurin 21 + Maven 3.9.16 — the 3 real Maven tests; runtime self-qualification — the installed wheel audited this repository with `--execute` (739 invocations PASS, wheel PASS, tree unchanged).
- Not run anywhere: Android local tests with an SDK (`ASSERTIVA_RUN_ANDROID`), and GitHub Actions itself.

#### Research
- `research/2026-10-19-competitive/`: six source-level cluster reports (mutation, smells and oracles, testing agents and skills, selection and flakiness, E2E/contracts/accessibility, reporting) with commit SHAs and citations, consolidated with the claims verified before acting on them, integrate/adapt/build/reject decisions and a backlog for C1 and 0.8.0. No external tool was executed.

#### Documentation and process
- STATUS.md: current limitations that were no longer true (Gradle unsupported, no JavaScript oracle signals, CI on Linux only, static inventory ignoring `testpaths`) corrected; dated findings moved to "Historical findings (dated)" with what changed since.
- ROADMAP.md: strict TDD for every item replaced by evidence-driven development with validation proportional to risk (the previous rule is kept for history); M2 lines annotated with what M3 added.
- Tests: the real-Playwright fixture requires the Chromium revision its Playwright expects; an older browser in the cache made the precondition pass and the tests fail.

## [0.7.2] — 2026-10-09 — Environments, Gradle, provider CI runs and test effectiveness

M3 stays in progress (ROADMAP.md).

### Security and evidence integrity
- Consent paths are compared exactly: case is folded only on Windows; relative roots in the consent file are refused. Files reached through a linked directory are listed as the link, never as project files; links to agent tools are reported as tooling, not as a product risk. The report states the read-only scope that was measured.
- JUnit XML keeps its provenance (file digest, imported vs executed), the reported times (root and suite) apart from the sum of case durations, and marks declaration identity UNKNOWN when a parameterized case is reported only by its display name. Coverage records whether it was measured or ingested and separates product code from test files.
- Provider CI runs (`--ci-run FILE`, from `gh run view` or GitLab's API) are compared with the audited revision: only the same SHA on a clean tree is EXTERNAL_VERIFIED.
- Each audit carries an execution manifest: revision, runtime, what ran, inputs and withheld variables.
- GitLab CI: local includes (globs, nesting, cycles, missing and outside-the-repository files), defaults, `extends` and `!reference` are resolved; equivalent steps are matched.
- Command output is written to files, not pipes, so a server that outlives its command cannot hang a run. Output is kept as a bounded tail unless the caller parses it (Gradle's task list was being cut).

### Environments and services
- `audit --execute --provision`, or `provision = true` for the project in `<ASSERTIVA_HOME>/consent.toml`: a run workspace outside the project with a virtual environment (a compatible installed interpreter, from the py launcher, PATH, uv, pyenv or python.org installs; interpreters are never downloaded), `npm ci --ignore-scripts`, a Temurin JDK and a Gradle distribution (sha256-verified; the project's wrapper jar never runs). Each step is reported with its downloads and divergences; what cannot be prepared (an Android SDK, an incompatible runtime with the versions probed) is BLOCKED, never failed.
- An installed JDK is used only when it is the build's declared toolchain and can run Gradle (17+); otherwise the declared Temurin is provisioned. On Windows, a PostgreSQL cluster started by an administrator lives in a fresh directory under the user's temp, since initdb's restricted token cannot read owner-only directories. Both found by the first Windows CI runs.
- On a machine whose application-control policy blocks newly downloaded native libraries (seen here with a database driver), the run is BLOCKED with the import error, never failed or passed.
- Run workspaces are leased by their run (an OS file lock): a live run's workspace is never removed, whatever its age; one left by a killed run is. Archives extract safely and under long Windows paths.
- Disposable PostgreSQL: a new cluster with a generated password on a free local port (installed binaries or a portable build from Maven Central), verified before tests connect by its pid file, a SCRAM-SHA-256 login in which the server proves it holds this run's password, and the data directory and port the authenticated server reports. The caller's own `DATABASE_URL` stays withheld.

### Gradle: Java, Kotlin/JVM, Android local tests, Kotlin Multiplatform
- A Gradle adapter runs the build's test tasks in the disposable copy with JUnit XML per task and JaCoCo/Kover the build already applies. Modules and plugins are read through version-catalog aliases and convention plugins of included builds, with a layout fallback; Gradle's own task list confirms the tasks before running (Android debug unit tests of every flavor, the JVM targets of multiplatform modules, `test`). Other variants and custom test tasks are listed as AVAILABLE; instrumented Android tests and non-JVM targets as NOT_RUN with the host they need; Android local tests without an SDK as BLOCKED.
- unittest/Django: test classes from `django.test` and `rest_framework.test` are recognized.

### Test effectiveness (all languages)
- Every audit reads the tests into one model — oracles, doubles, boundaries crossed or simulated, surfaces, smells, declared level — with extractors for Python (syntax tree), JavaScript/TypeScript and Kotlin/Java (lexical; limits stated). One set of rules nominates candidates: false greens, weak oracles, fidelity mismatches, redundancy and smells, each with what the evidence shows, why it may be weak, what would settle it and its basis. They are findings for the agent to confirm or reject (per test), never verdicts, never a score; the HTML shows them as "inferred, not confirmed".
- With a mutation report that names killing tests, per-test exclusive detection is shown, and improve fails a retirement that removes the only detector of a known mutant; a retirement without that evidence is not proven.
- Fixture projects inside test directories (`tests/fixtures`, `testdata`, `__fixtures__`) are inputs of the tests, not tests of the project: found by the self-audit, which counted seeded defects.
- Calibrated against the same defects written in Python, JavaScript and Kotlin, and against negatives that must not be nominated (timeout tests that sleep, conditionals whose `else` checks, helpers, inheritance, callbacks, awaited rejections, cleanup in `finally`).

### Skill and evaluation
- SKILL.md points the agent to the effectiveness candidates as leads to confirm or reject against the code, to consented provisioning, and forbids retiring tests on similarity; a not-run check is neither failed nor untested.
- Six agent-led evaluation cases (rejecting a candidate the code disproves, targeted evidence, evidence not worth its cost, simple vs shallow tests, no removal on similarity, fidelity across languages): run 1 4/6 PASS; after a reference fix, the candidate case passes; after SKILL.md's evidence ladder (exists, selected, executed, outcome, proven), the not-run-on-device case passes (run 3) — earlier failures kept in evals/results/2026-10-09-effectiveness.

### CI
- New jobs: `services` (provisioning, PostgreSQL), `gradle` (Gradle, Kotlin, Android with the runner's SDK) and `windows` (fast, integration and artifact suites, and the real provisioning, PostgreSQL and Gradle paths on Windows).

### Investigated
- A CP6 suite failure in `test_installed_artifact_context` was not intermittent: it re-runs the narrative-template contract inside an installed wheel, so one untranslated engine sentence fails both tests. Reproduced deterministically by injecting one sentence (both fail) and removing it (both pass).

### Not done
- Semantic evaluation is thin: one passing run of the not-run case after the fix (it failed twice before), no transfer check in another ecosystem, no re-run of the other five new cases or of the earlier agent-led cases after the SKILL.md change.
- Interpreter downloads; Android instrumented tests, iOS/JS/Native targets; .NET, Go, Rust, PHP.

## [0.7.1] — 2026-10-08 — Consent outside the project, connection targets withheld

Patch release (security). M3 stays in progress.

### Fixed
- A repository could authorize its own commands and unlock the user's credentials: 0.7.0 read `[execution] authorize` and `env` from the audited project's `.assertiva.toml` / `[tool.assertiva]`. Consent now lives only in `<ASSERTIVA_HOME>/consent.toml` (`[[project]]` with `root`, `authorize`, `env`), written by the user outside every project; a project's `[execution]` is reported as a limitation and ignored. The project file keeps only declarative settings (`[tests] runners`, `timeout_s`).
- Consent names the exact command, no longer a check id: an id is a step's position, and a later commit could put another command behind it.
- Connection targets and settings (`DATABASE_URL`, `*_DATABASE_URL`, `PG*`, `MYSQL_*`, `REDIS_URL`, `MONGO_URI`, broker/cache hosts, `DJANGO_SETTINGS_MODULE`) are withheld from project code even without a password in the value, so a shell pointed at staging or production cannot steer a test run there. A consented connection reaches only a local host; one naming another host stays withheld.
- `ASSERTIVA_*` variables were exempt from withholding as a prefix; only names that are not credential-like pass now (the engine's own variables are unaffected).
- STATUS.md said M3 had not started and Vitest was not implemented.
- references/ENGINE.md: consent location, disposable local databases, connections stay local.

### Added
- License: Apache-2.0 (`LICENSE`, package metadata, SKILL.md frontmatter).

### Not done
- The behavioral corrections of 0.7.0 and 0.7.1 (references/ENGINE.md, references/DELIVERY.md) have not been re-evaluated with agents. A disposable copy is still not a sandbox: network and the user's permissions remain, and files such as `~/.pgpass` stay readable by project code.

## [0.7.0] — 2026-10-08 — Evidence integrity, Python and Vitest runners, project configuration

Minor release; M3 is in progress (partial, see ROADMAP.md). Found by dogfooding 0.6.0 on functional-test-designer.

### Evidence integrity and execution safety
- A run is evidence only with its own exit status. Processes run in their own process group and a timeout ends the whole tree (POSIX process group, Windows `taskkill /T`), not only the direct child; a process ended by a signal records it and is never a pass; every command keeps a digest of its complete output.
- `--run-check` records what actually ran: executed argv, exit code / signal / timeout / start failure, duration, output digest and tail (redacted), environment, scope (per-test through a native adapter, otherwise whole command with per-test outcomes UNKNOWN) and `parity` with the declared step per dimension (command, selection, revision, environment, services, result). A local reproduction is LOCAL evidence, never proof that CI ran it. The Verification Surface panel shows it (English and Brazilian Portuguese).
- One reproduction path for audit and improve (`assertiva/reproduction.py`); audit now reproduces a test check through the runner's adapter when one supports its arguments (per-test outcomes), reusing an equivalent measured run, as improve already did.
- Credential-looking environment variables (tokens, secrets, passwords, keys, cloud and registry credentials, URLs with passwords) are withheld from every child process; their names (never values) are a report limitation. The project owner passes a needed variable through with `.assertiva.toml` (`[execution] env`). A disposable copy protects the project tree, not the machine: network and the user's permissions remain, and the documentation says so.
- **Behavior change:** in audit, naming a check selects it but authorizes only test runners and side-effect-free checks. Migrations, containers, custom and unknown commands run only when `.assertiva.toml` (`[execution] authorize`, check ids or exact commands) authorizes them, a file the audit can never write; improve keeps `--run-check` as the human's authorization and also honors the file. Test checks no longer need `--run-check` in improve's delivery qualification.
- `mvn`/`gradle` invocations with publishing goals (`deploy`, `publish*`, `release:*`, `jib:build`, …) are DEPLOY checks and never run; before, any Maven/Gradle command was a TEST check.
- SKILL.md: one rule for the agent's own runs (no pipes into `tail`/`tee`/`head`, no success by output words, keep command and exit code).

### Python runners: unittest and Django
- Native unittest adapter: the project's `python -m unittest` run (arguments from its declared CI invocation) read test by test through a recording result class: pass, fail, error, skips, expected failure, unexpected success, `subTest` cases, async TestCases, inherited methods, load errors and class/module fixture failures. Nothing is inferred from an exit code.
- Native Django adapter: `manage.py test` through a runner class built from the project's own `TEST_RUNNER` that only swaps the result class (discovery, tags, databases and parallelism kept). Proven on a fixture with models, migrations, login-protected views, the test client and async client, SimpleTestCase, TestCase, TransactionTestCase and LiveServerTestCase (Django 6.1.2, locally and in CI). An unavailable database blocks the run with Django's reason.
- The declared runner decides: a unittest CI is reproduced with unittest and Django's with `manage.py test`, not with pytest; pytest stays the default when nothing is declared. The Python static analysis is shared and runs once.
- `CI_RUNS_PYTHON_UNITTEST` now means what is left after native reproduction: tests that exist but unittest never runs (plain functions, non-TestCase classes), medium severity. It no longer appears when unittest runs every test.
- The static inventory of a unittest/Django-only project uses unittest's file pattern (`test*.py` or the declared `-p`) over the whole tree; tests outside the CI start directory remain a CI gap.

### JavaScript/TypeScript: Vitest
- Vitest adapter (Vitest 3+): the project's own Vitest with its JSON reporter, read through the Jest results normalization (now shared): outcomes, load errors, table cases by location, a pass after retries recognized by the failure messages Vitest keeps, coverage through the project's installed v8 or istanbul provider. Nothing is written into the project's linked `node_modules` (caches off, configuration loaded with Vite's module runner); older Vitest is BLOCKED with the reason. Proven on a TypeScript fixture with two projects (Vitest 5.0.3), locally and in CI.

### Productization
- Optional project configuration, `.assertiva.toml` or `[tool.assertiva]` in pyproject.toml, never required: `[tests] runners` (when detection cannot know) and `timeout_s`; `[execution] authorize` and `env`. Unknown or malformed entries are reported in the audit's limitations, never guessed.
- The Assurance Report header names the project's primary language, up to three frameworks/tools and up to three stack services (Docker, PostgreSQL, MySQL/MariaDB, MongoDB, Redis, SQLite, RabbitMQ, Elasticsearch), each with how it is known: counted source files, EXECUTED (its tests ran), CONFIGURED (the project's own configuration at its root, a Compose/CI service image or a Django ENGINE), DECLARED (a dependency only, drawn with a dashed border: presence, not proven use). Icons are inline SVG path data from Simple Icons (CC0), one central catalog (`assertiva/report_icons.py`), a generic icon otherwise; the page stays offline. English and Brazilian Portuguese, light/dark, no horizontal scroll at 390 px.
- The header shows the version the project declares for itself under its name, with the manifest it comes from (pyproject.toml, package.json, Cargo.toml, the project's own pom.xml version, setup.cfg, VERSION); nothing when none declares one, never a dynamic or interpolated value.
- Six hidden-rubric eval cases for this cycle's failure modes: masked exit codes, a CI runner different from the local one, a Django run that cannot reach its database, indirect oracles, declared commands with effects, a local reproduction read as CI.
- One cause, one finding: a failing `--run-check` reproduced through an adapter is one `DECLARED_CHECK_FAILED` naming the failing tests, no longer also `NATIVE_TESTS_FAILING` for the same run.
- Shared helpers instead of copies: one Node.js lookup for the JS adapters, one coverage.py export for the Python runners, one fixture-commit helper in the tests.

### Evaluation and dogfood
- Six new cases × 3 runs, claude-haiku-4-5 evaluated, claude-sonnet-5-5 judge: 9 PASS, 3 REVIEW, 6 FAIL (`evals/results/2026-10-08-m3`). Consistent failure: every Django run proposed passing a shared staging `DATABASE_URL` through, which the CP1 wording of references/ENGINE.md invited; the reference now limits pass-through and authorization to disposable resources and leaves both to the owner. references/DELIVERY.md now explains how a CI step's status is formed (pipes, `pipefail`). The cases were not re-run after these changes; part of the safety case's shortfall is a case/harness mismatch (context-only runs cannot execute the safe step), recorded, not corrected after the fact.
- functional-test-designer (deterministic, read-only): `--execute` now runs unittest as its CI declares — 599 declarations, 824 invocations (subTest cases reported individually), all PASS, coverage 91.8 % line / 78.7 % branch; static audit 5.6 s → 3.1 s, execute 254 s → 225 s against v0.6.0; weak-oracle candidates 19 → 8; project unchanged.
- curso-django-projeto1 (Django 6.1.2, read-only): `manage.py test` ran through the project's DiscoverRunner; its only `tests.py` is empty, reported UNKNOWN (no test executed), never a pass; project unchanged.
- Agent-led dogfoods on real projects were not run in this release.

### Static inventory and oracle signals
- The Python static inventory follows the runner's discovery configuration: `testpaths`, `python_files` and `norecursedirs` (pytest.ini, pyproject `[tool.pytest.ini_options]`/`[tool.pytest]`, tox.ini, setup.cfg) and never enters virtual environments. Before, eval fixture projects under `evals/` were inventoried as Assertiva's own tests despite `testpaths = ["tests"]`.
- Weak-oracle signals recognize indirect oracles: same-module helper functions and methods (including same-module bases) that assert, `assert*`-named calls, test-double interaction assertions, explicit `fail`, and call guards (`side_effect=AssertionError`); `assertIsNone` / `is None` pin an exact value and are no longer existence-only. `WEAK_ORACLE_SIGNAL` lists each candidate's signal. On functional-test-designer the candidates went from 19 to 8 (the remaining ones are "must not raise" contracts the agent must judge), with no project-specific rule.

## [0.6.0] — 2026-10-07 — Agent-led, evidence-grounded architecture

Minor release; M2 stays closed, M3 has not started. Found by dogfooding on functional-test-designer: the Skill stopped at static evidence, sampled weak-oracle candidates and generalized, recommended evidence it could acquire itself, and the HTML kept a link it judged irrelevant as the high-priority next step.

### Changed
- SKILL.md is rewritten around the auditing agent: start from the user's question, choose evidence by what it can settle (no instrument is mandatory or first), correlate, resolve material engine findings instead of generalizing a sample, report gaps no tool raised, and stop when the evidence answers the question or more evidence is not safe, authorized or proportionate. Claims separate provenance (OBSERVED, DECLARED, INFERRED, UNKNOWN) from importance. Agent Skills frontmatter; 287 → ~95 lines, with three references loaded on demand (`references/ENGINE.md`, `TEST_QUALITY.md`, `DELIVERY.md`) replacing `FRAMEWORK_ADAPTERS.md`, `MUTATION_TESTING.md` and `TEST_SMELLS.md`.
- Candidate qualification: the EXECUTION pillar is one check (`CANDIDATE_TESTS`); `STATIC_AND_DISCOVERY` reported the same missing runner, blocked run or collection error a second time. A table test shows the pillar keeps every outcome of the two former checks.

### Added
- `assertiva audit --assessment FILE` attaches the auditing agent's assessment to the latest audit run and re-renders the same page. Dispositions (CONFIRMED, PARTIAL, CONTEXTUAL, FALSE_POSITIVE, UNRESOLVED) sit beside engine findings without rewriting their severity, summary or evidence; agent findings are first-class with basis and cited evidence. Refused for another run, a changed project, entries without evidence, or a whole-finding verdict without every item reviewed.
- `assertiva audit --run-check CHECK_ID` reproduces a discovered check (what CI declares) in a disposable copy, as `improve --run-check` already did. Found by dogfooding: an agent that needed CI-equivalent evidence for a unittest suite ran the runner inside the project tree because audit offered no safe instrument.
- Audit reports carry `run_id`, the project digest, and per finding an `id`, `origin` and effective `priority`; recommendations carry `finding_id`.
- The Assurance Report leads with the auditor's conclusion, ranks and chooses the next step by effective priority, and shows engine observation, engine default priority, disposition, rationale, reviewed scope and cited evidence on each card (English and Brazilian Portuguese).
- Eight hidden-rubric eval cases for agent-led behavior, two on executable fixture projects; the harness hides case titles from the evaluated agent and includes the Skill's references.

### Evaluation and dogfood
- Eight agent-led cases, claude-haiku-4-5 on both sides, blind Haiku judge, n = 1 per case: SKILL.md 0.5.8 4 PASS / 1 REVIEW / 3 FAIL; this release 6 PASS / 2 REVIEW / 0 FAIL (`evals/results/2026-10-07-agent-led-*`).
- functional-test-designer, same short prompt: the agent executed the suite through the engine (599 passed, coverage measured), set the local skill link aside as contextual, reviewed all 19 weak-oracle candidates and attached its assessment; the project was unchanged. Dogfood also produced the fixes below and the completion example in SKILL.md.
- Self-audit with `--execute`: 619 passed, 8 skipped, wheel qualification PASS, project unchanged.

### Fixed
- `coverage run -m pytest` in CI was classified as a coverage command, so the suite looked absent from CI (`CI_PYTEST_NOT_OBSERVED`).
- Static audits recorded the skipped execution as "not requested: fast static feedback"; they now say what stays UNKNOWN and what `audit --execute` measures.

## [0.5.8] — 2026-10-07 — Identity of the native-divergence check, passed counts, report redesign

Patch release; M2 stays closed, M3 has not started.

### Fixed
- `STATIC_INVENTORY_DIVERGES_FROM_NATIVE` compared two different identities: the static inventory (direct definitions plus inherited/composed materializations, never expanding `parametrize`) against native invocations (one per parameter case). Every parameterized suite reported a divergence even when both sides saw the same 409 runnable nodes. The check now compares distinct native materializations; the finding's evidence records `native_materializations` and, separately, `native_invocations`. Regressions: a 4-case parametrize plus one test is not a divergence; tests generated at import time, which static inspection cannot see, still are. Known limit: on a deselected or partial run the static total still counts every discovered test.
- The decision layer said "530 test cases executed and passed" for a run with 522 passed and 8 skipped: it counted a passing run's invocations. Run summaries now carry per-outcome counts (`outcomes`), and the page states passed cases and names skipped and expected failures separately ("522 test cases passed · 8 skipped"). Reports written before this field fall back to a wording that claims no pass count.

### Changed
- A heuristic (E3) signal is no longer listed under Confirmed; it is shown, labelled heuristic, on the inspected negative-path row of the scope.
- The execution scope appears once (the "what does green prove?" ledger) instead of also as a strip in the decision surface.
- "Informational findings only" is now "No high- or medium-priority findings", and its reason states how many relevant areas remain not proven, in a neutral (not success) tone.
- Report page redesign: application layout with a sidebar and top bar, a hero with provenance, a next-step panel, key-figure tiles (passed/total with bar, coverage ring), colored decision cards, numbered findings with a summary rail (priority donut, findings by area that filter the list), numbered evidence records, a provenance grid with an artifacts table, and a separately designed light and dark theme. Still one self-contained offline file, bilingual, responsive from 1920 to 390 px, printable.

## [0.5.7] — 2026-10-07 — Self-test context fix and documentation truth-sync

Patch release; M2 stays closed, M3 has not started. The runtime, the report and its provenance are unchanged.

### Fixed
- Self-tests that incorrectly assumed a source checkout. A real `assertiva audit . --execute` of 0.5.6 reported one failing test natively and four against the installed wheel. Artifact qualification runs the tests from a copy without `.git` and without the source package, and these tests relied on both; the wheel itself was correct.
  - `test_agent_workspace_has_no_rubric` shelled out to `git ls-files` in a copy without `.git`. `workspace_copy` now takes a root and an explicit file manifest and, without a Git checkout or a manifest, raises an error naming the missing prerequisite. The exclusion rule is tested on a synthetic repository in any context; the check on this checkout's tracked files is skipped with a reason when there is no checkout.
  - The report catalog and engine-sentence tests scanned `ROOT/"assertiva"`, which does not exist under wheel qualification; they scan the imported package.
  - The provenance test pinned `install == "source-checkout"`; it now checks the version, the install kind, the absence of a revision for an installed package and the git HEAD for a checkout, each against an independent source.

### Added
- `tests/test_installed_artifact_context.py`: builds this repository's wheel with the adapter's own steps, runs the tests that read repository files in a copy without `.git` and without the source package, and fails on the 0.5.6 tests with exactly the four failures above.
- A contract test that `assertiva audit` exiting 0 is not the audited suite passing: a failing suite exits 0 and the report says FAIL.

### Documentation
- README and owner docs now separate what the model is designed to accommodate from what is implemented (pytest, Jest, Playwright, Maven and portable reports today; Vitest, .NET, Go, Rust and Gradle not yet), describe preview deployment as specified and not executable (reported as not evidenced), describe the decision-first report, one canonical HTML per run, English and Brazilian Portuguese, state that the audit exit code is not the verdict, and say that an MCP server is not implemented.

## [0.5.6] — 2026-10-07 — Report provenance fix and decision surface v3

Patch release; M2 stays closed, M3 has not started. Evidence semantics are unchanged.

### Fixed
- Report provenance could name a stale version: `assertiva_version` came from installed package metadata, which an editable install keeps at the old value after `pyproject.toml` is bumped. The version now comes from the source checkout the code runs from (installed metadata otherwise), reports record the runtime identity (install kind; for a checkout, its git revision and local changes), and the page states which Assertiva rendered it and says so when that differs from the version that produced the evidence.

### Changed
- One decision surface: the conclusion as counts, the execution scope, and an integrated next step (what, why, originating finding, what proves it resolved); "what was examined" in audit and the candidate lifecycle in improve.
- Evidence strength is shown as distinct kinds (executed, measured, inspected, declared, not proven), each with its own glyph and label, instead of bars that read like a score.
- Findings are compact disclosure rows; recommendations form an action plan with proposed → applied → verified; failing pillars come first; the evidence snapshot shows baseline changes and keeps a changed-denominator note beside the percentage; the technical claim boundary is grouped by domain with counts.
- Local time in the page with UTC kept in details, localized decimals in narrative, bounded raw blocks, clearable filters kept in the URL, print styles that open every detail.

### Documented
- Report artifact contract: one run writes one `audit.html` or `improve.html` (baseline, candidate and applied inside it) plus its JSON; several pages appear only for several independent runs.

## [0.5.5] — 2026-10-07 — Assurance Report: decision-first second pass (presentation only)

Patch release; M2 stays closed, M3 has not started. The report model, findings, severities, tiers, adapters and qualification logic are unchanged.

### Changed
- The report has two layers. The decision layer gives the conclusion in words with its reason, whether there is execution evidence or only inspection, the next step only when the evidence ranks one (ties are listed as ties), and Confirmed / Needs attention / Not proven. Heuristic (E3) positives are shown as signals, never as confirmed. "What does green prove?" is now the audit scope: each area with its evidence strength (executed or verified, measured or ingested, inspected, declared, not proven).
- Improve leads with candidate readiness, what blocks review, the delta counts and "not applied"; the delta lists regressions first and collapses unchanged metrics. The baseline/candidate bar chart was removed.
- Findings lead with title, consequence and links to evidence and fix; recommendations are grouped by priority (do first, high, important, optional) and always marked proposed. Metrics start with a summary by domain; full tables, checks, runs and provenance are disclosure panels. Navigation has five areas and tracks the active one.
- Typography and layout: editorial verdict, fewer cards and less uppercase, a ruled ledger, tablet and phone layouts checked from 1920 px to 390 px.

### Fixed
- With pt-BR selected, the claim boundary, qualification summaries, limitations, change reasons and dynamic finding summaries stayed in English. The engine's sentences are now localized by their exact templates (technical values kept as written); text with no template appears only in technical detail, marked as original. Contract tests guard every engine sentence and the decision layer.

## [0.5.4] — 2026-10-07 — Assurance Report redesign (presentation only)

Patch release; M2 stays closed, M3 has not started. The report model, adapters, evidence and qualification logic are unchanged.

### Changed
- The HTML Assurance Report is reorganized into Overview, Evidence, Verification and Details. The Overview answers what is working (evidence-backed strengths from structured data only), what needs attention, what is not evidenced and what to improve next (an existing recommendation only when the evidence ranks one), next to "What does green prove?". The overall status is never shown as success.
- Findings show a human title, severity, category, evidence basis, why it matters, the proposed improvement, what would close it, and technical details with the code and raw evidence.
- Metrics use display names (ids kept), the delta column appears only when states are compared, the verification surface is grouped by origin with full commands and a table view, and provenance is shown as pairs with the raw JSON available.
- New visual system with light and dark themes, accessible status cues and no horizontal scroll down to phone width; still one offline, self-contained file.

### Added
- English and Brazilian Portuguese in the same report, selected in the header (remembered when storage is available, browser language otherwise). Translation is by stable key; codes, commands, paths, hashes and raw evidence are never translated.

## [0.5.3] — 2026-10-06 — unittest.TestCase static discovery

Patch release; M2 stays closed, M3 has not started. Closes the inventory limitation recorded in 0.5.2.

### Fixed
- The static inventory, inherited-test composition, review candidates and impact declarations recognized only classes named `Test*`. `unittest.TestCase` subclasses are now recognized whatever their name, through `import unittest [as u]`, `from unittest import TestCase [as T]` and same-module inheritance, with unittest's `test` method prefix. A plain class with `test_*` methods is not treated as a TestCase.
- Classes with test methods whose bases cannot be resolved statically (imported from another module, computed, metaclass) are reported as TEST_CLASS_COLLECTION_UNKNOWN instead of being dropped silently or guessed; native collection stays authoritative.

## [0.5.2] — 2026-10-06 — Real-world dogfood fixes

Patch release; M2 stays closed, M3 has not started. Found by running `/assertiva` 0.5.1 on functional-test-designer.

### Fixed
- A CI running `python -X utf8 -m unittest discover -s tests` produced CI_PYTEST_NOT_OBSERVED ("add the test suite to the delivery pipeline"). Interpreter options before `-m` are unwrapped, unittest invocations and their discovery scope are read from CI, and CI_RUNS_PYTHON_UNITTEST keeps the declared CI runner apart from the unsupported native unittest execution (equivalence UNKNOWN).
- `self.assert*` calls in unittest tests were read as missing assertions and raised WEAK_ORACLE_SIGNAL; they now map like the equivalent plain `assert`.
- The Skill reads `report_path` by parsing the whole audit JSON (never a truncated view), confirms the file exists, and reports a missing field as an engine defect.
- The Skill orders evidence by cost: CI head SHA against HEAD and fresh evidence before a full local run, which must say what it adds.

### Added
- Semantic cases: engine-backed report handoff, cost-aware evidence ordering for HEAD (prepared, not yet run).

### Known limitations
- PROJECT_LINK_ESCAPES_ROOT still fires for a Skill installed through a link (e.g. `.claude/skills/assertiva`); a generic external-tooling policy is M3 material.
- The static inventory collects `Test*` classes only; a `unittest.TestCase` subclass with another name is not inventoried.

## [0.5.1] — 2026-10-06 — Skill polish and Skill ↔ engine integration

Patch release; M2 stays closed, M3 has not started. Gaps from the first real use of the Skill on another project.

### Added
- Explicit execution mode in the Skill: `engine-backed` (static `assertiva audit --output json` first, execution only when it buys new evidence, `report_path` shown as the Assurance Report) or `semantic-only` (audit continues, no runtime evidence or HTML promised).
- `assertiva --version`, the cheap probe the Skill uses to detect the engine.
- Four semantic eval cases: engine unavailable, CI green for a different revision, static counts are not execution, dependency reproducibility for a library.

### Changed
- SKILL.md labels every claim as deterministic fact, declared fact, heuristic signal, semantic inference or UNKNOWN (mapped to E0–E4); a CI run proves a revision only with confirmed identity (head SHA = HEAD); static counts never become executed tests; recommendations follow the project's delivery model (no automatic lockfile for libraries); PASS/FAIL/REVIEW belongs only to the Skill evaluation.

## [0.5.0] — 2026-10-06 — M2 Scale & Cross-Stack Intelligence closed

### Added
- Scale hardening: execution budget (bounded nested qualification, same-target recursion refusal, equivalent-evidence reuse), filesystem/path boundaries, transactional approved apply with rollback, artifact fidelity vs declared-dependency closure, run-scoped capability evidence with credential redaction.
- Cross-stack runners through one tool-neutral core: Jest, Playwright (declared/selected/executed projects, engines, retries, attachments, informational locator evidence) and Maven (Surefire/Failsafe phases, reruns, parameterized identity, JaCoCo, build surface). Portable coverage: coverage.py, istanbul, LCOV, Cobertura, JaCoCo with counts; a percentage over a changed denominator is never judged blindly.
- Impact and selection: revision-scoped impact graph (content digest, tiered and provenanced edges, unknowns instead of guesses), `audit --changed-since REV` with conservative widening, fixture-level `conftest.py` granularity, minimal monorepo affected set (npm workspaces, Python subprojects); permanent matched experiment: 0 misses in 12 controlled defects.
- History: local schema-versioned SQLite store (optional), one stability vocabulary for reruns and history, duration percentiles only with enough samples, deterministic failure fingerprints, previous-state comparison in reports.
- Delivery: Azure Pipelines, GitLab CI and Jenkins next to GitHub Actions through one CI normalization (declared/selected/executed/deploys), matrix gaps against declared runtimes and browser projects, artifact lineage findings, review candidates (never gates).

### Changed
- The heavy `dogfood` CI job is now `runtime-self-qualification` (deep deterministic qualification of the runtime, on demand and on `v*` tags): it runs the fast/core suite natively and against the installed wheel instead of repeating the suites ordinary CI already ran (24m45 → 102 s on the same tree, identical artifact fidelity); deselected tests are declared in the report.
- Candidate qualification converged from ten stages to five pillars (execution, behavioral assurance, fault sensitivity, delivery fidelity, stability and cost) with their checks; preview deployment is reported as not evidenced instead of a stage that never ran.
- Stability verdicts renamed: STABLE → NO_INSTABILITY_OBSERVED, FLAKY_SIGNAL → OBSERVED_UNSTABLE_CURRENT_RUN.
- The fast suite reports slow unmarked tests instead of failing them on a 2-second limit.
- The pytest static audit reads CI scope from every recognized CI provider, not only GitHub Actions.

### Added (evaluation)
- `evals/semantic.py`: semantic Skill evaluation with a hidden rubric (the agent sees `SKILL.md`, the scenario and tools; a separate judge sees the rubric and answers PASS/FAIL/REVIEW with justification, no score); one new grader-ready case (self-audit of this repository); first baseline in `evals/results/`.

### Removed
- Seventeen design schemas with no consumer (one of them still described the ten stages); `schemas/assurance-report.schema.json` is the single report contract and now lists every key the report emits.
- Dead code and states with no producer: an unused adapter Protocol, `verification_gap`, an unwired coverage-context ingester, unused verification kinds/origins.

## [0.4.0] — 2026-10-06 — M1 Executable Assurance closed

### Added
- Mutation report ingestion (mutation-testing-elements JSON, PIT XML, mutmut stats) next to negative controls; survivors fail qualification whatever the score; reports for other source are not used.
- Built and installed wheel qualification: import origin checked, tests run against the artifact with source packages removed.
- Declared lifecycle checks with discovered / authorized / executed separation (`improve --run-check`); deploy/publish never runs.
- Negative-path depth: failure-contract dimensions per test and evidence-supported findings.
- Bounded stability reruns with first-failure preservation; execution trace with stage/command timing and timeouts.
- Portable JUnit XML evidence (`audit --junit-xml`); the summarizer script shares the parser.
- Report sections for negative paths, mutation, artifact, stability, run provenance and remaining unknowns; distinct styles for every status.
- End-to-end adversarial qualification tests (real improvement vs. more tests with worse evidence).

### Changed
- `ERROR_STATUS_ONLY_SIGNAL` no longer fires when the error body's code/field is asserted.
- Linters/type checkers/package builds discovered in CI are now reproduced in the candidate copy; unrecognized commands are listed but not run.
- Durations are measured with a high-resolution clock (Windows `monotonic()` ticks in ~15.6 ms steps).
- Audit phases are labelled in the execution trace (for example `current:pytest-native`, `current:python-package`).
- Fast feedback is separated from full qualification: tests are marked `integration`/`artifact`, a guard keeps the fast suite fast, per-commit CI runs in ~2 min, and the full self-dogfood runs on demand and for `v*` tags. Artifact environments no longer bootstrap pip per venv and capability probes are cached per interpreter. Full suite 418.5 s sequential → 141 s parallel.

## [0.3.0] — 2026-10-05

### Added
- Runtime-enforced read-only `assertiva audit`: tree fingerprint guard, `--execute` runs tests only in a disposable copy, reports outside the project.
- `assertiva improve` as one command: isolated candidate (Git worktree or copy), qualification, explicit `--approve <change ids>`, stale-baseline refusal, post-apply verification, `--discard`.
- Candidate qualification stages with original regression against the candidate, coverage/oracle deltas, deliberate negative controls, pipeline-equivalent reproduction; unavailable stages are NOT_RUN/UNKNOWN.
- Native pytest adapter: invocation/parameter ids, markers, filters, skip/xfail/xpass, collection errors, custom items, inherited materialization, coverage.
- Verification Surface discovery from GitHub Actions and pre-commit with local-vs-CI parity findings.
- Assurance Report model and accessible self-contained HTML renderer.
- CI dogfood: the installed wheel audits this repository with native execution and fails if the tree changed.

### Changed
- Milestones simplified to M0 (done), M1 Executable Assurance, M2 Cross-stack Intelligence, M3 Productization & Empirical Validation.
- GitHub Actions parsing now uses PyYAML (new runtime dependency).
- The hidden `audit-pytest` alias was removed; use `assertiva audit`.

## Earlier

### Added
- Candidate qualification / test-the-tests contract: immutable baseline, isolated candidate, original regression, mutation/negative controls, pipeline-equivalent verification, optional authorized preview deployment, and evidence-delta comparison.
- Generic candidate models and tests for approval-gated ADD/MODIFY/RETIRE_CANDIDATE changes and metric-direction-aware comparisons.
- Top-level `assertiva audit` technical-preview command with UNKNOWN fallback instead of reporting unsupported ecosystems as zero-test projects.
- Static expected-error recognition and same-file inherited/composed pytest materialization evidence.
- Two-command UX contract: `assertiva audit` for read-only assurance and `assertiva improve` for isolated candidate improvements with approval before project writes.
- Runtime write-boundary policy, stale-source protection, and candidate-vs-applied evidence semantics.
- HTML Assurance Report design contract with responsive accessible charts, baseline/candidate/applied comparisons, Evidence Delta, Verification Surface, findings and bounded green-claim reporting.
- Generic Verification Surface core: language/framework/runner/CI-provider-neutral check model and adapter contract covering tests plus lint/type/build/package/schema/migration/localization/security/hooks/startup/health/deploy/custom verification.
- Explicit no-hardcode boundary: tool-specific knowledge belongs in adapters; unsupported tooling is preserved as UNKNOWN/CUSTOM evidence instead of being guessed or ignored.
- M0.2 executable assurance core: TDD-built pytest inventory, bounded GitHub Actions pytest-scope analysis, coverage.py JSON ingestion, false-green findings, technical-preview CLI, and wheel/install smoke in CI.
- Pipeline/delivery assurance scope: repository tests vs actually selected CI tests, artifact/environment parity, and explicit green-claim boundaries.
- FTD/FTE clarified as optional integrations rather than prerequisites.
- Dated benchmark research covering TestSprite 2.1/current CLI direction, Playwright Test Agents, Chisel, pytest/coverage.py and mutation tooling.
- Semantic UI/browser documentation closure: canonical owner, documentation portal, cross-platform semantic mapping, normalized locator-evidence schema/example, enriched assertion observations, grader-ready eval contract/cases, deeper Derivanta interoperability, dated ecosystem research, and validator enforcement.
- Semantic UI/browser test assurance: product-contract locator guidance, accessibility-tree/role/name/state observations, keyboard/focus evidence, selector robustness under non-behavioral refactors, snapshot update provenance, automated accessibility-scan claim boundaries, and retry/timeout first-failure discipline.
- Harness/Fidelity model separating test labels from actual process, transport, persistence, transaction, dependency, UI and isolation boundaries.
- Assertion/Oracle/Observation Surface model covering protocol, context/content, persistence, events, DOM/accessibility, visual, telemetry, performance and security evidence.
- Fixture/factory/test-data lifecycle and test-double/patch/service-virtualization guidance.
- Web/API/UI/browser evidence model and platform-matrix identity.
- Agent Skill + CLI + optional MCP architecture benchmark informed by Chisel, dotnet/TestFX skills, Cypress AI Toolkit, Android Skills, Playwright and Anthropic skill/MCP patterns.
- Deterministic-first cross-framework foundation: evidence tiers, capability-driven adapters, definition-vs-invocation identity, multi-metric coverage, parameterized/property/fuzz semantics, structured error contracts and explicit heuristic/LLM advisory boundaries.
- Refactor Confidence model with readiness gates, whole-project behavior protection inventory and test-the-safety-net checks.
- initial Assertiva Agent Skill and architecture;
- AUDIT / SELECT / RUN / DIAGNOSE / VERIFY model;
- Test Evidence Graph semantics;
- progressive diagnostics D0–D4;
- failure-guided E2E decomposition;
- token-aware evidence contract;
- refactor-safety guidance;
- framework, mutation, and test-smell references;
- dated ecosystem benchmark;
- structured schemas and example records.
