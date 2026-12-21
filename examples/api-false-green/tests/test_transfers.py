"""Two tests of the same operation over real HTTP (loopback). Both pass on the correct service.

`test_transfer_is_accepted` checks the status only; `test_transfer_moves_the_amount` reads both balances back. With
the persistence step removed from `bank/app.py` (the planted fault), the first stays green and the second fails.
"""

import json
import unittest
import urllib.request

from bank.app import serve


def call(base, method, path, payload=None):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = urllib.request.Request(base + path, data=data, method=method, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=5) as response:
        return response.status, json.loads(response.read())


class TransferTests(unittest.TestCase):
    def setUp(self):
        self.server, self.base = serve()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def test_transfer_is_accepted(self):
        status, _ = call(self.base, "POST", "/transfers", {"from": "a", "to": "b", "amount": "30"})
        assert status == 201

    def test_transfer_moves_the_amount(self):
        status, _ = call(self.base, "POST", "/transfers", {"from": "a", "to": "b", "amount": "30"})
        assert status == 201
        assert call(self.base, "GET", "/accounts/a")[1]["balance"] == "70"
        assert call(self.base, "GET", "/accounts/b")[1]["balance"] == "30"
