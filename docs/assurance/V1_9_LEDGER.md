# v1.9.0 campaign ledger

Polyglot test intelligence and assurance: Go first, then the ecosystems that can be proven by running them. It continues
[V1_3_8_LEDGER](V1_3_8_LEDGER.md) and what PRs #63 to #90 integrated; nothing there was redone.

- **Baseline:** v1.8.2, `main` at `fe8287a`, no open issue or pull request.
- **Author and review:** one agent (Claude) wrote, tested and reviewed every change. That is not an independent review.
- **Host:** Windows 10, Python 3.12, 12 logical CPUs, shared with other work: wall-clock numbers of this machine are noisy.
- **States:** observed, reproduced, fixed, validated, integrated, published; `BLOCKED`, `PARTIAL`, `DEFERRED`, `NOT_RUN`.

## Go

The ground truth (`tests/fixtures/go-stock/GROUND_TRUTH.json`) was written before the reader and the runner existed.

| ID | What was checked | How | Result |
| --- | --- | --- | --- |
| G-01 | names of the tests read against `go/ast` | 14 public projects, 5,850 tests | no test missing, none invented |
| G-02 | what each of the 14 fixture tests proves | ground truth | all agree |
| G-03 | native run: a green root and a nested module that fails | Go 1.27.5, Windows; the fixture also in a Linux container | as the ground truth says |
| G-04 | 8 seeded faults against the original suite and a stronger one | negative controls through the engine, 16 runs | 16 of 16 as predicted: 7 survive the original suite, all 8 are caught by the stronger one |
| G-05 | build failure, panic, timeout, `TestMain` that exits, failing teardown, repeated names, no module offline, newer Go asked for, only skips | events recorded from Go 1.27.5 and the same projects run live | no case reads as a pass |
| G-06 | Gremlins 0.10.2 on `stock/stock.go` | run by the engine | original suite 11 caught, 7 missed, 4 not covered; stronger 16, 4, 2; a red suite is refused |
| G-07 | provisioning without Go on the machine | go.dev archive by sha256, `go mod download`, then the run | done; `go.mod` and `go.sum` of the project unchanged |

What the calibration on public projects changed in the reader: assertion libraries imported with a dot, methods of a helper
of another package of the project, two messages for one comparison, a check chosen by the row of a table, a check behind a
check, `recover()` followed by a failure, examples that return early.

## .NET, Rust, C++, PHP and Ruby

One small project per stack with a known failure, a skip and a trap its own tool reports as a success
(`tests/fixtures/stacks/GROUND_TRUTH.json`, written before the adapters ran on them).

| ID | What was checked | How | Result |
| --- | --- | --- | --- |
| N-01 | outcomes of every stack | .NET SDK 10, Cargo 1.93, CMake 4.2, PHPUnit 13 (its log also from 8.5, 9.6 and 10.5) and RSpec 3.13, in the CI job `stacks` (Ubuntu 26.04) and in a container without network; .NET also on Windows | as the ground truth says |
| N-02 | Microsoft.Testing.Platform | xUnit v3 4.0.4 and MSTest 4.5.3 on Windows | as the ground truth says; it showed that a floating package version needs a local source, now given |
| N-03 | names of C# tests against Roslyn | 7 public projects, 8,545 tests | none missing; 200 extra, all under `#if` |
| N-04 | names of Rust tests against `syn` | 8 public projects, 6,724 tests | none missing; 73 extra, inside macros such as `proptest!` |
| N-05 | code that does not build, no tests, a selection, a project that is not changed | every stack that has the case | no case reads as a pass |
| N-06 | preparation with consent | NuGet packages on Windows, a crate in a Linux container; the same audit without consent first | BLOCKED without, run with; the project unchanged |

False greens of the tools themselves, found while recording their output: `dotnet test` ends with 0 when it finds no test; a
Rust test that calls `process::exit(0)` ends Cargo with 0 and no result; `ctest` ends with 0 in a folder that was not configured;
PHPUnit passes a test without an assertion; a JUnit case with only `status="disabled"` read as a pass here.

## A repository with several stacks

The control (`tests/test_polyglot.py`): Python that passes, Go with one known failure, Rust without its tool and Elixir, which
nothing here runs. Before the correction Elixir and a Ruby folder left no trace, and two Python tests read in the source were
compared with ten that ran in three languages. Each stack now has its own answer in the JSON, the page and the gate
(`--fail-on test-failure` ends with 1). A change in C# or Rust selects the full suite: no file of theirs is tied to a test.

## Decisions by ecosystem

Versions, licences and activity read in the official repositories on 2026-12-27.

| Ecosystem | Decision | Why |
| --- | --- | --- |
| Go (BSD-3-Clause), Gremlins 0.10.2 (Apache-2.0) | ADOPT | run on two systems; Gremlins is maintained, zimmski/go-mutesting is not |
| .NET, xUnit v3 4.0.4, NUnit 5.0.0, MSTest 4.5.3 (MIT and Apache-2.0) | ADOPT | TRX is the common report of both test platforms |
| Rust and Cargo | ADOPT | libtest has no stable JSON output, so its text is read; nextest 0.9.154 (Apache-2.0) is recognized as a check, and its JUnit is imported |
| CMake 4.5.2 (BSD-3-Clause), GoogleTest, Catch2 | ADOPT the run | CTest writes JUnit since 3.21; what a C++ test checks is not read. Meson 1.13.1 deferred: its JUnit is imported |
| PHPUnit 13.5.6 (BSD-3-Clause), RSpec 3.13 (MIT) | ADOPT the run | both have a structured report. Pest 5.5.0 and Minitest 6.1.0 were deferred, and run since after 1.9.4 |
| Stryker.NET 5.2.0, cargo-mutants 27.1.0, Infection 0.35.16, Mull 0.40.0 | DEFER | not run by the engine; reports of the Stryker family are imported. The `mutant` gem has a commercial licence: not proposed |
| Dart/Flutter, Swift 6.4.4, Elixir 1.20.5, Scala through sbt 2.1.4 | DEFER, then ADOPT after 1.9.4 | the maintainer asked for them; see the end |
| Shell (bats 1.14.0), PowerShell (Pester 6.3.0), R, Julia, Robot Framework 7.5.1 and the rest | DEFER | same path; Bats, Pester and Robot Framework write JUnit |

## A copy that ran the original sources

Found on 2026-12-27 while checking what the new PHP runner needs installed, not by a test that failed. A disposable copy
links the installed packages of the project. Two kinds of entry in there belong to the project itself: Composer's loader,
which finds the project from its own real address, and the packages of an npm, pnpm or Yarn workspace.

| ID | Case | Before | After |
| --- | --- | --- | --- |
| L-01 | Composer 2 project, PHPUnit 11, a fault put in the copy's `src/` | PASS | FAIL |
| L-02 | npm workspace, `node --test`, a fault in the copy's `packages/core` | PASS (since the first Node runner) | FAIL |
| L-03 | the same package imported as built (`dist`, ignored by Git) | control `SURVIVED` | control `INVALID`, and the package is named |
| L-04 | a package that the compared state does not have | borrowed from the project | absent, as in that state |
| L-05 | StrykerJS 10.0.0 with Jest, five mutants in `packages/core` | error, "No tests were executed" | 5 detected |

Who was affected: negative controls and `improve` in such projects. A plain audit was not: its copy equals the
project. Left: an installed third-party package that imports one of the project's own still gets the original; Python
imports have their own check (`source_identity`).

## Evaluation on projects the readers never saw

Six public projects chosen after the readers were finished (GuardClauses, Humanizer, semver, walkdir, httprouter, go-cache),
12 tests of each drawn with a fixed seed. What every test checks was labelled from the source before looking at the
reader's answer. The labels are by the author of the readers: blind, not independent. The readers were not tuned on them.

| | Weak oracle flagged | Not flagged |
| --- | --- | --- |
| Weak by the label | 3 (TP) | 1 (FN) |
| Not weak by the label | 3 (FP) | 61 (TN) |

68 of 72 are counted: three check a specific error and were read as such, one checks only that code compiles. Of the 68, 64 agree.
Three false alarms in six flags is too many to act on without reading the test, which is why these signals are leads and
never a status; with so few positives, no precision or recall is claimed. The false alarms are Go comparisons of a boolean
(`if !found`) read as truthiness; the miss is a Rust test that checks only `is_err()` behind a helper. Version 1.8.2 read no test in
these projects.

**Agent with and without the Skill: `NOT_RUN`.** It needs independent agent sessions and graders; none was run, and no gain is claimed.

## Benchmarks

v1.8.2 against this branch, the same Linux container, interleaved runs, processor time, on a machine shared with other work.
The spread between runs was 15–20%, so no difference below is a measured change.

| Case | Runs | v1.8.2 | 1.9.0 | Median | Peak memory |
| --- | --- | --- | --- | --- | --- |
| import the CLI | 15 | 0.44 s | 0.47 s | +7.6% | 32 → 32 MB |
| static audit, small project | 15 | 1.18 s | 1.24 s | +5.0% | 40 → 41 MB |
| audit with execution, small project | 7 | 3.27 s | 3.42 s | +4.8% | 41 → 41 MB |
| static audit of this repository | 4 | 25.47 s | 24.53 s | −3.7% | 96 → 100 MB |
| wheel | — | 684 kB | 770 kB | +12.6% | — |

The first measurement of the small static audit was +11.8%: every sentence pattern of the Portuguese page was compiled at
the start, and the file list was asked from Git more than once. Both were corrected before this table.

## Maintenance decisions

`vulture` at 60% confidence gives 18 names in the engine; every one was read. A comparison of function bodies with their names
removed (45 syntax nodes or more) finds no duplicate in `assertiva/`.

| Target | Decision | Why |
| --- | --- | --- |
| pytest hooks and `__getattr__` in the evidence plugins (6 names) | KEEP | called by pytest and unittest, not by the engine |
| fields of records (11 names) | KEEP | part of the JSON or of the public record; removing one changes the contract |
| `ISOLATION_SANDBOX` | KEEP | says on purpose that no sandbox is provided |
| the same two hooks written in the four Node runners | CONSOLIDATE | now `NodeProject` in `node_caches.py` |
| status rules of the five new runners | CONSOLIDATE | one base, `native_run.py`; each adapter has only what its tool does differently |
| sentence patterns, file list | OPTIMIZE | see the benchmarks |
| `run_audit` and other long functions | DEFER | long, tested and stable: splitting them now changes no behavior and risks some. Reopen when a change in one of them causes a defect |
| code to remove | none | nothing unused was found |

## The feedback of a project, from the report to the correction

A local rehearsal on a synthetic repository made for it, not a report from a real user.

| Step | Evidence |
| --- | --- |
| audit with v1.8.2 | the repository's Elixir tests are not mentioned anywhere |
| feedback written by the audit and imported | `AFB-8f3c46fe83`; a second import is skipped as already imported |
| reproduced, then corrected here | `eec56f1`, a commit found in this repository |
| tests run again and recorded | 40 passed |
| the same audit with this branch | the Elixir files are named by `TESTS_WITHOUT_A_RUNNER` |
| the same tests at `cdabad5`, the merge on `main` | 40 passed; the entry is `VERIFIED_AT_SHA` |

A real one arrived during the campaign from another project's session: a project called `engine` got a feedback file that
Assertiva refused to read. It was corrected with its own test in PR #93.

## What is left

| Item | State | What reopens it |
| --- | --- | --- |
| Runners for Dart/Flutter, Swift, Elixir, Scala, Pest and Minitest | added after 1.9.4, see the end | — |
| Mutation for C++, Ruby, Scala, Swift, Dart and Elixir | DEFERRED | a project with the tool installed; the reports of the Stryker family are imported. `mutant`, the one for Ruby, has a commercial licence |
| What C++, PHP and Ruby tests check | corrected after 1.9.4, see the end | — |
| Change-based selection in .NET and Rust | added after 1.9.4, see the end | — |
| Go booleans read as truthiness | corrected after 1.9.0, see below | sets corrected after 1.9.1, see the end |
| Agent with and without the Skill | `NOT_RUN` | independent sessions and graders |
| `go test -race` and `-fuzz` run by the engine | added after 1.9.4, see the end | — |

## Go booleans, after 1.9.0

The rule was written from the language and from the 14 projects of G-01, not from the six of the evaluation above. It was then
checked on five projects not used before (viper `15bdf58`, golang-lru `2bb2909`, logrus `1c35db3`, btree `aeba20f`, websocket
`e064f32`): 40 of the 185 checks that 1.9.0 called truthiness, drawn with a fixed seed and labelled from the source before the
new answer was seen.

| | Result |
| --- | --- |
| labels that agree | 39 of 39; one was ambiguous and is not counted |
| tests with only weak checks in the 14 projects (7,257 tests) | 1,056 before, 774 after |
| the same in the five new ones (393 tests) | 35 before, 26 after |
| tests or checks that appeared or were lost | none |

The labels are by the author of the rule: blind, not independent. The table of the evaluation above keeps the numbers of 1.9.0.

### Go sets, after 1.9.1

Belonging to a set, or to a map of what the test expects, is a whole check. In 1.9.2 a variable counts as a set when its type is
written in the same file; the next section is about the others.

| | Result |
| --- | --- |
| checks that changed in the 14 calibration projects (7,257 tests) | 4, all lookups in a set or in the expected names |
| blind labels on nine new projects (12,022 tests), every map lookup of the 1.9.1 reader that the script found | 28 of 28 agree; one was ambiguous and is not counted |
| checks that changed in those nine | 5, the ones labelled as sets or expected names |

The projects: nats.go `bb9a25c`, minio-go `06c4d52`, consul-template `e23dc92`, memberlist `5cd2c4b`, prometheus/common `4480bd0`,
go-github `21ef171`, bbolt `eeed89e`, fsnotify `20b1e15` and kubernetes/utils `0fdc4ec`. The labels are by the author of the rule.

### Go sets of another file, after 1.9.2

The type of the map is followed through variables, fields, functions, methods and named types, in the package and in the
project's own packages. A type of another module stays unknown, and so does a name whose declarations disagree.

| | Result |
| --- | --- |
| checks that changed in the projects already used and in four new ones for calibration (26,717 tests) | 2, both sets declared in another file |
| blind labels on ten new projects (18,200 tests), every map lookup of the 1.9.2 reader that the script found | 334 of 334 agree: 331 are not sets and 3 are |
| checks that changed in those ten | 3, the ones labelled as sets |

Such sets are rare: the numbers show that other maps are left alone, and say little about the sets that are still missed.

Calibration: etcd `f85a0b3`, prometheus `af9983c`, containerd `fe1c32d` and helm `b7d816c`. Blind: nomad `d7d6b9c`, golang/tools
`505531a`, docker/cli `ede7277`, traefik `b66bd2d`, hugo `a6bbad4`, grpc-go `698819a`, kustomize `5fcaa5b`, opa `229de47`, serf
`de09668` and thanos `2c2b49a`. The labels are by the author of the rule. docker/cli also showed that a comparison of
`gotest.tools` ended the reader; the 1.9.2 side of the table was measured with that one line corrected.

### Go sets of a library, after 1.9.3

A library is read in the `vendor` folder of the module that uses it. Without one, four packages are known by what they declare,
checked in their sources: `sets` of k8s.io/apimachinery, `set` of k8s.io/utils, `set` of minio-go v7 and `Keyify` of samber/lo.
What the project keeps comes first. The cache of modules of the computer is not read, by decision: the same project would get
another answer in another computer. A set of any other library, not vendored, stays weak.

| | Result |
| --- | --- |
| checks that changed in the projects already used and in four new ones for calibration (27,100 tests) | none |
| blind labels on nine new projects that use these libraries (13,647 tests), every map lookup of the 1.9.3 reader that the script found | 288 of 288 agree: 283 are not sets and 5 are |
| checks that changed in those nine | 5, the ones labelled as sets, with `vendor` and also without it |

Calibration: controller-runtime `b9db1f1`, external-dns `9b2e5cb`, karpenter `9b8f1e8` and machine-config-operator `8dbf77f5`.
Blind: cluster-api `4c5596e`, knative/serving `603bfcc`, cluster-version-operator `6758ea6`, kueue `423cdde`, ingress-gce
`c54c06e`, minikube `5894ecc`, autoscaler `02f07cc`, istio `0e1b201` and hive `3245d3a0`. The labels are by the author of the rule.

## What PHP, Ruby and C++ tests check, after 1.9.4

Three readers, one per language, that give the same facts as the others. The expected answers of the fixtures
(`tests/fixtures/stacks/GROUND_TRUTH.json`, `checks`) were written before the readers ran on them.

| ID | What was checked | How | Result |
| --- | --- | --- | --- |
| P-01 | PHPUnit and Pest | 9 public projects to write the rules, 8 others to check them; 7,380 and 5,232 tests | 40 tests of the second group labelled from the source before the answers were seen: one difference (an expected error whose class belongs to the project is a specific one, as in the other languages). The waits of Laravel Dusk were missing and were added |
| P-02 | RSpec, Minitest, test-unit and Rails | 10 projects and 8 others; 31,178 and 7,300 tests | 48 labelled: one real difference (a helper took the name of another one in the project), corrected, and one of convention (`key?` counts as presence) |
| P-03 | GoogleTest, Catch2, doctest and Boost.Test | 9 projects and 8 others, one of them without tests of these frameworks; 6,496 and 6,964 tests | 42 labelled: 3 differences (a helper in a `testing` folder, `EXPECT_DEBUG_DEATH`, a value read as a pointer), corrected; `StaticAssertTypeEq` and a macro between the name and the body, found in the same projects, too |
| P-04 | no test is missed | the same tests counted by an independent search | C++: 4 of 13,464 missing, with a name made by a macro or a body shared by two branches of the preprocessor. Ruby: 15 in `sinatra`, made inside a method or a `proc`, and 2 in `rspec-expectations`, inside a string that is evaluated |
| P-05 | names against the tools | the fixtures with PHPUnit 13, RSpec 3.13, GoogleTest, Catch2 3 and doctest in a container without network; 6 Ruby projects with their own RSpec (`--dry-run`) | every name of the fixtures agrees; in the projects the names that differ are computed when the file loads, come from the matcher of a one-line example, or belong to a shared group |

After the differences were corrected the samples are no longer unseen: the numbers above describe the first answer.

## Pest, Minitest, ExUnit, Dart, Swift and sbt, after 1.9.4

One small project for each (`tests/fixtures/stacks`), with a failure, a skip, a test that checks nothing and one trap of the
tool; the expected results were written before the runners ran. All of them ran in containers without network.

| ID | What was checked | How | Result |
| --- | --- | --- | --- |
| Q-01 | every result of the fixtures | Pest 4.7.8, Minitest 5.26, Elixir 1.18.6, Dart 3.14, Swift 6.2.4 and sbt 1.11.7 | Minitest, Dart and ExUnit agreed at the first run; Pest, Swift and sbt had the outcomes right and some names wrong, corrected |
| Q-02 | totals of public projects, against what the tool prints | Dart: `collection` 1706, `path` 505, `args` 292. Elixir: `plug` 764, `nimble_options` 160, `jason` 445, `gen_stage` 215. Minitest: `globalid` 188, `connection_pool` 87, `roda` 2106, `minitest` 434, `rack-test` 301, `simple_form` 806. Pest: `termwind` 196, `period` 572, `pest-plugin-arch` 121, `laravel-data` 1411. Swift: `swift-algorithms` 224, `swift-prometheus` 66. sbt: `circe-config` 28 | the same totals and the same failures. For Dart the reporter prints no total: only its own success is compared |
| Q-03 | what the projects showed | the same runs | `roda` loads Minitest by another name and was not recognized; the suite of Minitest makes reporters of its own, whose results were counted as if they were tests (495 for 434): both corrected. `rake` is written for test-unit, `swift-argument-parser` does not build with this Swift: both said |
| Q-04 | what the tools hide | the fixtures | ExUnit prints a test whose `setup_all` failed like one that passed; the JUnit file of XCTest shows a skipped test as passed; a crash in XCTest leaves the later tests without a word; `dart test` downloads by itself when it finds a package changed. Each one has a test |
| Q-05 | the newest major versions | the same fixtures with Pest 5, Minitest 6, Elixir 1.20 and sbt 2.1.4 | the same results. sbt 2 keeps a cache of the tests that passed: `testFull` is used, and a second run gave every result again |
| Q-06 | Flutter 3.50.4 | by hand, a synthetic project with widget tests | results and selection right; the reason of a failure is only in what Flutter prints, and is now read. Not in CI |

Not covered: the test targets of an Xcode project, test-unit, Mill, Scala.js and Scala Native apart, and Windows for these six tools
(only the parts that need no tool run there).

## Stryker.NET, cargo-mutants and Infection, after 1.9.4

One project for each (`tests/fixtures/mutation-stacks`) with the same rule, `total >= 10000`, and tests that look only at 1 and at
20000. Everything ran in containers without network.

| ID | What was checked | How | Result |
| --- | --- | --- | --- |
| R-01 | a fault no test notices, and the test that notices it | `audit --mutate`, a stronger test in the candidate of `improve`, `--mutate` again | Stryker.NET 5.2.0 and Infection 0.35.16 leave the boundary alive and the test at 10000 is named as what kills it. cargo-mutants 27.1.0 does not try that change, and every run says so; its case is a function without a test, tested inside the same file |
| R-02 | a red suite | the same projects with the rule broken | refused before any mutant, in the three |
| R-03 | totals against the tool run by hand | `semver` 83 caught and 17 missed, `hex` 60, 14, 4 that do not build and 1 timeout; `CSharpFunctionalExtensions` 59.09 %, `FluentResults` 93.98 %; `lcobucci/clock` 6 of 6. The .NET projects were set to build for .NET 10 only | the same |
| R-04 | what the measurement showed | xUnit v3, Pest, a workspace, a project in a subfolder, a package that is missing | under VSTest, Stryker.NET says that every mutant of an xUnit v3 suite survived: those suites run through Microsoft.Testing.Platform, and a run in which no test was seen to reach the code is refused. Infection does not run Pest: said, not blamed on the tests. With several files its HTML report drops the folder they share |
| R-05 | where the tool itself stops | the same two by hand | `GuardClauses` (.NET): rows of data with the current time in their name end the first run. `MediatR`: the preview support for Microsoft.Testing.Platform loses the test process and every mutant is an error: the run is refused |

Not covered: Windows and macOS for these three tools, F# and Visual Basic, and `cargo nextest`.

## Selection by change in .NET, Rust, PHP and Ruby, after 1.9.4

The question was always the same: is there a test that really depends on a file and that a change to this file would not select? The
answer came from the tool that knows it (the build, or the coverage of each test file run by itself), on public projects, in
containers without network.

| ID | What was checked | How | Result |
| --- | --- | --- | --- |
| S-01 | .NET, by project | what MSBuild says each of 31 projects compiles and references: `MediatR`, `GuardClauses`, `FluentResults`, `CSharpFunctionalExtensions` and the fixture | no file and no reference missed |
| S-02 | Rust, by package and test target | the files `rustc` lists for each program of `regex` and `semver` | no source file and no package missed. Data files that `regex` includes by a path a macro makes are not mapped: a change there runs the full suite |
| S-03 | PHP, by name | PHPUnit coverage of each test file: `PHP-Parser`, `commonmark`, `comparator`, `csv`, `inflector`, `monolog` and `psr7` | 9,480 pairs of a file and a test file that runs it, none missed. It costs precision: on average a change selects 92, 75, 100, 100, 74, 25 and 78 % of the test files, and 6 to 21 % are needed. The first measure had missed pairs, through an installed package that uses classes of the project and through names in `phpunit.xml`: both are read now |
| S-04 | Ruby, by name: rejected | coverage of each test file of `dry-types`, `globalid`, `grape`, `httparty`, `rack`, `rack-test`, `roda`, `rspec-expectations` and `hanami-utils` | with every caution a change selected all the tests. Without them it still selected 80 to 100 %, and missed pairs in seven of the nine (195 of 1,586 in `roda`). A change outside the test files runs the full suite, and says so |
| S-05 | Ruby, between test files | the same runs, and `connection_pool`, `faraday`, `mustermann` and `thor` | a changed test file selects 9 to 33 % of the suite on average in ten projects, most often only itself, and all of it in `roda` and `rspec-expectations`. Only `grape` has test files that run others (53 pairs): none missed |
| S-06 | the whole way | `audit --changed-since HEAD --execute` after a change in one file | `faraday` (RSpec) 1 of 46 test files, `globalid` (Minitest) 1 of 9, `inflector` (PHPUnit) 20 of 23, `semver` 1 of 5 for a test and 5 of 5 for the library, `FluentResults` 12 of 23; all passed |

Not covered: C and C++ (what a test program compiles is known only after CMake configures, and CTest names programs, not files: the
full suite runs), F# and Visual Basic, Rust features other than the default ones, and the other stacks. A framework of PHP that is not
in the list of the reader is treated as a plain project.

## The race detector and fuzzing of Go, after 1.9.4

Go 1.27.5 on Linux, in containers without network.

| ID | What was checked | How | Result |
| --- | --- | --- | --- |
| T-01 | a race the tests do not notice, and an input nobody wrote | `tests/fixtures/go-edge/races` and `fuzzes`: a counter without its lock, whose tests pass; a cut at eight bytes with one long seed | the race is named by its line and by the one test that shows it; the short input is found, kept, and given with the command that repeats it |
| T-02 | `--race` against `go test -race` by hand | `uuid`, `toml`, `golang-lru`, `atomic`, `go-toml`: 6,275 results. `websocket`: 80, of which 2 need the network | the same results and no race, in both |
| T-03 | a lock removed on purpose | `Add` of `golang-lru/expirable` | found, in the lines that use the list without the lock. The same access can be reported many times by Go (68 here): each pair of places counts once |
| T-04 | `--fuzz` on real targets | all the targets of `uuid`, `toml`, `goldmark`, `go-toml` and `compress` (33) | every target found and run by itself; none broke. In `compress` some targets spend all of a short time on the inputs they already have, and Go calls that a pass: the engine said so too, and now says UNKNOWN |
| T-05 | where it cannot run | no cgo, no C compiler | BLOCKED, with the reason |

Not covered: Windows and macOS for the race detector, and a race or fuzz stage in `improve`.
