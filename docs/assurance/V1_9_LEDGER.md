# v1.9.0 campaign ledger

Polyglot test intelligence and assurance: Go first, then the ecosystems that can be proven by running them. It continues
[V1_3_8_LEDGER](V1_3_8_LEDGER.md) and what PRs #63 to #90 integrated; nothing there was redone.

- **Baseline:** v1.8.2, `main` at `fe8287a`, no open issue or pull request.
- **Author and review:** one agent (Claude) wrote, tested and reviewed every change. That is not an independent review.
- **Host:** Windows 10, Python 3.12, 12 logical CPUs, shared with other work: wall-clock numbers of this machine are noisy.
- **States:** observed, reproduced, fixed, validated, integrated, published; `BLOCKED`, `PARTIAL`, `DEFERRED`, `NOT_RUN`.

## Go

The ground truth (`tests/fixtures/go-stock/GROUND_TRUTH.json`) was written before the reader and the runner existed.

| ID | What was checked | How | Result |
| --- | --- | --- | --- |
| G-01 | names of the tests read against `go/ast` | 14 public projects, 5,850 tests | no test missing, none invented |
| G-02 | what each of the 14 fixture tests proves | ground truth | all agree |
| G-03 | native run: a green root and a nested module that fails | Go 1.27.5, Windows; the fixture also in a Linux container | as the ground truth says |
| G-04 | 8 seeded faults against the original suite and a stronger one | negative controls through the engine, 16 runs | 16 of 16 as predicted: 7 survive the original suite, all 8 are caught by the stronger one |
| G-05 | build failure, panic, timeout, `TestMain` that exits, failing teardown, repeated names, no module offline, newer Go asked for, only skips | events recorded from Go 1.27.5 and the same projects run live | no case reads as a pass |
| G-06 | Gremlins 0.10.2 on `stock/stock.go` | run by the engine | original suite 11 caught, 7 missed, 4 not covered; stronger 16, 4, 2; a red suite is refused |
| G-07 | provisioning without Go on the machine | go.dev archive by sha256, `go mod download`, then the run | done; `go.mod` and `go.sum` of the project unchanged |

What the calibration on public projects changed in the reader: assertion libraries imported with a dot, methods of a helper
of another package of the project, two messages for one comparison, a check chosen by the row of a table, a check behind a
check, `recover()` followed by a failure, examples that return early.
