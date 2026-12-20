# Derivanta Framework — Assertiva 1.2.0 dogfood intake (executed, not only static)

**Status:** THREE DEFECTS FIXED ON BRANCH `fix/derivanta-framework-dogfood` (AXF-DF-01..03), each with a regression
test that fails without its fix; the fixes are the author's own and are not independently reviewed.
**Observation date:** 2026-12-20.
**Subject:** Derivanta Framework (`Soturine/derivanta`), branch `evolution/framework-continuity-20261218`: run 1 at
`b929d5daa6a804c0757b6f55f015c46c974e2f47` with local changes (959 files, tree digest `c3a94ac3…07ec86d`); runs 2–4 on a clean export of `a6cb186` (run 4 with the new tests committed in the copy).
**Instrument:** Assertiva **1.2.0** from source `d5acaed` (the release merge), CPython 3.12.6 on Windows 10, run as
`python -m assertiva.cli` from the checkout; runs 2–4 with the branch's fixes applied. Cosmic Ray 8.9.0 in an
isolated virtual environment; nothing installed globally.
**Provenance:** the same model family maintains the Derivanta Framework, ran Assertiva and judged the results:
self-review plus tool evidence, not an independent qualification. Raw reports stay outside Git; their SHA-256 prefixes
are listed in §5.

## 1. What ran

| Run | Command (abridged) | Result |
| --- | --- | --- |
| 1 | `audit <derivanta> --execute --timeout-s 1800` | 5 declared `unittest discover -s` parts run in a disposable copy, all PASS: 325 invocations in 166.8 s; findings `TEST_SMELL_SIGNALS` (5 tests, EXCESSIVE_MOCKING), `UNCLASSIFIED_VERIFICATION`, `CI_SINGLE_OS` |
| 2 | `… --mutate scripts/eval_review_batches.py --mutate-tests scripts/tests/test_eval_review_batches.py --mutation-plan-only` | universe 904 mutants, estimate 9 838 s on one worker (10.9 s per mutant); `TEST_SMELL_SIGNALS` no longer reported (AXF-DF-02 fixed) |
| 3 | same, `--mutation-sample 80 --mutation-seed 20261220 --mutation-budget workers=4 --coverage-report <scripts/tests coverage>` | see §4 |
| 4 | as run 3 with the new tests and `--mutation-budget time=1h,workers=4` | see §4 |

Coverage was measured separately (coverage.py over `scripts/tests` in an exported copy: total 86%,
`check_markdown_links.py` 0% although CI runs it) and fed to run 3 as a report.

## 2. Findings in Assertiva

### AXF-DF-01 — the execution manifest reproduces only the first of several declared invocations (P1, FIXED)

- **Observed:** `execution_manifest.runs[0].command` was the first part's argv (43 tests) while `invocations` was 325;
  the five parts lived only in `states.current.runs[0].declared_invocations`, and the HTML provenance block showed the
  first command alone. Re-running "the" command from the manifest reproduces 13% of the run.
- **Fix:** each manifest run carries `parts` (argv, declared command and source, status, exit code, invocations,
  reason); the page lists one line per part that ran. A single run has no `parts`.
- **Regression oracle:** `test_the_execution_manifest_keeps_every_declared_part_not_only_the_first` (fails without the
  fix) and `test_a_single_run_has_no_parts_in_the_manifest`.

### AXF-DF-02 — EXCESSIVE_MOCKING counted repeated patches and captured output (P2, FALSE_POSITIVE, FIXED)

- **Observed:** five Derivanta tests flagged; all five run the real code with module path constants redirected to a
  temporary corpus and stdout captured. Example: `test_main_exit_codes` patches `mod.CASES`, `sys.stdout` and
  `sys.stderr` in three successive `with` blocks: three things, counted as eight. `patch.object(mod, "A")` and
  `patch.object(mod, "B")` were also recorded under the one name `mod`.
- **Fix:** the smell counts distinct replaced targets (`mod.A`, `mod.B`), and `print` / `sys.stdout` / `sys.stderr`
  capture is not a collaborator. The exposed `doubles` list is unchanged.
- **Regression oracle:** `test_repeated_patches_and_captured_output_are_not_excessive_mocking` and the negative control
  `test_four_distinct_replaced_collaborators_are_still_excessive_mocking` (both fail without the fix: the old count
  flagged the three-collaborator test too).

### AXF-DF-03 — a suite declared twice ran once with no trace of the second declaration (P3, FIXED)

- **Observed:** Derivanta's CI runs `discover -s scripts/tests` in two steps of one job. Assertiva ran it once, which is
  right, but nothing in the evidence said a second declaration existed, so a reader could not tell deduplication from
  omission.
- **Fix:** the plan entry keeps `also_declared_in` (one source per extra declaration), carried into the run's
  `declared_invocations` and the manifest's `parts`. A source names the workflow job, not the step.
- **Regression oracle:** `test_a_suite_declared_twice_runs_once_and_the_plan_says_where_else_it_was_declared`.

### AXF-DF-04 — survivors inside annotations could carry a "likely equivalent" hint (P3, PROPOSED, NOT IMPLEMENTED)

- **Observed:** 2 of the 14 surviving sites in run 3 were `|` → `+`/`*`/`//`/`&`/`^` inside `str | None` parameter
  annotations of a module with `from __future__ import annotations`: no runtime path evaluates them there.
- **Why not excluded automatically:** annotations are evaluated by `typing.get_type_hints`, dataclasses, pydantic and
  similar, where such a mutant raises; equivalence depends on the project, so the tool may hint, not decide.
- **Proposal:** mark a survivor whose mutated node lies in an annotation as `likely equivalent: annotation` in the
  survivor list, kept in the denominator until a reviewer records the equivalence.

### Run observation (not a defect)

The re-run after the new tests measured a 116 s baseline for a file that took 10 s in run 3 (machine noise), so its
estimate crossed the unauthorized 1 800 s limit and Assertiva planned without running
(`MUTATION_PLAN_REQUIRES_AUTHORIZATION`), with the reason. Declaring `--mutation-budget time=1h` ran it. The behavior
is the documented one; the per-mutant timeout (`3 × baseline + 5 s`) inherits the noise.

## 3. Contribution to the subject

| Signal | Classification | Outcome in Derivanta |
| --- | --- | --- |
| Five declared suites executed and counted per part | real, confirms CI scope | 325 tests pass in a copy; not proof that CI ran them |
| `TEST_SMELL_SIGNALS` EXCESSIVE_MOCKING ×5 | false positive (AXF-DF-02) | no test change |
| Coverage gap (`check_markdown_links.py` 0%) | real gap, found with the coverage step of the same dogfood | 13 tests added; 97% branch coverage; one real defect found and fixed (an angle-bracket destination with a space, valid CommonMark, was reported as broken) |
| `CI_SINGLE_OS` | true, low value for a documentation repository | none |
| `UNCLASSIFIED_VERIFICATION` (validator scripts) | true: the steps are repository scripts | none |
| Mutation sample (§4) | real: 9 of 18 survivors were test gaps | tests added; every non-equivalent sampled mutant detected in run 4 |

## 4. Mutation runs (3 and 4)

| Run | Tests | Outcome over the same 80 sampled mutants (seed 20261220, universe 904) |
| --- | --- | --- |
| 3 | `test_eval_review_batches.py` at `a6cb186` (14 tests) | 62 killed, 18 survived over 14 sites: 77.5 %, Wilson 95 % 67–85 % |
| 4 | the same file with tests written against the survivors (17 tests), run with nothing else on the machine | 71 killed, 9 survived, 0 timeouts: 88.75 %, 80–94 % |

Each of the 18 survivors was read in the source. The 9 killed in run 4 were real test gaps: batch numbering past the
first batch, an empty manifest, each malformed case shape on its own, per-severity tally counts, the frozen sampled
population, a zero draw, the procedure text and the bound's rounding. The 9 that survive run 4 are equivalent:
- four BitOr mutants in annotations, plus one more at line 323 (AXF-DF-04);
- `|` → `^` on two disjoint sets;
- JSON indentation;
- the bisection iteration count;
- `!=` → `is not` on small integers (CPython caching).

Assertiva's survivor list with the source line (`survivor_sites[].original`) made the reading fast. Its accounting
(population, sample, interval) was correct and the same across runs. An intermediate re-run made while another suite
loaded the machine gave 9 TIMEOUTs counted as detected, one of them on an annotation mutant that cannot change
behavior. It was discarded, and run 4 was repeated alone. The timeout-as-detected convention is shown separately, as
documented, but under load it inflates detection: a TIMEOUT on a mutant later read as equivalent is a signal worth
surfacing (folded into AXF-DF-04's proposal).

## 5. Raw report digests (SHA-256 prefix)

| Run | File | Digest |
| --- | --- | --- |
| 1 | `audit.json` | `9adc1a61c40a913a` |
| 2 | `audit.json` | `9b91b0edba2079b5` |
| 3 | `audit.json` | `e25cbec8de26b4f3` |
| 4 | `audit.json` | `7ed6655c79dccbfc` |
| discarded loaded re-run | `audit.json` | `acb576d70e240e96` |

## 6. Not done

- No independent review of the three fixes; the regression tests are the evidence.
- Local gate on Windows 10 (CPython 3.12.6): `ruff check .`, `scripts/validate_repo.py`, the fast suite (1 280 passed,
  8 skipped) and the integration/artifact suite (199 passed, 13 skipped; three failures were environmental and pass
  after installing `build` and pointing TMP/TEMP at a writable directory, as the CI image provides). Remote CI on the
  branch is reported in the pull request, not here.
- Mutation ran on one module (`eval_review_batches.py`) with a seeded sample, not on the whole gate code.
- The Derivanta CI workflow (owner-only) was not changed: its single job name `markdown-links` covers every step.
