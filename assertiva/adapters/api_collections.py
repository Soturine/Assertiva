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

Test scripts are read as text, one check per `expect(...)`/`pm.response.to...`/`insomnia.response.to...` statement. A check
inside a function counts for the scripts that use the function; in Bruno also when `require` takes it from a file of the
project. A check built at runtime, or in a package, is not followed (the limit says so). The project or CI runs the collection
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
    "test scripts are read as text: an assertion in a package or in an object's method, or built at runtime, is not attributed",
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


def _names(text: str) -> set[str]:
    return set(re.findall(r"(?<![\w$])[A-Za-z_$][\w$]*", text))


def _used(script: str, roots: set[str] | None = None) -> str:
    """The script without the bodies of the named functions nothing uses: a function that only exists checks nothing. A
    function handed to another (`pm.test("x", check)`) is used. With ``roots``, only the bodies those names reach."""
    from .test_facts import _js_functions, _strip_strings_and_comments

    clean = _strip_strings_and_comments(script)
    # `pm.test("x", function check() {...})`: a function written where it is used
    functions = [f for f in _js_functions(clean) if not re.search(r"(?:[(,=:?&|!\[]|\breturn)\s*(?:async\s+)?$", clean[max(0, f[0] - 40):f[0]])]
    if not functions and roots is None:
        return script

    def outside(start: int, end: int) -> str:
        """The code of this span that is not the body, or the name, of a function defined inside it."""
        chars = list(clean[start:end])
        for position, _, _, (low, high) in functions:
            if start <= position and high <= end and (low, high) != (start, end):
                chars[position - start:high - start] = " " * (high - position)
        return "".join(chars)

    names = _names(outside(0, len(clean))) if roots is None else set(roots)
    kept: list[tuple[int, int]] = []
    while new := [f for f in functions if f[1] in names and f[3] not in kept]:
        for _, _, _, span in new:
            kept.append(span)
            names |= _names(outside(*span))
    if roots is not None:
        return "\n".join(script[low:high] for low, high in kept)
    chars = list(script)
    for low, high in sorted((f[3] for f in functions), key=lambda span: span[0] - span[1]):  # outer functions first
        text = script[low:high] if (low, high) in kept else re.sub(r"[^\n]", " ", script[low:high])
        chars[low:high] = text
    return "".join(chars)


_REQUIRE = re.compile(r"\b(?:const|let|var)\s+(?:\{(?P<names>[^}]*)\}|(?P<whole>[\w$]+))\s*=\s*require\(\s*(['\"`])(?P<spec>\.{1,2}/[^'\"`]+)\3\s*\)\s*;?")


def _with_required(script: str, folders: list[Path], root: Path) -> str:
    """The script with the functions it uses from the project's own files (Bruno: `require('./lib/checks')`, from the
    collection's folder) in place of the `require`. A file outside the project is never read."""
    found = list(_REQUIRE.finditer(script))
    rest = _REQUIRE.sub("", script)
    used, out = _names(rest), [rest]
    for m in found:
        spec = m.group("spec")
        path = next((p for folder in folders for p in (folder / spec, folder / f"{spec}.js", folder / spec / "index.js") if p.is_file()), None)
        if path is None or not path.resolve().is_relative_to(root.resolve()):
            continue
        library = re.sub(r"\b(?:module\.)?exports\.(\w+)\s*=(?!=)", r"const \1 =", path.read_text(encoding="utf-8", errors="replace"))
        if m.group("whole"):
            wanted = set(re.findall(rf"(?<![\w$.]){re.escape(m.group('whole'))}\s*\.\s*([\w$]+)", rest))
        else:
            pairs = [[part.strip() for part in item.partition(":")[::2]] for item in m.group("names").split(",")]
            wanted = {name for name, local in pairs if (local or name) in used}
        out.append(_used(library, wanted))
    return "\n".join(out)


def script_checks(script: str) -> list[tuple[str, str, str]]:
    """(oracle, surface, normalized text) of each check statement in a test script."""
    out = []
    script = _used(script)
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


def bru_request(text: str, folders: list[Path] = (), root: Path | None = None) -> Request | None:
    """The request of a `.bru` file. ``folders`` are where its scripts look for a file they `require`, inside ``root``."""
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
            for oracle, surface, line in script_checks(_with_required(body, folders, root) if root else body):
                request.checks.append((oracle, surface))
                request.signature.append(line)
    return request


def bruno_files(root: Path) -> list[Path]:
    out = []
    for current, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in _SKIP_DIRS and not d.startswith(".") and d != "environments"]
        out += [Path(current) / f for f in files if f.endswith(".bru") and f not in _BRU_SKIP]
    return sorted(out)


def _bruno_folders(path: Path, root: Path) -> list[Path]:
    """The collection's folder (it holds `bruno.json` or `collection.bru`), then the request's own."""
    above = [p for p in path.parents if p.is_relative_to(root)]
    return [*(p for p in above if (p / "bruno.json").is_file() or (p / "collection.bru").is_file()), path.parent]


def bruno_facts(root: str | Path) -> list[TestFacts]:
    root, out = Path(root), []
    for path in bruno_files(root):
        text = path.read_text(encoding="utf-8", errors="replace")
        request = bru_request(text, _bruno_folders(path, root), root)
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

_SEND = re.compile(r"\b(?:bru|pm|insomnia)\.sendRequest\s*(?=\()")
_RESOLVED = re.compile(r"[\w$.]+\.(?:interpolate|replaceIn)\s*(?=\()")


class _Script:
    """The literal strings and objects of one script, by the code that names them."""

    def __init__(self, script: str):
        from .test_facts import _strip_strings_and_comments

        self.text, self.clean = script, _strip_strings_and_comments(script)

    def trim(self, start: int, end: int) -> tuple[int, int]:
        part = self.clean[start:end]
        return start + len(part) - len(part.lstrip()), end - (len(part) - len(part.rstrip()))

    def value(self, name: str) -> tuple[int, int] | None:
        """Where the value of a variable is written, when it is given only once: otherwise which one is not known."""
        from .test_facts import _expression_end

        given = list(re.finditer(rf"(?<![\w$.]){re.escape(name)}\s*(?P<more>[+?|&]{{0,2}})=(?![=>])\s*", self.clean))
        return self.trim(given[0].end(), _expression_end(self.clean, given[0].end())) if len(given) == 1 and not given[0].group("more") else None

    def string(self, start: int, end: int, seen: frozenset[str] = frozenset()) -> str | None:
        """The string an expression gives, with `${name}` for each part that is not literal; None when none is."""
        from .test_facts import _arguments

        def named(name: str) -> str | None:
            span = self.value(name) if name not in seen else None
            return self.string(*span, seen | {name}) if span else None

        parts, literal, depth, begin = [], False, 0, start
        for i in range(start, end + 1):
            depth += {"(": 1, "[": 1, "{": 1, ")": -1, "]": -1, "}": -1}.get(self.clean[i], 0) if i < end else 0
            if i == end or self.clean[i] == "+" and not depth:
                parts.append(self.trim(begin, i))
                begin = i + 1
        out = []
        for low, high in parts:
            text, wrapped = self.text[low:high], _RESOLVED.match(self.clean, low, high)
            inner = _arguments(self.clean, wrapped.end()) if wrapped else None
            if re.fullmatch(r"(['\"`]).*\1", text, re.S) and not re.search(r"['\"`]", self.clean[low + 1:high - 1]):
                found = re.sub(r"\$\{\s*([\w$]+)\s*\}", lambda m: named(m.group(1)) or m.group(), text[1:-1])
            elif inner and inner[1] == high and len(inner[0]) == 1:
                found = self.string(*inner[0][0], seen)
            else:
                found = named(text) if re.fullmatch(r"[\w$]+", text) else None
            literal = literal or found is not None
            out.append(found if found is not None else "${%s}" % (text if re.fullmatch(r"[A-Za-z_$][\w$]*", text) else "x"))
        return "".join(out) if literal else None

    def request(self, start: int, end: int) -> tuple[str, str] | None:
        """(method, url) of the first argument of `sendRequest`: a URL, or an object with `url` and `method`."""
        from .test_facts import _block, _top_level_items

        name, seen = self.text[start:end], frozenset()
        if re.fullmatch(r"[A-Za-z_$][\w$]*", name) and (span := self.value(name)):
            (start, end), seen = span, frozenset({name})
        if self.clean[start:start + 1] != "{":
            url = self.string(start, end, seen)  # pm.sendRequest("url", callback): a GET
            return ("GET", url) if url else None
        block, fields = _block(self.clean, start), {}
        for low, high in _top_level_items(self.clean, start + 1, block[1] - 1) if block else ():
            low, high = self.trim(low, high)
            field = re.match(r"['\"]?(\w+)['\"]?\s*(:|$)\s*", self.text[low:high])
            if field:  # `{ url }` is `{ url: url }`
                fields[field.group(1)] = self.string(low + field.end() if field.group(2) else low, high)
        return (fields.get("method") or "GET").upper(), fields["url"] if fields.get("url") else None


def script_requests(script: str) -> list[tuple[str, str]]:
    """(method, url) of each `bru.sendRequest` / `pm.sendRequest` in a script: a read-back is often made there, not as a
    request of its own. The URL is read from a string, a sum of strings or a variable given one; `${name}` stands for a part
    that is not literal. A variable given more than one value, or by a call, is not seen, never guessed."""
    from .test_facts import _arguments

    if "sendRequest" not in script:
        return []
    code, out = _Script(script), []
    for match in _SEND.finditer(code.clean):
        arguments = _arguments(code.clean, match.end())
        found = code.request(*code.trim(*arguments[0][0])) if arguments and arguments[0] else None
        if found and found[1]:
            out.append(found)
    return out


def _exec_scripts(node) -> list[str]:
    """Every script of a Postman collection (collection, folder and request events), one by one."""
    if isinstance(node, dict):
        lines = node.get("exec")
        own = ["\n".join(map(str, lines)) if isinstance(lines, list) else lines] if isinstance(lines, (list, str)) else []
        return own + [s for k, v in node.items() if k != "exec" for s in _exec_scripts(v)]
    return [s for v in node for s in _exec_scripts(v)] if isinstance(node, list) else []


def collection_requests(root: str | Path) -> list[tuple[str, str, str]]:
    """(file, method, url) of every Bruno and Postman request, and of the requests their scripts send: the
    calls a collection makes, for surface matching."""
    root, out = Path(root), []
    for path in bruno_files(root):
        text = path.read_text(encoding="utf-8", errors="replace")
        rel = path.relative_to(root).as_posix()
        request = bru_request(text)
        if request is not None:
            out.append((rel, request.method, request.url))
        out += [(rel, m, u) for name, body in bru_blocks(text) if name.startswith(("script", "tests"))
                for m, u in script_requests(body)]
    for path, data in postman_collections(root):
        rel = path.relative_to(root).as_posix()
        out += [(rel, r.method, r.url) for _, r, _ in postman_requests(data)]
        out += [(rel, m, u) for script in _exec_scripts(data) for m, u in script_requests(script)]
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
