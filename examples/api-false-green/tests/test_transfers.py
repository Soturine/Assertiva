"""Tests of the transfer service over real HTTP (loopback). All pass on the correct service.

Each planted fault in `tests/test_api_false_green.py` (the Assertiva repository) breaks one rule of `bank/app.py`; the
status-only tests stay green under every one of them, and the test that reads the effect back fails:

- `test_transfer_is_accepted`, `test_an_overdraft_is_refused`: status only;
- `test_transfer_moves_the_amount`: both balances read back (persistence, amount);
- `test_another_owner_is_refused`: 403 and the balance unchanged (authorization);
- `test_a_repeated_key_applies_once`: same id, applied once (idempotency);
- `test_an_overdraft_leaves_the_balance`: 422 and the balance unchanged (state after rejection).
"""

import json
import unittest
import urllib.error
import urllib.request

from bank.app import serve


def call(base, method, path, payload=None, headers=None):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = urllib.request.Request(base + path, data=data, method=method,
                                     headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read())


def pay(base, amount="30", owner="a", key=None):
    headers = {"X-Owner": owner, **({"Idempotency-Key": key} if key else {})}
    return call(base, "POST", "/transfers", {"from": "a", "to": "b", "amount": amount}, headers)


def balance(base, account):
    return call(base, "GET", f"/accounts/{account}")[1]["balance"]


class TransferTests(unittest.TestCase):
    def setUp(self):
        self.server, self.base = serve()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def test_transfer_is_accepted(self):
        status, _ = pay(self.base)
        assert status == 201

    def test_transfer_moves_the_amount(self):
        status, _ = pay(self.base)
        assert status == 201
        assert balance(self.base, "a") == "70"
        assert balance(self.base, "b") == "30"

    def test_another_owner_is_refused(self):
        status, body = pay(self.base, owner="b")
        assert status == 403 and body["error"] == "not_owner"
        assert balance(self.base, "a") == "100"

    def test_a_repeated_key_applies_once(self):
        first, again = pay(self.base, key="k-1"), pay(self.base, key="k-1")
        assert again[1]["id"] == first[1]["id"]
        assert balance(self.base, "a") == "70"

    def test_an_overdraft_is_refused(self):
        status, _ = pay(self.base, amount="500")
        assert status == 422

    def test_an_overdraft_leaves_the_balance(self):
        status, body = pay(self.base, amount="500")
        assert status == 422 and body["error"] == "insufficient_funds"
        assert balance(self.base, "a") == "100"
