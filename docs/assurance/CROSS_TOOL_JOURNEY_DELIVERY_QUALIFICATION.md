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
