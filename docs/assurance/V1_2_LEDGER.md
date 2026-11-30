# Assertiva 1.2 candidate — checkpoint ledger and resume instructions

Branch `integration/v1.2-adaptive-assurance` (from `main` `8ff4048e60a0252b5828c3f7e3db19763b4544c1`, the `v1.1.0` merge).
Per-item dispositions live in the [remediation ledger](REMEDIATION_1_2.md) (source of truth:
[REMEDIATION_1_2.json](REMEDIATION_1_2.json), rendered and checked by `python scripts/gap_matrix.py --check`). This page
records checkpoints, baseline, frozen criteria and how to resume. "1.2.0" is a direction, not a decided version: the
version is chosen after the compatibility review (CP7) and nothing is tagged or released without the owner.

## Resume

1. `git fetch && git switch integration/v1.2-adaptive-assurance` and read the last row of the checkpoint log below.
2. Local gates (Windows, CPython 3.12, project `.venv` from `constraints.txt` with cosmic-ray 8.7.0 and ruff 0.17.3):
   `ruff check .`, `python scripts/validate_repo.py`, `python scripts/gap_matrix.py --check`,
   `pytest -q -n auto -m "not integration and not artifact"`, `pytest -q -n auto -m "(integration or artifact) and not browser and not jvm"`.
3. Continue with the "next" of the last checkpoint. Reproducers for PR #14 are in
   [docs/dogfood/ftd-v2.6.0/reproducers](../dogfood/ftd-v2.6.0/reproducers/README.md); a 1.1.0 comparison tree is
   `git worktree add --detach <dir> 8ff4048`.

## CP0 — baseline (2026-11-30)

| Item | Observed |
| --- | --- |
| `main` = `origin/main` = tag `v1.1.0` target | `8ff4048`; working tree clean |
| Git identity | `Rafael Souza <64234795+Soturine@users.noreply.github.com>`; no AI trailer in any commit of this branch (checked per checkpoint with `git log main..HEAD --format='%an %ae %cn %(trailers)'`) |
| Open PRs | #14 (FTD v2.6.0 intake, `5423367`, 2 commits, docs only), #15 (draft, `a0e9fbc`, 3 commits, docs only). Both merged into this branch with history (`10e6498`, `b0ecbdb`); PR #15's three root files moved to [docs/dogfood/ecosystem-evolution/](../dogfood/ecosystem-evolution/ECOSYSTEM_EVOLUTION_PROPOSAL.md) with their PR #14 links made relative |
| Other branches | 13 historical remote branches, all merged or recorded in [V1_BRANCH_DISPOSITION](V1_BRANCH_DISPOSITION.md) / 1.1 readiness; none carries unmerged runtime work relevant here; none deleted |
| Tracked files | 738 (assertiva/ 26 089 lines of Python) |
| `ruff check .` | All checks passed |
| `scripts/validate_repo.py` | passed |
| Fast suite, global Python 3.12.10 (no cosmic-ray) | 1212 passed, 7 skipped, 148 s |
| Integration + artifact, global Python | 187 passed, 14 skipped, 606 s (Cosmic Ray tests skipped: tool absent) |
| Fast suite, `.venv` (CI constraints) | 1212 passed, 6 skipped, 151 s |
| Integration + artifact, `.venv` | 199 passed, 6 skipped, 753 s. Skips: POSIX signals/permissions (3), symbolic links not creatable here (4 across both runs), opt-in Gradle (4) and services (1) |
| Not run locally | `browser`, `jvm`, Gradle/services jobs (they run in CI); Linux and Python 3.11 (CI) |

Reproduced on `8ff4048` with the PR #14 synthetic reproducers (Cosmic Ray 8.7.0, the CI pin; the intake used 8.9.0):
AXF-FTD-01 (`MUTATION_RUN_NOT_COMPLETED`, file selection, import error), AXF-FTD-02 (7082 planned, `stage: budget`),
AXF-FTD-03 (`TEST_CLASS_COLLECTION_UNKNOWN tests/test_history.py::HistoryTransport`), and the incidental
`CI_PYTEST_NOT_OBSERVED` on stdlib-unittest projects without CI.

Reconciliation facts found in CP0/CP1 (details in the ledger):

- **ID collision:** PR #15's work packages `AX-E01..10` reuse a name the 0.10.0 gap matrix already gives to
  `AX-E01..06` (Derivanta cross-dogfood, other meaning). PR #15's are recorded as `PR15/AX-E01..10`, never renumbered.
- **AXF-DV-02 is AXF-05 surviving in another path:** 0.10.1 fixed root discovery of declared `-s` suites for the
  *execution* run (AXF-05); the *mutation* command still rebuilt `unittest discover` from the root. Derivanta round 2
  ([audit §10 and §12.5](https://github.com/Soturine/Derivanta/blob/7462c09/docs/audits/M0_2026_11_29_FULL_FRAMEWORK_AUDIT.md))
  shows exactly that: the execution ran the 5 declared suites, `--mutate` found 0 tests. Same root cause as AXF-FTD-01.
- **Same defect class in Django:** the execution run uses the declared `manage.py` path; 1.1.0's mutation command
  named `manage.py` at the root. pytest has no equivalent gap (both paths use pytest's own root configuration).
- **No PBD dogfood record exists in this repository** (only mentioned by PR #15); nothing to reconcile for it yet.
- Historical intakes (Derivanta M1–M3, VozNativa, DrawLab AG-*, TCC, 0.10.1 DG-*, V1/V1.1 dogfoods) are already
  dispositioned in their ledgers; the items that recur here are linked by `shared_root_cause_ids` (AXF-05, AXF-VN-01,
  DG-0101-12, IDEA-02, AG-11), not copied.

### Frozen acceptance criteria (before any remediation)

1. Each fixed item has a regression test that fails on `8ff4048` and passes on the candidate, plus a clean control.
2. The mutation baseline and every mutant use the execution run's runner context; zero tests is never a baseline and
   never a kill; baseline/import/infrastructure failures are never counted as detection.
3. No code path refuses a mutation run only because of its planned count, and no numeric ceiling replaces 300
   (PR #14 policy); every reduction of work is a named population with its rule; `not_run` is always visible.
4. Scores state numerator, denominator, scope and timeout convention; targeted/sampled/partial work never yields a
   module or project score; comparisons require comparable plans.
5. Existing contracts stay readable (older `audit.json` / `MutationRun` records load); additions are additive or
   documented in a migration note.
6. Q1–Q14 each get an explicit status with evidence; synthetic scale is labelled as such and never reported as real
   throughput; nothing large runs without authorization.
7. No gate is relaxed, no CI trigger changed, no AI attribution, no private data in fixtures, reports or commits.

## Checkpoint log

| CP | Input SHA | Scope | Result | Commit | Next |
| --- | --- | --- | --- | --- | --- |
| CP0 | `8ff4048` | baseline, branches/PRs, reproduction, ledger, frozen criteria | recorded above | this commit | CP2 |
| CP1/CP2a | `8ff4048` + PR #14/#15 | mutation runner context (AXF-FTD-01, AXF-DV-02, Django), imported-base resolution (AXF-FTD-03) | 14 + 6 new tests; fail-before on `8ff4048`: 2 of the 3 real-run tests fail as in the intakes, negative control passes on both. Missed at commit time: `tests/test_mutation_tools.py::test_cosmic_ray_runs_only_a_selected_unittest_file` (integration) pinned the old command and failed on `58579be`; corrected in CP2b | `58579be` | CP2b |
| CP2b | `58579be` | population accounting (`assertiva/mutation_accounting.py`), `MutationRun.plan` (additive), Cosmic Ray skipped results keep who skipped them, report JSON `accounting` and HTML line (EN/PT-BR) | 12 new tests; fast suite 1241 passed, 6 skipped | `f6613be` | CP3a |
| CP3a | `f6613be` | PR #14 policy for Cosmic Ray: `MAX_MUTANTS` removed; plan, estimate, authorization gate, plan only, scopes (lines, function, changed-since), seeded sample, budgets (time, mutants, workers; memory recorded), deterministic parallel shards, resumable sessions with stale refusal; findings `MUTATION_PLAN_REQUIRES_AUTHORIZATION`, `MUTATION_PLAN_ONLY` (EN/PT-BR); StrykerJS/PIT refuse the options; docs, CHANGELOG, [MIGRATION_V1_2](../MIGRATION_V1_2.md). The 1.0 invariant "no aggregate score key" caught an `accounting.score` key, renamed `detection` | 15 policy tests (real Cosmic Ray runs for Q1 small, Q2, Q3 function, Q4, Q5 time budget, Q6/Q7 stale); real pilot: 200 of the 7082 mutants with 1 and 4 workers, identical outcomes, exec 54 s vs 25 s per shard; batching the session markers cut that run from 131 s to 76 s; fast suite 1247 passed, 6 skipped; integration + artifact 204 passed, 12 skipped (6 more than the baseline: the worktree had no JS fixture `node_modules`; after `npm ci --ignore-scripts` as in CI, the Jest/Vitest/StrykerJS files ran 50 passed, 0 skipped); `test_mutation.py` malformed-report test pinned to each input's own diagnostic (AXF-DV-05 lesson) | `492937a` | CP4 |
| CP4a | `492937a` | test-of-tests on the new code with Assertiva's own engine: `--mutate assertiva/mutation_accounting.py` (689 mutants, 6 workers, COMPLETE; refused by 1.1.0's 300 cap). Found a circular oracle in my own tests (DG-12-04) and a mutation-evidence integrity defect (DG-12-03: Cosmic Ray records killed mutants as incompetent on Windows when pytest prints non-UTF-8; Assertiva had counted them as invalid). Both fixed | same population: 399 killed / 238 survived / 52 ERROR → 636 / 53 / 0; encoding regression fails on `8ff4048` for its own reason (0 KILLED) after a first fixture was caught failing for another (AXF-DV-02) | `496ee7d` | CP5a |
| CP5a | `496ee7d` | feedback and identity from the FTD intake: AXF-FTD-04 (one entry per id, relates_to, dry-run parity), AXF-FTD-05 (external complements), AXF-FTD-06 residual (declared Skill version, `assertiva identity --skill`, Portfolio WITHDRAWN/DUPLICATE_OF), AXF-FTD-07 (receipt link reasons, attach lines); references updated | 5 + 2 + 3 new tests; the 5 feedback tests fail on `8ff4048` for their intended reasons; fast suite 1273 passed, 6 skipped | `4c348a4` | CP4b |
| CP4b | `4c348a4` | evals/: 0 of 79 cases state an input the agent must accept (DG-12-05); CASE_SPEC clean-control and grader self-test rules; `semantic.py controls` (planted always-reject/always-accept/keyword-echo), `inventory`, and `record` admissibility (ADMISSIBLE only when the judge failed every planted response) | 4 new harness tests; no judge or agent run (budget not approved: NOT_RUN) | `36a3bad` | CP6 |
| CI | `d41b713` | PR #16 run 46504617465 on `4c348a4` failed on Windows: the CRLF identity test assumed an LF checkout (Windows CI uses core.autocrlf), the AXF-FTD-06 trap in the test itself; fixed by making both endings explicit (`d41b713`) | run 46505557462 on `d41b713`: validate, Python 3.11 and Windows success; full jobs skipped on pull requests by the existing policy | `d41b713` | - |
| CP6a | `d41b713` | dogfood on Derivanta `7462c09` (read-only `git archive` export, throwaway Git repo, nothing changed in Derivanta). 1.1.0: `validate.py` refused at budget (361 > 300); whole suite 0 tests. Candidate: 5 declared suites as context; `validate.py` 361 mutants all run, 307 killed / 54 survived, matching Derivanta's own native count and survivor region; `eval_relations.py` BLOCKED in the engine by a Git-state test that cannot pass in a copy without `.git` (Derivanta made its copy a Git repo by hand), now diagnosed (DG-12-06) | 1 new test (fails before the diagnostic, control runs) | `2457f6d` | CP6b |
| CP6b | `2457f6d` | dogfood on FTD `c8dfb7f` (v2.6.0 candidate; read-only export, project venv in the scratchpad with its requirements and Cosmic Ray 8.7.0): `reading.py` plans 2058 (as in the intake), full run estimated 16.8 h and changed lines 656 (4.2 h), so both stop for authorization; a seeded sample of 30 changed-line mutants ran (6 workers, 319 s): SAMPLED, 23/7, Wilson 0.59-0.88 for that scope. DG-12-07: `-X utf8` of FTD's declared command is not reproduced (both paths) | real runs only; no new test | `8505104` | CP6c |
| CP6c | `8505104` | research record [research/2026-11-30-v1.2-mutation-and-evaluation-assurance.md](../../research/2026-11-30-v1.2-mutation-and-evaluation-assurance.md): Cosmic Ray 8.7.0 and 8.9.0 read at source (the decode defect is in the latest release too; line filter single module; exec resumes pending work); the mutation suite passes with 8.9.0 as project interpreter (36 tests); carried mechanisms dispositioned; comparative agent qualification BLOCKED | 36 passed against 8.9.0 | `72425ac` | CP7 |
| CP7 | `72425ac` | every AX-E/AXF-DV item dispositioned (FIXED 12, PARTIAL 11, NOT_RUN 4, REPRODUCED-deferred 2, BLOCKED 1, DUPLICATE_OF 1, WITHDRAWN 1); [readiness](V1_2_RELEASE_READINESS.md) with the 1.2.0 (minor) recommendation; STATUS and ROADMAP | final local: gates pass, fast suite 1277 passed, 6 skipped; integration and the PR/main CI in the PR #16 record | this commit | merge PR #16 when CI is green; tag/release only with the owner |

## Feedback for sibling projects (recorded here, not filed; their owners decide)

| Project | Observation (reproducible from the commands above) | Suggestion |
| --- | --- | --- |
| FTD (`c8dfb7f`) | a seeded sample of 30 of the 656 mutants on lines changed in v2.6.0 in `scripts/reading.py`, run against `tests/test_ingestion.py` and `tests/test_native_first.py`, left 7 survivors: lines 132 and 333 (`or` → `and`), 417 (`==` → `is`, possibly equivalent), 455 (`\|` → `-`), 841 and 848 (`+` → `**`, `<<`, `\|`) | review whether those lines' behaviour is asserted elsewhere in the suite before adding tests; the sample is an estimate for those lines with those two test files, not FTD's score |
| Derivanta (`7462c09`) | `benchmarks/agent-workflows/validate.py`: 54 of 361 survive (same as the audit's own count), lines ~150-189; `scripts/tests/test_eval_relations.py::test_live_corpus_identity_comes_from_git` needs a Git repository, so engine-run mutation of `eval_relations.py` needs a selection without it | the survivor region is the one the audit already recorded as residual; consider isolating the Git test in its own module so the rest can be mutated in a copy |
| Cosmic Ray (upstream, 8.7.0) | `testing.run_tests` decodes test stdout as UTF-8 and returns `incompetent` when that raises, also on the killed branch (Windows console output) | decode with `errors="replace"` or keep bytes; a crash while reading output is not the mutant's incompetence |
