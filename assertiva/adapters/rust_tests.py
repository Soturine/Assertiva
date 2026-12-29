"""Rust tests read without Cargo: `#[test]` and the attributes made like it (tokio, rstest, test-case, proptest), in the unit
modules of `src/` and in `tests/`.

What a test checks comes from its assertion macros, from the helper functions and macros of its own crate that check
something, and from `#[should_panic]`. The reading is lexical: comments and the text of strings are blanked, brackets are paired.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from assertiva.effectiveness import TestFacts

from .lexical import Check, Source, blank, checking, inside, outermost, pair
from .native_run import IGNORED, folders_with

LIMITS = [
    "Rust tests are read lexically: helper functions and macros are followed inside the same crate by their name; tests a macro makes, "
    "code of other crates and what a feature flag removes are not seen",
]

_HIDE = re.compile(r"//[^\n]*|/\*.*?(?:\*/|\Z)|\b(?:b|c)?r(?P<h>#*)\".*?(?:\"(?P=h)|\Z)|\b[bc]?\"(?:\\.|[^\"\\])*\"?|\"(?:\\.|[^\"\\])*\"?|b?'(?:\\[^\n]{1,10}?|[^\\'\n])'", re.S)
_ATTRIBUTE = re.compile(r"#\s*(?=\[)")
_IS_TEST = re.compile(r"(?:\w+::)*(?:\w*test|test_case|quickcheck|test_matrix|test_log::test)\Z")
_FN = re.compile(r"\bfn\s+(?P<name>\w+)\s*(?:<[^(]*>)?\s*(?=\()")
_MODULE = re.compile(r"\bmod\s+(?P<name>\w+)\s*(?=\{)")
_MACRO = re.compile(r"\bmacro_rules!\s*(?P<name>\w+)\s*(?=[{(\[])")
_CALL = re.compile(r"(?<![\w$])(?P<name>\w+)!\s*(?=[(\[{])")
_CALLED = re.compile(r"(?<![\w$])\w+!?(?=\s*(?:::\s*<[^()]*>\s*)?[(\[{])")
_OPENS = re.compile(r"[{;]")
_COMPARES = re.compile(r"==|!=|<=|>=|(?<=[\s)\]])[<>](?=\s)|\.(?:contains|contains_key|starts_with|ends_with|any|all|eq|ne|lt|gt|le|ge|is_match|is_subset|is_superset|abs_diff_eq|eq_ignore_ascii_case)\s*\(")
_ERR = re.compile(r"\bErr\s*\(\s*(?P<any>_|\.\.|)\s*\)|\bErr\s*\(")
_STATUS = re.compile(r"\bstatus(?:_code)?\s*(?:\(\s*\))?\s*\Z")
_SNAPSHOT = re.compile(r"snapshot|goldenfile", re.I)
_EXPECT_TEST = re.compile(r"\.\s*assert_(?:eq|debug_eq)\s*(?=\()")
_COMMAND = re.compile(r"\.\s*assert\s*\(\s*\)")
_COMMAND_TEXT = re.compile(r"\.\s*(?:stdout|stderr)\s*\(")
_FAILS_ON_ERROR = re.compile(r"\.\s*(?:unwrap|expect)\s*\(|\?\s*[;.)]|\?\s*\Z")
_GUARDS = {"panic", "unreachable", "todo", "unimplemented", "bail", "prop_assume"}
_SLEEP = re.compile(r"\bsleep(?:_ms)?\s*\(")
_SPAWN = re.compile(r"\bspawn(?:_blocking|_local)?\s*(?=\()")
_JOINED = re.compile(r"\.\s*join\s*\(|\bjoin(?:_all)?!?\s*\(|\.\s*await\b|\bscope\s*\(")
_DOUBLE = re.compile(r"\b(?P<name>Mock[A-Z]\w*|Fake[A-Z]\w*|Stub[A-Z]\w*)\s*(?:::\s*(?:new|default|start)\s*\(|\{)")
_BOUNDARIES = (("HTTP", re.compile(r"\breqwest\b|\bTestServer\b|\boneshot\s*\(|\bTestRequest\b|\bhyper::")), ("DATABASE", re.compile(r"\bsqlx::|\bPgPool\b|\bSqlitePool\b|\bPgConnection\b|\brusqlite\b|\bdiesel::")),
               ("PROCESS", re.compile(r"\bCommand::(?:new|cargo_bin)\s*\(|\bcargo_bin(?:_cmd)?!")), ("NETWORK", re.compile(r"\bTcp(?:Listener|Stream)::|\bUdpSocket::")),
               ("FILESYSTEM", re.compile(r"\bfs::\w+\s*\(|\bFile::(?:open|create)\s*\(|\btempdir\s*\(|\bTempDir::|\bNamedTempFile::")))
_SIMULATED = (("HTTP", re.compile(r"\bMockServer::|\bmockito::|\bhttpmock\b|\bwiremock\b")),)
_REMOTE, _STORE = re.compile(r"api|http|client|gateway", re.I), re.compile(r"repo|store|database|\bdb", re.I)


_INLINE = re.compile(r"#\s*\[\s*(?:cfg\s*\(\s*test\s*\)|(?:\w+\s*::\s*)*test\b[^\]]*)\s*\]")


@dataclass
class Function:
    name: str
    modules: tuple[str, ...]  # the inline modules around it
    body: tuple[int, int]
    attributes: list[tuple[str, int, int]]
    returns: str = ""


@dataclass
class File:
    rel: str
    source: Source
    tests: list[Function]
    helpers: list[tuple[str, tuple[int, int], bool]]  # name (`name!` of a macro), body, whether it is test code


def read(raw: str) -> Source:
    def hidden(match: re.Match) -> str:
        text = match.group()
        return blank(text) if text.startswith(("//", "/*")) or len(text) < 2 else '"' + blank(text[1:-1]) + '"'

    return pair(raw, _HIDE.sub(hidden, raw))


def _body(source: Source, at: int) -> tuple[tuple[int, int], str] | None:
    """(body, return type) of the function whose parameters open at ``at``; None for a declaration of a trait."""
    end = source.end(at)
    opened = next(source.outside(_OPENS, end, len(source.code)), None) if end else None
    if opened is None or opened.group() == ";" or not (closes := source.end(opened.start())):
        return None
    return (opened.start() + 1, closes - 1), source.code[end:opened.start()].strip()


def parse(raw: str, rel: str) -> File:
    source = read(raw)
    modules = [(m.end(), source.end(m.end()), m["name"]) for m in _MODULE.finditer(source.code) if source.end(m.end())]
    macros = [(m.end(), source.end(m.end()), m["name"]) for m in _MACRO.finditer(source.code) if source.end(m.end())]
    groups, run, last = {}, [], None
    for found in _ATTRIBUTE.finditer(source.code):
        end = source.end(found.end())
        if end is None:
            continue
        name = re.match(r"\s*[\w:]+", source.code[found.end() + 1:end - 1])
        run = [*run, (name.group().strip() if name else "", found.end() + 1, end - 1)] if last is not None and not source.code[last:found.start()].strip() else \
            [(name.group().strip() if name else "", found.end() + 1, end - 1)]
        last = end
        groups[end] = run
    starts = {end: attributes for end, attributes in groups.items()}
    ends = sorted(starts)
    tests, helpers = [], [(name + "!", (a, b), True) for a, b, name in macros]
    test_modules = [(a, b) for a, b, name in modules if re.search(r"tests?\b", name)]
    index, in_tests = 0, bool(re.search(r"(?:^|/)(?:tests/|[^/]*test[^/]*\.rs$)", rel))
    for found in _FN.finditer(source.code):
        while index < len(ends) and ends[index] <= found.start():
            index += 1
        near = ends[index - 1] if index else None
        words = source.code[near:found.start()] if near is not None else ""
        attributes = starts[near] if near is not None and re.fullmatch(r"\s*(?:pub(?:\s*\([^)]*\))?\s+)?(?:(?:async|const|unsafe)\s+)*(?:extern\s*\"[^\"]*\"\s*)?", words) else []
        made = _body(source, found.end())
        if made is None or any(a <= found.start() < b for a, b, _ in macros):
            continue
        body, returns = made
        if any(_IS_TEST.match(n) for n, _, _ in attributes):
            around = tuple(n for a, b, n in modules if a <= found.start() < b)
            tests.append(Function(found["name"], around, body, attributes, returns))
        else:
            own = in_tests or inside(found.start(), test_modules) or bool(re.match(r"assert|check|verify|expect", found["name"]))
            helpers.append((found["name"], body, own))
    return File(rel, source, tests, helpers)


def without_tests(raw: str) -> str:
    """The code of a file with its inline tests (`#[cfg(test)]`, `#[test]`) blanked, the lines of the rest where they were."""
    source, out, done = read(raw), list(raw), 0
    for found in _INLINE.finditer(source.code):
        opened = source.code.find("{", found.end())
        stop = source.code.find(";", found.end())
        end = stop + 1 if stop >= 0 and (opened < 0 or stop < opened) else source.end(opened) if opened >= 0 else None
        if found.start() < done or not end:
            continue
        out[found.start():end] = [c if c == "\n" else " " for c in raw[found.start():end]]
        done = end
    return "\n".join(line.rstrip() for line in "".join(out).splitlines()).rstrip()


def _condition(code: str) -> tuple[str, str | None]:
    """What `assert!(condition)` proves."""
    code = code.strip()
    if code == "true":
        return "TRUTHY", "TAUTOLOGY"
    if code == "false":
        return "GUARD", None  # it fails when it is reached
    if re.fullmatch(r"!?\s*[\w.:()&?\s\[\]\"]*\.is_ok\(\)", code):
        return "NO_ERROR", None
    if re.search(r"\.is_err\(\)\s*\Z", code):
        return "BROAD_ERROR", None
    if "matches!" in code and (error := _ERR.search(code)):
        return "BROAD_ERROR" if error["any"] else "SPECIFIC_ERROR", None
    if "matches!" in code or re.search(r"\.is_(?:ok|err|some|none)_(?:and|or)\s*\(", code):
        return "VALUE", None
    if re.search(r"\.is_(?:some|none)\(\)\s*\Z", code) or re.match(r"!.*\.is_empty\(\)\s*\Z", code, re.S):
        return "EXISTENCE", None
    if re.search(r"\.is_success\(\)\s*\Z", code):
        return "STATUS_ONLY", None
    return ("VALUE" if _COMPARES.search(code) or code.endswith(".is_empty()") else "TRUTHY"), None


def _macro(source: Source, name: str, at: int, end: int) -> tuple[str, str | None] | None:
    """(oracle, smell) of a macro call; None when it checks nothing."""
    word = name.removeprefix("debug_").removeprefix("prop_").removeprefix("verify_")
    if name in _GUARDS:
        return "GUARD", None
    if _SNAPSHOT.search(name):
        return "SNAPSHOT", None
    if not re.match(r"assert|check_|ensure", word):
        return None
    args = source.split(at + 1, end - 1)
    if word in ("assert", "ensure"):
        return _condition(source.code[slice(*args[0])] if args else "")
    if word in ("assert_ok", "assert_some", "assert_none"):
        return ("NO_ERROR" if word == "assert_ok" else "EXISTENCE"), None
    if word == "assert_err":
        return "BROAD_ERROR", None
    if "matches" in word:
        error = _ERR.search(source.code[slice(*args[1])]) if len(args) > 1 else None
        return ("VALUE" if not error else "BROAD_ERROR" if error["any"] else "SPECIFIC_ERROR"), None
    if word in ("assert_eq", "assert_ne") and len(args) >= 2:
        left, right = (re.sub(r"\s+", "", source.raw[slice(*a)]) for a in args[:2])
        if left == right and word == "assert_eq":
            return ("DETERMINISM", None) if "(" in left else ("VALUE", "TAUTOLOGY")
        if any(_STATUS.search(source.code[slice(*a)]) for a in args[:2]):
            return "STATUS_ONLY", None
    return "VALUE", None


def _checks(source: Source) -> list[Check]:
    out = []
    for call in _CALL.finditer(source.code):
        end = source.end(call.end())
        found = _macro(source, call["name"], call.end(), end) if end else None
        if found:
            text = re.sub(r"\s+", " ", source.raw[call.start():end])
            surface = "EXCEPTION" if found[0].endswith("ERROR") else "RESPONSE_STATUS" if found[0] == "STATUS_ONLY" else "RETURN"
            out.append(Check(call.start(), end, found[0], surface, text, found[1]))
    for match in _EXPECT_TEST.finditer(source.code):
        if end := source.end(match.end()):
            out.append(Check(match.start(), end, "SNAPSHOT", "RETURN", re.sub(r"\s+", " ", source.raw[match.start():end])))
    for match in _COMMAND.finditer(source.code):
        end = next((m.start() for m in source.outside(re.compile(";"), match.end(), len(source.code))), match.end())
        rest = source.code[match.end():end]
        out.append(Check(match.start(), end, "VALUE" if _COMMAND_TEXT.search(rest) else "STATUS_ONLY", "RETURN", re.sub(r"\s+", " ", source.raw[match.start():end])))
    return outermost(out)


class Crate:
    """The Rust files of one package, read once."""

    def __init__(self, root: Path, folder: str):
        self.files = [parse(p.read_text(encoding="utf-8", errors="replace"), p.relative_to(root).as_posix()) for p in sources(Path(root) / folder)]
        self.checks = {f.rel: _checks(f.source) for f in self.files}
        self.helpers = checking([(name, any(body[0] <= c.start < body[1] and c.oracle != "GUARD" for c in self.checks[f.rel]), f.source.code[slice(*body)])
                                 for f in self.files for name, body, own in f.helpers if own], _CALLED)
        names = [re.escape(n) for n in sorted(self.helpers)]
        self.call = re.compile(rf"(?<!\bfn )(?<![\w$])(?:(?:{'|'.join([*names, 'assert_[a-z_0-9]+', 'compile_fail'])}))\s*(?:::\s*<[^()]*>\s*)?(?=[(\[{{])")

    def calls(self, source: Source, body: tuple[int, int]) -> list[tuple[int, int]]:
        """Calls to what checks elsewhere: the crate's own helpers, and functions of any crate named `assert_…`."""
        return [(m.start(), end) for m in self.call.finditer(source.code, *body) if (end := source.end(m.end()))]


def sources(folder: Path) -> list[Path]:
    """The `.rs` files of a package, without those of a package inside it."""
    out, pending = [], [folder]
    while pending:
        for entry in pending.pop().iterdir():
            if entry.is_dir() and not entry.is_symlink():
                if (entry.name not in IGNORED or entry.name == "bin") and not entry.name.startswith(".") and not (entry / "Cargo.toml").is_file():
                    pending.append(entry)
            elif entry.suffix == ".rs":
                out.append(entry)
    return sorted(out)


def _may_not_run(source: Source, body: tuple[int, int], checks: list[Check]) -> bool:
    """Every check sits in an `if` or `if let` whose other side checks nothing."""
    spans = []
    for match in re.finditer(r"\bif\b", source.code[slice(*body)]):
        at = body[0] + match.end()
        opened = next(source.outside(re.compile(r"\{"), at, body[1]), None)
        end = source.end(opened.start()) if opened else None
        if end:
            other = re.compile(r"\s*else\b").match(source.code, end)
            if not other or not any(c.start > other.end() for c in checks):
                spans.append((opened.start(), end))
    return all(c.oracle != "GUARD" and inside(c.start, spans) for c in checks)


def _never_joined(source: Source, body: tuple[int, int], checks: list[Check]) -> bool:
    """Every check runs in a task or thread nothing waits for: its panic does not reach the test."""
    spans = [(body[0] + m.end(), end) for m in _SPAWN.finditer(source.code[slice(*body)]) if (end := source.end(body[0] + m.end()))]
    return bool(spans) and all(inside(c.start, spans) for c in checks) and not _JOINED.search(source.code[max(b for _, b in spans):body[1]]) \
        and not any(re.search(r"\b(?:block_on|scope)\s*\(?\s*(?:\|\w+\|)?\s*\{?\s*\Z", source.code[body[0]:a]) for a, _ in spans)


def _fact(file: File, crate: Crate, test: Function) -> TestFacts:
    from .test_facts import _basis_signals, _determinism_oracles, _level, _norm, _rungs, _time_is_subject

    source, (start, end) = file.source, test.body
    code, raw = source.code[start:end], source.raw[start:end]
    own = [c for c in crate.checks[file.rel] if start <= c.start < end]
    calls = [Check(a, b, "HELPER", "RETURN", _norm(source.raw[a:b])) for a, b in crate.calls(source, test.body) if not any(c.start <= a < c.end for c in own)]
    checks = outermost([*own, *calls])
    if panics := next(((a, b) for n, a, b in test.attributes if n == "should_panic"), None):
        text = source.raw[slice(*panics)]
        checks.insert(0, Check(start, start, "SPECIFIC_ERROR" if "expected" in text else "BROAD_ERROR", "EXCEPTION", _norm(text)))
    if not checks and _FAILS_ON_ERROR.search(code):
        checks = [Check(start, end, "NO_ERROR", "RETURN", "no error came back")]
    oracles, smells = _determinism_oracles([c.oracle for c in checks], [c.smell for c in checks if c.smell], len(checks))
    if checks and not panics:
        if _never_joined(source, test.body, checks):
            smells.append("UNAWAITED_ASYNC")
        elif _may_not_run(source, test.body, checks):
            smells.append("CONDITIONAL_ASSERTION")
    if _SLEEP.search(code) and not _time_is_subject(test.name, raw):
        smells.append("SLEEP")
    if checks and {c.oracle for c in checks} == {"SNAPSHOT"}:
        smells.append("SNAPSHOT_ONLY")
    doubles = list(dict.fromkeys(m["name"] for m in _DOUBLE.finditer(code) if m["name"] != "MockServer"))
    if len(doubles) >= 4:
        smells.append("EXCESSIVE_MOCKING")
    simulated = {n for n, p in _SIMULATED if p.search(code)} | {n for n, p in (("HTTP", _REMOTE), ("DATABASE", _STORE)) if any(p.search(d) for d in doubles)}
    boundaries = {n for n, p in _BOUNDARIES if p.search(code)} | simulated
    rows = tuple(_norm(source.raw[a:b].partition("(")[2].rpartition(")")[0].rpartition(";")[0] or source.raw[a:b].partition("(")[2].rpartition(")")[0])
                 for n, a, b in test.attributes if (n in ("case", "test_case") or n.startswith("case::")) and "(" in source.code[a:b])
    return TestFacts(test_id="::".join([file.rel, *test.modules, test.name]), path=file.rel, language="rust", oracles=tuple(dict.fromkeys(oracles)),
                     assertions=len(checks), doubles=tuple(doubles), boundaries=tuple(sorted(boundaries)), simulated=tuple(sorted(simulated)),
                     surfaces=tuple(sorted({c.surface for c in checks})), smells=tuple(dict.fromkeys(smells)), declared_level=_level(file.rel),
                     oracle_signature=" ; ".join(sorted(c.text for c in checks)), body_signature=_norm(raw), parameters=rows,
                     basis_signals=_basis_signals(raw), rungs=_rungs(raw, boundaries, simulated))


_MARK = re.compile(r"#\s*\[\s*(?:\w+::)*(?:\w*test|test_case|quickcheck)\b")


def packages(root: Path) -> list[str]:
    """Folders with a `Cargo.toml` that declares a package."""
    return [f for f in folders_with(Path(root), lambda n: n == "Cargo.toml")
            if re.search(r"(?m)^\s*\[package\]", (Path(root) / f / "Cargo.toml").read_text(encoding="utf-8", errors="replace"))]


def tested(root: Path, folder: str) -> bool:
    return any(_MARK.search(p.read_text(encoding="utf-8", errors="replace")) for p in sources(Path(root) / folder))


def rust_facts(root: str | Path) -> list[TestFacts]:
    root, out = Path(root), []
    for folder in packages(root):
        if tested(root, folder):
            crate = Crate(root, folder)
            out += [_fact(file, crate, test) for file in crate.files for test in file.tests]
    return sorted(out, key=lambda f: f.path)
