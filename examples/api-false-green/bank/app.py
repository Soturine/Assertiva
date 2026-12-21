"""A synthetic transfer service (standard library only) for the API false-green demonstration.

POST /transfers {"from", "to", "amount"} -> 201 {"id"}; GET /accounts/<id> -> 200 {"id", "balance"}.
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
    next_id = 1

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
        transfer(self.store, data["from"], data["to"], amount)
        transfer_id, Handler.next_id = Handler.next_id, Handler.next_id + 1
        return self._send(201, {"id": transfer_id})

    def do_GET(self):  # noqa: N802
        account = self.path.removeprefix("/accounts/")
        if account not in self.store:
            return self._send(404, {"error": "not_found"})
        return self._send(200, {"id": account, "balance": str(self.store[account])})

    def log_message(self, *args):  # quiet test output
        pass


def serve():
    Handler.store, Handler.next_id = new_store(), 1
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"
