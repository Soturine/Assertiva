"""Bruno, Postman and Insomnia collections (AS-API-01/02): requests, oracle facts and target policy, read from the files.

Nothing here runs a collection or sends a request. The facts use the shared oracle vocabulary, as the Hurl reader does
(``assertiva.adapters.hurl``): a checked status is STATUS_ONLY, a presence or type predicate is EXISTENCE, a compared
value is VALUE.

- Bruno (`.bru`, one request per file): the `assert` block (`res.status: eq 201`; `eq` is the default operator; a
  line starting with `~` is disabled) and the JavaScript `tests` block. `collection.bru`, `folder.bru` and environment
  files hold no request and are skipped.
- Postman (collection format v2.x, JSON with `info.schema` on schema.getpostman.com): one fact per request; its `test`
  scripts, and those of every folder and of the collection above it (Postman runs them for each request below).
- Insomnia: the v5 YAML file (`type: collection.insomnia.rest/5.x`; folders nest requests under `children`) and the
  v4 export (`_type: export`, `__export_format: 4`; resources linked by `parentId`). A request's `afterResponse`
  script, with those of its folders and of the collection (Insomnia runs them for each request below), and in v4 the
  legacy `unit_test` resources that name the request.

Test scripts are read as text, one check per `expect(...)`/`pm.response.to...`/`insomnia.response.to...` statement: a helper that wraps the
assertions, or a check built at runtime, is not followed (the limit says so). The project or CI runs the collection
(`bru run --reporter-junit`, `newman run -r junit`); the JUnit report is read with ``--test-results``.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from assertiva.effectiveness import TestFacts

from .hurl import _SKIP_DIRS, _host, _loopback

LIMITS = [
    "Bruno, Postman and Insomnia collections are read from the files, not executed by Assertiva: run them with the "
    "project's own command (bru run --reporter-junit FILE, newman run -r junit, inso run collection --output FILE) and "
    "pass the report with --test-results",
    "test scripts are read as text: an assertion inside a helper function, or built at runtime, is not attributed",
    "variables ({{name}}) are not resolved: a templated host or value is unknown, never guessed",
]

_BRU_METHODS = ("get", "post", "put", "patch", "delete", "head", "options", "connect", "trace")
_BRU_SKIP = {"collection.bru", "folder.bru"}
_BRU_EXISTENCE = {"isDefined", "isUndefined", "isNull", "isEmpty", "isNotEmpty", "isString", "isNumber", "isBoolean", "isArray",
                  "isJson", "isTruthy", "isFalsy"}
_STATUS_TO = re.compile(r"(?:pm|insomnia)\.response\.to\.(?:not\.)?(?:have\.status|be\.(?:ok|success|info|redirection|clientError|serverError|error|"
                        r"accepted|badRequest|unauthorized|forbidden|notFound|rateLimited))\b")
_STATUS_SUBJECT = re.compile(r"expect\(\s*(?:(?:pm|insomnia)\.response\.(?:code|status)|res\.(?:status|getStatus\(\))|res\.statusCode|"
                             r"response\d*\.(?:status|statusCode|code))\s*\)")
_EXISTENCE_JS = re.compile(r"\.(?:exist|undefined|null|empty|ok)\b(?!\s*\()|\.(?:an?|jsonSchema|instanceOf|instanceof)\s*\(|"
                           r"\.(?:property|header|jsonBody|keys)\(\s*(['\"`])[^'\"`]*\1\s*\)")
_CHECK = re.compile(r"\bexpect\s*\(|(?:pm|insomnia)\.response\.to\.|\bassert\.\w+\s*\(")


@dataclass
class Request:
    name: str
    method: str
    url: str
    checks: list[tuple[str, str]] = field(default_factory=list)  # (oracle, surface)
    signature: list[str] = field(default_factory=list)
    collection: str = ""  # Insomnia: the collection (workspace) name and the request's own name, as Inso reports them
    leaf: str = ""


def script_checks(script: str) -> list[tuple[str, str, str]]:
    """(oracle, surface, normalized text) of each check statement in a test script."""
    out = []
    for raw in re.split(r";|\n", script):
        line = raw.strip()
        if not line or line.startswith("//") or not _CHECK.search(line):
            continue
        if _STATUS_TO.search(line) or _STATUS_SUBJECT.search(line):
            out.append(("STATUS_ONLY", "RESPONSE_STATUS", _norm(line)))
            continue
        if re.search(r"responseTime|\.duration\b", line):
            continue
        surface = "RESPONSE_HEADER" if re.search(r"header|cookie", line, re.I) else "RESPONSE_BODY"
        out.append(("EXISTENCE" if _EXISTENCE_JS.search(line) else "VALUE", surface, _norm(line)))
    return out


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _facts(test_id: str, rel: str, language: str, requests: list[Request], body: str) -> TestFacts:
    from .test_facts import _level

    oracles = [o for r in requests for o, _ in r.checks]
    surfaces = {s for r in requests for _, s in r.checks}
    count = len(oracles)
    return TestFacts(test_id=test_id, path=rel, language=language, oracles=tuple(dict.fromkeys(oracles)), assertions=count,
                     boundaries=("HTTP",) if requests else (), surfaces=tuple(sorted(surfaces)),
                     smells=() if count else ("NO_ASSERTION",), declared_level=_level(rel),
                     oracle_signature=" ; ".join(sorted(s for r in requests for s in r.signature)), body_signature=_norm(body),
                     rungs=("HTTP:REAL",) if requests else ())


# --- Bruno -------------------------------------------------------------------------------------------------------------

def bru_blocks(text: str) -> list[tuple[str, str]]:
    """(name, body) of each top-level block: `name {` at the start of a line, closed by `}` alone at the start of one."""
    blocks, name, lines = [], None, []
    for line in text.splitlines():
        if name is None:
            match = re.match(r"^([\w:.-]+)\s*\{\s*$", line)
            if match:
                name, lines = match.group(1), []
        elif line.rstrip() == "}":
            blocks.append((name, "\n".join(lines)))
            name = None
        else:
            lines.append(line)
    return blocks


def bru_request(text: str) -> Request | None:
    blocks = bru_blocks(text)
    method = next(((n, b) for n, b in blocks if n in _BRU_METHODS), None)
    if method is None:
        return None
    url = next((m.group(1).strip() for m in re.finditer(r"^\s*url\s*:\s*(.*)$", method[1], re.M)), "")
    meta = next((b for n, b in blocks if n == "meta"), "")
    name = next((m.group(1).strip() for m in re.finditer(r"^\s*name\s*:\s*(.*)$", meta, re.M)), "")
    request = Request(name=name, method=method[0].upper(), url=url)
    for block, body in blocks:
        if block == "assert":
            for line in body.splitlines():
                line = line.strip()
                if not line or line.startswith("~") or ":" not in line:
                    continue
                subject, _, rest = line.partition(":")
                subject, operator = subject.strip(), (rest.split() or ["eq"])[0]
                if subject == "res.status":
                    check = ("STATUS_ONLY", "RESPONSE_STATUS")
                elif subject.startswith("res.responseTime"):
                    continue
                else:
                    surface = "RESPONSE_HEADER" if subject.startswith(("res.headers", "res.cookies")) else "RESPONSE_BODY"
                    check = ("EXISTENCE" if operator in _BRU_EXISTENCE else "VALUE", surface)
                request.checks.append(check)
                request.signature.append(_norm(line))
        elif block == "tests":
            for oracle, surface, line in script_checks(body):
                request.checks.append((oracle, surface))
                request.signature.append(line)
    return request


def bruno_files(root: Path) -> list[Path]:
    out = []
    for current, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in _SKIP_DIRS and not d.startswith(".") and d != "environments"]
        out += [Path(current) / f for f in files if f.endswith(".bru") and f not in _BRU_SKIP]
    return sorted(out)


def bruno_facts(root: str | Path) -> list[TestFacts]:
    root, out = Path(root), []
    for path in bruno_files(root):
        text = path.read_text(encoding="utf-8", errors="replace")
        request = bru_request(text)
        if request is not None:
            rel = path.relative_to(root).as_posix()
            out.append(_facts(rel, rel, "bruno", [request], text))
    return out


# --- Postman -----------------------------------------------------------------------------------------------------------

def _is_postman(data) -> bool:
    info = data.get("info") if isinstance(data, dict) else None
    return isinstance(info, dict) and "getpostman.com/json/collection" in str(info.get("schema", "")) and isinstance(data.get("item"), list)


def _tests(node: dict) -> str:
    out = []
    for event in node.get("event") or []:
        if isinstance(event, dict) and event.get("listen") == "test" and not event.get("disabled"):
            exec_ = (event.get("script") or {}).get("exec", "")
            out.append("\n".join(exec_) if isinstance(exec_, list) else str(exec_))
    return "\n".join(out)


def _url(request) -> str:
    url = request.get("url", "") if isinstance(request, dict) else request
    if isinstance(url, dict):
        return str(url.get("raw") or "")
    return str(url or "")


def postman_requests(data: dict) -> list[tuple[str, Request, str]]:
    """(folder path / name, request, its test scripts) for every request, with inherited folder and collection tests."""
    out = []

    def walk(items, prefix, inherited):
        for item in items:
            if not isinstance(item, dict):
                continue
            name = f"{prefix}{item.get('name', '')}"
            scripts = "\n".join(s for s in (inherited, _tests(item)) if s)
            if isinstance(item.get("item"), list):
                walk(item["item"], name + "/", scripts)
            elif "request" in item:
                raw = item["request"]
                method = (raw.get("method") if isinstance(raw, dict) else None) or "GET"
                request = Request(name=name, method=str(method).upper(), url=_url(raw))
                for oracle, surface, line in script_checks(scripts):
                    request.checks.append((oracle, surface))
                    request.signature.append(line)
                out.append((name, request, scripts))

    walk(data["item"], "", _tests(data))
    return out


def postman_collections(root: Path) -> list[tuple[Path, dict]]:
    out = []
    for current, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in _SKIP_DIRS and not d.startswith(".")]
        for f in files:
            path = Path(current) / f
            if not f.endswith(".json") or path.stat().st_size > 5_000_000:
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            if "getpostman.com/json/collection" not in text:
                continue
            try:
                data = json.loads(text)
            except ValueError:
                continue
            if _is_postman(data):
                out.append((path, data))
    return sorted(out, key=lambda pair: pair[0])


def postman_facts(root: str | Path) -> list[TestFacts]:
    root, out = Path(root), []
    for path, data in postman_collections(root):
        rel = path.relative_to(root).as_posix()
        for name, request, scripts in postman_requests(data):
            out.append(_facts(f"{rel}::{name}", rel, "postman", [request], f"{request.method} {request.url}\n{scripts}"))
    return out


# --- Insomnia ----------------------------------------------------------------------------------------------------------

_INSOMNIA_MARKERS = ("collection.insomnia.rest/5", "__export_format")


def _is_insomnia(data) -> str | None:
    """"v5" (a request collection file), "v4" (an export) or None."""
    if not isinstance(data, dict):
        return None
    if str(data.get("type", "")).startswith("collection.insomnia.rest/5") and isinstance(data.get("collection"), list):
        return "v5"
    if data.get("_type") == "export" and data.get("__export_format") == 4 and isinstance(data.get("resources"), list):
        return "v4"
    return None


def insomnia_collections(root: Path) -> list[tuple[Path, dict]]:
    import yaml

    out = []
    for current, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in _SKIP_DIRS and not d.startswith(".")]
        for f in files:
            path = Path(current) / f
            if not f.endswith((".yaml", ".yml", ".json")) or path.stat().st_size > 5_000_000:
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            if not any(marker in text for marker in _INSOMNIA_MARKERS):
                continue
            try:
                data = json.loads(text) if f.endswith(".json") else yaml.safe_load(text)
            except (ValueError, yaml.YAMLError):
                continue
            if _is_insomnia(data):
                out.append((path, data))
    return sorted(out, key=lambda pair: pair[0])


def _insomnia_request(name: str, method, url, scripts: str, collection: str = "", leaf: str = "") -> Request:
    request = Request(name=name, method=str(method or "GET").upper(), url=str(url or ""), collection=collection, leaf=leaf)
    for oracle, surface, line in script_checks(scripts):
        request.checks.append((oracle, surface))
        request.signature.append(line)
    return request


def insomnia_requests(data: dict) -> list[tuple[str, Request, str]]:
    """(folder path / name, request, its scripts) for every HTTP request, with inherited folder and collection scripts."""
    out = []
    if _is_insomnia(data) == "v5":
        def after(node) -> str:
            scripts = node.get("scripts") if isinstance(node, dict) else None
            return str(scripts.get("afterResponse") or "") if isinstance(scripts, dict) else ""

        def walk(items, prefix, inherited):
            for item in items:
                if not isinstance(item, dict):
                    continue
                name = f"{prefix}{item.get('name', '')}"
                scripts = "\n".join(s for s in (inherited, after(item)) if s)
                if isinstance(item.get("children"), list):
                    walk(item["children"], name + "/", scripts)
                elif "url" in item and "method" in item:
                    request = _insomnia_request(name, item["method"], item["url"], scripts, str(data.get("name") or ""), str(item.get("name", "")))
                    out.append((name, request, scripts))

        walk(data["collection"], "", after(data))
        return out
    resources = [r for r in data["resources"] if isinstance(r, dict)]
    by_id = {r.get("_id"): r for r in resources}
    unit_tests: dict[str, list[str]] = {}
    for r in resources:
        if r.get("_type") == "unit_test" and r.get("requestId"):
            unit_tests.setdefault(r["requestId"], []).append(str(r.get("code") or ""))
    for r in resources:
        if r.get("_type") != "request":
            continue
        chain, parent, seen = [], by_id.get(r.get("parentId")), set()
        while isinstance(parent, dict) and parent.get("_id") not in seen:  # folders and the workspace above it
            seen.add(parent.get("_id"))
            chain.insert(0, parent)
            parent = by_id.get(parent.get("parentId"))
        folders = [p.get("name", "") for p in chain if p.get("_type") == "request_group"]
        name = "/".join([*folders, str(r.get("name", ""))])
        scripts = "\n".join(s for s in [*(str(p.get("afterResponseScript") or "") for p in chain),
                                         str(r.get("afterResponseScript") or ""), *unit_tests.get(r.get("_id"), [])] if s)
        workspace = next((str(p.get("name") or "") for p in chain if p.get("_type") == "workspace"), "")
        out.append((name, _insomnia_request(name, r.get("method"), r.get("url"), scripts, workspace, str(r.get("name", ""))), scripts))
    return out


def insomnia_facts(root: str | Path) -> list[TestFacts]:
    root, out = Path(root), []
    for path, data in insomnia_collections(root):
        rel = path.relative_to(root).as_posix()
        for name, request, scripts in insomnia_requests(data):
            out.append(_facts(f"{rel}::{name}", rel, "insomnia", [request], f"{request.method} {request.url}\n{scripts}"))
    return out


# --- shared ------------------------------------------------------------------------------------------------------------

_SEND = re.compile(r"\b(?:bru|pm|insomnia)\.sendRequest\(")
_SEND_URL = re.compile(r"""\burl\s*:\s*(?:\w+\.interpolate\(\s*)?["'`]([^"'`]+)["'`]""")
_SEND_METHOD = re.compile(r"""\bmethod\s*:\s*["'`](\w+)["'`]""")
_SEND_STRING = re.compile(r"""\s*(?:\w+\.interpolate\(\s*)?["'`]([^"'`]+)["'`]""")


def script_requests(script: str) -> list[tuple[str, str]]:
    """(method, url) of each literal `bru.sendRequest` / `pm.sendRequest` in a script: a read-back is often made there,
    not as a request of its own. A URL held in a variable is not seen."""
    out = []
    for match in _SEND.finditer(script):
        rest = script[match.end():match.end() + 400]
        following = _SEND.search(rest)
        rest = rest[:following.start()] if following else rest  # never the next call's url
        string = _SEND_STRING.match(rest)
        if string:  # pm.sendRequest("url", callback): a GET
            out.append(("GET", string.group(1)))
            continue
        url, method = _SEND_URL.search(rest), _SEND_METHOD.search(rest)
        if url:
            out.append(((method.group(1) if method else "GET").upper(), url.group(1)))
    return out


def _exec_text(node) -> str:
    """Every script line of a Postman collection (collection, folder and request events)."""
    if isinstance(node, dict):
        lines = node.get("exec") if isinstance(node.get("exec"), (list, str)) else None
        own = ("\n".join(map(str, lines)) if isinstance(lines, list) else lines or "") if lines is not None else ""
        return "\n".join([own, *(_exec_text(v) for k, v in node.items() if k != "exec")])
    if isinstance(node, list):
        return "\n".join(_exec_text(v) for v in node)
    return ""


def collection_requests(root: str | Path) -> list[tuple[str, str, str]]:
    """(file, method, url) of every Bruno and Postman request, and of the literal requests their scripts send: the
    calls a collection makes, for surface matching."""
    root, out = Path(root), []
    for path in bruno_files(root):
        text = path.read_text(encoding="utf-8", errors="replace")
        rel = path.relative_to(root).as_posix()
        request = bru_request(text)
        if request is not None:
            out.append((rel, request.method, request.url))
        out += [(rel, m, u) for m, u in script_requests(text)]
    for path, data in postman_collections(root):
        rel = path.relative_to(root).as_posix()
        out += [(rel, r.method, r.url) for _, r, _ in postman_requests(data)]
        out += [(rel, m, u) for m, u in script_requests(_exec_text(data))]
    for path, data in insomnia_collections(root):
        rel = path.relative_to(root).as_posix()
        for _, request, scripts in insomnia_requests(data):
            out += [(rel, request.method, request.url), *((rel, m, u) for m, u in script_requests(scripts))]
    return out


def target_policy(urls: list[str]) -> dict:
    """The Hurl rule for any list of request URLs: ALLOWED (loopback only), REFUSED (a literal host outside the
    machine) or UNKNOWN (a variable decides the host)."""
    hosts = [_host(u) for u in urls]
    outside = sorted({h for h in hosts if h is not None and not _loopback(h)})
    decision = "REFUSED" if outside else "UNKNOWN" if any(h is None for h in hosts) else "ALLOWED"
    return {"decision": decision, "hosts": outside, "requests": len(urls), "templated": sum(h is None for h in hosts)}


def insomnia_names(root: str | Path) -> dict[str, str]:
    """`collection name/request name` -> the Insomnia file declaring it: how an Inso run report names a request (its
    folders are not in the report). A name two requests or files share is left out."""
    root, seen, out = Path(root), {}, {}
    for path, data in insomnia_collections(root):
        rel = path.relative_to(root).as_posix()
        for _, request, _ in insomnia_requests(data):
            key = f"{request.collection}/{request.leaf}" if request.collection else request.leaf
            seen[key] = seen.get(key, 0) + 1
            out[key] = rel
    return {k: v for k, v in out.items() if seen[k] == 1}


def result_names(root: str | Path) -> dict[str, str]:
    """Newman's and Inso's names for a request, each tied to its file; a name both readers know is left out."""
    postman, insomnia = postman_names(root), insomnia_names(root)
    return {k: v for k, v in {**postman, **insomnia}.items() if not (k in postman and k in insomnia)}


def postman_names(root: str | Path) -> dict[str, str]:
    """`collection name/request path` -> the collection file declaring it: how Newman's JUnit names a request's suite
    (no file is reported). A name two collections share is left out."""
    root, seen, out = Path(root), {}, {}
    for path, data in postman_collections(root):
        rel = path.relative_to(root).as_posix()
        for name, _, _ in postman_requests(data):
            key = f"{data['info'].get('name', '')}/{name}"
            seen[key] = seen.get(key, 0) + 1
            out[key] = rel
    return {k: v for k, v in out.items() if seen[k] == 1}
