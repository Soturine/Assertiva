# v1.3.8 maintenance ledger

One round of maintenance after v1.3.7: dogfood findings, the JDK outage, report readability and performance. It continues
[V1_3_LEDGER](V1_3_LEDGER.md); rows there keep their status unless a row here names them.

- **Baseline:** v1.3.7 `0ec30c2`; `main` at `f4bd3a5` when the round began. **Candidate:** `main` at `72c9330`.
- **Author and review:** one agent (Claude) wrote, tested and reviewed every change. That is not an independent review.
- **Host:** Windows 10, Python 3.12, 12 logical CPUs. Remote CI covers Linux, Windows and Python 3.11.
- **States:** observed, reproduced, fixed, validated, integrated, published; `BLOCKED`, `PARTIAL`, `DEFERRED`, `NOT_RUN`.
  A row is *integrated* when its fix is on `main` with green CI. Published means in a release.

## Findings of this round

| ID | Origin (sanitized) | Class, severity | Reproducer and regression | Integrated by |
| --- | --- | --- | --- | --- |
| M138-01 | CI outage, issue #55 | environment, P1 | HTTP 403 stub; `tests/test_jdk_sources.py` | #56 `4269e76` |
| M138-02 | Node project, issue #50 | false positive (severity), P2 | `tests/test_unclassified_gap.py` | #52 `6913966`, `f1bc3c8` |
| M138-03 | API project with two contract documents | wrong count, P2 | `tests/test_api_collections.py` | #51 `714e634` |
| M138-04 (AXR-14) | Windows shell path | refusal of valid input, P2 | `tests/test_declared_runs.py` | #49 `01ef11c` |
| M138-05 | game mod in Lua | wrong language in the header, P3 | `tests/test_technologies.py` | #49 `01ef11c` |
| M138-06 | Node monorepo | false positive, P1 (high finding) | `tests/test_corepack_scripts.py` | #48 `730cd88` |
| M138-07 | limit stated by #48 | false positive, P2 | `tests/test_script_environment.py` | #57 `01edd7e` |
| M138-08 | Node project | false positive, P2 | `tests/test_setup_steps_are_not_checks.py` | #53 `2773cda` |
| M138-09 | parametrized pytest module | false positive, P1 | `tests/test_checks_that_may_not_run.py` | #54 `145d759`, #57 `7d255d2` |
| M138-10 | no user name in the environment | crash, P2 | `tests/test_cli.py` | #59 `d29a007` |
| M138-11 | Portuguese report | English text in it, P3 | `tests/test_report_ui.py` | #59 `157ba49` |
| M138-12 | Lua/Busted qualification | **false green, P1** | `tests/fixtures/busted-results`, `tests/test_junit.py` | #60 `92f15e1` |
| M138-13 | dead-code review | wrong type in evidence, P3 | `tests/test_script_graph.py` | #61 `c4e9ec2` |
| M138-14 | profile of the static audit | slowness, P2 | `tests/test_static_inventory_once.py` | #61 `c60757c` |

## Reconciliation of earlier IDs

Nothing verified was reopened.

| Source | Result |
| --- | --- |
| AXR-02, 03, 04, 05, 06, 08 | fixed in 1.0.0; no new evidence against them |
| AXR-14 | fixed here (M138-04) |
| AXF-FTD-01..07, AXF-DV-01..08 (FTD, Derivanta) | dispositioned in [V1_2_LEDGER](V1_2_LEDGER.md); unchanged |
| AXF-VN-01..05 (VozNativa) | fixed in 1.0.0; unchanged |
| AXF-M1..M3, AXF-01..08 (Derivanta Engine) | fixed in 0.10.1, AXF-08 partial (its semantic evaluation is NOT_RUN); unchanged |
| AQ, AQ-X, XA, DG12, AS-API, Q-API, AS | as in V1_3_LEDGER. Every `NOT_RUN` there is still not run |
| AQ-12, AQ-02 (truthful zero) | one more path covered: an import whose run stopped outside a test (M138-12) |
| AS-04 (stacks without an adapter) | PARTIAL: Lua/Busted qualified as IMPORT_ONLY |

Upstream policy: present in `references/UPSTREAM_MAINTENANCE.md`, linked from `SKILL.md`, `references/DOGFOOD.md` and
`CONTRIBUTING.md`. It grants nothing by itself, needs no sibling tool, and a user without GitHub keeps the local audit,
its dogfood file and the optional Portfolio.

Routing aid ([proposal](../dogfood/FEEDBACK_ROUTING_PROPOSAL.md)): **DEFERRED**. Capture, deduplication, withdrawal and
proof states already exist offline, and this round needed no bundle. Reopen when two projects send intakes that take
manual consolidation.

## One complete dogfood cycle

Synthetic cart module in Lua, isolated `ASSERTIVA_HOME`, nothing uploaded.

1. **Observe.** Busted 2.2.0 ran in a disposable container beside a spec file with a syntax error, and exited 1.
2. **Report.** v1.3.7 read its JUnit file as PASS; `--fail-on imported-failure` exited 0. An agent-led assessment wrote
   the entry to `audit.dogfood.json`; no local path was in it.
3. **Deduplicate.** `portfolio import-feedback`: dry run `CREATE`, import `CREATE AFB-90cbaa918a`, again
   `SKIP_ALREADY_IMPORTED`.
4. **Fix.** Branch, four tests failing first, two controls unchanged, PR #60, CI, merge.
5. **Receipt.** `portfolio move`: REPRODUCED, FIXED_IN_ASSERTIVA_BRANCH (`COMMIT_RESOLVED`), VERIFIED_AT_SHA `5f198af`
   (`RETEST_RESULTS_RECORDED`, 19 passed). The gate now exits 1.
6. **Return** to the round.

Lua/Busted: a runtime was available only in a container. Clean, failing, load-error and hook-error reports are real; no
native adapter exists, and lint or format tools do not count as tests.

## v1.3.7 against the candidate

Same input for each version; labels written before the run.

| Input | v1.3.7 | `f4bd3a5` | candidate |
| --- | --- | --- | --- |
| 10 pytest tests: 5 always check something, 5 may check nothing (`FALSE_GREEN_CANDIDATE`) | TP 2, FP 1, FN 3, TN 4 | TP 2, FP 0, FN 3, TN 5 | TP 2, FP 0, FN 3, TN 5 |
| 4 Busted reports through `--fail-on imported-failure` | TP 1, FN 2, TN 1 | TP 1, FN 2, TN 1 | TP 3, FN 0, TN 1 |

The three false negatives are the same in every version: a test whose only check is a `pytest.raises` under a condition,
one after an early `return`, and one with assertions in a loop over a directory listing that may be empty (B138-01).
The sample is small and written by the author. It shows these cases, not a rate. No unknown was counted as a result.
Agent with and without the Skill: **NOT_RUN** (no authorization for a paid trial).

## Applied research (2026-12-25)

| Source | Use here | For and against | Decision |
| --- | --- | --- | --- |
| [Busted JUnit handler](https://sources.debian.org/src/lua-busted/2.3.0-1/busted/outputHandlers/junit.lua) (MIT, from general knowledge) | where errors outside a test go | real output confirmed it | **ADOPT**: M138-12 |
| [CTRF](https://github.com/ctrf-io/ctrf) (MIT, from general knowledge) | attempts and flaky tests | the reader already keeps the first outcome and the attempt count | no change needed |
| [Hypothesis stateful](https://hypothesis.readthedocs.io/en/latest/stateful.html) (MPL-2.0, from general knowledge) | Portfolio state machine | would add a test dependency; no defect points there | **DEFER** until a Portfolio state defect |
| [pytest-testmon](https://pypi.org/project/pytest-testmon/) (MIT per PyPI) | selection from coverage data | needs its own database and plugin in the project's environment | **REJECT** as a dependency; selection stays static |
| [pytest-impacted](https://pypi.org/project/pytest-impacted/) | selection from imports | overlaps `--changed-since` | **RESEARCH**: a source of comparison cases for AS-02 |

Improvements taken from this list: one (M138-12). The second allowed slot was not used.

## Gate M: maintenance and performance

Three versions, each from its own worktree, runs interleaved after one warm-up (none for *large*). Median ± median
absolute deviation. Other programs were using the machine, so CPU time is the steadier number.

| Input | Measure | v1.3.7 | `f4bd3a5` | candidate | Against v1.3.7 |
| --- | --- | --- | --- | --- | --- |
| large: this repository at v1.3.7, 112 test files, n=3 | wall | 24.45 ± 0.07 s | 22.88 ± 0.26 s | 14.71 ± 2.29 s | −40% |
| | CPU | 22.52 ± 0.19 s | 21.69 ± 0.78 s | 13.33 ± 1.84 s | −41% |
| | peak memory | 46 MiB | 46 MiB | 60 MiB | +14 MiB |
| medium: 30 test files, n=5 | wall | 5.61 ± 0.39 s | 6.55 ± 0.36 s | 4.31 ± 0.11 s | −23% |
| | CPU | 4.75 ± 0.17 s | 5.67 ± 0.38 s | 3.56 ± 0.05 s | −25% |
| monorepo: 40 Python and 40 Node packages, synthetic, n=5 | wall | 5.65 ± 0.80 s | 5.21 ± 0.36 s | 4.18 ± 0.10 s | −26% |
| small: `examples/api-false-green`, n=7 | wall | 1.40 ± 0.02 s | 1.47 ± 0.13 s | 1.33 ± 0.10 s | within noise |
| `--help`, n=9 | CPU | 0.34 ± 0.03 s | 0.33 ± 0.03 s | 0.36 ± 0.03 s | within noise |
| HTML of one report, n=5 | wall | 43 ± 4 ms | 54 ± 2 ms | 50 ± 2 ms | within noise |
| | size | 303 KiB | 303 KiB | 295 KiB | −3% |

Counts from the profile of *large*: calls 103.2 M to 49.5 M, nodes walked 5.8 M to 2.0 M, sources parsed 1173 to 831.
On the four inputs the full JSON is identical before and after the optimization, except for ids and times.

| Candidate | Decision | Why |
| --- | --- | --- |
| Signals rebuilding the whole pytest audit | OPTIMIZE | the inventory the audit already has is passed on |
| Repeated walks of one function | OPTIMIZE | node list kept for the last 512 functions; costs the memory above |
| `import` inside a function called 900,000 times | OPTIMIZE | moved after the check that rejects almost every call |
| Reading every file twice for the read-only guard | KEEP | it is the proof that the audit changed nothing |
| 831 parses for 112 test files | DEFER | about 3 s; needs one shared module object across readers |
| Persistent cache, parallel analysis | REJECT | no measurement asks for them |
| `_collection_cause`, `_python_script_runs`, `effectiveness.DIMENSIONS` | REMOVE | no caller, no dynamic use |
| `ISOLATION_SANDBOX` | KEEP | documented as unsupported on purpose |
| 18 other Vulture reports | KEEP | pytest hooks and serialized fields |
| 67 report texts no page used | REMOVE | checked against the renderer |
| Identical functions in `assertiva/` (45 AST nodes or more) | none found | names normalized |
| `docs/assets/overview.png`, `assurance-report.png` (2.1 MB) | DEFER | nothing links them here; other pages might |
| `SKILL.md` (19.7 KB) and references (73 KB) | KEEP | one entry point, details loaded on demand, no broken link |
| CI jobs | KEEP | the fast suite on 3.11 and on Windows proves different things; no gate was removed |

Not measured: memory by allocation, files visited per stage, subprocess counts, a cold file cache, Linux and macOS.

## Residual backlog

| ID | P | What | State |
| --- | --- | --- | --- |
| B138-01 | P2 | the three false negatives above | fixed after 1.4.1, PR #72 |
| B138-02 | P2 | the same path in two services counts as one operation | fixed after 1.4.1, PR #74: documents that name different APIs are different services |
| B138-03 | P2 | a bare `self.assertRaises(X)` never entered counts as an assertion | fixed after 1.4.1, PR #72 |
| B138-04 | P3 | `env` with options before a script is not read | fixed after 1.4.1, PR #74; `env -C DIR` still is not, because it changes the folder |
| B138-05 | P3 | the second JDK source looks only at the latest release; its macOS bundle was tested synthetically | open, no defect: only a major version is ever requested, and the publisher's list of releases is not in a usable order. Reopen when a pinned older JDK is needed |
| B138-06 | P3 | one shared parse per test file | open: reopen when the static audit of a real project passes 30 s |
| B138-07 | P3 | feedback routing bundle | open: reopen when two projects need manual consolidation |
