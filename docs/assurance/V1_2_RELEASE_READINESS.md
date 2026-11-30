# Assertiva 1.2.0 — readiness

Branch `integration/v1.2-adaptive-assurance`, PR #16 (into `main`). Baseline `v1.1.0` = `8ff4048`. This is a readiness
record. The owner chose 1.2.0 on 2026-11-30 after the merge of PR #16 (`1a4af2d`); the tag and the GitHub Release are
published only with the owner's confirmation and after `main`'s CI.
Per-item evidence: [REMEDIATION_1_2](REMEDIATION_1_2.md); checkpoints and commands: [V1_2_LEDGER](V1_2_LEDGER.md);
contract changes: [MIGRATION_V1_2](../MIGRATION_V1_2.md); research: [2026-11-30 record](../../research/2026-11-30-v1.2-mutation-and-evaluation-assurance.md).

## Version recommendation

**1.2.0 (minor).** The CLI, report version and schemas stay compatible: new options, findings, states and report fields
are additive, and 1.1.0 records load. Behaviour that changes on purpose is listed in the migration note: the mutation
command follows the execution run's runner context, the 300-mutant refusal is gone (a run over the estimate threshold
stops for authorization instead), a tool crash is not run instead of an invalid mutant, duplicate feedback is merged.
The removed Python constant `cosmic_ray.MAX_MUTANTS` was internal. The pyproject version and `SKILL.md`'s declared
version are `1.2.0`, kept equal by a test.

## What the candidate delivers (qualified)

| Area | Items | Evidence level |
| --- | --- | --- |
| Runner context for mutation | AXF-FTD-01, AXF-DV-02, DG-12-01 (Django), DG-12-06 (missing `.git` named) | fail-before tests on `8ff4048`; real re-runs on FTD `c8dfb7f` and Derivanta `7462c09` |
| Adaptive mutation policy, no fixed ceiling | AXF-FTD-02, AXF-DV-01; Q2, Q4, Q9 PASS; Q1, Q3, Q5-Q8, Q10, Q11, Q13, Q14 PARTIAL; Q12 NOT_RUN | Cosmic Ray end to end with 8.7.0 (CI pin) and 8.9.0; real: Derivanta 361 mutants (54 survivors, as its audit measured), FTD 2058 planned and a 30-mutant seeded sample; the authorized full 7082-mutant run was **not** executed |
| Mutation evidence integrity | DG-12-03 (killed mutants counted invalid on Windows), DG-12-04 (circular oracle in new tests) | self-mutation of the accounting module: 238 → 53 survivors, 0 tool errors, same 689-mutant population |
| Evaluation assurance | DG-12-05 (0 of 79 eval cases with a clean control; grader self-test before agent verdicts count) | instrument and tests; no judge or agent run |
| Feedback, receipts, identity | AXF-FTD-03, -04, -05, -06 (residual; claim stays withdrawn), -07 | fail-before tests on `8ff4048` |

## Not done, blocked or deferred (each with its reason in the ledger)

- **Agent and judge runs** (grader self-test execution, trigger/activation, competent-agent comparison, PR15/AX-E10):
  BLOCKED — no approved eval budget and no host where oracles are unreachable.
- **Authorized full 7082-mutant run** (Q1 at full scale) and the full FTD `reading.py` run (about 16.8 h estimated):
  not run; they need the owner's go-ahead. No throughput at full scale is claimed.
- **StrykerJS and PIT** keep fixed concurrency/threads and a 3600 s wall limit and refuse the new options; incremental
  reuse across states (Q6) is not implemented (a changed test refuses the session); external sharding is not offered.
- **No gate consumes `not_comparable` yet** (improve deltas, `--fail-on`); accounting already marks the runs.
- `improve --mutate` has no policy options: a target estimated over 30 minutes stops at `authorization` there (1.1.0
  refused it at 300 planned mutants).
- Documents (PR15/AX-E03), other stacks (AX-E04), interoperability (AX-E06, AXF-DV-07): unchanged, NOT_RUN.
- DG-12-02 (`CI_PYTEST_NOT_OBSERVED` on unittest-only projects) and DG-12-07 (declared `-X utf8` not reproduced):
  reproduced, deferred.
- Independent review: none beyond tool evidence and the author's own review; reviewers of the same model family were
  not used for this candidate.

## Gates

Local (Windows 11, CPython 3.12.10, project `.venv` from `constraints.txt`), per checkpoint and on the final SHA, are in
the ledger. Remote: PR #16 runs (validate on Linux 3.12, Python 3.11, Windows) — see the ledger's CI rows. The full
qualification (integration and artifact suites on Linux, browser, JVM, Gradle, services, runtime self-qualification)
runs on `main` and on dispatch by the existing policy.
