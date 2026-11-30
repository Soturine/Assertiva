# Migrating from 1.1 to the 1.2 candidate

Nothing a 1.1 user runs today stops working: commands, report version (`report_version` "1") and the dogfood and
context schemas are unchanged. The changes below are additive, except the ones marked **changed** or **removed**.

## Mutation runs

| What | 1.1.0 | 1.2 candidate |
| --- | --- | --- |
| Planned count over 300 (Cosmic Ray) | refused, `stage: budget`, no mutant run | **removed**: planned, estimated, run when authorized or shaped by scope/sample/budget; a run estimated over 30 min without authorization stops at `stage: authorization` (finding `MUTATION_PLAN_REQUIRES_AUTHORIZATION`) |
| `cosmic_ray.MAX_MUTANTS`, `config.max_mutants` | present | **removed** |
| New options (audit) | — | `--mutation-plan-only`, `--mutation-authorize full`, `--mutation-budget`, `--mutation-scope`, `--mutation-sample` + `--mutation-seed`, `--mutation-session`; StrykerJS and PIT refuse them (`stage: policy`) |
| Test command of the baseline and mutants | rebuilt from the project root (`unittest discover`, dotted modules, `manage.py` at the root) | **changed**: the execution run's runner context. Recorded in `config.runner_context` (parts, import path entries, basis DECLARED/INFERRED/DEFAULT); `config.test_command` names the plan runner when several parts or an import path entry are needed |
| Per-mutant timeout | 60 s | **changed**: `max(60 s, 3 × baseline + 5 s)`, with `config.timeout_basis` |
| `MutationRun.plan` | — | added (universe, scope rules, sample, estimate, authorization, plan and state digests, session, capabilities); empty for imported reports and older records, which still load |
| Report, per mutation run | counts, survivors… | adds `plan` and `accounting` (populations, selection, completion, mode, `detection` with numerator, denominator, timeout convention; `bounds` instead of a rate when work is missing) |
| Cosmic Ray `skipped` results | `IGNORED` | still `IGNORED` for filters (now with the rule in `status_reason`); Assertiva's own markers become `UNKNOWN` with `not sampled` or `not run: <why>` |

A consumer that compared two runs' detection should call `mutation_accounting.not_comparable(a, b)` first: runs with
another selection, scope rule, sample design, tool, operators or runner, and any PARTIAL run, are not comparable.

## Static inventory

`TEST_CLASS_COLLECTION_UNKNOWN` follows a base imported from a project module (bounded); fewer helper doubles are
listed. A class whose base cannot be resolved is still listed.

## Feedback, receipts and identity

| What | 1.1.0 | 1.2 candidate |
| --- | --- | --- |
| Repeated feedback ids in one dogfood file | written twice | **changed**: one entry with `occurrences_in_run`; `relates_to` links (additive field, accepted on import) |
| `import-feedback` plan for a repeated id | dry run `CREATE` twice; import `SKIP_ALREADY_IMPORTED` | **changed**: `SKIP_DUPLICATE_IN_REPORT` in both |
| External tests/mutation/coverage run on an executed stack | feedback `UNSUPPORTED` / `capability_gap` | **changed**: mechanical observation `external_complement` |
| Portfolio states | … `REOPENED`, `REGRESSION` | adds `WITHDRAWN`, `DUPLICATE_OF` (`--duplicate-of`) |
| Receipts | `link` | adds `link_reasons` |
| Cosmic Ray tool traceback in a result | `ERROR` (invalid mutant) | **changed**: `UNKNOWN`, `not run: the tool failed while evaluating this mutant (…)` |
| CLI | — | `assertiva identity [--skill DIR]` |
