"""Lua tests as test facts: Busted and plenary (`describe`/`it` with luassert) and LuaUnit, read from the files.

The source is read lexically: comments and strings are blanked, then every block (`function … end`, `if`, `do`,
`repeat … until`) and every bracket is paired in one pass, so what a test contains comes from the language's own
structure. A file whose blocks do not close gives no facts. Assertions are read by the words luassert joins
(`assert.is_not.equal`, `assert.are_same`), so each spelling of a check is the same check. Helpers are followed in the
file and in the test-support modules it requires; nothing runs here.
"""

from __future__ import annotations

import re
from bisect import bisect_left
from dataclasses import dataclass, field
from pathlib import Path

from assertiva.effectiveness import TestFacts

LIMITS = [
    "Lua tests (Busted, plenary, LuaUnit) are read lexically: helper functions are followed in the same file and in the "
    "test-support modules it requires; installed modules, modules of the product and functions built when the test runs are not",
]

_BLANK = re.compile(r"--\[(?P<c>=*)\[.*?(?:\](?P=c)\]|\Z)|--[^\n]*|\[(?P<s>=*)\[.*?(?:\](?P=s)\]|\Z)"
                    r'|"(?:\\.|[^"\\\n])*"?' r"|'(?:\\.|[^'\\\n])*'?", re.S)
_PAIRED = re.compile(r"[()\[\]{}]|\b(?:function|if|do|repeat|end|until)\b")
_CLOSES = {")": ("(",), "]": ("[",), "}": ("{",), "end": ("function", "if", "do"), "until": ("repeat",)}
_WORD = re.compile(r"[A-Za-z_]\w*")
_SPACE = re.compile(r"\s*")
_GROUPS = ("describe", "context", "insulate", "expose")
_TESTS = ("it", "test", "spec")
_HOOKS = ("before_each", "setup", "lazy_setup", "strict_setup")
_BLOCK = re.compile(r"(?<![\w.:])(?:a\.|async\.)?(?P<kind>describe|context|insulate|expose|it|test|spec|before_each|setup|lazy_setup|strict_setup)\s*(?=\()")
_FUNCTION = re.compile(r"\bfunction\b")
_NAMED = re.compile(r"\s*(?P<name>[A-Za-z_][\w.:]*)\s*\(")
_ASSIGNED = re.compile(r"(?P<local>\blocal\s+)?(?<![\w.:])(?P<name>[A-Za-z_][\w.]*)\s*=\s*\Z")
_CALL = re.compile(r"(?<![\w.:])(?P<name>[A-Za-z_]\w*(?:[.:][A-Za-z_]\w*)*)\s*[({\"'\[]")
_REQUIRE = re.compile(r"\blocal\s+(?P<name>\w+)\s*=\s*require\s*\(?\s*[\"'](?P<module>[\w./-]+)[\"']")
_ALIAS = re.compile(r"\blocal\s+(?P<name>\w+)\s*=\s*assert\.(?P<chain>[\w.]+)[ \t]*(?=\n|;|\Z)")
_ASSERT = re.compile(r"(?<![\w.:])assert\b(?!\s*=)")
_UNIT = re.compile(r"(?<![\w.:])(?:\w+[.:])?assert(?P<words>_?[A-Za-z]\w*)\s*\(")
_UNIT_TEST = re.compile(r"(?:[Tt]est\w*[.:])?[Tt]est\w*\Z")
_LUAUNIT = re.compile(r"\bluaunit\b", re.I)
_COMPARES = re.compile(r"==|~=|<=|>=|[<>]")
_STATUS = re.compile(r"(?:^|[._])status(?:_?code)?$", re.I)
_DOUBLE = re.compile(r"(?<![\w.:])(?:stub(?:\.new)?|spy\.on)\s*\(\s*(?P<table>[\w.]+)\s*,\s*[\"'](?P<key>\w+)[\"']"
                     r"|\bpackage\.(?:loaded|preload)\s*(?:\[\s*[\"'](?P<module>[^\"'\n]+)[\"']\s*\]|\.(?P<field>\w+))\s*=(?!=)"
                     r"|(?<![\w.:])mock\s*\(\s*(?P<mocked>[\w.]+)\s*,\s*true")
_WAIT = re.compile(r"(?<![\w.:])(?:\w+[.:])*wait_(?:until|for)\w*\s*(?=\()")  # `helpers.wait_until(f)`: fails when it never happens
_FAILS = re.compile(r"(?<![\w.:])(?:assert\.fail|lu\.fail|luaunit\.fail|error|assert(?=\s*\(\s*false\b))\s*(?=\()")  # after an `if`, this is the check
_SLEEP = re.compile(r"\b(?:ngx|socket|system|copas|vim\.uv|vim\.loop)\.sleep\s*\(|\bos\.execute\s*\(\s*[\"']sleep\s", re.I)
_BOUNDARIES = (("HTTP", re.compile(r":request_uri\s*\(|\bhttps?\.request\s*[({]|\b\w*client:(?:send|request|get|post|put|patch|delete)\s*[({]")),
               ("DATABASE", re.compile(r"\b(?:db|conn|connection|pg|mysql|sqlite|cursor)\w*:(?:query|execute|exec)\s*\(")),
               ("FILESYSTEM", re.compile(r"\bio\.(?:open|lines)\s*\(|\bos\.(?:remove|rename|tmpname)\s*\(|\blfs\.\w+\s*\(")),
               ("PROCESS", re.compile(r"\bos\.execute\s*\(|\bio\.popen\s*\(")))
_REMOTE = re.compile(r"api|http|fetch|client|curl|request", re.I)
_TEST_FOLDERS = {"spec", "specs", "test", "tests"}
_ROOTS = ("", "spec", "test", "tests", "lua", "src", "lib")

_FILLERS = frozenset("is are was were has have be a an the does to of all".split())
_VALUES = frozenset("equal equals eq same near almost items matches match contains contain icontains unique true false covers".split())
_TYPES = frozenset("table string number boolean function userdata thread coroutine callable".split())
_ERROR_DETAIL = frozenset("match matches msg message like".split())


@dataclass
class _Source:
    raw: str
    code: str  # the same length, with comments and the text of strings blanked
    pairs: dict[int, int] = field(default_factory=dict)  # where each block or bracket opens: where it ends

    def end(self, start: int) -> int | None:
        return self.pairs.get(start)


@dataclass(frozen=True)
class _Check:
    start: int
    end: int
    oracle: str
    surface: str
    text: str
    smell: str | None = None
    setup: bool = False  # `local f = assert(io.open(p))`: a precondition of the test when it checks something else


def _source(raw: str) -> _Source:
    def blank(match: re.Match) -> str:
        text = match.group()
        if text.startswith("--"):
            return re.sub(r"[^\n]", " ", text)
        edge = len(match.group("s")) + 2 if text.startswith("[") else 1
        return text[:edge] + re.sub(r"[^\n]", " ", text[edge:-edge]) + text[-edge:] if len(text) >= 2 * edge else text

    source = _Source(raw, _BLANK.sub(blank, raw))
    stack: list[tuple[str, int]] = []
    for match in _PAIRED.finditer(source.code):
        token = match.group()
        if token not in _CLOSES:
            stack.append((token, match.start()))
        elif stack and stack[-1][0] in _CLOSES[token]:
            source.pairs[stack.pop()[1]] = match.end()
    return source


def _outside(source: _Source, pattern: re.Pattern, start: int, end: int):
    """Matches of ``pattern`` between ``start`` and ``end`` that are not inside a nested bracket or block."""
    at = start
    while at < end:
        found = pattern.search(source.code, at, end)
        opened = _PAIRED.search(source.code, at, found.start() if found else end)
        if opened:
            at = max(source.end(opened.start()) or opened.end(), opened.end())
        elif found:
            yield found
            at = found.end()
        else:
            return


_COMMA = re.compile(",")


def _split(source: _Source, start: int, end: int) -> list[tuple[int, int]]:
    """The arguments between two positions, as positions without the surrounding spaces."""
    if not source.code[start:end].strip():
        return []
    cuts = [start, *(m.end() for m in _outside(source, _COMMA, start, end)), end + 1]
    out = []
    for a, b in zip(cuts, cuts[1:]):
        text = source.raw[a:b - 1]
        out.append((a + len(text) - len(text.lstrip()), a + len(text.rstrip())))
    return out


def _arguments(source: _Source, at: int) -> tuple[list[tuple[int, int]], int] | None:
    """The arguments of the call whose arguments start at ``at`` (`(a, b)`, `"text"`, `[[text]]`, `{…}`), and its end."""
    char = source.code[at:at + 1]
    if char in ("(", "{"):
        end = source.end(at)
        if end is None:
            return None
        return (_split(source, at + 1, end - 1) if char == "(" else [(at, end)]), end
    if char and char in "\"'" or re.compile(r"\[=*\[").match(source.code, at):
        text = _BLANK.match(source.raw, at)
        return ([(at, text.end())], text.end()) if text else None
    return None


def _words(name: str) -> list[str]:
    return [w.lower() for w in re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+", name)]


def _oracle(source: _Source, words: list[str], args: list[tuple[int, int]], unit: bool) -> tuple[str, str]:
    """(oracle, surface) of a check from the words that name it."""
    texts = [source.raw[a:b] for a, b in args]
    negated = bool({"not", "no"} & set(words))
    said = set(words) - _FILLERS - {"not", "no"}
    if said & {"error", "errors"}:
        if negated:
            return "VALUE", "RETURN"
        detailed = said & _ERROR_DETAIL or len(args) > 1 and not unit  # LuaUnit: what follows are the function's arguments
        return "SPECIFIC_ERROR" if detailed else "BROAD_ERROR", "EXCEPTION"
    if "status" in said or said & _VALUES and any(_STATUS.search(t) for t in texts) and any(re.fullmatch(r"[1-5]\d\d", t) for t in texts):
        return "STATUS_ONLY", "RESPONSE_STATUS"
    surface = "RESPONSE_BODY" if any(re.search(r"\bbody\b", source.code[a:b]) for a, b in args) else "RETURN"
    if said & {"truthy", "falsy", "eval"}:
        compared = args and next(_outside(source, _COMPARES, *args[0]), None)
        return "VALUE" if compared else "TRUTHY", surface
    if said == {"nil"}:
        return "EXISTENCE" if negated else "VALUE", surface
    if said & _VALUES or unit and said <= {"nan", "inf"}:
        return "VALUE", surface
    if said <= _TYPES and said:
        return "EXISTENCE", surface
    return "HELPER", surface


def _fixed(source: _Source, words: list[str], args: list[tuple[int, int]]) -> str | None:
    """A check whose result does not depend on the code: a value compared with itself, or a constant checked."""
    from .test_facts import DETERMINISM_CHECK

    texts = [re.sub(r"\s+", " ", source.raw[a:b]) for a, b in args]
    said = set(words) - _FILLERS
    if "not" in said or not texts:
        return None
    if said & {"equal", "equals", "same", "eq"} and len(texts) > 1:
        if texts[0] == texts[1] and texts[0] not in ("{}", "{ }"):
            return DETERMINISM_CHECK if "(" in source.code[slice(*args[0])] else "TAUTOLOGY"
        return None
    return "TAUTOLOGY" if said & {"true", "truthy"} and texts[0] == "true" else None


def _luassert(source: _Source, match: re.Match, chain: str | None = None) -> _Check | None:
    """The check that starts at `assert`: `assert.is_true(x)`, `assert.spy(s).was.called_with(1)`, `assert(x == 1)`.
    ``chain`` gives the words of a name that stands for one (`local eq = assert.are.same`)."""
    code, start = source.code, match.start()
    at, words, first, args, called = match.end(), _words(chain or ""), None, [], False
    while True:
        here = _SPACE.match(code, at).end()
        if code.startswith(".", here) and not code.startswith("..", here):
            word = _WORD.match(code, _SPACE.match(code, here + 1).end())
            if not word:
                break
            if called:
                words, called = [], False  # `assert.message("x").is_true(y)`: the last call is the check
            words += _words(word.group())
            first = first or word.group()
            at = word.end()
        elif words and not called and (key := re.compile(r"\[\s*[\"'](\w+)[\"']\s*\]").match(source.raw, here)):
            words += _words(key[1])  # `assert.is["true"](x)`
            at = key.end()
        elif not called and (found := _arguments(source, here)):
            args, at = found
            called = True
            if not words:
                break  # `assert(x)`: what follows is used from the value it returns
        else:
            break
    if not called:
        return None
    text = re.sub(r"\s+", " ", source.raw[start:at]).strip()
    if words == ["fail"]:
        return None
    if first in ("spy", "stub", "mock"):
        return _Check(start, at, "INTERACTION", "INTERACTION", text)
    if words:
        oracle, surface = _oracle(source, words, args, unit=False)
        return _Check(start, at, oracle, surface, text, _fixed(source, words, args))
    value = source.raw[slice(*args[0])] if args else ""
    if not value or value in ("false", "nil"):
        return None  # `assert(false, "unreachable")` marks a branch, it does not check a value
    before = code[max(0, start - 40):start].rstrip()
    used = before.endswith(("=", "(", ",", "{")) or re.search(r"\breturn$", before) or bool(re.match(r"\s*[:.\[]", code[at:at + 40]))
    compared = next(_outside(source, _COMPARES, *args[0]), None)
    return _Check(start, at, "VALUE" if compared else "TRUTHY", "RETURN", text, "TAUTOLOGY" if value == "true" else None,
                  setup=bool(used) and not compared)


def _checks(source: _Source, unit: bool) -> list[_Check]:
    found = [_luassert(source, m) for m in _ASSERT.finditer(source.code)]
    for alias in _ALIAS.finditer(source.code):
        for call in re.finditer(rf"(?<![\w.:]){re.escape(alias['name'])}(?=\s*[({{\"'])", source.code):
            found.append(_luassert(source, call, alias["chain"]))
    if unit:
        for match in _UNIT.finditer(source.code):
            read = _arguments(source, match.end() - 1)
            if read:
                words = _words(match["words"])
                oracle, surface = _oracle(source, words, read[0], unit=True)
                found.append(_Check(match.start(), read[1], oracle, surface, re.sub(r"\s+", " ", source.raw[match.start():read[1]]),
                                    _fixed(source, words, read[0])))
    return _outermost([c for c in found if c])


def _outermost(checks: list[_Check]) -> list[_Check]:
    """The checks in order, without those inside another: what an expected error's function asserts is part of it."""
    out: list[_Check] = []
    for check in sorted(checks, key=lambda c: (c.start, -c.end)):
        if not (out and check.start < out[-1].end):
            out.append(check)
    return out


def _between(items: list, starts: list[int], start: int, end: int) -> list:
    return items[bisect_left(starts, start):bisect_left(starts, end)]


def _functions(source: _Source) -> list[tuple[int, int, str, bool]]:
    """(start, end, name, whether it is local) of the file's named functions, in order."""
    out = []
    for match in _FUNCTION.finditer(source.code):
        end = source.end(match.start())
        if end is None:
            continue
        before = source.code[max(0, match.start() - 200):match.start()]
        named = _NAMED.match(source.code, match.end())
        assigned = None if named else _ASSIGNED.search(before)
        if named or assigned:
            local = re.search(r"\blocal\s+\Z", before) if named else assigned["local"]
            out.append((match.start(), end, (named or assigned)["name"], bool(local)))
    return out


def _helpers(source: _Source, checks: list[_Check], known: set[str], support: bool) -> set[str]:
    """The names of the file's functions that check something, directly or through one another. In a support module a
    plain `assert(f())` usually guards the set-up, so there only a comparison counts."""
    functions = _functions(source)
    proven = {name for _, _, name, _ in functions} & known
    callers: dict[str, set[str]] = {}
    events = [(c.start, None) for c in checks if not c.setup and not (support and c.text.startswith("assert(") and c.oracle == "TRUTHY")]
    events += [(m.start(), m["name"]) for m in _CALL.finditer(source.code)]
    events.sort(key=lambda e: e[0])
    stack: list[tuple[int, str]] = []
    at = 0
    direct: set[str] = set()
    for position, called in events:
        while at < len(functions) and functions[at][0] <= position:
            start, end, name, _ = functions[at]
            while stack and stack[-1][0] <= start:
                stack.pop()
            if stack:
                callers.setdefault(name, set()).add(stack[-1][1])  # a function made inside another belongs to it
            stack.append((end, name))
            at += 1
        while stack and stack[-1][0] <= position:
            stack.pop()
        if stack and called is None:
            direct.add(stack[-1][1])
        elif stack:
            callers.setdefault(called, set()).add(stack[-1][1])
    queue = list(direct | proven | known)
    seen = set(queue)
    while queue:
        for caller in callers.get(queue.pop(), ()):
            if caller not in seen:
                seen.add(caller)
                queue.append(caller)
    return seen & {name for _, _, name, _ in functions}


class _Project:
    def __init__(self, root: Path):
        self.root = root
        self.modules: dict[str, set[str]] = {}

    def _module(self, name: str) -> str | None:
        """The test-support file a `require` names: under the project, a test folder or a source folder."""
        path = name.replace(".", "/").strip("/")
        for base in _ROOTS:
            for candidate in (f"{path}.lua", f"{path}/init.lua"):
                rel = f"{base}/{candidate}" if base else candidate
                if _TEST_FOLDERS & set(rel.lower().split("/")[:-1]) and ".." not in rel.split("/") and (self.root / rel).is_file():
                    return rel
        return None

    def required(self, source: _Source) -> set[str]:
        """`name.function` for every checking function of the support modules a file requires."""
        out = set()
        for match in _REQUIRE.finditer(source.raw):
            if source.code[match.start():match.start() + 5] == "local" and (rel := self._module(match["module"])):
                out |= {f"{match['name']}{mark}{function}" for function in self._checking(rel) for mark in ".:"}
        return out

    def _checking(self, rel: str) -> set[str]:
        if rel not in self.modules:
            self.modules[rel] = set()  # modules that require each other
            source = _source((self.root / rel).read_text(encoding="utf-8", errors="replace"))
            proven = _helpers(source, _checks(source, unit=bool(_LUAUNIT.search(source.raw))), self.required(source), support=True)
            self.modules[rel] = {re.split(r"[.:]", name)[-1] for name in proven}
        return self.modules[rel]


def _name(source: _Source, start: int, end: int) -> str:
    """A test's name as the runner prints it; what is computed appears between braces."""
    parts, at = [], start
    for cut in [*re.finditer(r"\.\.", source.code[start:end]), None]:
        stop = start + cut.start() if cut else end
        piece = source.raw[at:stop].strip()
        quoted = re.fullmatch(r"\"(.*)\"|'(.*)'|\[\[(.*)\]\]", piece, re.S)
        parts.append(next(g for g in quoted.groups() if g is not None) if quoted else "{" + piece + "}")
        at = start + cut.end() if cut else end
    return re.sub(r"\s+", " ", "".join(parts)).strip()


@dataclass(frozen=True)
class _Test:
    name: str
    start: int
    end: int
    hooks: tuple[tuple[int, int], ...] = ()


def _test_makers(source: _Source, functions: list[tuple[int, int, str, bool]]) -> set[str]:
    """The file's functions that make a test named by their argument: `it(title .. " as JSON", fn(…))`."""
    taking: dict[str, list[tuple[int, int, str]]] = {}
    for start, end, name, _ in functions:
        opened = source.code.find("(", start, end)
        for a, b in _split(source, opened + 1, (source.end(opened) or opened + 1) - 1):
            taking.setdefault(source.code[a:b], []).append((start, end, name))
    makers = set()
    for match in _BLOCK.finditer(source.code):
        titled = _WORD.match(source.code, _SPACE.match(source.code, match.end() + 1).end())
        if titled and match["kind"] in _TESTS:
            makers |= {name for start, end, name in taking.get(titled.group(), ()) if start < match.start() < end}
    return makers


def _busted(source: _Source) -> list[_Test]:
    functions = _functions(source)
    named = {name: (start, end) for start, end, name, _ in functions}
    makers = _test_makers(source, functions)
    blocks = [(m.start(), m.end(), m["kind"]) for m in _BLOCK.finditer(source.code)]
    if makers:
        blocks += [(m.start(), m.end("name"), "it") for m in _CALL.finditer(source.code) if m["name"] in makers]
        blocks.sort()
    skip = [named[name] for name in makers]
    groups: list[tuple[int, str, list]] = [(len(source.code), "", [])]
    found = []
    for at, opens, kind in blocks:
        read = _arguments(source, _SPACE.match(source.code, opens).end())
        if not read or not read[0] or any(start <= at < end for start, end in skip):
            continue
        args, end = read
        given = args[0 if kind in _HOOKS else -1]
        opened = _FUNCTION.search(source.code, *given)
        body = (opened.start(), source.end(opened.start())) if opened else named.get(source.code[slice(*given)])
        if not body or not body[1] or kind not in _HOOKS and len(args) < 2:
            continue
        while len(groups) > 1 and groups[-1][0] <= at:
            groups.pop()
        if kind in _HOOKS:
            groups[-1][2].append(body)
        elif kind in _GROUPS:
            groups.append((end, _name(source, *args[0]), []))
        else:
            name = " ".join(filter(None, [*(g[1] for g in groups), _name(source, *args[0])]))
            found.append((name, *body, [g[2] for g in groups]))
    return [_Test(name, start, end, tuple(h for hooks in within for h in hooks)) for name, start, end, within in found]


def _luaunit(source: _Source) -> list[_Test]:
    return [_Test(name.replace(":", "."), start, end) for start, end, name, local in _functions(source)
            if not local and _UNIT_TEST.fullmatch(name)]


_BRANCH = re.compile(r"\b(?:elseif|else)\b")
_IF = re.compile(r"\bif\b")
_FOR = re.compile(r"\bfor\b")
_DO = re.compile(r"\bdo\b")
_PCALL = re.compile(r"(?<![\w.:])x?pcall\s*(?=\()")


def _may_not_run(source: _Source, test: _Test, checks: list[_Check]) -> str | None:
    """The smell of a test whose every check sits in an `if` that has a branch without one: over a loop's cases it is a
    filter. What a wait's function decides is not one: the wait goes on until the check ran."""
    starts = [c.start for c in checks]
    waits = _spans(source, _WAIT, test)
    partial = []
    for match in _IF.finditer(source.code, test.start, test.end):
        end = source.end(match.start())
        if end and _between(checks, starts, match.end(), end) and not _inside(match.start(), waits):
            branches = list(_outside(source, _BRANCH, match.end(), end - 3))
            cuts = [match.end(), *(b.end() for b in branches), end]
            complete = any(b.group() == "else" for b in branches)
            if not complete or not all(_between(checks, starts, a, b) for a, b in zip(cuts, cuts[1:])):
                partial.append((match.start(), end))
    if not partial or not all(_inside(c.start, partial) for c in checks):
        return None
    loops = []
    for match in _FOR.finditer(source.code, test.start, test.end):
        opened = next(_outside(source, _DO, match.end(), test.end), None)
        if opened and (end := source.end(opened.start())):
            loops.append((opened.start(), end))
    return "FILTERED_LOOP_ASSERTION" if all(_inside(start, loops) for start, _ in partial) else "CONDITIONAL_ASSERTION"


def _spans(source: _Source, call: re.Pattern, test: _Test) -> list[tuple[int, int]]:
    return [(m.end(), end) for m in call.finditer(source.code, test.start, test.end) if (end := source.end(m.end()))]


def _inside(position: int, spans: list[tuple[int, int]]) -> bool:
    return any(start <= position < end for start, end in spans)


def _ignored(source: _Source, test: _Test, checks: list[_Check]) -> bool:
    """A check inside a `pcall` whose result nothing reads: its failure stops there."""
    starts = [c.start for c in checks]
    for match in _PCALL.finditer(source.code, test.start, test.end):
        end = source.end(match.end())
        before = source.code[max(test.start, match.start() - 60):match.start()].rstrip()
        read = before.endswith(("=", "(", ",", "{")) or re.search(r"\b(?:return|if|not|and|or|while|until)$", before)
        if end and not read and _between(checks, starts, match.end(), end):
            return True
    return False


def _facts(source: _Source, rel: str, test: _Test, checks: list[_Check], calls: list[re.Match]) -> TestFacts:
    from .test_facts import _basis_signals, _determinism_oracles, _level, _norm, _rungs, _time_is_subject

    body = source.raw[test.start:test.end]
    code = source.code[test.start:test.end]
    if any(not c.setup for c in checks) or calls:
        checks = [c for c in checks if not c.setup]
    helpers = [_Check(m.start(), m.end(), "HELPER", "RETURN", m["name"] + "(…)") for m in calls]
    checks = _outermost([*checks, *helpers])
    smell = _may_not_run(source, test, checks) if checks else None
    if not checks:  # `if not found then assert.fail("…") end` checks its condition
        decided = [span for m in _IF.finditer(source.code, test.start, test.end) if (span := (m.start(), source.end(m.start())))[1]]
        checks = [_Check(a, b, "GUARD", "RETURN", _norm(source.raw[a:b])) for a, b in decided if any(True for _ in _FAILS.finditer(source.code, a, b))]
        checks = _outermost(checks)
    if not checks:
        checks = [_Check(start, end, "EXISTENCE", "STATE", _norm(source.raw[start:end])) for start, end in _spans(source, _WAIT, test)]
    oracles, smells = [c.oracle for c in checks], [c.smell for c in checks if c.smell]
    oracles, smells = _determinism_oracles(oracles, smells, len(checks))
    if smell:
        smells.append(smell)
    if _ignored(source, test, checks):
        smells.append("SWALLOWED_EXCEPTION")
    if any(code[m.start():m.start() + 2].strip() for m in _SLEEP.finditer(body)) and not _time_is_subject(test.name, body):
        smells.append("SLEEP")
    doubles = []
    for start, end in (*test.hooks, (test.start, test.end)):
        for match in _DOUBLE.finditer(source.raw, start, end):
            if source.code[match.start()] != " ":
                doubles.append(f"{match['table']}.{match['key']}" if match["key"] else match["module"] or match["field"] or match["mocked"])
    doubles = list(dict.fromkeys(doubles))
    if len(doubles) >= 4:
        smells.append("EXCESSIVE_MOCKING")
    simulated = {"HTTP"} if any(_REMOTE.search(d) for d in doubles) else set()
    boundaries = {name for name, pattern in _BOUNDARIES if pattern.search(code)} | simulated
    return TestFacts(test_id=f"{rel}::{test.name}", path=rel, language="lua", oracles=tuple(dict.fromkeys(oracles)), assertions=len(checks),
                     doubles=tuple(doubles), boundaries=tuple(sorted(boundaries)), simulated=tuple(sorted(simulated)),
                     surfaces=tuple(sorted({c.surface for c in checks})), smells=tuple(dict.fromkeys(smells)), declared_level=_level(rel),
                     oracle_signature=" ; ".join(sorted(c.text for c in checks)), body_signature=_norm(body), basis_signals=_basis_signals(body),
                     rungs=_rungs(body, boundaries, simulated))


def _is_test_file(path: Path) -> bool:
    return path.suffix == ".lua" and (bool(re.search(r"(?:^|[_\-.])(?:spec|test|tests)(?:[_\-.]|$)", path.stem.lower()))
                                      or bool(_TEST_FOLDERS & {p.lower() for p in path.parts[-6:-1]}))


def lua_facts(root: str | Path) -> list[TestFacts]:
    from .test_facts import _walk

    root = Path(root)
    project, out = _Project(root), []
    for path in _walk(root, lambda p: p.suffix == ".lua" and _is_test_file(p.relative_to(root))):
        raw = path.read_text(encoding="utf-8", errors="replace")
        unit = bool(_LUAUNIT.search(raw))
        if not unit and not re.search(r"\b(?:it|test|spec)\s*\(", raw):
            continue
        source = _source(raw)
        tests: list[_Test] = []
        for test in sorted(_busted(source) + (_luaunit(source) if unit else []), key=lambda t: t.start):
            if not (tests and test.start < tests[-1].end):  # a test written inside another is that test's own material
                tests.append(test)
        if not tests:
            continue
        checks = _checks(source, unit)
        starts = [c.start for c in checks]
        known = project.required(source)
        known |= _helpers(source, checks, known, support=False)
        calls = [m for m in _CALL.finditer(source.code) if m["name"] in known and not re.search(r"\bfunction\s+$", source.code[max(0, m.start() - 12):m.start()])]
        called = [m.start() for m in calls]
        rel = path.relative_to(root).as_posix()
        out += [_facts(source, rel, t, _between(checks, starts, t.start, t.end), _between(calls, called, t.start, t.end)) for t in tests]
    return out
