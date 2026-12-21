# Windows / node:test dogfood intake — 2026-12-20

**Scope.** One agent-led audit (`audit --execute --provision`) of a static web application: a React front end bundled
with esbuild, a Python data pipeline, a pytest suite (133 tests) and a node:test suite (95 tests), on Windows 10 with
Python 3.12 and Node 24. Engine: 1.2.0 at `origin/main` (1d0af3a). The project is not named here and none of its code
is copied; every defect below has a synthetic reproducer in `tests/test_dogfood_windows_node.py`.

**What the run showed.** Both suites were reported FAIL: pytest 37 passed, 94 errors, 2 failed; node:test 53 passed,
14 failed. The agent reproduced every cause outside the engine: none was a product defect.

| Id | Kind | Observed | Cause (proven) | Fix | Regression test (negative control) |
|---|---|---|---|---|---|
| AXF-WN-01 | EVIDENCE_INCONSISTENCY | 94 errors with origin PRODUCT, "raised in product code at e-packages/_pytest/pathlib.py:272" | the plugin kept `longrepr[-1000:]`, cut inside `site-packages`; the half path is not recognized as a library | cut at a line boundary (`_tail`) | `test_a_failure_tail_never_starts_in_the_middle_of_a_frame` (the old cut reads as PRODUCT) |
| AXF-WN-02 | ADAPTER_ERROR | every test using `tmp_path` errored with `PermissionError: [WinError 5]` on `%TEMP%\pytest-of-<user>` | pytest's shared base directory on this machine was unusable; the run used it | `--basetemp` inside the run's temporary folder unless the caller sets one | `test_pytest_temporary_paths_never_depend_on_the_machines_shared_directory` (a caller's broken basetemp fails) |
| AXF-WN-03 | MISSING_ANALYSIS | node:test failures had no failure signature and no origin | Node writes the stack in the `<failure>` text and the short message in the attribute; only the attribute was kept | keep the text when it has frames the attribute lacks; bound both first | `test_a_junit_failure_keeps_the_stack_from_the_element_text`; existing `test_huge_output_is_bounded` caught a quadratic search in the first version |
| AXF-WN-04 | EVIDENCE_INCONSISTENCY | a run the engine executed (`ENGINE_EXECUTED`) listed "results were produced outside Assertiva" | the node-test filter looked for a phrase the limitation does not contain | remove the exact imported-report limitation | `test_a_node_test_run_does_not_claim_its_results_came_from_outside_and_keeps_locations` |
| AXF-WN-05 | COST | a static audit ("seconds; executes nothing") took 16 min 19 s | the read-only guard hashed the content of 45 thousand files (0.79 GB, mostly gitignored `node_modules` and a tool's scratch folder) twice; on Windows each open is also scanned | content for project files, metadata for ignored ones | `test_ignored_dependencies_are_fingerprinted_by_metadata_and_project_files_by_content`; the guard still fails on write, create and delete of an ignored file |
| AXF-WN-06 | FALSE_POSITIVE | `LOCAL_CHECK_NOT_OBSERVED_IN_CI` listed the project's `e2e` script although CI runs it (`run: |` step: `npx playwright install ...` then `npm run e2e -- ...`) | `script_calls` split a step on `&&`, `||`, `;` and `&` only: the whole block was one command starting with `npx` | each line is a command; a backslash-newline continues it | `test_a_multiline_ci_step_covers_the_script_it_runs`, `test_a_script_on_a_later_line_of_a_multiline_step_is_called` (control: a single-line step still covers, an unrun script is still missing) |

**Not engine defects.**

- 13 node:test failures: the copy had no generated payload (gitignored output of the project's own generator, which
  its CI runs before the tests); the tests say so with the command to run. 1 failure: `git` outside a checkout.
  Both are faithful to a fresh checkout; the report could say that the disposable copy excludes ignored files.
- `SESSIONNAME` (the Windows console session name) is withheld as credential-like: harmless, noted.
- Accented test names looked garbled in the agent's terminal; the ids are correct UTF-8 (the agent's console, not the
  engine).

**External runs on the audited revision** (agent, not engine): pytest 133 passed (exit 0, `--basetemp` set),
node:test 95 passed (exit 0), JUnit kept under the evidence root.
