"""A synthetic transfer service (standard library only) for the API false-green demonstration.

POST /transfers {"from", "to", "amount"} with `X-Owner: <from>` -> 201 {"id"}; a repeated `Idempotency-Key` -> 200 with
the first id, applied once; another owner -> 403; an unknown account or a non-positive amount -> 422; more than the
balance -> 422 {"error": "insufficient_funds"}; a body that is not such an object -> 422; a method no path
declares -> 405. GET /accounts/<id> -> 200 {"id", "balance"}; GET /transfers/<id> -> 200
{"id", "from", "to", "amount"} (declared in openapi.json, exercised by no test: the surface gap the audit reports).
`serve()` starts it on an ephemeral loopback port and returns (server, base_url). Nothing here reaches the network.
"""

from __future__ import annotations

import json
import threading
from decimal import Decimal, InvalidOperation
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

    def _send(self, status: int, payload: dict, allow: str | None = None) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        if allow:
            self.send_header("Allow", allow)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):  # noqa: N802 (http.server's naming)
        if self.path != "/transfers":
            return self._not_allowed()
        try:
            data = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
            amount = Decimal(str(data["amount"]))
            valid = amount.is_finite() and amount > 0 and data["from"] in self.store and data["to"] in self.store
        except (ValueError, TypeError, KeyError, InvalidOperation):
            valid = False
        if not valid:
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
        if self.path == "/transfers":
            return self._not_allowed()
        if self.path.startswith("/transfers/"):
            tail = self.path.removeprefix("/transfers/")
            found = self.transfers.get(int(tail)) if tail.isdigit() else None
            return self._send(200, found) if found else self._send(404, {"error": "not_found"})
        account = self.path.removeprefix("/accounts/")
        if account not in self.store:
            return self._send(404, {"error": "not_found"})
        return self._send(200, {"id": account, "balance": str(self.store[account])})

    def _not_allowed(self):  # 405 with the methods openapi.json declares for the path (Schemathesis checks both)
        self._send(405, {"error": "method_not_allowed"}, allow="POST" if self.path == "/transfers" else "GET")

    do_PUT = do_PATCH = do_DELETE = do_OPTIONS = do_TRACE = do_HEAD = do_QUERY = _not_allowed

    def log_message(self, *args):  # quiet test output
        pass


def serve():
    Handler.store, Handler.transfers, Handler.keys = new_store(), {}, {}
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"
