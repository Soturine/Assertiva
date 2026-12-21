"""Hurl collections (AS-API-01/02): discovery, entry structure, oracle facts and target policy, read from the files.

Nothing here runs Hurl or sends a request. A `.hurl` file is a sequence of entries: a request line (`METHOD URL`),
request headers and sections, an optional body, then an optional response section — `HTTP <status>` (or `HTTP *`,
which checks no status), implicit header and body checks, `[Captures]` and `[Asserts]`. Hurl runs a file as one test,
so the facts are per file; each entry keeps its operation and line for the reader.

What the checks prove follows the shared oracle vocabulary (``assertiva.effectiveness``): a status is STATUS_ONLY, a
presence or type predicate (`exists`, `isString`, `count > 0`) is EXISTENCE, a compared value is VALUE. Whether a
status-only entry is enough is a semantic question (a denied request may legitimately be checked by its status alone;
a creation whose effect is read back by a later entry of the same file is checked by that read): the facts state what
is visible, the agent judges the contract.

Execution is the project's or the CI's: Hurl writes JUnit (`--report-junit`), which Assertiva already reads with
``--test-results``. ``target_policy`` says, before anything would run, where a file sends requests.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from assertiva.effectiveness import TestFacts

LIMITS = [
    "Hurl collections are read from the files, not executed by Assertiva: run them with the project's own command (hurl --test "
    "--report-junit DIR) and pass the JUnit report with --test-results",
    "variables ({{name}}) are not resolved: a templated host or value is unknown, never guessed",
]
_METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS", "CONNECT", "TRACE", "LINK", "UNLINK", "PURGE", "LOCK",
            "UNLOCK", "PROPFIND", "VIEW", "QUERY")
_REQUEST = re.compile(rf"^(?P<method>{'|'.join(_METHODS)})\s+(?P<url>\S.*?)\s*$")
_RESPONSE = re.compile(r"^HTTP(?:/[\d.]+)?\s+(?P<status>\d{3}|\*)\s*$")
_SECTION = re.compile(r"^\[(?P<name>[A-Za-z]+)\]\s*$")
_HEADER = re.compile(r"^[A-Za-z0-9!#$%&'*+.^_`|~-]+\s*:\s")
_CAPTURE = re.compile(r"^(?P<name>[A-Za-z_][\w-]*)\s*:\s*(?P<query>.+)$")
_EXISTENCE = re.compile(r"\b(?:not\s+)?(?:exists|isBoolean|isCollection|isDate|isEmpty|isFloat|isInteger|isIsoDate|isNumber|isString|"
                        r"isIpv4|isIpv6|isUuid|isList|isObject)\b\s*$|\bcount\s*(?:>\s*0|>=\s*1|!=\s*0)\s*$")
_LOOPBACK = {"localhost", "::1", "[::1]"}
_SKIP_DIRS = {"node_modules", ".git", "build", "dist", "venv", ".venv", "__pycache__", "target"}


@dataclass
class Entry:
    method: str
    url: str
    line: int
    status: str | None = None  # the expected status, "*" (any) or None (no response section)
    headers_checked: int = 0
    body_checked: bool = False
    asserts: list[str] = field(default_factory=list)
    captures: dict[str, str] = field(default_factory=dict)  # name -> query


def entries(text: str) -> list[Entry]:
    """The entries of a Hurl file, in order. Comment lines and multi-line bodies (``` … ```) never start an entry."""
    out: list[Entry] = []
    section, raw, in_response = None, False, False
    for number, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if raw:
            raw = not stripped.startswith("```")
            continue
        if not stripped or stripped.startswith("#"):
            continue
        request = _REQUEST.match(stripped)
        if request:
            out.append(Entry(request["method"], request["url"], number))
            section, in_response = None, False
            continue
        if not out:
            continue
        entry = out[-1]
        response = _RESPONSE.match(stripped)
        if response:
            entry.status, in_response, section = response["status"], True, None
            continue
        named = _SECTION.match(stripped)
        if named:
            section = named["name"]
            continue
        if stripped.startswith("```"):
            raw = not (len(stripped) > 3 and stripped.endswith("```"))
            if in_response and section is None:
                entry.body_checked = True
            continue
        if not in_response:
            continue
        if section == "Asserts":
            entry.asserts.append(stripped)
        elif section == "Captures":
            captured = _CAPTURE.match(stripped)
            if captured:
                entry.captures[captured["name"]] = captured["query"].strip()
        elif section is None:
            if _HEADER.match(stripped) and not entry.body_checked:
                entry.headers_checked += 1
            else:  # JSON, XML, `one-line`, base64,/hex,/file, bodies: an exact comparison of the body
                entry.body_checked = True
    return out


def _assert_kind(text: str) -> tuple[str | None, str]:
    """(oracle, surface) of one `[Asserts]` line."""
    query = text.split(None, 1)[0]
    if query == "status":
        return "STATUS_ONLY", "RESPONSE_STATUS"
    surface = "RESPONSE_HEADER" if query in ("header", "cookie", "url", "redirects", "version") else "RESPONSE_BODY"
    if query == "duration":
        return None, "TIMING"
    if _EXISTENCE.search(text):
        return "EXISTENCE", surface
    return "VALUE", surface


def _tautology(entry: Entry) -> bool:
    """An assert whose expected value is a capture of the same response with the same query compares a value with
    itself (Hurl evaluates captures before asserts)."""
    for line in entry.asserts:
        for name, query in entry.captures.items():
            if re.search(r"\{\{\s*" + re.escape(name) + r"\s*\}\}", line) and line.startswith(query):
                return True
    return False


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _level(rel: str) -> str | None:
    from .test_facts import _level as level

    return level(rel)


def file_facts(path: Path, rel: str) -> TestFacts:
    text = path.read_text(encoding="utf-8", errors="replace")
    found = entries(text)
    oracles, surfaces, smells, signature = [], set(), [], []
    count = 0
    for entry in found:
        if entry.status not in (None, "*"):
            oracles.append("STATUS_ONLY")
            surfaces.add("RESPONSE_STATUS")
            signature.append(f"{entry.method} status {entry.status}")
            count += 1
        if entry.headers_checked:
            oracles.append("VALUE")
            surfaces.add("RESPONSE_HEADER")
            count += entry.headers_checked
        if entry.body_checked:
            oracles.append("VALUE")
            surfaces.add("RESPONSE_BODY")
            count += 1
        for line in entry.asserts:
            oracle, surface = _assert_kind(line)
            if oracle:
                oracles.append(oracle)
            surfaces.add(surface)
            signature.append(_norm(line))
            count += 1
        if _tautology(entry):
            smells.append("TAUTOLOGY")
    if not count:
        smells.append("NO_ASSERTION")
    return TestFacts(test_id=rel, path=rel, language="hurl", oracles=tuple(dict.fromkeys(oracles)), assertions=count,
                     boundaries=("HTTP",) if found else (), surfaces=tuple(sorted(surfaces - {"TIMING"})),
                     smells=tuple(dict.fromkeys(smells)), declared_level=_level(rel), oracle_signature=" ; ".join(sorted(signature)),
                     body_signature=_norm(text), rungs=("HTTP:REAL",) if found else ())


def hurl_files(root: Path) -> list[Path]:
    import os

    out = []
    for current, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in _SKIP_DIRS and not d.startswith(".")]
        out += [Path(current) / f for f in files if f.endswith(".hurl")]
    return sorted(out)


def hurl_facts(root: str | Path) -> list[TestFacts]:
    root = Path(root)
    return [file_facts(path, path.relative_to(root).as_posix()) for path in hurl_files(root)]


def _host(url: str) -> str | None:
    """The literal host of a request URL, or None when a variable decides it."""
    if url.startswith("{{"):
        return None
    try:
        host = urlsplit(url).hostname
    except ValueError:
        return None
    if host is None or "{{" in url.split("//", 1)[-1].split("/", 1)[0].split(":")[0]:
        return None
    return host


def _loopback(host: str) -> bool:
    return host in _LOOPBACK or host.endswith(".localhost") or re.fullmatch(r"127(?:\.\d{1,3}){3}", host) is not None


def target_policy(path: str | Path) -> dict:
    """Where a collection would send requests, decided before anything runs: ALLOWED (loopback only), REFUSED (a
    literal host outside the machine: never run without the user's consent naming it) or UNKNOWN (a variable decides
    the host). `localhost` is taken as loopback (RFC 6761); a redirect or a resolver override is not followed here."""
    found = entries(Path(path).read_text(encoding="utf-8", errors="replace"))
    hosts = [_host(e.url) for e in found]
    outside = sorted({h for h in hosts if h is not None and not _loopback(h)})
    decision = "REFUSED" if outside else "UNKNOWN" if any(h is None for h in hosts) else "ALLOWED"
    return {"decision": decision, "hosts": outside, "requests": len(found), "templated": sum(h is None for h in hosts)}
