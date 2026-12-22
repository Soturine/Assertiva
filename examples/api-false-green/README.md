# API false green: a 201 is not a transfer

A synthetic transfer service (`bank/app.py`, standard library only, loopback port), its contract (`openapi.json`) and
six tests over real HTTP (`tests/test_transfers.py`). Two of them check the status only; each of the other four reads
back the effect of one rule. Each planted fault breaks one rule of `bank/app.py`:

| Planted fault | Status-only tests (`test_transfer_is_accepted`, `test_an_overdraft_is_refused`) | The test that reads the effect back |
| --- | --- | --- |
| persistence removed: the transfer is accepted, never applied | **PASS** (false green) | `test_transfer_moves_the_amount` FAIL |
| the target is credited twice the amount | **PASS** | `test_transfer_moves_the_amount` FAIL |
| the owner is not checked (`X-Owner`) | **PASS** | `test_another_owner_is_refused` FAIL |
| a repeated `Idempotency-Key` applies again | **PASS** | `test_a_repeated_key_applies_once` FAIL |
| the debit happens before the funds check and is not restored | **PASS** | `test_an_overdraft_leaves_the_balance` FAIL |

On the correct service all six pass (the control). The regression test `tests/test_api_false_green.py` of this
repository plants each fault in a copy and audits it through the engine (`--execute`, unittest, disposable copy) on
every run of the integration suite.

What Assertiva says before anything runs:

```bash
assertiva audit examples/api-false-green --output json
```

- `WEAK_ORACLE_SIGNAL` names the status-only tests, in every form of the same pair: Python, Hurl
  (`api/*.hurl`), Bruno (`api/bruno/*.bru`), Postman (`api/postman/transfers.postman_collection.json`) and Insomnia
  (`api/insomnia/transfers.insomnia.yaml`, v5);
- `API_OPERATION_NOT_EXERCISED` names `GET /transfers/{id}`: declared in `openapi.json`, called by no test request
  (matched by method and path against the literal requests of the tests and collections; INFERRED).

Assertiva reads the collections without running them. Run them against a running service with the project's own
command (`hurl --test --variable base=http://127.0.0.1:<port> --report-junit DIR`, `bru run --env-var base=... --reporter-junit FILE`,
`newman run ... -r junit`) and pass the JUnit output to `assertiva audit --test-results`.

Schemathesis (`st run openapi.json --url http://127.0.0.1:<port> --report junit --exclude-checks positive_data_acceptance`;
the service rejects some schema-valid requests by rule) passes this service with the persistence fault planted too: every
answer conforms to the document, and the amount still never moves. An oasdiff report (`oasdiff breaking OLD NEW -f json`)
goes to `assertiva audit --contract`: a breaking change is reported as a contract change, not as a failing test.

Whether a status-only check is enough is a contract question: a denied request can legitimately be checked by its
status alone. Here the contract is "the amount moves once, only for its owner, and a refusal changes nothing", which
only a read-back observes.
