# Cross-tool assurance: user journeys, semantic evidence and delivery

**Status:** proposed qualification intake, NOT_RUN; v1.2.0 public baseline. All examples are synthetic and independently authored. Related public proposals: [FTD #5](https://github.com/Soturine/functional-test-designer/pull/5), [PBD #4](https://github.com/Soturine/product-backlog-designer/pull/4), [FTE #4](https://github.com/Soturine/functional-test-executor/pull/4). Analogy is not proof that Assertiva has the same defects.

Do not duplicate the current semantic UI, verification-surface, pipeline, assertion, fixture and execution-fidelity contracts. Start from [semantic UI](../SEMANTIC_UI_AND_BROWSER_ASSURANCE.md), [pipeline assurance](../PIPELINE_AND_DELIVERY_ASSURANCE.md), [oracles](../ASSERTIONS_ORACLES_AND_OBSERVATION_SURFACES.md), [fixtures](../TEST_DATA_FIXTURES_FACTORIES.md), [interoperability](../FTD_FTE_INTEROPERABILITY.md), [evidence](../EVIDENCE_CONTRACT.md) and the actual runtime/tests. Maintain agent semantic ownership, normalized framework-neutral capabilities, local/disposable execution and no mandatory dependency on another skill. Existing implementations are positive controls, not work to rebuild.

| ID | Proposed priority | Qualification target |
| --- | --- | --- |
| XA-01 | P1 | Reachability, journey and variant fidelity |
| XA-02 | P1 | Causal action/oracle, negative controls and persistent effects |
| XA-03 | P1 | Fixture isolation, real concurrency and response ordering |
| XA-04 | P1 | Exact native verification surface and CI/merge/deploy parity |
| XA-05 | P0 | Immutable baseline and evidence/trace invalidation |
| XA-06 | P1 | Failure classification, risk and actionable report context |
| XA-07 | P1 | Effective definitions and cross-tool handoff |
| XA-08 | P2 | Evidence reuse, checkpoints, bounded diagnostic cost |

## XA-01 — Challenge shortcuts with real user journeys

Synthetic library app explicitly supports two authorized client layouts, Classic and Compact. Both pages and endpoints work; the Compact menu lacks the required Reservations entry. Native tests accessing the target URL may all pass but cannot prove the named user journey. Audit whether the actual test actions and assertions cover the claimed entry, role, destination and outcome. Distinguish entry visibility, reachability, backend authorization and feature behavior. Do not flag legitimate API/direct-route tests as weak merely because they do not click a menu; evaluate the stated claim. A missing required UI element is not a locator-healing request. Do not infer additional interfaces from unrelated code.

Use the native runner trace, accessible role/name, action and navigation evidence when available. Negative controls: broken setup causes denial before the intended guard, one shell passes while the other fails, a bypassed menu, wrong identity or target build. Positive controls: valid short direct-route tests, an actual menu-to-page journey, and a product with only one supported layout. Semantic review identifies the gap; deterministic checks establish trace identity and observed mechanics. Do not add string-based detection or a mandatory browser dependency.

Where appropriate, exercise a targeted synthetic behavioral mutant that removes the required entry while retaining the endpoint. A mutant is killed only by a test observing the intended contract; distinguish timeout, infrastructure/collection failure and invalid mutant. Do not inflate mutation score with unrelated failures. Qualify actual tests and their ability to catch the defect, not just a test definition.

## XA-02 — Causal and observable evidence

Regression pairs: test asserts two values changed while action edits one; unchanged original/new fixture values; a success message without persistence; a transient message expected after reload; a file existence check without reading rows; equal record counts with swapped values; failed mutation that never reaches the target due to authentication; rollback claim after unverified fault injection. Correct controls explicitly perform the change, verify relevant data and state, include meaningful positive and negative controls, read the export and compare identities/values/relations. Trace relevant oracle authority. Distinguish runner PASS, structural coverage and actual behavioral confidence; do not weaken a test to make it pass. Preserve concise sufficient procedures. Evidence provenance labels do not mechanically decide finding severity.

## XA-03 — State and timing fidelity

Assess whether independent sessions, controlled barriers or retained/released requests actually establish concurrency or out-of-order delivery; two tabs, fixed sleeps or generic network throttling alone are insufficient. Include clear-while-request-pending, old response overwriting new state, two simultaneous mutations and lost response after commit. Verify exact effects, retry/idempotency and rollback. Do not infer production equivalence from a local simulation.

Differentiate read-only, own-data cleanup, shared seed reset, disposable database and external state. A nonempty cleanup instruction is not evidence of self-cleaning. Require verified fixture availability/ownership and positive control; use isolated disposable execution under authorization. A shared seed reset is a harness action, not per-case restoration. Consider order dependence and parallel invocation collision. No destructive probe on shared/production state by default.

## XA-04 — Verification surface and exact delivery path

Use existing verification-surface and delivery owners. Discover actual repo-native pre-commit hooks, lint, formatter, typing, templates, localization, schema/migrations, build, package, startup, unit/integration/E2E and security gates where applicable; exact tool versions, flags, matrices, required/advisory status, and conditions. Compare expected gates with actual local, merge-candidate, remote CI, build and deployed artifact evidence. A passing focused suite with missing lint is not full qualification. A source tree that passes does not establish deployed artifact parity.

Synthetic CI fixture: selected tests green but required formatter fails; new target-branch commit changes the combined tree; a build omits a required menu; a database upgrade conflicts with already-applied history; a legacy fixture fails in both baseline and candidate. Distinguish missing gate, actual new regression, preexisting failure, unknown environment, unrelated job, and policy-authorized exception. Reproduce same environment/configuration for baseline/candidate comparison, report failure IDs and limits; never silently exempt a blocking gate. Inspect migration graph and actual ledger/schema only in authorized context; verify identity, values and relationships in restore/upgrade, not counts alone. Never suggest destructive migration repair from filename alone.

## XA-05 — Baseline and evidence containment

Reconcile existing read-only audit/tree fingerprint and candidate approval protections. Qualify all writer paths, copied metadata, stale root pointers, symlinks/junctions/hard links, absolute paths, nested roots and rejection atomicity. Synthetic copied workspace cannot write to original, even after failure/resume; compare full inventory and digests. Retain original evidence and prior attempts. Require candidate/target identity, code/config/environment/fixture/authority digests and explicit scope before reuse. Changed oracle or supported variant can invalidate evidence even if test name stays stable. No automatic rewrite of finalized artifacts.

## XA-06 — Explain risk and blockers in the report

Distinguish product defect, test weakness, harness error, environment/infrastructure, unknown requirement, missing fixture, review pending and external dependency. Explain consequence, precise source/evidence, uncertainty and next action in the chosen language. A high-priority test can be blocked; priority/risk, readiness, execution verdict and automation suitability are distinct. Preserve justified priority and no aggregate score. Resolve an ambiguity from supplied authority when possible rather than ask unnecessary human questions; never declare a policy answered from code alone. Include direct read-only evidence of the specific issue without requiring a local secondary report or generic machine code. Sanitize internal paths, logs and credentials. Human-readable and structured results must reconcile.

## XA-07 — Interoperability and current effective definitions

Optional FTD/FTE/PBD imports carry exact stable keys, approved actions/expected observations, claim/criterion mappings, source/overlay digest, variant, revision, evidence and status. Verify full effective selection after two maintenance overlays, not canonical plus latest delta. Missing metadata/lineage remains unknown. Distinguish mapped/designed/executed/passed and current versus historical evidence; verify case/step anchors and no broad name-based trace credit. Accept flat or grouped selections without confusing membership with execution identity. Review existing readers; preserve old compatibility and no required integration. Assertiva audits fidelity; it does not own functional test publication, product decisions or backlog mutation. If an export round-trip is audited, compare full selected managed fields/read-back, not only counts. No live tracker mutation during qualification.

## XA-08 — Bounded execution and checkpoints

Use existing adaptive selection and escalation: exact reproducer, affected regression, relevant broader evidence, applicable full release gates. Reuse evidence only when its identity and policy permit, never treat a selected/in-progress suite as full PASS. Preserve completed/remaining checks, native commands/exit codes, baseline/candidate signatures, first failures and structured raw evidence; resume without regenerating approved artifacts. Aggregate independent actionable errors. Record timing/cost only when observed, avoid redundant context dumps and repeated full-suite work. No bypass of native mandatory checks or hidden retries. Test interruption, stale evidence and changed configuration.

## Qualification protocol

- Inspect actual public runtime/ledger before implementing; map each XA to existing findings, owners and tests. Report already-supported behavior as a positive control, not a new defect or new gate.
- Add standalone synthetic repros and held-out valid/invalid controls using real native runners where appropriate; qualify both deterministic adapters and source-grounded agent semantic review. Retain prior false-green controls and evidence. Use optional dependencies only when scoped and supported.
- Compare baseline/candidate under matched conditions; record commands, commits, actual executed checks, skipped/blocked/unknown cases, mutation validity and residual limitations. Test native platform support and installed artifact per repository policy. No claim of universal runtime coverage or release readiness.
- Update owner docs, status, roadmap and eval admission only after qualification. This PR introduces no executable eval or runtime changes, no live network/tracker operations, no new release.


## Post-v1.2.0 dogfood intake — native execution, evidence completeness and efficiency

**Status:** proposed remediation and synthetic reproduction specifications, NOT_RUN in this PR. Do not interpret the public examples as executed tests or release qualification. The following intake is a generalized engineering backlog; all examples, identifiers, values and scenarios are synthetic. Priorities are proposed according to evidence-integrity risk, not a release commitment. Preserve the existing dogfood format, gap policy, agent-first architecture and the [v1.2 ledger](V1_2_LEDGER.md) (see also [roadmap](../../ROADMAP.md)). Reconcile prior AXF-VN/FTD/DV findings, XA-01–08, mutation policy and [API adapter proposal #20](https://github.com/Soturine/Assertiva/pull/20) before implementation. One root cause should have one owner and one regression family, not duplicate gates.

| Intake | Proposed priority | Category | Existing owner |
| --- | --- | --- | --- |
| DG12-01 | P1 | False CI/local mismatch | XA-04 |
| DG12-02 | P2 | Wrong runner-specific diagnostic | XA-04 |
| DG12-03 | P1 | Suite selection / invocation fidelity | XA-04/08 |
| DG12-04 | P2 | Provisioning contract / environment mapping | XA-03/04 |
| DG12-05 | P1 | Silent result loss | XA-06/07 |
| DG12-06 | P1 | Django mutation selection | XA-02/08 |
| DG12-07 | P2 | Avoidable execution in plan-only | XA-08 |
| DG12-08 | P3 | Conservative template impact selection | XA-01/08 |
| DG12-09 | P1 | Source-backed semantic assurance and honest limits | XA-01/02/06 |
| DG12-10 | P1 | Discover and identify omitted tests | XA-04/06 |
| DG12-11 | P2 | Truncation and report completeness | XA-06 |
| DG12-12 | P3 | Early environment incompatibility | XA-04/08 |
| DG12-13 | P2 | Installed distribution / runtime identity | XA-05/06 |
| DG12-14 | P2 | Resource-aware qualification and delivery efficiency | XA-04/08 |

DG12-01–12 are remediation candidates for the twelve core intake items. DG12-13 is an additional installation-metadata observation to reproduce; DG12-14 consolidates optimization opportunities and is not a claimed engine defect. The latter two do not inflate the count of core defects. The semantic limitation and conservative fallback are not automatically bugs. Reproduce each against the public baseline before assigning a confirmed runtime-defect status.

### DG12-01 / DG12-02 — Native verification identity and false-positive diagnostics

A pre-commit hook and a CI command can invoke the same tool using different spelling or wrappers. Normalize actual executable/module identity (including python -m, supported launchers, safely parsed shell blocks, and known aliases) through the existing capability/verification registry. Investigate djLint, basedpyright, Hadolint and ShellCheck in both pre-commit and GitLab CI. Avoid an independent lookup table for each reader. Matching names is not proof of equivalent version, options, scope, rules or actual execution. Unknown wrappers remain unknown unless inspected; do not execute arbitrary shell to discover intent.

Synthetic regressions: direct tool invocation, module invocation, multiline shell, wrapper with inspectable target, same tool with narrower scope, conditional/skipped job, actual absent hook. LOCAL_CHECK_NOT_OBSERVED_IN_CI must not accuse a present tool of absence merely because the command was unclassified; genuine missing checks and scope/version differences remain visible. Distinguish declared, observed and executed.

For CI_PYTEST_NOT_OBSERVED, use the actual detected runner(s) and native adapter. A Django/unittest project with coverage-wrapped manage.py test does not need pytest just to satisfy an audit. Qualify stdlib unittest, Django runner, pytest and a mixed project with a genuinely omitted suite. Keep compatible diagnostic identifiers or document migration; never silence legitimate missing-test warnings globally.

### DG12-03 — Discover all native invocations; do not mistake a focused job for the whole suite

A fictional museum application declares a full SQLite suite in a multiline CI script using coverage run manage.py test, plus a separate PostgreSQL contract module using explicit settings and test labels. A parser that recognizes only the latter must not silently substitute it for the full suite. Inventory commands with original job, scope, runner, settings, working directory, environment requirements and provenance. Safely normalize coverage wrappers and supported shell syntax without losing arguments, settings, exit status or coverage behavior. Keep multiple complementary invocations rather than a single arbitrary global argv.

For full-project execution, identify the broad suite and separately qualify additional suites/configurations that it does not exercise. For targeted execution, preserve user selection. If genuinely ambiguous, report it and expose a compatible explicit selector; do not invent a CLI before reviewing current contracts. Execution, selection, baseline and mutation must use consistent resolved invocations. Unknown or unsupported invocations remain explicit. Never patch away a legitimate CI job to make native discovery pass.

Acceptance: synthetic GitLab CI with full coverage-wrapped Django suite, labeled database-specific suite, standalone unittest discovery, and an optional job with distinct configuration. Verify exact resolved commands, required environment and test populations; real local runs of full and focused variants; no false full-suite claim, no loss of configuration-specific coverage, and clear ambiguity diagnostics. Negative controls include unsupported shell composition, failure inside a wrapper, and zero collected tests. Coordinate shared adapter normalization with #20.

### DG12-04 — Provisioning and project-specific environment contracts

Provisioned disposable services can be healthy while the project's settings expect different variable names. Inspect declared settings/environment contracts where safely possible; offer explicit, validated mapping from provisioned host/port/database/user/password to project-defined variables. Reuse existing provisioning and consent interfaces. Validate required names before long runs, report missing names without printing secret values, distinguish configuration failure from product failure, and clean up provisioned resources.

Synthetic regression: a database test config requires LAB_DB_HOST/LAB_DB_PORT while provisioner provides its own defaults; first prove a clear preflight BLOCKED outcome with missing names, then a successful authorized mapping and real isolated test. Include wrong credentials, missing service, absent consent, no external network and unrelated environment variables. Never inherit production credentials or silently fall back to a shared database.

### DG12-05 — Result ingestion must not silently discard reports

A directory containing several JUnit XML reports must be recognized as JUnit or produce an actionable explicit unsupported/ambiguous result, not an empty Allure success. Detect content and structure rather than directory shape alone. Reuse the current ingestion contract; support per-file parse diagnostics and reconcile the number of discovered, parsed, rejected and deduplicated reports/results. Preserve attempt, configuration and source identity; same test name in distinct configurations is not automatically a duplicate. Keep imported evidence provenance distinct from native execution.

Acceptance: directory with two valid JUnit XML files (one failing test), nested suites, actual Allure results, mixed or malformed report files, duplicate copies, legitimate zero-result report, Unicode and unreadable paths. Failure must remain visible after aggregation and JSON/HTML rendering. No silent empty PASS; report ambiguous/partial ingestion explicitly. Preserve single-file behavior and existing safety limits for untrusted report files.

### DG12-06 — Native Django mutation selectors and early validation

Review the Cosmic Ray adapter's Django test-plan and command-building branches against existing unittest path-to-module behavior. A file selector accepted by the selection layer cannot be appended raw to manage.py test when the native runner expects dotted test labels. Conversely, accepting only files at the selection boundary must not render a supported native label impossible to express. Reuse a canonical selector resolver: constrain filesystem selectors to the disposable project, resolve unambiguous importable test labels, preserve package/discovery semantics, and reject incompatible or escaping input early. Support directory and file forms; evaluate explicit dotted labels within the same safety contract rather than accepting arbitrary module names. Keep the baseline command and mutant commands aligned.

Synthetic real-run fixture: a Django app with tests in two modules, plus a standalone unittest suite. A selected file resolves to the correct dotted Django label; a directory resolves to the intended tests; a supported explicit label selects the same population. Run a killable and a surviving mutant with real native tooling; record selected tests, baseline, outcomes and native commands. Invalid/outside-project/ambiguous selectors must fail before a full baseline execution or mutation provisioning. Preserve previous AXF-VN/FTD regression coverage, mutation budget/consent and correct failure attribution; collection errors, infrastructure failures and unrelated failures are not kills.

### DG12-07 — Plan-only should be cheap; evidence reuse must be exact

Investigate whether mutation planning unnecessarily reruns a full suite before displaying a plan or rejecting inputs. Separate validation, discovery/planning, baseline qualification and mutation execution. A plan-only request should not execute a full test suite unless an indispensable observation is explicitly required, disclosed and authorized. Prefer existing compatible receipts instead of repeating work; a real mutation run still requires a valid passing baseline and exact selected population.

Acceptance: instrument runner invocation counts; plan-only on a fresh synthetic repository produces a plan or a clear need for evidence without hidden suite execution; repeated identical plan does not rerun tests. Valid baseline reuse must bind tree/working state, command, selection, runtime/dependencies, settings, environment, fixture identity and evidence provenance; changed source, selection, config, failed/incomplete/expired receipt invalidates reuse. Missing evidence remains unknown. Validate unsupported arguments first; preserve budget-aware mutation, refusal on failed baseline and applicable mandatory full release gates. Measure wall time and avoided executions, not estimated token claims.

### DG12-08 — Template-aware adaptive selection without unsafe narrowing

Full-suite fallback after template changes is a conservative valid outcome, not a false result. Investigate source and observed dependencies among templates, inheritance/includes, rendering views/controllers, route entry points, components and tests. Use existing selection protocol; no brittle filename-only rules. Dynamic template resolution, common layout, global helpers, unknown references or incomplete dependency graph can require FULL_SUITE. Support Django/Jinja and analogous server-rendered ecosystems only with actual adapter qualification.

Synthetic regression: leaf template and its test, another independent view, a shared layout affecting both, dynamic include and authorization-sensitive menu. Compare selected run against full suite and targeted behavioral mutations, report missed failures and scope uncertainty. Optimize only when evidence supports safe narrowing; do not replace the user's requested full-project audit with diff-based selection.

### DG12-09 — The suite can enforce the wrong behavior

Extend XA-01/02: a green suite may not merely omit a requirement; an exact list/assertion copied from defective implementation can actively reject the correct behavior. Use the already fictional library reservation example: requirement explicitly requires the Reservations entry; variant A omits it; an old exact-list test expects the omission and passes A but fails corrected variant B. A direct-route test passes both. A requirement-backed new test passes B, rejects A, and checks the intended role and destination. Keep an explicitly approved exact-list contract as a valid control. Do not infer exact menu policy from implementation alone.

Evaluate the cross matrix (old/new tests × defective/correct implementation), native browser journey when justified, negative controls with baseline validity, and source authority including approved supersession. Distinguish an oracle that protects a defect, absent coverage, valid narrow test and specification ambiguity. Coverage of Python statements or branches does not establish rendered UI, JavaScript, navigation or product acceptance. A legitimate 403/404/400 assertion can be the whole contract for a denial case; test redirect destination or response/body/state only where required, rather than flag all status-only tests. Preserve conditional-assertion false-green detection and valid duplicate-test controls.

The deterministic engine supplies candidate findings, inventory and evidence; the agent must read authority and behavior and explicitly report unreviewed scope. Use existing semantic assessment and negative-control contracts; investigate safely combining authorized disposable service provisioning with negative controls where supported, rather than bypassing isolation. A manual mutant or external browser run is not ENGINE_EXECUTED. Held-out synthetic cases should measure false positive/negative rates and whether an agent finds the problem without a solution hint. Do not implement a hardcoded menu detector or claim static analysis can infer every business requirement.

### DG12-10 — Full repository discovery and explicit omitted-test identity

Inventory static definitions, native collection, executed attempts, CI declarations and actual CI receipts as separate sets, not one count. Reconcile qualified IDs, parameterizations, framework labels and paths across multiple suites, settings, platform and database configurations. A focused CI job is not the whole repository; a test skipped on SQLite may require PostgreSQL; a separate standalone test directory may not be collected by manage.py test. List actual unmatched definitions/paths and reasons (not collected, skipped, excluded, other runner, unsupported, uncertain mapping). Do not call a helper class an omitted test merely because static inventory saw it.

Synthetic repository: an application suite, a standalone infrastructure unittest suite, a database-specific test skipped on SQLite and a valid helper; CI initially runs only the main suite. Verify actionable omitted identities and required configuration; adding the complementary jobs resolves the supported findings. Distinguish declared job coverage from observed remote execution, and duplicate attempts from unique tests. If evidence cannot map exact IDs, report uncertainty rather than manufacture a list. Elevate risk for verified unexecuted required tests; never imply full semantic review from full execution. Provide per-module discovered/analyzed/executed/pass/fail/skip/blocked counts with denominators, and actual semantic-review scope.

### DG12-11 — Complete actionable evidence, bounded display

If an oracle finding counts more subjects than it displays, identify the truncation and provide an accessible complete structured list or documented pagination/export. JSON and HTML must agree on totals, shown, remaining, filters and provenance. A short summary is useful; silent loss is not. Synthetic fixture with a list exceeding the display cap, exactly at cap and zero; verify all subjects are recoverable, stable order, no duplicates, explicit truncation and manageable report size. Do not inflate results by repeating the same evidence. Keep backward-compatible schemas or version/migrate with tests.

### DG12-12 — Platform preflight before expensive provisioning

Detect clearly incompatible runtime/platform requirements early where deterministically knowable (for example a required POSIX-only import on a native Windows execution path). Do not flag guarded optional imports as proof of incompatibility. Use existing preflight and environment contract; suggest supported WSL/container or native alternative, never bypass consent or launch an external service automatically. Synthetic fixtures: unconditional required POSIX import on Windows, guarded optional import, working Linux execution, Windows-compatible project and unknown dependency. Verify early actionable BLOCKED for the incompatible path, no unnecessary service provisioning and no invented failure for valid controls.

### DG12-13 — Runtime versus package metadata (additional observation)

A source/editable install can have an engine identity matching the current source revision while installed distribution metadata still advertises an earlier version. Reproduce in an isolated synthetic package/install; distinguish source identity, runtime version, distribution metadata and installed artifact identity. Make discrepancy visible, never silently label stale package metadata as current release evidence or perform a global reinstall. Test clean wheel, editable current install, stale editable metadata and conflicting import paths. Preserve identity checks that already work. This is an installation/diagnostic candidate, not yet a confirmed engine defect.

### DG12-14 — Resource-aware test and CI efficiency (optimization intake)

Extend XA-04/08 without prescribing more runners, parallelism or infrastructure. In a synthetic constrained shared host, measure queue/lock wait, job duration, critical path, CPU, peak RAM, disk/network, cache cold/warm behavior and application responsiveness where observable. Serial execution may protect services; no unconditional recommendation to remove locks. Evaluate bounded concurrency only against actual capacity and operational policy.

Investigate repeated fixture/setup cost, expensive password hashing used solely in disposable test settings (never weaken production or security-policy tests; fail closed if fast test configuration reaches deploy), redundant dependency installation, build-layer invalidation from early revision metadata, cache export/import, scanner database freshness, artifact transfers, repeated compilation, tag/digest lineage and retag qualification. Preserve any mandatory source-protection/compilation contract and security gates; no scanner threshold changes, secret-bearing artifacts or unsafe cache reuse. Consider build-once/promotion only where identical immutable artifact and input/configuration identity, fresh security evidence, environment approvals and deployment/smoke checks permit. A tag alone is not evidence. No live deployment or host change for a benchmark.

For product-level findings, distinguish unsafe fixed database identities, fixture sequence assumptions, cache/header behavior, authorization, vulnerable dependencies and stale deployment metadata from Assertiva defects. Use synthetic controls: same logical identity under different primary keys, engine-specific concurrency, valid/invalid authorization, wrong artifact digest, missing or stale scanner evidence. Observe actual native behavior and external control boundaries; do not infer a confirmed exposure from a missing local guard or turn Assertiva into a mandatory security scanner. Import/run appropriate native tools with authorization and label provenance. No arbitrary product changes in audit.

Acceptance: matched baseline/candidate experiments with complete applicable gates and equivalent behavior, exact command/config/artifact identity, measured benefit and overhead, and explicit unavailable runner metrics. Count actual reused/skipped/blocked executions separately. No overall pipeline acceleration claim from a small subset benchmark. Record optional proposals separately from reproduced tool defects.

### Intake execution and exit

1. First reproduce DG12-01–06 and DG12-10 on standalone public synthetic fixtures, including existing positive controls. Prioritize any confirmed silent evidence loss, wrong invocation or selector defect.
2. Reuse the existing verification registry, adapter contracts, evidence formats and qualification ledger. Combine DG12-07/08/12/14 as measured efficiency work; DG12-09 requires semantic eval plus behavioral controls; DG12-11/13 extend report/identity owners. Map overlap with #20 before changing shared code.
3. Preserve prior valid capabilities: native runner execution and tree identity, imported-result provenance, conditional false-green detection, duplicate candidates, artifact-lineage finding, conservative selection, failed-baseline mutation refusal and skill identity. These are regression targets, not new features to duplicate.
4. Use real native Django/unittest/coverage/JUnit and mutation tooling where available. Use Windows/Linux cases, installed artifact checks and historical regression gates. Keep semantic evaluator independence and limits explicit; not-run cases remain NOT_RUN. No need to impose one development methodology; characterization, TDD, property/metamorphic tests or focused real-run experiments as appropriate.
5. Consolidate duplicates, remove unnecessary processing only after measurement, and stop at the committed scope's qualification criteria. Maintain privacy: no private project code, reports, metrics, identifiers, logs, screenshots or links in public fixtures, documentation, commits or PR descriptions. No runtime fix, benchmark result, new release or CI result is claimed by this documentary intake.


## Final intake follow-up — mutation attribution and multi-runner reconciliation

These are synthetic qualification proposals, not executed public reproductions. Keep the core intake IDs stable: the additional mutation-attribution item is DG12-15, while the multi-runner finding belongs to DG12-03/10 rather than a duplicate implementation.

### DG12-15 — Test-to-mutant attribution and bounded mutation execution (P2)

Where the native mutation tool exposes killing-test identities, retain exact native test IDs and their configuration, mutant identity, execution attempt and provenance. Where a tool reports only a suite-level exit status, mark individual attribution unavailable; never infer which test killed a mutant from a filename, first failure or selected population. Evaluate optional targeted replay in a disposable environment only with explicit cost/budget accounting and a passing matching baseline. Do not require expensive per-test replay by default. A replay can establish an independently observed kill, not the identity of a historical first killer.

Distinguish valid kills, survivors, equivalent candidates, proven equivalent mutants, timeouts, invalid mutations, configuration/collection failures, not-run work and unmutated controls. An agent's equivalence judgment is separate from native tool status and needs a rationale; do not silently exclude uncertain survivors or inflate scores. Report planned, attempted, evaluated and total mutation population, selection strategy, sample scope, raw denominator and any explicitly justified adjusted denominator. A bounded sample is not a repository-wide mutation score.

Extend DG12-07: report baseline qualification, setup/provisioning, mutation execution, replay, cleanup and total elapsed time separately. Document whether a budget applies to mutation execution or the whole operation; verify observed overruns, in-flight work and graceful termination before claiming a defect. Respect budget semantics, preserve partial results, distinguish excluded overhead, and avoid hidden full-suite reruns.

Synthetic controls: a mutant caught by two tests, a survivor, a demonstrably equivalent mutation over disjoint sets, a conditional-equivalence candidate, invalid import mutation, timeout, and a runner exposing only suite-level outcome. Compare native attribution, replay-derived attribution and unavailable attribution. Include duplicate test names in different configurations and partial/budget-limited execution. Verify correct kill provenance, stable counters and bounded report size; preserve existing complete survivor listings and honest agent/native separation. Qualify with real native tooling where available and reconcile shared mutation adapters with #20.

### DG12-03 / DG12-10 — Additional multi-runner false-positive regression (P1)

In the fictional museum application already used above, keep the full coverage-wrapped Django suite unchanged within a multiline CI step. Add an independent stdlib unittest discovery command for infrastructure tests. The added valid invocation must not cause previously covered application tests to be reclassified as unobserved merely because a different runner was recognized. Conversely, removing or narrowing the actual Django command must still surface omitted application tests. Compare before/after verification identities by job, invocation, scope and configuration, not only total counts or deduplicated command strings. Unknown syntax should remain explicit; a declaration is not a remote execution receipt.

Exercise direct commands, multiline blocks, wrappers, simultaneous complementary runners, selected database-specific tests, and genuine omitted suites. Assert that the full-suite execution route, verification surface and test-inventory reconciliation agree. This is an additional regression under the existing invocation/discovery owner, not a separate parser or suppression rule.

### Behavioral qualification refinements — existing owners only

Extend DG12-09, DG12-10 and XA-01/02/03 with synthetic examples covering independent access policies for adjacent workflows, menu visibility versus direct authorization, server-rendered content versus JavaScript interaction, duplicate prevention at lookup versus persistence, and concurrency of registration versus submission. A test for one transition or database configuration does not automatically protect another. Use positive and negative controls, real browser execution where justified, and controlled independent database connections for concurrency. A surviving mutant establishes a protection gap only after validating that the mutated path was reached, the requirement is applicable, and another guard does not make the mutation equivalent. A green unmutated control is not a surviving fault.

Extend existing state/integration qualification with fictional technical identities under reordered primary keys, assertions on actual authorship, failure after an external service accepts a request, and fixture initialization against preexisting identities. Distinguish test setup symptoms from product dependencies. Preserve evidence of the legacy contract even when test fixtures are corrected. Never infer real external duplicates from mocked acceptance, or a real deployment incident from an isolated destructive-fixture experiment. Check external idempotency contracts and operational boundaries separately. These examples extend existing risk families, not new mandatory scanners.

All follow-up specifications are NOT_RUN. Preserve agent-led assessment provenance, qualify the actual released runtime before remediation, and consolidate overlapping items before implementation. No private evidence, project identifiers, internal measurements, runtime fixes or release claims are included.

## Audit the tests AND the chosen engineering method (2026-12-15)

Review of README v1.2.0 and XA/DG12 addendum: existing evidence-led selection, actual native runner, mutation classification and adaptive semantics are appropriate. The gap to investigate is **capability versus mechanism**: a test may kill a mutant and still freeze an unnecessary implementation, or report green without proving its stated obligation. Extend XA-02/03 and DG12-09/15, reconcile #20 and the v1.2 qualification, do not introduce a competing scorer.

For each significant test/eval/heuristic audit ask: what authority and risk justify the test; does it reach the intended behavior; can a valid alternative implementation pass; can a meaningful fault fail; is the mechanism itself a public contract; does a native tool already answer the question; does the test suite cover benign/no-change and genuine defects; is reviewer independence real? Classify capability, contract, implementation-coupled (possibly justified), invalid oracle, equivalent mutation, insufficient evidence or unknown using grounded agent judgment, not a closed keyword classifier. A surviving mutation is evidence only after reachability and equivalence analysis. Distinguish selection quality from full-suite coverage and uncertainty from failure.

Adaptive selection: assess project maturity, language, current test runner, runtime availability, semantic versus mechanical responsibility and risk. Research current applicable methods/tools on material decisions via authorized agent (risk-based, characterization, BDD/ATDD, contracts, property/model/metamorphic, mutation, fuzz, real UI/HIL, independent human/agent eval, newer methods); no mandatory TDD, no universal mutation threshold or stack-to-tool whitelist. Keep, simplify, replace, delegate, or remove an ineffective mechanism only with preserved authority and equivalent/stronger coverage; no gate relaxation or hidden baseline edits. For deterministic engine defects selective TDD is appropriate. For semantic diagnosis use varied real artifacts and reviewer rubrics, with holdout and false-accept/false-refuse measures. Do not automatically run or install tools in the target; static remains safe, execution authorized disposable.

Controls (NOT_RUN): two independent valid implementations with identical behavior; irrelevant method rename; a genuine broken boundary; suite that tests only a mock; test asserting private method invocation but not the outcome; equivalent mutant; a valid zero-finding project; missing native runner; agent-generated green report without executed assertions; outdated methodology guidance. Compare released vs candidate and agent-only baseline, with native runner/fixture identities and costs. Judge coverage and recommendation utility, not test count. References: [ISO/IEEE testing techniques](https://standards.ieee.org/ieee/29119-4/7500/), [Anthropic evals](https://www.anthropic.com/research/demystifying-evals-for-ai-agents), [OpenAI skill evals](https://developers.openai.com/blog/eval-skills). This is a proposed qualification extension, not a reproduced defect or runtime change.

## Focused qualification packages — capability and method audit (2026-12-15)

Review disposition: retain XA and DG12; avoid another scorer or global test taxonomy. Reconcile API #20 and existing native adapter/eval contracts; investigate each finding at the actual owner before fixing. Deliver small compatible slices rather than treating all observations as proven defects:
1. Characterize native discovery/run/selection and report identity (DG12-01/03/10/13); compare full and selected suites with an independently known omitted-test control.
2. Qualify oracle and mutation attribution (XA-02/03, DG12-09/15); distinguish reached non-equivalent mutants, equivalent mutants, infrastructure errors and incidental implementation constraints.
3. Reconcile evidence and delivery gates (XA and DG12-11/12/14) with actual target revision, missing environment and resource limits; then qualify end-to-end. Preserve prior baselines and API work owner; no mandatory dependency.

Worked fixture: service contract returns a user's own active records only. Implementations A (filter in repository) and B (equivalent authorized query) both satisfy the public contract. Control C omits tenant filter; control D tests only a mocked result; control E insists a private helper was invoked but checks no actual record. Independent reference data contains two tenants, one active and one inactive record each. A/B must not be rejected merely for different call path; C must fail via actual boundary; D/E cannot support full claim. Check reachability and equivalence before counting mutants. Run native tests in disposable environment only after authorization; no target credentials or external writes.

Evaluate agent-only, released Assertiva and candidate with same source, runner, budgets and fixture. Independent grader sees authority and raw native artifacts; blind variant identity where feasible. Record TP/FP/FN/TN with definitions and denominators, unassessable cases separately, selection versus complete-suite coverage, test/mutant attribution, actual run IDs, costs, runtime and adjudication. Use controls for empty findings on valid code, stale test result, missing runner and falsely green exit. Do not optimize solely for mutation score or require exact recommendation text. Before changing a gate, compare retaining, generalizing, replacing or delegating to native tool and prove equivalent/stronger coverage. Investigate new approaches when material, not mandatory web calls on every audit. Qualification NOT_RUN. [Anthropic grader safeguards](https://www.anthropic.com/research/building-strong-safety-evaluations) and [OpenAI eval workflows](https://developers.openai.com/api/docs/guides/agent-evals) support independent task and trace evidence; no external runtime required.

## Source-level retrospective: selection, oracle heuristics and mutation denominators

2026-12-15, STATIC_PARTIAL / experiments NOT_RUN. Inspected `main@d5acaed41bf304502b3aee88a31c2579ae948dc1`, 773 tree blobs inventoried. Do not treat this as a comprehensive code review or proof of new defects.

| Inspected source | Observed implementation | Recommendation |
| --- | --- | --- |
| [assertiva/selection.py](https://github.com/Soturine/Assertiva/blob/d5acaed41bf304502b3aee88a31c2579ae948dc1/assertiva/selection.py) | E0–E3 proven paths, E4 heuristic as not proof, widening for unknown dependencies, confidence BOUNDED_BY_UNKNOWNS vs PROVEN_PATHS; prioritization orders, never removes a test. | Keep evidence distinctions and safe widening. Existing selection is not an indiscriminate keyword-only gate. Qualify what “proven paths” actually supports and avoid conflating reachability with correct oracle. |
| [assertiva/mutation_accounting.py:85–142](https://github.com/Soturine/Assertiva/blob/d5acaed41bf304502b3aee88a31c2579ae948dc1/assertiva/mutation_accounting.py#L85-L142) | Conservation of universe/excluded/unsampled/executed/reused/not_run, separates partial bounds, counts killed+timeout per declared convention, excludes error/equivalent, Wilson interval only for declared uniform complete sample. | Keep denominator and scope. Investigate timeout attribution, equivalent controls and selection bias before comparing a score; not evidence that a timeout always demonstrates useful assertion. |
| [tests/test_oracle_calibration.py:132–178](https://github.com/Soturine/Assertiva/blob/d5acaed41bf304502b3aee88a31c2579ae948dc1/tests/test_oracle_calibration.py#L132-L178) | Synthetic tests distinguish mocking subject from dependency/interaction, and imported asserting helper from logging helper. | Reuse positive and benign controls. Tests establish static classifier behavior for examples, not actual target behavior or universal mock smell. |

Existing evals include HEURISTIC_SELECTOR_OVERREACH, SELECTOR_BLIND_SPOT, SELECTOR_SURVIVES_NONBEHAVIORAL_REFACTOR, SEMANTIC_LOCATOR_IMPLEMENTATION_COUPLING, SNAPSHOT_AUTO_UPDATE_REGRESSION and MOCK_AWAY_INTEGRATION_BOUNDARY; these are tree-discovered overlap leads. Read actual case and owner before adding more. Current native adapters, review and evidence owners exist; no parallel scorer.

### A-S1: test selection is not test adequacy

Invented public contract: list only active records owned by current tenant. A test may reach the exact changed function but assert only response status, while another integration test witnesses tenant exclusion. Compare selected vs full native suite on the same revision; build one omitted integration fault and one benign refactor that preserves public output. Record selection recall relative to independent actual failing tests, reachability evidence level, widened set, false excludes and cost. Compare conservative full run, existing selector and minimal alternative; dynamic/reflection paths may require widening. A legitimate exact helper interaction can be necessary for side-effect contract, but cannot substitute for tenant isolation. Do not strengthen heuristics by listing domain terms.

### A-S2: mutation evidence and score interpretation

Use independently seeded semantic/control faults and matched native runners: real missing tenant filter, equivalent syntactic mutation, infrastructure timeout unrelated to mutant, actual mutant-induced nontermination, test not reaching mutated code, and excluded/unsampled cases. Keep declared timeout convention in reporting; separately expose reasons/observations and whether the failure supports the claimed capability. If existing accounting already carries enough evidence, improve interpretation/routing rather than arithmetic. A high detection rate of a targeted sample is not a full-suite claim. Compare only same universe/selection/operators/runner/timeout/revision; reused evidence must be compatible. Report counts, unknown/equivalent, denominator and uncertainty; don't invent a universal score threshold.

### A-S3: oracle calibration across implementations

Static mocked-subject flags are valid leads; a product integration claim needs actual integration evidence. Test two implementations with equivalent public behavior, two valid helper arrangements, and a bad mock that makes incorrect production code pass. Seed a false positive where the asserted interaction itself is the contract (e.g. exactly one authorized external effect). Compare static, native execution, and semantic review. For each classifier owner, measure false positives/negatives with independently labelled benign/fault cases not all written from its implementation. Check shared helper/macro, asynchronous assertion, unsupported runner and partial parse as applicable. Distinguish candidate finding from verified defect and absence of finding from assurance. Preserve valid hard mechanical checks; remove/replace only with justified equivalent/stronger evidence.

### Delivery and qualification

Map native adapters/test_facts, pytest_audit, assessment, verification and existing mutation/report contracts before implementation; those paths were found in inventory, not fully read. Reconcile #19/#20 and existing DG/XA packages. First characterize selection and accounting, then reproduce actual error if any, then modify smallest owner, run frozen regressions and new external holdout. Compare agent-only, released Assertiva and candidate on same project fixture/runner/tools/budget. Independent reviewer checks obligations and actual outcome, not expected smell labels. No runtime execution or test pass claimed. [Google behavior versus implementation](https://testing.googleblog.com/2013/08/testing-on-toilet-test-behavior-not.html) supports legitimate interaction contracts; [CheckList](https://aclanthology.org/2020.acl-main.442/) suggests alternative-valid and perturbation controls; current judge calibration literature must be evaluated in context, not copied as threshold.
