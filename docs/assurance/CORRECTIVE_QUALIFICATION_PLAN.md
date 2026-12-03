# Corrective qualification plan

**Status:** proposed regression and improvement backlog; no execution or release claim. Baseline: v1.2.0. Reconcile against the actual implementation, existing evals, status and roadmap before modifying code. Preserve the agent-first semantic contract and the native/dynamic assurance core; static analysis is a bounded signal, not a substitute for execution.

## Corrective work

P0 = evidence integrity / execution blocker; P1 = material reliability; P2 = UX/robustness. Every example below is a standalone synthetic test specification.

| ID | Priority | Candidate work | Regression and clean control |
|---|---|---|---|
| AQ-01 | P0 | Runner-specific mutation target normalization | A small Django catalogue has a file path, directory, dotted module, class and method selector. Resolve to runner-compatible labels, preserving import roots, Windows paths and intended selection. Refuse ambiguous/out-of-root paths. Existing valid selectors remain unchanged. Baseline collection must actually succeed before mutation. |
| AQ-02 | P0 | Truthful execution reports | Inject rejected baseline, zero selected/evaluated mutants, unavailable provider, timeout, partial success and imported evidence. Structured counts, status, narrative, HTML and receipts must agree; never describe unexecuted mutants as executed. Distinguish completed zero population from failure. |
| AQ-03 | P1 | Framework/runner identity and CI parity | Mixed Django, unittest and pytest synthetic suites with actual collection commands. Do not infer pytest obligation from Python method names. Distinguish declared, collected, materialized, invoked, attempted and CI-observed checks. Positive control: a genuine missing required pytest CI check is still detected. |
| AQ-04 | P1 | Snapshot-bound external receipts | Verify permitted external coverage/mutation/test evidence for an exported tree without Git metadata, using canonical content digest, scope, environment, command and artifact hashes. Tampered, mismatched or unverifiable receipts remain unverified. Imported observations never become native execution. |
| AQ-05 | P1 | Contextual oracle quality | Permission and unsupported-method tests may legitimately assert status only; verify lack of side effects when required. A success response that never checks required persistence is a candidate for a weak oracle. Evaluate semantic intent and expected result rather than blanket assertion counts. |
| AQ-06 | P1 | Execution planning and preflight | Detect actual runner, collection mode, settings, interpreter, project root and dependencies. Discover/execute selected targets under the established authorization and isolation policy. Distinguish known runner support from unknown configuration. |
| AQ-07 | P1 | Assessment submission | Validate all independent missing/invalid metadata before attachment. Atomic write, explicit schema version, clear example, prior accepted assessment preserved after rejected attempt. |
| AQ-08 | P1 | Fallback taxonomy and feedback deduplication | Differentiate missing provider, failed provider, fallback used, environment blocked, unverified receipt, false positive and genuine capability gap. One defect with multiple receipts remains one defect; preserve evidence and distinct scopes. Reuse existing identity scheme rather than invent a parallel registry. |
| AQ-09 | P1 | Environment fidelity | Synthetic lockfile and actual interpreter/package versions disagree, dependency missing and backend substituted. Report declared versus observed versions, collection failures and scope limits; do not attribute baseline environment failures to candidate changes. |
| AQ-10 | P1 | Local/CI/build parity | Show what each environment actually executed, including tests outside the main runner, skipped workflow steps and service/backend differences. Unknown CI is not failing CI. |
| AQ-11 | P1 | Multi-run assurance aggregation | Link immutable baseline/current/fallback runs, coverage scope and receipts. Distinguish AGENT_LED, engine verification, complete/partial and imported/unverified evidence; never promote confidence solely by merging reports. |
| AQ-12 | P1 | Mutation discrimination | Preserve population, filter, selected/excluded/evaluated, killed/survived/equivalent/invalid/error/timeout/not-run counts. Targeted heterogeneous samples are not comparable global scores. Verify survival with intended suite and distinguish equivalence from unknown. |
| AQ-13 | P2 | Progress and resumability | Long-running bounded providers expose phase, timeout/heartbeat where supported, interruption and resume evidence; no fabricated percent complete or elapsed/cost claims. |
| AQ-14 | P2 | UTF-8 and cross-platform UX | Round-trip accented synthetic assessment text through Windows PowerShell and Linux, CLI, JSON and HTML. Validate actual bytes and encoding; no silent replacement. |
| AQ-15 | P2 | Host portability | Fresh install and actual native skill invocation on supported hosts, version/entrypoint provenance, isolated cleanup and clear manual fallback classification. Discovery alone does not qualify invocation. |
| AQ-16 | P1 | Semantic false-green evaluation | Fictional booking feature returns success for wrong business outcome; legacy test passes, corrected assertion fails on old implementation and passes on corrected implementation. Blind agent must detect mismatch without answer key, then demonstrate dynamic contrast. Clean control must not be rejected. |
| AQ-17 | P2 | Browser/JS evidence | Synthetic asynchronous search with stale response, cancellation, network error and missing option catalogue. Browser or native JS runner checks actual behavior; HTTP/template tests do not prove client execution. Preserve existing browser assurance and selection contracts. |

## Execution and acceptance

1. Establish immutable baseline, inspect existing implementations, reproduce suspected regressions in synthetic fixtures and classify confirmed bugs versus enhancement candidates. If reproduction fails, record evidence and do not manufacture a defect.
2. Apply narrowly scoped changes with regression tests, compatibility and security controls. Preserve runner/provider-neutral interfaces and native execution; no blanket dot replacement, unrestricted install, arbitrary command escalation or static-only substitute.
3. Run targeted test, lint/type checks where applicable, property tests and dynamic mutation regressions, then full applicable suites and installed artifact qualification on supported platforms. Record all failed, skipped, blocked and not-run checks.
4. Conduct native agent-led dogfood in a fresh session on synthetic Django/unittest/pytest fixtures plus a non-Python control where relevant. Freeze evidence before independent semantic adjudication. Test claims against source, code and executable counterexamples; maintain oracle isolation, clean controls and evidence provenance.
5. Compare baseline and candidate with the same runner, scope, budget and mutation population where feasible. Report incomparable conditions explicitly, not a fabricated improvement percentage. No duplicate test-count inflation or weakening existing checks.
6. Record actual provider commands, model/host if observable, environment, digests, receipt binding, evidence status and limits. Publish only synthetic artifacts produced in this qualification; this plan contains no completed execution results.

## Suggested sequencing

- **1.2.1 candidate:** AQ-01–03, AQ-07–08 and AQ-14 as applicable after reproduction; include any narrowly necessary receipt/report integrity fixes. Exit: no false execution claims, correct selection/collection, accurate mixed-runner findings and honest fallback results.
- **1.3.0 candidate:** remaining evidence-linkage, runner generalization, semantic and browser qualification; consolidate multi-run evidence without changing its authority. Release numbers are tentative; current status and compatibility govern.

Use existing owner documents: [roadmap](../../ROADMAP.md), [status](../../STATUS.md), [evidence contract](../EVIDENCE_CONTRACT.md), [test identity](../TEST_IDENTITY_AND_DISCOVERY.md), [harness fidelity](../TEST_HARNESS_AND_FIDELITY.md), [assertion/oracle model](../ASSERTIONS_ORACLES_AND_OBSERVATION_SURFACES.md), [execution security](../EXECUTION_SECURITY.md), [Derivanta integration](../DERIVANTA_INTEGRATION.md), [v1.2 release readiness](V1_2_RELEASE_READINESS.md). Update those owners only where contracts actually change, with migration notes, evals and qualification evidence.
