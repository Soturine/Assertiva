# API false green: a 201 is not a transfer

A synthetic transfer service (`bank/app.py`, standard library only, loopback port) and two tests of the same operation
over real HTTP (`tests/test_transfers.py`):

| Test | Checks | Correct service | Persistence removed (planted fault) |
| --- | --- | --- | --- |
| `test_transfer_is_accepted` | status 201 | PASS | **PASS** (false green) |
| `test_transfer_moves_the_amount` | status 201 and both balances read back | PASS | FAIL |

What Assertiva says, statically and from a native run:

```bash
assertiva audit examples/api-false-green --execute --output json
```

- `WEAK_ORACLE_SIGNAL` names `test_transfer_is_accepted` (`HTTP_STATUS_ONLY`): its only check is the status;
- the `--execute` run (unittest, in a disposable copy) gives per-test outcomes.

To see the false green, remove the line `transfer(self.store, data["from"], data["to"], amount)` from a copy of
`bank/app.py` and audit the copy: the status-only test stays green, the read-back test fails. The regression test
`tests/test_api_false_green.py` of this repository does exactly that, through the engine, on every run of the
integration suite.

`api/transfer_accepted.hurl` and `api/transfer_moves_amount.hurl` are the same pair as a Hurl collection (status only, then a read-back). Assertiva reads it
(`test_effectiveness.languages.hurl`) without running it; run it with `hurl --test --variable base=http://127.0.0.1:<port>`
against a running service and pass `--report-junit` output to `assertiva audit --test-results`.

Whether a status-only check is enough is a contract question: a denied request can legitimately be checked by its
status alone. Here the contract is "the amount moves", which only a read-back observes.
