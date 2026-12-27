# Proof of protection: audit, a gap, a stronger test, the gain proven

A reproducible walk-through on `tests/fixtures/protection-demo`, the same flow `tests/test_proof_of_protection.py`
runs through the CLI. It shows what 0.8.0 adds: Assertiva runs a native mutation tool on the states it measures and
reports, for a candidate test change, which deliberate breaks the baseline missed and the candidate now detects —
not a coverage percentage and not a test count.

## The project

`pricing.discount_cents(total_cents, member)` gives members 10 % of orders of 100.00 or more, rounded down to whole
cents. Its test checks only that the result exists:

```python
def test_member_gets_a_discount():
    assert discount_cents(15000, True) is not None
```

## Prerequisites

The project's environment needs pytest and Cosmic Ray (`pip install pytest cosmic-ray` in the interpreter the tests
run with). Assertiva does not install either; without Cosmic Ray, `--mutate` is BLOCKED with that reason.

## 1. Audit: the gap, and what the suite misses

```
assertiva audit protection-demo --execute --python <that interpreter> --mutate pricing.py
```

- the engine reports a weak-oracle signal on `test_member_gets_a_discount` (existence only);
- Cosmic Ray, run on a disposable copy, mutates `pricing.py` 24 times; the suite detects 4 and **20 survive**
  (`total_cents // 10` → `* 10`, `>= 10000` → `> 10000`, `10000` → `10001`, …). The run is tied to the audited state
  by the sources and tests it saw.

## 2. Improve: a stronger test, written only in the candidate workspace

```
assertiva improve protection-demo --python <interpreter>          # baseline measured, workspace created
```

Write `strengthened/test_pricing.py` into the candidate workspace as `tests/test_pricing.py`: exact values, the
inclusive threshold (10000 and 9999) and the rounding (10005 → 1000).

## 3. Qualification: the same breaks on both states

```
assertiva improve protection-demo --python <interpreter> --mutate pricing.py --negative-controls negative-controls.json
```

Observed on 2026-10-19 (Cosmic Ray 8.7.0; Python 3.12 on Windows 11 and on Debian bookworm), commit `5fe2124`:

| | Baseline | Candidate |
| --- | --- | --- |
| Mutants of `pricing.py` | 4 detected, 20 survived | 24 detected |
| Negative control `threshold-exclusive` (`>=` → `>`) | survived | detected by `test_the_threshold_is_inclusive` |

`candidate_qualification.protection` lists 21 gained breaks (20 mutants and the control), 0 lost and 0 still
undetected; the fault-sensitivity check passes with "protection gained", and the improve page shows the
**Protection the candidate adds** panel. Nothing is applied until the change id is approved; the project is unchanged.

A candidate that weakens the tests instead (only the existence check left) fails the same check with
`PROTECTION_LOST`, naming the mutants the baseline detected and the candidate no longer does.

## What this proves, and what it does not

- It proves that, for these 24 mutants of this file and this deliberate break, the candidate's tests fail where the
  baseline's passed, on the same code, both runs executed by Assertiva.
- Cosmic Ray runs the whole test command per mutant and records no killing test, so a gained mutant is attributed to
  "the candidate's tests" and the changed files, not to one test; negative controls do name the detecting test.
  StrykerJS and PIT record every detecting test (below), so their gains are attributed to the named tests.
- Mutants outside the named files, equivalent mutants and behaviors no operator changes are not covered; a mutant the
  candidate still misses keeps the check from passing.
- An imported mutation report proves no difference: only runs executed and tied on both states are compared.

## The same flow on JavaScript and Java (0.9.0)

The same pricing rule, with the same weak test, in two more stacks. `--mutate` chooses the tool that fits each
project (StrykerJS for a Jest project, PIT for a Maven build that declares it); the project's installed tool is used,
never one Assertiva installs. Both tools record every detecting test, so each gained mutant names the tests that
detect it. Run by `tests/test_mutation_tools.py` and `tests/test_pit.py` (CI java job); numbers observed on
2026-10-19.

| | `tests/fixtures/js-stryker` (StrykerJS 10.0.0, Jest) | `tests/fixtures/java-pit` (PIT 1.30.0, JUnit 5, Maven offline) |
| --- | --- | --- |
| Weak test | `expect(discountCents(15000, true)).toBeDefined()` | `assertTrue(Pricing.discountCents(15000, true) >= 0)` |
| Baseline | 4 detected, 6 survived | 1 detected, 4 survived |
| Candidate (`strengthened/`) | 10 detected | 5 detected |
| Protection | 6 gained, 0 lost, 0 still undetected | 4 gained, 0 lost, 0 still undetected |
| Detected by | `the threshold is inclusive`, with `member gets a discount` and `the discount rounds down to whole cents` on some | `PricingTest.theThresholdIsInclusive`, with `PricingTest.memberGetsADiscount` on some |

```
assertiva audit <project> --execute --mutate src/pricing.js
assertiva improve <project>                      # write the stronger test in the candidate workspace
assertiva improve <project> --mutate src/pricing.js
```

The audit also lists, for each survivor of a run tied to the state, the original line and the change
(`survivor_sites`), and the effectiveness view's mutation contribution names, per test, the mutants it detects; with
these complete matrices it also shows which tests detect only mutants another test detects (`subsumed`). That is
evidence on the known mutants, not a reason to remove a test.

## Go, from the files to the gain (1.9.0)

`tests/fixtures/go-stock` keeps the inventory of a made-up shop: a tenant in every item, a discount from ten units, one
sale per key and a nested module with a failing test. Its suite is weak on purpose; `tests/fixtures/go-stock-stronger`
holds the stronger tests, and `GROUND_TRUTH.json` says what every test proves, written before the reader existed.

```
assertiva audit go-stock                                         # static: no Go needed
assertiva audit go-stock --execute --mutate stock/stock.go       # Go and Gremlins, already installed
```

- the static audit names the tests that check only that no error came back, only that something exists, or nothing;
- the run is **FAIL** although `go test ./...` at the root is green: the nested module `legacy` has its own `go.mod` and
  its own result, which the root command never reaches;
- Gremlins still runs, because the suite of the module it mutates is green; with that suite red it would be refused.

With the stronger tests copied to the workspace that `assertiva improve go-stock` creates, `assertiva improve go-stock --mutate stock/stock.go` compares the same
mutants on both states (Go 1.27.5, Gremlins 0.10.2, Windows, 2026-12-27):

| Mutants of `stock/stock.go` | Baseline | Candidate |
| --- | --- | --- |
| Detected | 11 | 16 |
| Survived | 7 | 4 |
| Not covered by any test | 4 | 2 |

Protection: 5 gained, 0 lost, 6 still undetected, so the check says **needs attention** and not success. The behaviors that
matter are shown apart, by eight faults put in the code (tenant isolation, the discount limit, the repeated key, the stock
given back when the ledger fails and others): 7 pass unnoticed under the original suite, all 8 are detected by the
stronger one. A race and a fuzz target are the agent's to run (`go test -race`, `go test -fuzz`): the engine reads the
fuzz seeds and recognizes both commands in CI, and never counts them as done.

## A fault in a package of the same repository (1.9.0)

A monorepo's own package reaches the tests through `node_modules`, where it is a link. Until 1.8.2 that link led a
disposable copy back to the original sources, so a fault put in the copy passed and the control said that the tests missed
it. The tests are in `tests/test_installed_links.py`; the same project, with a fault in `packages/core/index.js`:

| | 1.8.2 | 1.9.0 |
| --- | --- | --- |
| package imported from its sources | survived (false) | detected by the test |
| package imported as it was built (`dist`) | survived (false) | `INVALID`: the build does not follow the sources |
