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
| PHPUnit 13.5.6 (BSD-3-Clause), RSpec 3.13 (MIT) | ADOPT the run | both have a structured report. Pest 5.5.0 and Minitest 6.1.0 deferred: named, their JUnit is imported |
| Stryker.NET 5.2.0, cargo-mutants 27.1.0, Infection 0.35.16, Mull 0.40.0 | DEFER | not run by the engine; reports of the Stryker family are imported. The `mutant` gem has a commercial licence: not proposed |
| Dart/Flutter, Swift 6.4.4, Elixir 1.20.5, Scala through sbt 2.1.4 | DEFER | no project here needs them and no runner was tried; test files are named, results come by JUnit or a receipt |
| Shell (bats 1.14.0), PowerShell (Pester 6.3.0), R, Julia, Robot Framework 7.5.1 and the rest | DEFER | same path; Bats, Pester and Robot Framework write JUnit |
