# Roadmap

Milestones were simplified on 2026-10-05. The former M0, M0.1 and the completed part of M0.2 are merged into **M0**; the former M1–M7 lists are regrouped into M1–M3 below. Earlier milestone history remains in `CHANGELOG.md` and Git history.

Development rule (since 0.7.3): evidence-driven, with validation proportional to risk. A bug or regression is reproduced before it is fixed when that is technically feasible; a new capability is delivered with tests of its contracts, in whatever order serves the work; a refactoring keeps existing behavior (characterization tests where none pins it) and tests the risks it introduces; research and exploration may start with spikes before contracts are formalized; Skill and agent behavior is judged by behavioral evals, adversarial cases, independent judging and confirmation sets; a trivial change gets no redundant tests and no costly checks without a demonstrable benefit. Targeted checks run first and widen with impact, uncertainty and criticality; a release still needs its complete applicable qualification. Existing tests, regression and security checks, compatibility, CI and release gates are kept; tests are never weakened to get green, snapshots or mocks never hide defects, and test count is never inflated. Core contracts stay tool-neutral; concrete behavior lives in adapters.

Until 0.7.2 the rule was strict TDD for every item ("reproduce the false-green or evidence gap first, then implement the smallest deterministic capability"); the M0–M3 items above were built under it.

## M0 — Foundation and contracts ✅
- [x] provider-neutral SKILL.md, quality model, diagnostics D0–D4, Test Evidence Graph semantics
- [x] evidence tiers E0–E4, definition → materialization → invocation → attempt identity
- [x] multi-metric coverage, parameterized/property/fuzz and structured error semantics
- [x] harness/fidelity, assertions/oracles, fixtures/doubles, web/API/UI and semantic UI/browser models
- [x] refactor readiness model
- [x] two-command UX contract, write-boundary policy, candidate qualification and report architecture
- [x] generic VerificationCheck / VerificationSurface and adapter capability contract
- [x] schemas, examples, eval catalog, JUnit summarizer, repository validator
- [x] first static pytest inventory, bounded CI scope gaps, coverage.py JSON, smoke/weak-oracle findings

## M1 — Executable Assurance ✅
Audit and improve as a working, dogfooded vertical slice.

- [x] runtime-enforced read-only audit (tree fingerprint guard) with artifacts outside the project
- [x] isolated candidate workspace (Git worktree or copy) verified against the baseline
- [x] change set with ADD / MODIFY / RETIRE_CANDIDATE, fingerprints and diffs
- [x] explicit approval by change id, atomic stale-baseline refusal, post-apply verification
- [x] candidate qualification (five pillars with internal checks) with honest NOT_RUN / UNKNOWN / BLOCKED
- [x] original regression against the candidate
- [x] deliberate negative controls on baseline and candidate
- [x] mutation report ingestion: mutation-testing-elements JSON (Stryker family), PIT XML, mutmut stats
- [x] direction-aware baseline vs candidate deltas without a composite score
- [x] native pytest collection/execution: ids, parameters, markers, filters, skip/xfail/xpass, collection errors, custom items, inherited materialization
- [x] coverage.py line/branch measurement in qualification
- [x] Verification Surface discovery from GitHub Actions and pre-commit; local-vs-CI parity findings
- [x] pipeline-equivalent reproduction with discovered / authorized / executed separation
- [x] built and installed wheel qualification (import origin, tests against the artifact)
- [x] negative-path depth: failure-contract dimensions + evidence-supported findings
- [x] bounded stability signal with first-failure preservation
- [x] JUnit XML portable result fallback (audit)
- [x] Assurance Report model + accessible self-contained HTML
- [x] execution trace with stage/command timing and timeout provenance
- [x] runtime self-qualification: installed wheel audits this repository, runs it natively and qualifies its own wheel (on demand / release tags)
- [x] fast feedback separated from full qualification: test markers, slow-test reporting in the fast suite, parallel per-commit CI, fixture-based installed-CLI invariant

Deferred out of M1 (tracked in STATUS as SPECIFIED): final visual design of the HTML report (waiting for the visual reference), sdist verification, Cosmic Ray, JUnit/mutation evidence as improve candidate state for non-native runners, order dependence.

## M2 — Scale & Cross-Stack Intelligence (done, 2026-10-06)
Make the proven model scale, generalize beyond Python and select evidence without fabricating confidence. Internal areas (not separate milestones): scale hardening, cross-stack adapters, impact and selection, history, delivery.

Scale and hardening
- [x] execution budget: bounded nested qualification depth, same-target recursion refusal, equivalent-evidence reuse, recorded reasons
- [x] filesystem/path boundaries (symlinks, junctions, escapes, nested repos, case collisions)
- [x] transactional approved apply with rollback
- [x] artifact fidelity vs dependency closure (offline declared-dependency closure; clean index install and sdist still NOT_RUN)
- [x] run-scoped runtime capability evidence and credential redaction in traces
- [x] CI reproducibility and Python 3.11 compatibility (current official actions, constrained installs, minimum-Python job)

Cross-stack
- [x] cross-stack core contract tests (fake runner/coverage/artifact adapters)
- [x] first JavaScript/TypeScript test adapter (Jest; Vitest not yet at M2 close — *added in M3, 0.7.0*)
- [x] LCOV / Cobertura / JaCoCo coverage with numerators and denominators
- [x] Playwright semantic browser evidence (declared / selected / executed projects)
- [x] Java test evidence (JUnit Platform via Maven Surefire/Failsafe, JaCoCo; Gradle not yet at M2 close — *added in M3, 0.7.2*)
- .NET / Go / Rust, Vitest, Gradle: not required for M2 (Python, Jest, Playwright and Maven/Java proved the cross-stack core); not implemented in M2 — *Vitest and Gradle were added in M3; .NET, Go and Rust in 1.9.0*

Impact and selection
- [x] revision-scoped test impact graph with evidence tiers
- [x] test selection with conservative widening (never "no impact found = nothing to run")
- [x] monorepo affected sets (npm workspaces, Python subprojects)

History
- [x] minimal revision-aware history store (local SQLite, schema-versioned, optional)
- [x] historical flake / duration intelligence (order dependence: not measured)
- [x] deterministic failure fingerprinting and conservative grouping

Delivery
- [x] Azure Pipelines, GitLab CI, Jenkins verification discovery with matrix gaps (declared / selected / executed / deployed; execution stays UNKNOWN without run evidence)
- [x] tested vs published vs deployed artifact lineage (as far as evidence goes)
- [x] shared-oracle concentration, redundancy and mock-away review candidates (review only, never gates)

Dogfood
- [x] matched full-suite vs selected+widening experiments with known injected defects (miss rate first): `tests/test_selection_experiment.py`, 0 misses in 12 controlled defects

## Agent-led architecture (0.6.0, between M2 and M3)
Found by dogfooding: a static-first Skill stopped at static evidence, sampled candidates and generalized, and handed back evidence it could acquire, while the report contradicted its own conclusions.
- [x] Skill rewritten around the auditor: question-first investigation, free tool choice, completion adequacy, provenance separate from importance; three references by progressive disclosure
- [x] auditing agent's assessment attached to the run (`audit --assessment`): dispositions of engine findings, agent findings, conclusion; the report renders them beside raw engine evidence
- [x] EXECUTION pillar as one check (former discovery and candidate-test checks merged with equivalent protection)
- [x] eight hidden-rubric eval cases for agent-led behavior, two on executable fixtures

## M3 — Productization & Empirical Validation (in progress)
Started with what the 0.6.0 dogfood exposed (evidence integrity, execution safety) and the Python runners real projects use.
- [x] evidence integrity: a run's own exit status, process-tree timeouts, signals, output digests; `--run-check` execution records with per-dimension CI parity
- [x] execution safety: credential-looking variables withheld; checks with effects outside the copy need the user's consent (`<ASSERTIVA_HOME>/consent.toml`, never the project's files); connection targets withheld; publishing build goals never run
- [x] native unittest and Django (`manage.py test`) adapters; the declared runner decides
- [x] Vitest adapter (3+, TypeScript and projects), sharing the Jest results normalization
- [x] Gradle adapter (0.7.2): Java, Kotlin/JVM, Android local tests, KMP JVM targets; catalogs, convention plugins, task confirmation by Gradle; qualified on Windows and Linux CI
- [x] consented provisioning (0.7.2): virtual environments, npm, JDK, Gradle, disposable PostgreSQL; interpreter downloads not done
- [x] cross-language test effectiveness (0.7.2): one model, per-language extractors, candidates for the agent
- [x] project configuration, minimal and optional (`.assertiva.toml`: runners, timeout; consent stays with the user)
- [x] report header names language, frameworks and stack with how each is known
- [ ] stable CLI contract
- [ ] optional MCP server and revision-aware local evidence store
- [ ] optional FTD import and FTE/Azure bridges
- [ ] benchmark corpora: CI-green/deploy-fail, inherited/composed tests, expected-error paths
- [ ] multi-stack qualification (Python, JS, Playwright, Django, Java, .NET, Android, monorepo) — unittest, Django, Vitest, Gradle/Kotlin/Android local done; .NET, Go, Rust, C++, PHP and Ruby in 1.9.0
- [ ] paired baseline vs Assertiva trials

Milestones may reopen when new evidence exposes reusable gaps.

## Versions (since 2026-10-19)

The roadmap is organized by versions with perceptible functional progress. The 0.7.3 stabilization was not published on its own: its work (security re-audit, evidence-integrity fixes, documentation, transfer evaluation, benchmark sets, research wave 1) is the first part of 0.8.0, on branch `release/0.8.0` (the branch `release/0.7.3` keeps its history unchanged). The milestones M1–M10 below are kept for history and mapped onto versions.

- **0.7.2 — published (2026-10-09).**
- **0.8.0 — Intelligence & Proof of Protection** (implemented and qualified on `release/0.8.0`; no independent release, included in 0.9.0; see CHANGELOG): the former 0.7.3 fixes; evidence integrity for mutation reports that cannot be tied to the analyzed state; deeper oracle and mock analysis; a first executable integration with a mature native mutation tool (orchestrated in disposable copies, not reimplemented); `improve` showing the protection a strengthened test adds (what survived on the baseline and is detected by the candidate, and by which test); one reproducible end-to-end flow — audit, a gap found, a test improved, the gain proven; agent-led practices from research wave 1. Covers M1 (done), parts of M2, M3b and M4.
- **0.8.1 — Advanced Mutation & Improve:** folded into 0.9.0 (owner decision, 2026-10-19), not published on its own.
- **0.9.0 — Advanced Test Intelligence & Continuous Assurance — delivered 2026-10-20** (`v0.9.0`; qualified at `0cac223` and requalified at `32ce4d8` after the pre-publication fixes, see CHANGELOG). Includes the work of 0.7.3, 0.8.0 and 0.8.1. Scope: evidence-integrity and security fixes (CP1); executed mutation testing across stacks chosen by capability (Cosmic Ray under the declared Python runner, StrykerJS for Jest/Vitest, PIT for Maven) with per-test contribution from complete killer matrices (CP2); contract-driven test improvement (M2/M3b, CP3); selection and risk (M5) and failure intelligence (M6) (CP4); contracts, E2E fidelity, accessibility and portable results (M7, CP5); integration, demos and docs (CP6); full qualification (CP7).
  - **Complete (implemented and qualified):** the link-escape and evidence-binding fixes; engine-run mutation testing chosen by capability for Python (Cosmic Ray; pytest, unittest, Django), JavaScript/TypeScript (StrykerJS; Jest) and Java (PIT; Maven); per-test contribution and survivor sites; JS/TS and JVM false-green rules; oracle basis; the fidelity ladder; failure origin, novelty, clusters and the order probe; selection with cosmetic, dependency and declared changes and a history order; CTRF/Allure import and CTRF export; Pact; axe-core.
  - **Partial:** StrykerJS was run with Jest only (Vitest is recognized, not run); PIT through Gradle (its report can be imported) and Allure export are not implemented; the Pact Broker is not queried; ignored side effects are detected only for UI actions; witnesses are prepared (original line and change), not computed; test identity across renames, reproduction seeds and the search for the polluting test are not done; the fidelity ladder is read from code.
  - **Planned for 1.0:** ecosystem coverage (M8), including executed mutation testing for C#, Rust, PHP and Go; the competitive qualification lab (M9); release qualification (M10); the semantic evaluation rounds of the Skill with agents (never run for 0.9.0); a stable CLI and report contract.
  - Backlog (important, not blocking): outside a Git checkout a copy holds every entry of the project, installed dependencies included (`node_modules`, virtual environments), which is slow and can exceed Windows path limits; an orchestrated mutation run then ends with an explained error instead of a result. Reuse the installed-dependency linking used for Git projects.
  - Backlog (CP3, partial): ignored side effects are detected only for UI actions (`ACTION_WITHOUT_CHECK`); a Python or JVM call whose effect no assertion observes needs a calibrated rule (a first lexical attempt would flag cleanup calls). Witnesses are prepared (original line and change), not computed.
  - Backlog (CP4, partial): reproduction seeds (pytest-randomly, Jest `--seed`, Hypothesis) are not captured yet; stable test identity across renames is not tracked (history follows invocation ids); the order probe does not search for the polluting test; Gradle/Maven modules are not components yet.
  - Backlog (CP5, partial): Allure is imported, not exported (CTRF is); the Pact Broker (pending/WIP status, can-i-deploy) is not queried; accessibility reads axe-core only (Lighthouse, pa11y and similar on demand); the fidelity ladder reads code and is not reconciled with what a run reached.
  - Evaluated, not integrated in 0.9.0: **mutmut** (3.8.0, run on Linux on `tests/fixtures/protection-demo`, 2026-10-19). It runs only with pytest and only on POSIX, writes a `mutants/` tree into the project, and keeps per-mutant results as exit codes in an internal `.meta` file without detecting tests (6 mutants where Cosmic Ray plans 24 on the same file). For pytest projects it adds no evidence Cosmic Ray does not give; its CI stats stay importable. Reconsider on demand.
- **0.10.0 — Reliability, Portfolio Assurance & Continuous Dogfood — published 2026-10-31** (`v0.10.0`): closes the reproducible gaps of the TCC/Android, Derivanta Engine and DrawLab M10 dogfoods and four found while doing it (security of the package-closure check and of project wrappers, an eval trust boundary outside the model, code identity of green runs, failure origin, run limits, oracle calibration, targeted mutation, `node --test`, PlatformIO modalities), and adds three vertical slices: `assertiva portfolio` (registry, audits over time, Assertiva feedback kept apart), `assertiva explain` (one test's chain of evidence) and `audit --dependencies` (declared/locked/installed, usage, readiness). Open in this line: TCC-A02, TCC-A06, TCC-A12; blocked: TCC-A18 (emulator), semantic eval runs (owner budget approval). Status per gap: [docs/assurance/POST_DOGFOOD_GAP_MATRIX.md](docs/assurance/POST_DOGFOOD_GAP_MATRIX.md).
- **Post-0.10.0 Derivanta Engine M0.1/M1 dogfood intake (documented, not implemented):** eight findings (AXF-01..08: seven tool defects, one Skill REVIEW), full source-output links, reproducible regression gates, Portfolio mismatch (six unique records; AXF-07 missing) and follow-up prioritization in [docs/assurance/DERIVANTA_ENGINE_M1_DOGFOOD_INTAKE.md](docs/assurance/DERIVANTA_ENGINE_M1_DOGFOOD_INTAKE.md) and its [machine-readable matrix](docs/assurance/DERIVANTA_ENGINE_M1_FEEDBACK.json). No patch release/version has been approved; keep 0.10.0 history intact.
- **Post-0.10.0 Derivanta Engine M2 follow-up (documented, not implemented):** second evidence-backed round in the same [PR #3](https://github.com/Soturine/Assertiva/pull/3), with 5 reproduced historical AXF defects (01/02/03/04/07), AXF-05/06 not rerun, AXF-08 semantic REVIEW not rerun, and new AXF-M2-01 (always-pass `assert ... or True` false negative). Targeted mutation improved Engine tests (assurance 191→227/261, SARIF 178/216→196/214, policy 43→48/54, lockfiles 36→56/68, traceability 79→92/114); `core/maintainability.py` 594 planned > 300 budget, so NOT_EXECUTED. [M2 intake](docs/assurance/DERIVANTA_ENGINE_M2_DOGFOOD_INTAKE.md) and [structured feedback](docs/assurance/DERIVANTA_ENGINE_M2_FEEDBACK.json) link immutable source evidence and nine ranked proposals. **No Assertiva fixes or version bump are claimed.**
- **Post-0.10.0 Derivanta Engine M3 dogfood intake (documented, not implemented):** Assertiva 0.10.0 executed by the Engine M3 round (Windows); AXF-01/02/03/07/M2-01 reproduced again, AXF-04/05/06 not re-executed, AXF-08 not re-judged; new AXF-M3-01 (false positive for CI that runs pytest through a script) and AXF-M3-02 (imprecise error-contract evidence). One real Engine test improvement came from the instrument. [M3 intake](docs/assurance/DERIVANTA_ENGINE_M3_DOGFOOD_INTAKE.md), [structured feedback](docs/assurance/DERIVANTA_ENGINE_M3_FEEDBACK.json); earlier rounds in [PR #3](https://github.com/Soturine/Assertiva/pull/3). **No Assertiva fixes or version bump are claimed.**
- **Post-0.10.1 VozNativa dogfood intake (documented, not implemented):** Assertiva 0.10.1 used on a stdlib-unittest project (Windows); one real false green found and fixed in the project; new AXF-VN-01 (`--mutate-tests FILE` becomes `unittest discover -s FILE`, no mutant runs, labelled as an unreadable report), AXF-VN-02 (filtered-loop recommendation), AXF-VN-03 (no source identity for unittest runs), AXF-VN-04 (installed-wheel tests NOT_RUN for unittest) and observation AXF-VN-05. [Intake](docs/assurance/VOZNATIVA_V05_DOGFOOD_INTAKE.md), [structured feedback](docs/assurance/VOZNATIVA_V05_FEEDBACK.json). **No Assertiva fixes or version bump are claimed.**
- **Post-1.1.0 FTD v2.6.0 dogfood intake (documented, not implemented):** Assertiva 1.1.0 qualified a stdlib-unittest skill repository (Windows, Linux receipts). Eight feedback entries consolidated into AXF-FTD-01 (unittest file selection for mutation loses the discovery path; residual of AXF-VN-01), AXF-FTD-02 (the fixed 300-mutant ceiling refuses real targets; recurrence of DG-0101-12/IDEA-02; [adaptive execution policy proposal](docs/dogfood/MUTATION_EXECUTION_POLICY_PROPOSAL.md) to remove it), AXF-FTD-03 (helper double reported as a possibly uncollected test class), AXF-FTD-04 (duplicate derived entries, dry-run plan mismatch), AXF-FTD-05 (external runs on a supported stack derived as unsupported), AXF-FTD-06 (withdrawn agent error; residual Skill version marker) and AXF-FTD-07 (receipt link reasons). [Intake](docs/dogfood/ftd-v2.6.0/README.md), [structured feedback](docs/dogfood/ftd-v2.6.0/FEEDBACK.json), [routing proposal](docs/dogfood/FEEDBACK_ROUTING_PROPOSAL.md). **No Assertiva fixes or version bump are claimed.**
- **0.10.1 — Derivanta Dogfood Reliability Fixes — published 2026-11-01** (`v0.10.1`, merged through PR #5): the three Derivanta Engine intakes above are implemented with fail-before tests and controls; status per item, plus the discoveries made doing it (DG-0101-*) and triaged ideas (ADOPT/DEFER/REJECT/RESEARCH), in [docs/assurance/REMEDIATION_0_10_1.md](docs/assurance/REMEDIATION_0_10_1.md). Deferred to a next cycle: budget-aware mutation shards (IDEA-02, DG-0101-12) and an opt-in advisory lookup for `--dependencies` (IDEA-01); unreadable entries (Windows long paths, DG-0101-06) are now reported, not audited. AXF-08's semantic evaluation is NOT_RUN (published with the owner's acceptance); no 0.11.0 or 1.0.0 work is started by this release.
- **Post-1.2.0 Derivanta Framework dogfood intake (executed; three fixes on a branch, unreleased):** Assertiva 1.2.0 from source ran the Framework's five declared unittest suites (325 tests) and two seeded Cosmic Ray samples on its review-batch gate (Windows). AXF-DF-01 (manifest kept only the first declared part), AXF-DF-02 (EXCESSIVE_MOCKING counted repeated patches and captured output: five false positives) and AXF-DF-03 (silent deduplication of a suite declared twice) are fixed with regression tests; AXF-DF-04 (hint for survivors in annotations) is proposed. [Intake](docs/assurance/DERIVANTA_FRAMEWORK_DOGFOOD_INTAKE_2026-12-20.md). **No version bump or release is claimed.**
- **1.10.0 — More languages, from the run to the mutants — released 2026-12-29** (`v1.10.0`, merged through PRs #105 to #109; [release notes](docs/releases/v1.10.0.md)): Pest, Minitest, ExUnit, Dart and Flutter, Swift packages and sbt run; PHP, Ruby and C++ tests are read; mutation testing in C#, Rust and PHP; a change selects tests in .NET, Rust and PHP, and between Ruby test files; the race detector and the fuzz targets of Go run on request.
- **1.9.4 — Go sets from libraries — released 2026-12-29** (`v1.9.4`, merged through PR #103; [release notes](docs/releases/v1.9.4.md)): a Go set of a library counts as one when the library is in the `vendor` folder of the project or is one of four well-known packages.
- **1.9.3 — Go sets from other files, and a crash fixed — released 2026-12-28** (`v1.9.3`, merged through PR #101; [release notes](docs/releases/v1.9.3.md)): a Go set counts as one when its type is written in another file of the project or comes from a function; a comparison of `gotest.tools` with nil no longer ends the audit.
- **1.9.2 — Go sets are exact checks — released 2026-12-27** (`v1.9.2`, merged through PR #99; [release notes](docs/releases/v1.9.2.md)): a Go test that checks that a name belongs to a set, or to a map of what it expects, counts as an exact check; a lookup in any other map stays weak.
- **1.9.1 — Go booleans are exact checks — released 2026-12-27** (`v1.9.1`, merged through PR #97; [release notes](docs/releases/v1.9.1.md)): a Go test that checks a boolean counts as an exact check; a second result that only says that something is there stays weak.
- **1.9.0 — Go, .NET, Rust, C++, PHP and Ruby — released 2026-12-27** (`v1.9.0`, merged through PRs #91 to #93 and #95; [release notes](docs/releases/v1.9.0.md)): Go, .NET, Rust, CTest, PHPUnit and RSpec run, and Go, C# and Rust tests read; mutation with Gremlins; a language that nothing runs is named; the copies used for negative controls and `improve` no longer run the original sources in JavaScript workspaces; JUnit counters and disabled tests read correctly. What is left and what would reopen it: [ledger](docs/assurance/V1_9_LEDGER.md#what-is-left).
- **1.8.2 — Imported Busted reports, by file — released 2026-12-27** (`v1.8.2`, merged through PRs #84 and #89; [release notes](docs/releases/v1.8.2.md)): imported Busted reports tied to the spec files; a failure kept when two tests share a name; real tools and macOS in CI.
- **1.8.1 — Tests without a result are said — released 2026-12-27** (`v1.8.1`, merged through PRs #86 and #87; [release notes](docs/releases/v1.8.1.md)): the terminal says when the tests gave no result; Busted 2.3.0 file names read.
- **1.8.0 — The tests a product is missing — released 2026-12-27** (`v1.8.0`, merged through PRs #80 to #83; [release notes](docs/releases/v1.8.0.md)): missing kinds of test shown as leads; Lua (Busted, plenary, LuaUnit) read and Busted run; a previous API document compared; reader limits of 1.7.0 closed.
- **1.7.0 — Library checks and returned objects — released 2026-12-26** (`v1.7.0`, merged through PR #78; [release notes](docs/releases/v1.7.0.md)): HTTP client and screenshot checks read; returned objects and path aliases followed; a fake's own precondition no longer a check.
- **1.6.0 — Checks wherever they are written — released 2026-12-26** (`v1.6.0`, merged through PR #76; [release notes](docs/releases/v1.6.0.md)): checks made through objects, fixtures and matchers followed; everyday Kotlin and Playwright test shapes read.
- **1.5.0 — Checks that may never run — released 2026-12-26** (`v1.5.0`, merged through PRs #71 to #74; [release notes](docs/releases/v1.5.0.md)): Python tests that can pass without checking anything are reported; checks in helper functions, collection scripts and API services read correctly; the rest of the Portuguese report translated.
- **1.4.1 — Node assertions taken from the module — released 2026-12-26** (`v1.4.1`, merged through PR #69; [release notes](docs/releases/v1.4.1.md)): `const { equal } = assert` and its other forms read as assertions.
- **1.4.0 — Node's assert under any name — released 2026-12-26** (`v1.4.0`, merged through PR #67; [release notes](docs/releases/v1.4.0.md)): Node assertions read under the names each file imports.
- **1.3.9 — Findings in plain words, Node's assert read — released 2026-12-26** (`v1.3.9`, merged through PRs #64 and #65; [release notes](docs/releases/v1.3.9.md)): Node's `assert` module read as assertions; affected evidence of a finding named and translated in the HTML report.
- **1.3.8 — Fewer false alarms, a report anyone can read — released 2026-12-25** (`v1.3.8`, merged through PRs #47 to #61; [release notes](docs/releases/v1.3.8.md)): maintenance from real use, a readable HTML report, a faster static audit, Lua/Busted results qualified as imports. Open items: [residual backlog](docs/assurance/V1_3_8_LEDGER.md#residual-backlog).
- **1.3.7 — Inso run reports and declared local gates — released 2026-12-23** (`v1.3.7`, merged through PRs #44 and #45; [release notes](docs/releases/v1.3.7.md)): Inso `--output` reports read and tied to the Insomnia file; a run error is FAIL; `.assertiva.toml` `[[checks]]` local gates (never executed themselves) and `[scan] exclude`. Closes the 1.3 consolidation.
- **1.3.6 — Insomnia collections — released 2026-12-22** (`v1.3.6`, merged through PR #42; [release notes](docs/releases/v1.3.6.md)): AS-API-01, Insomnia v5 YAML and v4 exports read like Postman collections. Insomnia/Inso not run; an Inso run report is not read.
- **1.3.5 — Callers of removed API operations — released 2026-12-22** (`v1.3.5`, merged through PR #40; [release notes](docs/releases/v1.3.5.md)): Q-API-03, an oasdiff removal crossed with the tests that still call it (`API_REMOVED_OPERATION_STILL_CALLED`); requests sent from Bruno/Postman scripts seen.
- **1.3.4 — API contract and property tools — released 2026-12-22** (`v1.3.4`, merged through PR #38; [release notes](docs/releases/v1.3.4.md)): AS-API-04 run with oasdiff 1.46.0 and Schemathesis 4.36.5 themselves; oasdiff reports read as contract changes (`API_CONTRACT_BREAKING_CHANGE`), not failing tests; Schemathesis results tied to the API document. A test still calling a removed operation is not linked to the diff yet.
- **1.3.3 — Native Bruno and Newman qualification — released 2026-12-22** (`v1.3.3`, merged through PR #36; [release notes](docs/releases/v1.3.3.md)): Q-API-02 run with Bruno CLI 4.4.0 and Newman 6.2.3 themselves; imported results tied to the project files that declare them. The contract/property tools (oasdiff, Schemathesis) are still not run.
- **1.3.2 — Native Hurl qualification — released 2026-12-22** (`v1.3.2`, merged through PR #34; [release notes](docs/releases/v1.3.2.md)): Q-API-02 run with Hurl 8.1.0 itself; imported test identities made relative to the project. Bruno CLI, Newman and the contract/property tools are still not run.
- **1.3.1 — Evidence Integrity & API Test Effectiveness — released 2026-12-21** (`v1.3.1`; [release notes](docs/releases/v1.3.1.md); `v1.3.0` tagged, not published: its tag self-qualification failed on the declared dependency closure, fixed in 1.3.1). Content merged through PR #29 and PR #30 ([1.3.0 notes](docs/releases/v1.3.0.md)): PR #28 and the proposals of PR #19, PR #20 and two branches integrated with history; #18 fixed; API collections (Hurl, Bruno, Postman), declared-vs-called API operations and a five-fault API control. Tool-based contract/property checks BLOCKED (no tool provisioned), Insomnia not read; the rest per ID in the [ledger](docs/assurance/V1_3_LEDGER.md).
- **1.2.0 — Adaptive Mutation & Evaluation Assurance — released 2026-11-30** (`v1.2.0`, merged through PR #16; [release notes](docs/releases/v1.2.0.md); integrates PR #14 and PR #15): the FTD v2.6.0 intake (AXF-FTD-01..07) and the Derivanta round 1-3 intake (AXF-DV-01..08) dispositioned; PR #14's mutation execution policy implemented for Cosmic Ray (Q1-Q14 statuses in the ledger); evaluation assurance instrument for the evals. Agent/judge runs BLOCKED (budget, isolation); StrykerJS/PIT policy wiring, incremental reuse and Q12 deferred. [Readiness](docs/assurance/V1_2_RELEASE_READINESS.md), [ledger](docs/assurance/V1_2_LEDGER.md), [remediation](docs/assurance/REMEDIATION_1_2.md).
- **1.1.0 — Context-Aware, Adaptive & Continuous Test Assurance — released 2026-11-27** (`v1.1.0`, merged through PR #13; [release notes](docs/releases/v1.1.0.md)): documentary context and traceability verified by the engine; the adaptive-tool protocol for stacks without an adapter (demonstrated on Ruby and .NET 10 with real runners and Stryker.NET; native .NET/Go/Ruby adapters DEFERRED until Portfolio feedback shows the frequency); provider-neutral review records (no provider SDK: DEFERRED); portable dogfood beside every report and Portfolio import. Not run in this candidate: blind multimodal agent evaluation and PR #12's evaluation cases (eval budget), C++, Office and OCR fixtures. Decisions: [V1_1_BASELINE_AND_INTEGRATION](docs/assurance/V1_1_BASELINE_AND_INTEGRATION.md).
- **1.0.1 — Dogfood Reliability Fixes — released 2026-11-16** (`v1.0.1`, merged through PR #10; [release notes](docs/releases/v1.0.1.md)): read-only guarantee with linked `node_modules` (runner caches kept in the copy, declared by adapters), environment-caused collection errors, pre-commit hook attribution, Windows self-tests.
- **1.0.0 — Evidence-Grounded Test Assurance — released 2026-11-13** (`v1.0.0`, merged through PR #9; [release notes](docs/releases/v1.0.0.md)): integrates PRs #6-#8 and the Prescripta fixes; AXF-VN-01..05, AXR-02/03/04/05/06/08, the opt-in `--fail-on` gate, a lint gate and CI economy; first agent-led evaluation round (8 cases). Ecosystem expansion decision: **no new executor in 1.0**. .NET (Stryker.NET with VSTest or Microsoft.Testing.Platform) and Go (go test plus a mutator such as Gremlins) were both compared on cost, maturity, CI access and identity preservation. Neither toolchain was available here to run a real adapter against fixtures, and an adapter without a real runner is not shipped, so both are DEFERRED to 1.1 with .NET first (wider runner matrix, mature mutation tool). PIT through Gradle stays DEFERRED. [Readiness](docs/assurance/V1_RELEASE_READINESS.md).
- **1.0.0 — competitive maturity (original plan, kept for history):** ecosystem coverage (M8), including executed mutation testing for C# (Stryker.NET), Rust (cargo-mutants), PHP (Infection) and Go (a mutator chosen after evaluation), PIT through Gradle and other tools on demand, each an adapter module with real positive and negative tests; the competitive qualification lab with executed comparisons (M9), release qualification (M10), a stable CLI and report contract. Multi-agent work — semantic evaluation rounds of the Skill with separate agents and judges, and multi-agent research — is planned here (owner decision, 2026-10-19): until then, Skill changes ship with deterministic tests of the engine they rely on and are recorded as not semantically evaluated.

## Gap policy (since 2026-10-19)

A new finding is classified by criticality, impact, reproducibility and relation to the version in progress; it does not reopen completed scope or open a maintenance release by itself.
- **Blocking:** a reproduced security problem, evidence-integrity defect or proven loss of protection blocks publishing the affected functionality until fixed.
- **Important, not blocking:** goes to the backlog of the milestone it belongs to and is fixed there.
- **Optional:** improvements without demonstrated benefit, refactors for their own sake and speculative gaps never block progress.
- Never turn UNKNOWN into PASS, and never ignore a critical risk, to make a release.

A version is ready when its committed functionality is implemented and integrated, its acceptance criteria pass, no known critical defect invalidates what it claims, regression and applicable security checks are qualified, reports keep the proven apart from the unknown, non-blocking limitations are documented, benchmarks and evals claim no more than their evidence, and commits are organized by stage. Absence of all gaps is not required. Targeted checks run during development and widen with impact; the full qualification (suites on Windows and Linux, benchmarks, evals with an agreed budget) runs at the release milestone, and publishing waits for the owner's authorization.

## Milestones M1–M10 (2026-10-09 plan, kept for history; mapped to versions above)
Each milestone is its own checkpoint with acceptance criteria, positive and negative tests, evals where agent judgment is involved, documentation and its own commit. 0.7.2 is the baseline. Nothing here is claimed until it is implemented and qualified; comparisons with other tools are reported as executed (same revision, environment, budget and scope) or as documentary, never mixed, and no superiority is claimed without matching evidence.
- **M1 — Competitive capability audit:** done as research wave 1 (`research/2026-10-19-competitive/`).
- **M2 — Advanced test intelligence:** deeper oracle analysis (self-referential oracles, unobserved side effects, mocks that hide defects), targeted pseudo-mutation as an explicit hypothesis distinct from executed mutation, distinct contribution beyond textual similarity.
- **M3b — Intelligent test improvement:** contract-driven creation and strengthening of tests in improve (partitions, limits, invariants, right level, project style), each change compiled, run and challenged by negative controls or mutants; no reward for test count; production code untouched without specific authorization.
- **M4 — Mutation integration:** orchestration of native mutation tools per ecosystem with cost controls (targeted, incremental); executed vs detected vs survived vs no-coverage vs equivalent/inconclusive vs blocked, with tool, version, configuration, revision and killing tests.
- **M5 — Smart selection and risk:** conservative impact selection from changes, static and observed dependencies, history, cost and uncertainty; retrospective simulation of what a selection would have missed; never a safety claim from running fewer tests; release and CI gates preserved.
- **M6 — Failure intelligence:** history by stable test identity, retries that keep the first failure, seeds/order/environment, failure clustering, new vs recurring, product vs test vs infrastructure, order-dependence analysis, targeted reproduction.
- **M7 — Contracts, API, UI, E2E, accessibility:** use Playwright, Pact and axe-core results when present; distinguish mocks, simulators, disposable real services, real browsers, emulators and devices; no full-accessibility claim from an absence of automated violations.
- **M8 — Ecosystem coverage:** executable adapters for .NET, Go, Rust, PHP and Ruby, each with real-run qualification; capability classes EXECUTABLE, REPORT_INGESTION, STATIC_ANALYSIS, AGENT_ASSESSMENT, BLOCKED, UNSUPPORTED shown in the report; no empty adapters.
- **M9 — Competitive qualification:** a permanent lab on synthetic fixtures and suitably licensed public repositories, with known cases and separate confirmation cases (against overfitting); precision/recall of findings, false greens found, mutation sensitivity, consolidation safety, selection misses, cost; agent-led evals and polyglot dogfood.
- **M10 — Release qualification:** security, documentation, compatibility, performance, CI and publication criteria.

## Proposed cross-tool journey and delivery qualification

[Qualification addendum](docs/assurance/CROSS_TOOL_JOURNEY_DELIVERY_QUALIFICATION.md) (XA-01–08, NOT_RUN) extends current semantic UI, pipeline, evidence and interoperability owners. Reconcile against existing findings and regressions before implementation; no runtime or release claim.

The same [qualification addendum](docs/assurance/CROSS_TOOL_JOURNEY_DELIVERY_QUALIFICATION.md#post-v120-dogfood-intake--native-execution-evidence-completeness-and-efficiency) now includes DG12-01–12 (native execution, CI identity, result ingestion, mutation selectors, planning cost, semantic assurance and inventory/report fidelity), plus DG12-13 (installation identity observation) and DG12-14 (resource-aware optimization intake). Synthetic reproduction specifications are NOT_RUN; reconcile with the v1.2 ledger, earlier dogfood and #20 before implementation. No release commitment or runtime fix is claimed.

## Proposed corrective qualification

See [corrective qualification plan](docs/assurance/CORRECTIVE_QUALIFICATION_PLAN.md) for synthetic regression specifications and tentative 1.2.1 / 1.3.0 sequencing. Existing release status and evidence remain unchanged.
