# v1.3 campaign ledger (post-v1.2.0 consolidation)

One owner document for the post-v1.2.0 consolidation round: what was integrated, what was reproduced and fixed, what was
verified as already fixed, what was rejected, and what stays open, per source ID. Docs-only proposals integrated in this
round are **sources**, not delivered work. Statuses: `FIXED`, `ALREADY_FIXED_VERIFIED`, `PARTIAL`, `BLOCKED`, `NOT_RUN`,
`DEFERRED`, `DUPLICATE_OF`, `WITHDRAWN`, `ACCEPTED_LIMITATION`. Priority (P0 integrity/security, P1 false green or critical
function, P2 robustness, P3 UX) is separate from status.

- **Baseline:** `main` at `52f553c` (merge of #24), v1.2.0 released at `d5acaed`; `pyproject.toml` still 1.2.0.
- **Candidate branch:** `integration/v1.3-assurance`. Commits are listed per row.
- **Author / review:** one agent (Claude) wrote, tested and self-reviewed every change in this round. That is **not** an
  independent review; no second reviewer, judge or blind trial ran.
- **Host:** Windows 10, Python 3.12.6 (venv), Node 24.11.1, Java 22. `%TEMP%\pytest-of-<user>` is unusable on this host
  (WinError 5): every local pytest run here passes `--basetemp`. Not a regression; the same host condition AXF-WN-02 fixed
  in the adapter.

## Integrations

| Source | Kind | Disposition | Commit |
| --- | --- | --- | --- |
| PR #28 `fix/denarius-dogfood-windows-node` @ `9613931` | runtime | merged with history into the candidate; CHANGELOG conflict resolved keeping both sections; requalified on the merged tree (its CI of `cf1d8f9` is not evidence for it) | `dbaf7c1` |
| PR #19 `docs/journey-oracle-delivery-qualification` @ `decc40d` | docs-only | merged with history; XA-01–08, DG12-01–15 are backlog sources below | `19cef4f` |
| PR #20 `docs/api-engineering-integration-20261211` @ `e9b64de` | docs-only | merged with history; AS-API-01–09, Q-API-01–07 below | `419077a` |
| branch `docs/adaptive-assurance-research-20261207` @ `c338946` (no PR) | docs-only | merged with history; AS-01–05 below | `7533466` |
| branch `docs/assurance-corrective-roadmap` @ `743fc41` (no PR) | docs-only | merged with history; ROADMAP conflict with #19 resolved keeping both sections; AQ-01–17, AQ-X01–11 below | `1f83bb1` |
| 25 branches with 0 commits ahead of `main` | historical | ancestry confirmed (`git rev-list --left-right --count`), nothing to integrate; **not deleted** (no authorization to delete branches) | — |

Issues: #18 is fixed on the candidate (close only after it is on `main`). #21 and #22 were fixed by #25 (their regression
tests pass in the full suite of this round). #23 was an operation error with an old install (closed); not re-run.

## Changes delivered in this round

Each change has a test that failed before it for the stated reason and passes after, plus a clean control.

| ID | P | What was wrong | Fix | Proof | Commit |
| --- | --- | --- | --- | --- | --- |
| #18 | P1 | coverage record pointed at a deleted temp `coverage.json`, dropped per-file numbers parsed by every format, carried the local profile; `limitations: []` | `per_file`, `source_sha256`, `source_retained` per coverage record; a gone raw report is a stated limitation; temp/home paths as `<TEMP>/…`/`<HOME>/…` with `paths: named-roots`; HTML per-file table (least covered first, bounded, remaining count); older reports read back; unknown keys ignored by the reader | `tests/test_coverage_reports.py` (11 new): 9 fail on `dbaf7c1`; the integration test runs unittest under coverage.py through the adapter, the temp folder really removed, a 0% module still answerable | `28e3218`, `e2f20d8` |
| DG12-05 | P1 | `--test-results DIR` read any directory as Allure: a folder of JUnit files with a failure became one empty UNKNOWN run, no diagnostic | non-Allure directories walked; one run per file with its path; unparseable files BLOCKED with reason; unrecognized files listed; empty directory is UNKNOWN and says so | reproduced by CLI before the fix (0 invocations, UNKNOWN); `tests/test_result_directories.py` (5) | `a555b15` |
| AQ-01 / DG12-06 | P0 | a Django mutation run selected by file passed the path to `manage.py test`; Django refuses file paths, so the baseline failed and nothing was evaluated | `django_label`: files → dotted modules from manage.py's directory, node ids → dotted names, Windows separators, directories and dotted labels kept, outside/not-found refused before any baseline | reproduced with Django 5 on `tests/fixtures/django-site` (`RuntimeError: … path to a file`); `tests/test_django_mutation_selectors.py` (11, one runs the planned baseline under real Django) | `e2f20d8` |
| AQ-07 | P1 | a rejected assessment archived the accepted one as replaced history; `write_report` wrote `audit.json` in place before rendering the HTML | validate first, archive only a really replaced assessment; JSON and HTML rendered in memory, each swapped with `os.replace` | `tests/test_assessment.py` (2 new, both failed before) | `67bbc3f` |
| AXF-TSM-09 (1–2) | P2 | a tree changed by another process was reported as "read-only project was modified" (blaming the audit) | message: "changed during the audit", ignored-by-Git share; a static audit adds it ran no project code; exit 3 and no report unchanged | `tests/test_dogfood_windows_node.py` (2 new) | `ea962e3` |
| AS-API-01/02 (Hurl) | P1 | API collections were invisible to the test model | `assertiva/adapters/hurl.py`: entries (operation, line), STATUS_ONLY / EXISTENCE / VALUE (incl. implicit header/body checks), self-captured TAUTOLOGY, NO_ASSERTION, `target_policy` (loopback ALLOWED / outside REFUSED / variable UNKNOWN) | `tests/test_hurl.py` (11): same assertion count, different strength; comments and fenced bodies never start entries | `11a6165` |
| AS-API-01/07 | P1 | `hurl`, `bru run`, `newman run`, `postman collection`, `inso run` were UNKNOWN in CI; as tests they would have run on `--run-check` with requests leaving the copy | classified as TEST; reproducing one needs consent for the exact command; pytest still runs when named (control) | `tests/test_hurl.py` | `11a6165` |
| Q-API-01 (persistence) / XA-02 | P1 | — (control, not a defect) | `examples/api-false-green`: loopback transfer service; a planted fault removes persistence; the status-only test stays green, the read-back test fails, through the engine (`--execute`, unittest, disposable copy); clean service is the control | `tests/test_api_false_green.py` (now the five-fault matrix below) | `11a6165` |
| AS-API-01/02 (Bruno, Postman) | P1 | Bruno and Postman collections were invisible to the test model | `assertiva/adapters/api_collections.py`: `.bru` assert block (`eq` default, `~` disabled, timing excluded) and `tests` script; Postman v2.x per request with inherited folder/collection tests, disabled events skipped; one script classifier (status / existence / value, header vs body); `target_policy` for any URL list | `tests/test_api_collections.py`; the example's pair is named weak in Python, Hurl, Bruno and Postman alike | `05ed560` |
| AS-API-04 (static) | P1 | declared operations no test calls were invisible | `assertiva/api_surface.py`: OpenAPI 3 / Swagger 2 operations (JSON incl. minified, YAML; server or base path optional) vs literal requests in test files and collections; path parameters on either side match one segment; `API_OPERATION_NOT_EXERCISED` (info, INFERRED), only when a literal request was seen | `tests/test_api_collections.py` (runtime-built URL not claimed; no request seen, no finding); the repository's own audit reports only the example's planted operation | `05ed560` |
| AS-API-05 / Q-API-01 | P1 | — (control, not a defect) | the example enforces ownership, idempotency and funds; five planted faults (persistence, amount, authorization, idempotency, state after rejection) | `tests/test_api_false_green.py::test_each_planted_fault_leaves_the_status_only_tests_green[*]`: both status-only tests PASSED and the read-back FAILED under each fault; `test_the_clean_service_passes_every_test` is the control | `05ed560` |
| AS-API-02 (Python) | P2 | `status, body = client.post(...); assert status == 201` was a VALUE check, not status-only | a local `status`/`status_code` compared with an HTTP code literal is status-only; a domain value compared with `status` is not (control) | `tests/test_api_false_green.py` | `11a6165` |
| AQ-03 / DG12-02 (wording) | P2 | `CI_PYTEST_NOT_OBSERVED` called unittest TestCase tests "pytest-style" | runner-neutral text, `test_style` in evidence; finding ID unchanged | `tests/test_api_false_green.py` | `11a6165` |
| qualification | — | full suite on `11a6165` found 3 failures of this round: missing `<caption>` on the new table; environment workspace named while the interpreter inside it stayed absolute; installed-artifact self-test's inner pytest used the host's unusable basetemp | caption added; workspace path stays absolute (documented #18 limit); inner pytest gets its own `--basetemp` | rerun green | `e2f20d8` |

## Verified, rejected, accepted

| ID | Status | Evidence |
| --- | --- | --- |
| AXF-WN-01–04, 06 | ALREADY_FIXED_VERIFIED | #28's tests pass on the merged tree (fast suite 1314 passed / 7 skipped on `dbaf7c1`) |
| AXF-WN-06 hypothesis "a commented `# npm run x` line counts as run by CI" | WITHDRAWN (rejected) | `script_calls('npm test\n# npm run e2e', …) == ['test']`: the `#` token never matches a runner |
| AXF-WN-05 | ACCEPTED_LIMITATION | ignored files fingerprinted by metadata detect create/delete/write (tests); on Windows ctime is creation time, so a same-size write that restores mtime is not seen. Stated in `docs/EXECUTION_SECURITY.md` |
| AQ-14 | ALREADY_FIXED_VERIFIED | CLI on Windows with cp1252 locale, `PYTHONIOENCODING`/`PYTHONUTF8` unset: an assessment summary `Avaliação: ação ✓ 測試 — ok` round-trips through `--output json`, the stored `audit.json` and the HTML. Automated: `tests/test_assessment.py::test_accented_and_non_latin_text_round_trips_through_a_legacy_console_encoding` (subprocess with `PYTHONIOENCODING=cp1252`) |
| #24, #25, #26, #27 regressions | ALREADY_FIXED_VERIFIED (suite) | their tests are part of the full suite run on the candidate |
| #18 item 3 (environment workspace path) | ACCEPTED_LIMITATION | stays absolute in local reports (read with the interpreter path; its removal is checked by path); sanitize before export |

## Backlog dispositions (every source ID)

`NOT_RUN` means not attempted in this round; the historical status in its source document is unchanged.

### Corrective plan (AQ, branch `docs/assurance-corrective-roadmap`)

| ID | Status | Note / next action |
| --- | --- | --- |
| AQ-01 | FIXED | Django labels (above). unittest selection was fixed in v1.2 (AXF-VN-01) |
| AQ-02 | NOT_RUN | truthful zero/no-run across mutation, report and receipts: inject rejected baseline / zero population / timeout and compare JSON, HTML, receipts |
| AQ-03 | PARTIAL | wording and `test_style` fixed; a project can now declare where its tests are enforced (`.assertiva.toml` `[[checks]]`, PR #45): with a declared gate running a test runner and no CI, `TESTS_ENFORCED_BY_LOCAL_GATE_ONLY` (info, DECLARED) replaces `CI_PYTEST_NOT_OBSERVED`; the gate's own command is never executed (a consent bypass through `--run-check` was reproduced and fixed, `tests/test_declared_local_gates.py`); whether `CI_PYTEST_NOT_OBSERVED` should exist at all when no CI is recognized (`NO_DELIVERY_PIPELINE_OBSERVED` already says UNKNOWN) is open: decide with the owner, then fix the semantics |
| AQ-04 | NOT_RUN | snapshot-bound receipts for exported trees without Git |
| AQ-05 | PARTIAL | status-only through a local name; contextual judgment stays with the agent |
| AQ-06 | NOT_RUN | execution preflight |
| AQ-07 | FIXED | above |
| AQ-08 | NOT_RUN | fallback taxonomy and feedback dedup |
| AQ-09 | NOT_RUN | environment fidelity (declared vs observed versions) |
| AQ-10 | NOT_RUN | local/CI/build parity |
| AQ-11 | NOT_RUN | multi-run aggregation |
| AQ-12 | NOT_RUN | mutation discrimination accounting (v1.2 accounting exists; not re-qualified) |
| AQ-13 | NOT_RUN | progress/resume |
| AQ-14 | ALREADY_FIXED_VERIFIED | probe and automated regression (above); Linux CI runs the same test |
| AQ-15 | NOT_RUN | native Skill activation on hosts |
| AQ-16 | PARTIAL | dynamic contrast demonstrated for one API fault through the engine; no blind agent trial |
| AQ-17 | NOT_RUN | async browser behavior |
| AQ-X01–X03, X05–X09 | NOT_RUN | refinements of their AQ owners |
| AQ-X04 | ALREADY_FIXED_VERIFIED | `audit` exit 0 means a report was written (`tests/test_audit_exit_contract.py`); not re-examined further |
| AQ-X10 | PARTIAL | #18: coverage provenance (digest, retention, per-file); runner/backend scope unchanged |
| AQ-X11 | PARTIAL | AQ-07: a failed attach cannot corrupt the accepted report; feedback dedup not examined |

### Journey / delivery addendum (XA and DG12, PR #19)

| ID | Status | Note / next action |
| --- | --- | --- |
| XA-01 | NOT_RUN | journey entry vs direct route |
| XA-02 | PARTIAL | causal effect: API persistence fault (above); UI and export variants not run |
| XA-03 | NOT_RUN | state, timing, concurrency |
| XA-04 | NOT_RUN | verification surface vs delivered artifact |
| XA-05 | PARTIAL | guard attribution message; atomic report writes; writer-path inventory not re-audited |
| XA-06 | NOT_RUN | report risk/blocker context |
| XA-07 | NOT_RUN | effective cross-tool definitions |
| XA-08 | NOT_RUN | bounded execution and checkpoints |
| DG12-01 | NOT_RUN | hook/CI tool identity normalization (djLint, basedpyright, hadolint, shellcheck) |
| DG12-02 | PARTIAL | runner-neutral `CI_PYTEST_NOT_OBSERVED` wording |
| DG12-03 | NOT_RUN | coverage-wrapped Django + focused + standalone suites |
| DG12-04 | NOT_RUN | disposable service mappings |
| DG12-05 | FIXED | above |
| DG12-06 | DUPLICATE_OF AQ-01 | same root cause and fix |
| DG12-07 | NOT_RUN | cheap plan-only, exact reuse |
| DG12-08 | NOT_RUN | template impact selection |
| DG12-09 | PARTIAL | green suite enforcing wrong behavior: one API case |
| DG12-10 | NOT_RUN | omitted identities across suites |
| DG12-11 | PARTIAL | per-file coverage shown/remaining with full JSON (#18); other sections not reviewed |
| DG12-12 | NOT_RUN | early platform incompatibility |
| DG12-13 | NOT_RUN | runtime vs distribution metadata (`assertiva identity` exists since v1.2) |
| DG12-14 | NOT_RUN | resource-aware CI (observation) |
| DG12-15 | NOT_RUN | test-to-mutant attribution and elapsed/budget accounting |

### API proposal (PR #20)

| ID | Status | Note / next action |
| --- | --- | --- |
| AS-API-01 | PARTIAL | Hurl, Bruno, Postman and Insomnia collections read; their runners recognized in CI. Insomnia: v5 YAML and v4 export, shapes taken from Kong/insomnia's own examples and fixtures (read, not copied; fixtures written for this repository), `insomnia.*` checks classified like `pm.*`; `tests/test_api_collections.py`, and the example's Insomnia file is named by `WEAK_ORACLE_SIGNAL` and by `API_REMOVED_OPERATION_STILL_CALLED`. Inso run reports (`--output`, JSON) read with `--test-results`, shape taken from Inso's `RunCollectionResultReport` source; tied to the Insomnia file by collection/request name; `--includeFullData` content (headers, bodies, URLs) never copied (`tests/test_imported_result_identities.py`). Inso 13.5.0 (official Windows zip from Kong/insomnia `core@13.5.0`, published sha256 verified, a disposable tools folder; nothing global or in the project) ran the example's Insomnia file against a fresh loopback service: clean, both passed; persistence removed, the status-only request passed and the read-back failed; its report matched the shape read from the source. Found and fixed: the mirrored Postman collection made the names ambiguous, so neither result was linked; names are now matched per adapter. Optional regression `test_inso_…`. The Insomnia desktop app was not run. Bruno's OpenCollection YAML is not read |
| AS-API-02 | PARTIAL | Hurl oracle kinds; Python status-only through a local name. Mock fidelity, tenant leakage, retries: not examined |
| AS-API-03 | PARTIAL | JUnit qualified on real Hurl 8.1.0, Bruno CLI 4.4.0 and Newman 6.2.3 reports (passing and failing), each tied to its project file. No Hurl JSON or Newman JSON report parser |
| AS-API-04 | DONE (local) | static part: declared operations no test calls (`API_OPERATION_NOT_EXERCISED`). Tool part, with the owner's consent: oasdiff 1.46.0 (official Windows release, `checksums.txt` sha256 verified) and Schemathesis 4.36.5 (pip, pinned, own venv) in disposable tools folders; nothing global or in the project. Schemathesis on the example found three robustness defects (a junk body or a non-numeric id dropped the connection; undeclared methods answered 501), fixed in the example; then, excluding `positive_data_acceptance` (the service rejects schema-valid requests by rule), it passed both clean and with persistence removed: schema pass != business semantics. Its JUnit is tied to `openapi.json` (`operation_names`). oasdiff on the example's document against a revision removing `GET /transfers/{id}` and retyping `amount`: two breaking changes; read with `--contract` (JSON) or `--test-results` (JUnit) as `API_CONTRACT_BREAKING_CHANGE`, no longer as failing tests. Regressions: `tests/test_contracts.py`, `tests/test_imported_result_identities.py`, optional `test_schemathesis_…`, `test_oasdiff_…`. Not in CI (tools not provisioned there) |
| AS-API-05 | PARTIAL | five seeded semantic faults (persistence, amount, authorization, idempotency, state after rejection) with clean control through the engine; tenant leakage and retries not run |
| AS-API-06 | NOT_RUN | API-aware selection |
| AS-API-07 | PARTIAL | collection runners need consent to reproduce; target policy for Hurl decided statically |
| AS-API-08 | NOT_RUN | mock fidelity, outage, performance |
| AS-API-09 | NOT_RUN | GraphQL/gRPC/events |
| Q-API-01 | PARTIAL | five faults on one service; a second, independent service not run |
| Q-API-02 | PARTIAL | Hurl 8.1.0 (official Windows zip, published sha256 verified, extracted into a disposable tools folder with the owner's consent; not on PATH, nothing installed in the project) ran the example's two files, one fresh loopback service per file: clean, both PASSED; persistence removed, `transfer_accepted.hurl` PASSED (the false green) and `transfer_moves_amount.hurl` FAILED (`actual 100, expected 70`); its JUnit read with `--test-results` gave `IMPORTED_TEST_RESULTS_FAILING`. Found and fixed: imported identities were absolute machine paths matching no source file (`relative_identities`, `tests/test_imported_result_identities.py`). Optional regression `test_hurl_itself_…` runs when a Hurl binary is named. Bruno CLI 4.4.0 and Newman 6.2.3 (npm, exact versions, `--ignore-scripts`, a disposable tools folder; nothing global or in the project) ran the example's Bruno files (fresh service each) and Postman collection: clean, all passed; persistence removed, the status-only request passed and the read-back failed in both; JUnit read with `--test-results`. Found and fixed: their results were tied to no project file (Bruno's `file` is collection-relative, Newman reports none): `relative_identities` resolves both; optional regressions `test_bruno_cli_…`, `test_newman_…` |
| Q-API-03 | PARTIAL | property seed and contract drift run natively (see AS-API-04). Stale callers: oasdiff 1.46.0 on the example's document against a revision removing `GET /accounts/{id}` and `GET /transfers/{id}`; `API_REMOVED_OPERATION_STILL_CALLED` names the read-back tests calling the first in Python, Hurl, Bruno and Postman, and nothing for the second (no caller). Found and fixed on the way: requests sent from Bruno/Postman scripts (`bru.sendRequest`, `pm.sendRequest`) were not seen (`script_requests`). Regressions: `tests/test_contracts.py`, `tests/test_api_collections.py`, optional `test_oasdiff_removing_the_balance_read_…`. Limits: a removal oasdiff does not report (deprecated, sunset past: `[]`) is unseen; an oasdiff JUnit report names no operation; Pact was qualified earlier with pact-python fixtures only |
| Q-API-04 | PARTIAL | zero/malformed/unrecognized results in a directory (DG12-05); per-format retries and report versions not re-run |
| Q-API-05 | NOT_RUN | mock vs real, in-process vs deployed |
| Q-API-06 | PARTIAL | static target policy and runner consent; no isolated execution of a malicious collection |
| Q-API-07 | NOT_RUN | paired comparison with an independent judge |

### Adaptive research (AS, branch `docs/adaptive-assurance-research-20261207`)

| ID | Status | Note |
| --- | --- | --- |
| AS-01 | PARTIAL | same-count strong/weak controls for Hurl; no suite-wide ablation |
| AS-02 | NOT_RUN | selection vs full suite |
| AS-03 | NOT_RUN | mutation and improvement (beyond AQ-01) |
| AS-04 | NOT_RUN | unknown stacks / adaptive providers |
| AS-05 | NOT_RUN | semantic UI, CI/CD, docs |

### Recent dogfood residuals

| ID | Status | Note |
| --- | --- | --- |
| AXF-TSM-07 | DEFERRED | run a workspace package's own runner (cwd = package, hoisted node_modules); P1 for monorepos, not started |
| AXF-TSM-08 | NOT_RUN | observation (cold static audit 105 s); self-audit of this repository took 81 s on this host |
| AXF-TSM-09 | PARTIAL | proposals 1–2 done; optional "report marked tree changed" not implemented |
| AXF-DF-04 | DEFERRED | annotation survivors hint (P3); never exclude by syntax |
| DG-ENG-M4-01–05 | ALREADY_FIXED_VERIFIED (suite) | #24 tests pass |
| Mutation Q1–Q14 (v1.2 policy) | NOT_RUN | historical statuses in `V1_2_RELEASE_READINESS.md` unchanged; no new mutation qualification beyond AQ-01 |
| v1.2 readiness residuals (self-evaluation, judge trials, Q1 full 7082, `improve --mutate` policy) | NOT_RUN | unchanged |

## Validation in this round (local, this host)

| Tree | Command | Result |
| --- | --- | --- |
| `main` `52f553c` | fast/core (`-m "not integration and not artifact"`, `-n 6`, own basetemp) | 1298 passed, 7 skipped, 1 failed — the failure was caused by changing HEAD during the run (provenance test compared the new HEAD); not a product failure |
| `dbaf7c1` (#28 merged) | fast/core in a fixed worktree | 1314 passed, 7 skipped |
| `28e3218` (+#18) | fast/core in a fixed worktree | 1324 passed, 7 skipped |
| `11a6165` | full minus browser/jvm (`-m "not browser and not jvm"`) | 1549 passed, 19 skipped, 3 failed (fixed in `e2f20d8`, see above) |
| `e2f20d8` | mutation-related test files (19 files) | 235 passed, 2 skipped |
| `e2f20d8` | full minus browser/jvm, fixed worktree | 1572 passed, 19 skipped, 0 failed (13 min 55 s) |
| `05ed560` | full minus browser/jvm, fixed worktree (API depth: Bruno, Postman, API surface, five-fault matrix) | 1586 passed, 19 skipped, 0 failed (12 min 13 s) |
| `77461ec` | full minus browser/jvm, fixed worktree, Hurl 8.1.0 named by `ASSERTIVA_HURL` (the real-Hurl test ran) | 1679 passed, 19 skipped, 0 failed (9 min 55 s) |
| `274b2d7` | full minus browser/jvm, fixed worktree, Hurl 8.1.0, Bruno CLI 4.4.0 and Newman 6.2.3 named (the three real-tool tests ran) | 1684 passed, 19 skipped, 0 failed (8 min 5 s) |
| `ee37f7c` | full minus browser/jvm, fixed worktree, Hurl 8.1.0, Bruno CLI 4.4.0, Newman 6.2.3, Schemathesis 4.36.5 and oasdiff 1.46.0 named (the five real-tool tests ran) | 1690 passed, 19 skipped, 0 failed (8 min 39 s) |
| `eaf2d84` | full minus browser/jvm, fixed worktree, the five API tools named (Hurl, Bruno CLI, Newman, Schemathesis, oasdiff; all real-tool tests ran) | 1693 passed, 19 skipped, 0 failed (9 min 18 s) |
| `f85ce78` | full minus browser/jvm, fixed worktree, the five API tools named (all real-tool tests ran) | 1695 passed, 19 skipped, 0 failed (9 min 15 s) |
| `f0d39be` | full minus browser/jvm, fixed worktree, the five API tools and Inso 13.5.0 named (all real-tool tests ran) | 1701 passed, 19 skipped, 0 failed |
| `5dca90e` | full minus browser/jvm, fixed worktree, #44 and the #45 local gates combined, six tools named | 1716 passed, 19 skipped, 1 failed: the real-Inso test, its binary missing from the disposable folder; re-extracted (sha256 verified), it passed alone |
| `3e6c8ac` | PR #29 CI (run 50746991190): validate, Windows, Python 3.11 | success; browser, java, Gradle/Android, provisioning and runtime self-qualification skipped on pull requests by the workflow's policy (they run on `main`) |
| candidate | `ruff check .`, `scripts/validate_repo.py` | pass |

Not run locally: browser (Playwright) and JVM (Maven/Gradle) markers, provisioning against a real PostgreSQL service,
Linux/macOS, Python 3.11, wheel build and installed-artifact smoke outside the CI job. Remote CI is the gate for those.

## Self-dogfood (engine, static, on the candidate)

`assertiva audit .` on this repository (81 s, exit 0, `ENGINE_ONLY`, 0 agent feedback entries) found, among others:

- `WEAK_ORACLE_SIGNAL` (language hurl) on `examples/api-false-green/api/transfer_accepted.hurl`: the deliberately weak
  example collection is counted as one of this project's own API tests. Same rule as the JavaScript extractor (examples
  are not excluded). Classification: precision gap of this round's Hurl discovery (P3). Proposed regression: an
  example/documentation folder rule shared by every extractor, with a positive control (a real `api/` collection).
- `STATE_AFTER_REJECTION_NOT_EVIDENCED` (44 tests) and `UNCLASSIFIED_VERIFICATION` (5 CI steps): pre-existing, not triaged
  in this round.
