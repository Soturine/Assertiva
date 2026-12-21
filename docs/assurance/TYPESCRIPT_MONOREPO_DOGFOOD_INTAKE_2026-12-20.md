# TypeScript monorepo — Assertiva 1.2.0 dogfood intake (executed, not only static)

**Status:** FIVE DEFECTS FIXED ON BRANCH `fix/dogfood-typescript-monorepo-20261220` (AXF-TSM-01..05) and one stale
limitation corrected (AXF-TSM-06). Each fix has a regression test that fails without it. The fixes are the author's own
and have not been independently reviewed. Three items are proposals or observations only (AXF-TSM-07..09).

**Observation date:** 2026-12-20.

**Subject:** a private TypeScript application, kept anonymous here because it is not public:
- npm workspaces (`packages/*`, `apps/*`, `tools/*`);
- Vitest 5.1.2 at the root (180 invocations);
- a Playwright suite (desktop and mobile projects) inside a workspace package with its own `playwright.config.ts`;
- no CI configuration.

Clean working tree; its revision is recorded in the local reports only. No project code, data or names are copied into
this note.

**Instrument:** Assertiva **1.2.0** from source `1d0af3a` (main after PR #26), CPython 3.12.6 on Windows 10, run from the
checkout's virtual environment. Node 24. Nothing was installed globally.

**Provenance:** the same model family maintains the audited application, ran Assertiva and judged the results. This is
self-review plus tool evidence, not an independent qualification.

## 1. What ran

| Run | Command (abridged) | Result |
| --- | --- | --- |
| 1 | `audit <project>` (static) | 4 findings: `FALSE_GREEN_CANDIDATE` (1), `WEAK_ORACLE_SIGNAL` (11), `TEST_SMELL_SIGNALS` (5, FIXED_WAIT), `NO_DELIVERY_PIPELINE_OBSERVED`. Took 105 s cold and 10 s warm under cProfile (see AXF-TSM-08). |
| 2 | `audit <project> --execute --timeout-s 2400` | **exit 3, `READ-ONLY VIOLATION`, no report.** 235 files were written into the project's `node_modules/.vitest-cache` (AXF-TSM-01). |
| 3 | same, with AXF-TSM-01/02 fixed | Vitest PASS: 180 invocations in 12.0 s. The Playwright specs were neither run nor mentioned as not run (AXF-TSM-03). |
| 4 | same, with every fix | see §3 |

## 2. Findings in Assertiva

### AXF-TSM-01: Vitest 5's module cache was written into the audited project (P1, FIXED)

- **Observed:**
  - Vitest 5 keeps a file-system module cache in `node_modules/.vitest-cache` at the workspace root (`DEFAULT_CACHE_DIRNAME` in its `cli-api` chunk). It writes there even with `--no-cache`.
  - `NODE_TOOL_CACHE_ENTRIES` listed `.vite`, `.vitest`, `.cache` and `.vite-temp` only, so the copy linked `.vitest-cache` to the project's directory.
  - The run wrote into the project. The read-only guard caught it after the fact, and the audit ended with exit 3 and no report.
- **Fix:** `.vitest-cache` is declared as a node tool cache.
- **Regression oracle:** `test_vitest_5_module_cache_stays_in_the_copy`.

### AXF-TSM-02: caches created by the first run leaked through a whole-linked `node_modules` (P1, FIXED)

- **Observed:**
  - `link_installed` switched to "real directory, children linked, declared caches local" only when a declared cache **already existed** in the project.
  - A freshly installed `node_modules` has none, so it was linked whole, and the first Vite or Vitest run created its cache inside the project through the link. AXF-TSM-01 is one instance; the other is any project audited right after `npm ci`.
- **Fix:** when an adapter declares local caches, the directory is always a real directory in the copy, whether or not a cache exists yet. A directory with no declared caches is still linked whole.
- **Regression oracle:**
  - `test_caches_created_by_the_first_run_stay_in_the_copy`;
  - the existing `test_dependency_directories_without_caches_are_still_linked_whole` still passes.

### AXF-TSM-03: a workspace package's test suite was silently not executed (P1, FIXED as reporting)

- **Observed:**
  - The Playwright adapter looks for `@playwright/test` and `playwright.config.*` at the root only. Here both live in a workspace package, so the adapter was `UNSUPPORTED`.
  - The same audit counted the suite's 20 browser tests statically ("BROWSER: REAL 20"). The claim boundary still listed no unknown about them: a reader would take the Vitest PASS for the whole suite.
- **Fix:**
  - `unexecuted_test_files(facts, runs)` compares the test files read in the source with the files the executed runs named.
  - The comparison is per language, and only for a language whose runs name its files. A JUnit run that names classes gives nothing to compare, so nothing is claimed.
  - A full run with unexecuted files adds a `TEST_FILES_NOT_EXECUTED` finding (medium) and a claim-boundary line with the count and a sample.
  - A selected-set run (`--changed-since`) is excluded because it already reports what it left out.
- **Regression oracle:**
  - `test_files_of_another_runner_in_a_workspace_package_are_reported_as_not_executed`;
  - `test_nothing_is_claimed_when_the_runs_name_no_file_of_that_language`;
  - `test_no_runs_or_only_ingested_results_claim_nothing`;
  - `test_windows_separators_in_reported_paths_are_normalized`.
- **Not done:** running the workspace package's own runner (AXF-TSM-07).

### AXF-TSM-04: a sign contract was reported as a weak EXISTENCE oracle (P2, FALSE_POSITIVE, FIXED)

- **Observed:**
  - Every `toBeGreaterThan(0)` / `toBeLessThan(0)` / `toBeGreaterThan(-1)` was classified `EXISTENCE`.
  - The rule is meant for `expect(items.length).toBeGreaterThan(0)`. It also caught `expect(screenX(p)).toBeLessThan(0)` ("left of the screen") and `expect(signedArea(poly)).toBeGreaterThan(0)` ("counter-clockwise"), where the sign *is* the contract.
  - Three of the eleven weak-oracle tests were this case. `toBeLessThan(0)` can never mean "something exists".
- **Fix:**
  - `EXISTENCE` is kept only for a size or position argument (`.length`, `.size`, `.count`, `count…(`, `…Count`, `indexOf`, `findIndex`, `search`) compared with `> 0`, `> -1`, `>= 0` or `>= 1`.
  - Any other comparison is classified like other comparisons (`VALUE`).
- **Regression oracle:**
  - `test_a_comparison_with_zero_is_existence_only_for_a_size_or_position`;
  - `test_sign_contract_tests_are_not_weak_oracle_candidates`.

### AXF-TSM-05: a domain `status` field was reported as HTTP status-only (P2, FALSE_POSITIVE, FIXED)

- **Observed:** `expect(findSeats(...).status).toBe('region-only')` was classified `STATUS_ONLY` because the argument ends in `.status`. It asserts a specific domain state.
- **Fix:** `STATUS_ONLY` requires an HTTP status as the expected value: a 1xx–5xx literal or a named constant such as `StatusCodes.OK` or `HttpStatus.CREATED`.
- **Regression oracle:** `test_status_only_needs_an_http_status_as_the_expected_value`.

### AXF-TSM-06: the Vitest and Jest runs said no JavaScript oracle analysis existed (P3, FIXED)

- **Observed:** the run limitation read "no static oracle or negative-path analysis exists for JavaScript tests yet". The same report listed JavaScript weak-oracle and false-green candidates from the lexical test facts.
- **Fix:**
  - The limitation now says the JavaScript signals are lexical and that helpers and custom matchers are not followed.
  - The `static_oracle_analysis` capability is `UNKNOWN` with that note, as in the `node:test` adapter.
- **Regression oracle:** `test_js_runners_no_longer_say_javascript_tests_have_no_static_oracle_analysis`.

### AXF-TSM-07: npm workspace scripts and script wrappers are not followed (PROPOSED, NOT IMPLEMENTED)

- **Observed:**
  - The package-scripts adapter reads only the root `package.json`, so a workspace package's `"test:e2e": "playwright test"` is not discovered.
  - `npm run test:e2e -w <package>` at the root is `UNKNOWN` with no `reaches`.
  - `"test": "node tools/scripts/run-vitest.mjs run"` is `UNKNOWN`, although the wrapper only normalizes the working directory and spawns Vitest.
  - The Vitest adapter ran the suite anyway, from the config, so nothing was lost here. In a project where the wrapper adds flags or filters, the difference would matter.
- **Proposal:**
  - Discover workspace packages' scripts as checks with their directory.
  - Resolve `-w`/`--workspace` to the package's script.
  - Let runner adapters support a workspace package (run with its directory as the working directory and the hoisted `node_modules`).
  - Wrappers stay `UNKNOWN`: reading a script to guess what it spawns would be inference presented as classification.

### AXF-TSM-09: a static audit blames itself for another process's writes (PROPOSED, NOT IMPLEMENTED)

- **Observed:**
  - A static audit, which runs no project code, ended with "READ-ONLY VIOLATION: read-only project was modified" and no report.
  - The writes were Playwright traces under an ignored `test-results/`. They came from the project's own E2E suite, which was running at the same time in another terminal.
  - The guard is right to refuse a report on a tree that changed under it. The wording says the audit modified the project, though, and a static audit cannot have.
- **Proposal:**
  - Static mode: say the tree changed during the audit, not that the audit changed it.
  - In every mode: say which changed paths are ignored by the project's VCS.
  - Optionally, write a report marked "tree changed during the audit" instead of none.

### AXF-TSM-08: the first static audit took 105 s (OBSERVATION, not a defect)

The second run took 10 s under cProfile, about 8 s of it in the read-only guard's two tree fingerprints. The first run
read every file cold (and antivirus scanned it). No change proposed.

## 3. Correct reads, confirmed in the project

- `FALSE_GREEN_CANDIDATE` (`CONDITIONAL_ASSERTION`) was right: every assertion of an independent-oracle test sat behind `if (sunAltitude > 2)`. The project now counts the compared samples and requires at least 36 of 48.
- Two `BROAD_ERROR` leads (`toThrow()` with no error) were right. The project now asserts `RangeError`.
- `FIXED_WAIT` (5 browser tests) and the browser-test `EXISTENCE` oracles are fair leads. They are visibility checks around screenshots, and the project keeps them.
- `NO_DELIVERY_PIPELINE_OBSERVED` is right: the project has no CI yet.

## 4. Verification

- New and changed tests:
  - `tests/test_dogfood_typescript_monorepo.py` (8);
  - `tests/test_workspace.py` (2 new, 18 total).
  - All pass. On `main`, the new file does not even collect, because `unexecuted_test_files` does not exist there. The cache and oracle tests were seen red before their changes.
- Full suite: see the PR description (the same environment-caused failures as `main`, compared run for run).
- Real re-run on the subject (run 4): see the PR description.
- Remote CI not run.
