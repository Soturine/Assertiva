# Contributing

Keep Assertiva provider-neutral and evidence-driven.

Before adding a rule or integration:
1. identify the failure mode/problem;
2. determine whether it is reusable;
3. separate stable semantics from mutable tool behavior;
4. keep mutable versions/tool facts in dated research/adapters;
5. add or update an eval for consequential behavioral changes;
6. do not claim executable capability without implementation and tests.

## Fixes found while using Assertiva elsewhere

Follow [references/UPSTREAM_MAINTENANCE.md](references/UPSTREAM_MAINTENANCE.md): who authorizes, how to reproduce and route, what may be merged at each risk level, and when to stop.

## Validation levels

Validate in proportion to the change: targeted tests for the code touched and the fast suite (`pytest -m "not integration and not artifact"`) while developing; the full suite (`pytest -n auto`) at block gates; the runtime self-qualification (CI `workflow_dispatch` or a `v*` tag: the installed wheel audits this repository and qualifies its own wheel on the fast/core suite) when closing a milestone or changing how qualification itself works. Semantic Skill evaluation is separate (`evals/README.md`).

CI tool versions are pinned in `constraints.txt`; bump them deliberately in their own commit.

## Main branch

Recommended (not configured by tooling, it is an owner decision): protect `main` by requiring the `validate` and `Python 3.11 compatibility` checks. Direct pushes by the owner keep working unless admins are included in the rule.
