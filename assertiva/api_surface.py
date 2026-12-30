"""Declared API operations against the requests the tests make (AS-API-04, static part): which operations of an
OpenAPI or Swagger document no test calls.

The declared side is the project's own document (`openapi`/`swagger` at the top of a JSON or YAML file with `paths`).
The called side is what the test sources say literally: Hurl, Bruno and Postman requests, and, in Python, JavaScript
and JVM test files, a call such as `client.post("/transfers")`, `request(app).get('/x')`, MockMvc `get("/x")` or a
helper taking `"POST", "/transfers"`. A path parameter on either side (`{id}`, `{{id}}`, `${id}`, `:id`) matches any
one segment; a server or base-path prefix is accepted with or without it.

The result is INFERRED: a URL built at runtime, a generated client, or a call through a wrapper the patterns do not
know is not seen, so an operation listed may still be exercised. It is a lead for the agent, and it is emitted only
when the tests make at least one literal request (otherwise nothing was seen and nothing is claimed).
"""

from __future__ import annotations

import json
import os
import re
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

_METHODS = ("get", "put", "post", "delete", "options", "head", "patch", "trace")
_SKIP = {"node_modules", ".git", "build", "dist", "venv", ".venv", "__pycache__", "target", "site-packages"}
_SPEC_SUFFIXES = (".json", ".yaml", ".yml")
# A replacement field (`{order['id']}`, `${order["id"]}`) is one piece of the path, whatever it quotes. The three choices
# never overlap, so an unclosed brace costs no backtracking.
_URL = r"(?P<url>(?=/|https?://|\{|\$\{)(?:\{[^{}\n]*\}|\{(?![^{}\n]*\})|[^{'\"`])*)"
_CALL = re.compile(r"(?<![\w$])\.?(get|post|put|patch|delete|head|options)\s*\(\s*[fr]?(['\"`])" + _URL + r"\2",
                   re.I)
_PAIR = re.compile(r"(['\"])(GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)\1\s*,\s*[fr]?(['\"`])" + _URL + r"\3")
_PARAM = re.compile(r"^(?:\{\{?[^}]*\}?\}|\$\{[^}]*\}|:[A-Za-z_]\w*|<[^>]*>)$")


def spec_operations(root: str | Path) -> list[dict]:
    """[{file, method, path, prefix, title}] for every operation of every OpenAPI/Swagger document in the project."""
    import yaml

    root, out = Path(root), []
    for current, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in _SKIP and not d.startswith(".")]
        for name in files:
            path = Path(current) / name
            if not name.endswith(_SPEC_SUFFIXES) or path.stat().st_size > 5_000_000:
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            if not re.search(r"""(?:^|[{,])\s*["']?(?:openapi|swagger)["']?\s*:""", text, re.M):  # a minified JSON too
                continue
            try:
                data = json.loads(text) if name.endswith(".json") else yaml.safe_load(text)
            except (ValueError, yaml.YAMLError):
                continue
            if not isinstance(data, dict) or not ({"openapi", "swagger"} & set(data)) or not isinstance(data.get("paths"), dict):
                continue
            out += _operations(data, path.relative_to(root).as_posix())
    return out


def _operations(data: dict, rel: str) -> list[dict]:
    prefix, title = _prefix(data), _title(data)
    return [{"file": rel, "method": m.upper(), "path": str(route), "prefix": prefix, "title": title}
            for route, item in data["paths"].items() if isinstance(item, dict) for m in item if m in _METHODS]


def compare_previous(root: str | Path, evidence: dict, today: date | None = None) -> dict:
    """The operations of a previous API document that the project's documents of the same API no longer declare.

    The API is told by its title; a project with one API document needs no title to match only when either has none. A
    parameter's name and the server's address are not part of an operation. A removal announced with ``deprecated`` and
    whose ``x-sunset`` date passed (or that has none) is not breaking, as in oasdiff, but it is still a removal: the
    tests that call it are looked for all the same."""
    from .adapters.contracts import NOT_COMPARED, api_diff

    before, source = evidence["document"], evidence["source"]
    title = _title(before)
    declared = spec_operations(root)
    titles = {op["title"] for op in declared}
    same = [op for op in declared if op["title"] == title]
    if not same and len(titles) == 1 and (not title or titles == {""}):
        same = declared
    if not same:
        return {"source": source, "kind": "api-diff", "tool": "assertiva", "status": NOT_COMPARED, "changes": 0, "breaking": 0, "breaking_changes": [],
                "removed_operations": [], "reason": "no API document of the project has this title" if declared else "the project has no API document"}

    def key(op: dict) -> tuple:
        return op["method"], tuple("{}" if _PARAM.match(s) else s for s in _segments(op["path"]))

    current = {key(op) for op in same}
    changes = []
    for op in _operations(before, source):
        if key(op) in current:
            continue
        detail = before["paths"][op["path"]][op["method"].lower()]
        detail = detail if isinstance(detail, dict) else {}
        sunset = str(detail.get("x-sunset") or "")
        try:
            due = not sunset or date.fromisoformat(sunset[:10]) <= (today or date.today())
        except ValueError:
            due = False
        announced = detail.get("deprecated") is True and due
        changes.append({"rule": "operation-removed", "level": "INFO" if announced else "ERR", "operation": f"{op['method']} {op['path']}",
                        "text": "removed" + (", deprecated before" if detail.get("deprecated") is True else " without deprecation")
                                + (f", sunset {sunset[:30]}" if sunset else "")})
    item = api_diff(changes, source, tool="assertiva")
    item["removed_operations"] = sorted({c["operation"] for c in changes})
    item["compared_with"] = sorted({op["file"] for op in same})
    return item


def operation_names(root: str | Path) -> dict[str, str]:
    """`METHOD /path` -> the API document declaring it: how Schemathesis names each case of its JUnit report (no file is
    reported). An operation two documents declare is left out."""
    seen: dict[str, int] = {}
    out: dict[str, str] = {}
    for op in spec_operations(root):
        key = f"{op['method']} {op['path']}"
        seen[key] = seen.get(key, 0) + 1
        out[key] = op["file"]
    return {k: v for k, v in out.items() if seen[k] == 1}


def _prefix(data: dict) -> str:
    if data.get("basePath"):
        return str(data["basePath"]).rstrip("/")
    servers = data.get("servers")
    if isinstance(servers, list) and servers and isinstance(servers[0], dict):
        return urlsplit(str(servers[0].get("url", ""))).path.rstrip("/")
    return ""


def _title(data: dict) -> str:
    """The API a document names, without a version: `Orders API v2` and `orders api` are one contract at two moments."""
    info = data.get("info")
    title = str(info.get("title") or "") if isinstance(info, dict) else ""
    return " ".join(re.sub(r"\bv?\d+(?:\.\d+)*\b", " ", title.casefold()).split())


def _shared_folders(a: str, b: str) -> int:
    """How many leading folders two project files have in common."""
    return len(os.path.commonprefix([a.split("/")[:-1], b.split("/")[:-1]]))


def path_of(url: str) -> str | None:
    """The path a request URL names, without host, base variable, query or fragment; None when nothing is literal."""
    url = url.strip()
    url = re.sub(r"^(?:\{\{[^}]*\}\}|\$\{[^}]*\}|\{[A-Za-z_][\w.]*\})", "", url)  # {{base}}/x, ${base}/x, f"{base}/x"
    if re.match(r"^https?://", url):
        url = "/" + url.split("//", 1)[1].partition("/")[2]
    url = re.split(r"[?#]", url, maxsplit=1)[0]
    return url if url.startswith("/") else None


def _segments(path: str) -> list[str]:
    return [s for s in path.strip("/").split("/") if s]


def _matches(call: list[str], route: list[str]) -> bool:
    return len(call) == len(route) and all(c == r or _PARAM.match(c) or _PARAM.match(r) for c, r in zip(call, route))


def test_calls(root: str | Path, files: list[str]) -> list[dict]:
    """[{file, method, path}] of the literal requests in test source files and API collections."""
    from .adapters.api_collections import collection_requests
    from .adapters.hurl import entries, hurl_files

    root, out = Path(root), []
    for rel in sorted(set(files)):
        if rel.endswith((".hurl", ".bru", ".json")):
            continue
        try:
            text = (root / rel).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for match in [*_CALL.finditer(text), *_PAIR.finditer(text)]:
            method = (match.group(1) if match.re is _CALL else match.group(2)).upper()
            path = path_of(match.group("url"))
            if path:
                out.append({"file": rel, "method": method, "path": path})
    for path in hurl_files(root):
        rel = path.relative_to(root).as_posix()
        for entry in entries(path.read_text(encoding="utf-8", errors="replace")):
            if path_of(entry.url):
                out.append({"file": rel, "method": entry.method, "path": path_of(entry.url)})
    out += [{"file": f, "method": m, "path": path_of(u)} for f, m, u in collection_requests(root) if path_of(u)]
    return out


def removed_still_called(root: str | Path, test_files: list[str], contracts: list[dict]) -> list:
    """Q-API-03: operations an API document diff removes that a test request seen in the source still calls. Either
    the removal breaks these callers (and the consumers they stand for) or the tests exercise what no longer exists.
    The diff's paths carry no server prefix, so each project document's prefix is tried too. An oasdiff JUnit report
    names no operation and links nothing."""
    from .models import Finding

    removed = [(op, item["source"]) for item in contracts for op in item.get("removed_operations") or []]
    if not removed:
        return []
    prefixes = sorted({op["prefix"] for op in spec_operations(root) if op["prefix"]})
    calls = test_calls(root, test_files)
    rows = []
    for operation, source in removed:
        method, _, path = operation.partition(" ")
        routes = [_segments(path)] + [_segments(p + path) for p in prefixes]
        files = sorted({c["file"] for c in calls if c["method"] == method and any(_matches(_segments(c["path"]), r) for r in routes)})
        if files:
            rows.append({"operation": operation, "diff": source, "count": len(files), "tests": files[:20]})
    if not rows:
        return []
    return [Finding(
        "API_REMOVED_OPERATION_STILL_CALLED", "Tests still call operations that an API document diff removes.",
        {"count": len(rows), "operations": rows[:30], "basis": "INFERRED",
         "why": "matched by method and path against literal requests in test files and API collections; which of the two "
                "compared documents the project implements is not verified"},
        severity="medium",
        recommendation="If the removal ships, these tests (and the consumers they stand for) break: deprecate first or keep "
                       "the operation; if it already shipped, move the tests to what replaces it.")]


def surface(root: str | Path, test_files: list[str]) -> dict | None:
    """Declared operations, the ones a test calls, and the ones none does; None when there is no API document. An
    operation several documents declare (a previous contract kept beside the current one) counts once; the same path in
    documents that name different APIs is one operation of each. A call then counts for the document nearest to the test
    file, or for all of them when none is nearer."""
    declared = spec_operations(root)
    by_route: dict[tuple, dict[str, dict]] = {}
    for op in declared:
        by_route.setdefault((op["method"], op["prefix"] + op["path"]), {}).setdefault(op["title"], op)
    for services in by_route.values():
        if len(services) > 1:  # a document without a title does not say it is another service
            services.pop("", None)
    operations = [op for services in by_route.values() for op in services.values()]
    if not operations:
        return None
    calls = test_calls(root, test_files)
    exercised, missing = [], []
    for op in operations:
        routes = [_segments(op["path"])] + ([_segments(op["prefix"] + op["path"])] if op["prefix"] else [])
        hit = [c for c in calls if c["method"] == op["method"] and any(_matches(_segments(c["path"]), r) for r in routes)]
        rivals = [o["file"] for o in by_route[op["method"], op["prefix"] + op["path"]].values() if o is not op]
        hit = [c for c in hit if all(_shared_folders(c["file"], op["file"]) >= _shared_folders(c["file"], r) for r in rivals)]
        (exercised if hit else missing).append({**{k: op[k] for k in ("method", "path", "file")}, "shared": bool(rivals), "by": sorted({c["file"] for c in hit})[:5]})
    return {"documents": sorted({op["file"] for op in declared}), "operations": len(operations), "calls": len(calls),
            "exercised": exercised, "not_exercised": missing}


def findings(view: dict | None) -> list:
    from .models import Finding

    if not view or not view["calls"] or not view["not_exercised"]:
        return []
    listed = [f"{op['method']} {op['path']}" + (f" ({op['file']})" if op["shared"] else "") for op in view["not_exercised"]]
    return [Finding(
        "API_OPERATION_NOT_EXERCISED", "Some operations declared in the API document are called by no test request seen in the source.",
        {"documents": view["documents"], "operations": view["operations"], "exercised": len(view["exercised"]),
         "count": len(listed), "operations_not_exercised": listed[:30], "basis": "INFERRED",
         "why": "matched by method and path against literal requests in test files and API collections; a URL built at runtime, "
                "a generated client or an unknown wrapper is not seen, so a listed operation may still be called"},
        severity="info",
        recommendation="Add a test that calls each listed operation and checks its effect (not only its status), or record "
                       "why it is out of scope.")]
