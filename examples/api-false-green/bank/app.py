"""A synthetic transfer service (standard library only) for the API false-green demonstration.

POST /transfers {"from", "to", "amount"} with `X-Owner: <from>` -> 201 {"id"}; a repeated `Idempotency-Key` -> 200 with
the first id, applied once; another owner -> 403; an unknown account or a non-positive amount -> 422; more than the
balance -> 422 {"error": "insufficient_funds"}. GET /accounts/<id> -> 200 {"id", "balance"}; GET /transfers/<id> -> 200
{"id", "from", "to", "amount"} (declared in openapi.json, exercised by no test: the surface gap the audit reports).
`serve()` starts it on an ephemeral loopback port and returns (server, base_url). Nothing here reaches the network.
"""

from __future__ import annotations

import json
import threading
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

OPENING = {"a": Decimal("100"), "b": Decimal("0")}


def new_store() -> dict:
    return dict(OPENING)


def transfer(store: dict, source: str, target: str, amount: Decimal) -> None:
    store[source] -= amount
    store[target] += amount


class Handler(BaseHTTPRequestHandler):
    store: dict = {}
    transfers: dict = {}
    keys: dict = {}

    def _send(self, status: int, payload: dict) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):  # noqa: N802 (http.server's naming)
        if self.path != "/transfers":
            return self._send(404, {"error": "not_found"})
        data = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        amount = Decimal(str(data["amount"]))
        if amount <= 0 or data["from"] not in self.store or data["to"] not in self.store:
            return self._send(422, {"error": "invalid_transfer"})
        if self.headers.get("X-Owner") != data["from"]:
            return self._send(403, {"error": "not_owner"})
        key = self.headers.get("Idempotency-Key")
        if key in self.keys:
            return self._send(200, {"id": self.keys[key]})
        if amount > self.store[data["from"]]:
            return self._send(422, {"error": "insufficient_funds"})
        transfer(self.store, data["from"], data["to"], amount)
        transfer_id = len(self.transfers) + 1
        self.transfers[transfer_id] = {"id": transfer_id, "from": data["from"], "to": data["to"], "amount": str(amount)}
        if key:
            self.keys[key] = transfer_id
        return self._send(201, {"id": transfer_id})

    def do_GET(self):  # noqa: N802
        if self.path.startswith("/transfers/"):
            found = self.transfers.get(int(self.path.removeprefix("/transfers/") or 0))
            return self._send(200, found) if found else self._send(404, {"error": "not_found"})
        account = self.path.removeprefix("/accounts/")
        if account not in self.store:
            return self._send(404, {"error": "not_found"})
        return self._send(200, {"id": account, "balance": str(self.store[account])})

    def log_message(self, *args):  # quiet test output
        pass


def serve():
    Handler.store, Handler.transfers, Handler.keys = new_store(), {}, {}
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"
