"""Language extractors for test effectiveness: each turns its language's tests into the shared ``TestFacts``.

Python reads the AST (the same analysis as the weak-oracle signals, so helpers, guards and interaction checks count).
JavaScript/TypeScript (Jest, Vitest, Testing Library, Playwright, Cypress) and Kotlin/Java (JUnit 4/5, kotlin.test,
Kotest, Espresso, Compose UI test, MockK/Mockito) are read lexically: test blocks are found by their declaration and
brace matching, assertions by their matcher names. Checks made elsewhere, in a helper function, a page object
or a fixture, are followed by ``javascript_objects`` and ``jvm_objects`` while the code names where they come from; that
limit is stated with the results and the agent reads the code when it matters.
"""

from __future__ import annotations

import ast
import os
import re
from dataclasses import replace
from pathlib import Path
from typing import NamedTuple

from assertiva.adapters.python_test_classes import nodes
from assertiva.effectiveness import TestFacts

_MANIFESTS = ("package.json", "pyproject.toml", "setup.py", "settings.gradle", "settings.gradle.kts", "build.gradle",
              "build.gradle.kts", "pom.xml", "manage.py", "go.mod", "Cargo.toml")
_SKIP_DIRS = {"node_modules", ".git", "build", "dist", ".gradle", "venv", ".venv", "__pycache__", "target", "coverage"}
_LEVEL_WORDS = (("e2e", "E2E"), ("end-to-end", "E2E"), ("integration", "INTEGRATION"), ("integrationtest", "INTEGRATION"),
                ("functional", "FUNCTIONAL"), ("contract", "CONTRACT"), ("unit", "UNIT"))
LIMITS = {
    "python": ["Python tests are read from their syntax tree: helpers, page objects, fixtures and what functions return are followed "
               "in the test modules, the test-support folders and the project's own plugins; installed plugins are not"],
    "javascript": ["JavaScript/TypeScript tests are read lexically: helper functions, objects, fixtures and what functions return are "
                   "followed in the same file and in the test-support files it imports by a relative path, by an alias of TypeScript, Node, "
                   "Jest or Vite, or from a package of the same workspace; installed packages, aliases that a configuration computes and "
                   "macros are not",
                   "fixture projects inside test directories (tests/fixtures, testdata, __fixtures__) are inputs of the tests and are not read"],
    "jvm": ["Kotlin/Java tests are read lexically: helper functions, objects, base tests, extensions and what functions return are "
            "followed across the project's test sources and the modules made for tests; an object whose class the code does not "
            "name and helpers in the main sources of a product module are not",
            "fixture projects inside test directories (tests/fixtures, testdata, __fixtures__) are inputs of the tests and are not read"],
}


_FIXTURE_DIRS = {"fixtures", "__fixtures__", "testdata", "test-fixtures", "test_data"}
_TEST_DIRS = {"tests", "test", "__tests__", "spec", "specs"}


def _walk(root: Path, predicate) -> list[Path]:
    """Files under ``root``, skipping tooling directories and fixture projects inside test directories (inputs of
    the tests, not tests of this project; the Python inventory skips them through the runner's own settings)."""
    from assertiva.config import excluded, is_excluded

    skip = excluded(root)  # the project's `[scan] exclude`
    out = []
    for current, dirs, files in os.walk(root):
        here = Path(current).relative_to(root)
        inside_tests = bool(_TEST_DIRS & set(here.parts))
        dirs[:] = [d for d in dirs if d not in _SKIP_DIRS and not d.startswith(".") and not (inside_tests and d in _FIXTURE_DIRS)
                   and not is_excluded((here / d).as_posix(), skip)]
        out += [Path(current) / f for f in files if predicate(Path(current) / f) and not is_excluded((here / f).as_posix(), skip)]
    return sorted(out)


def _level(rel: str, extra: str = "") -> str | None:
    text = (rel + " " + extra).lower().replace("\\", "/")
    for word, level in _LEVEL_WORDS:
        if re.search(rf"(^|[/_\-. @(\"']){word}([/_\-. )\"']|$)", text):
            return level
    return None


_TIME_SUBJECT = re.compile(r"time_?out|expir|deadline|\bttl\b|_ttl|ttl_|debounce|throttl|elapsed|backoff|stale|clock|"
                           r"Timeout(Error|Exception|CancellationException)|TimeoutError", re.I)


def _time_is_subject(test_id: str, body: str) -> bool:
    """Whether time itself is what the test checks (timeouts, expiry, debounce): then a sleep or wait is the stimulus."""
    body = re.sub(r"\b(setTimeout|waitForTimeout|clearTimeout)\b", " ", body)  # the waiting call itself is not the subject
    return bool(_TIME_SUBJECT.search(test_id) or _TIME_SUBJECT.search(body))


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


# --- shared lexical helpers --------------------------------------------------------------------

def _strip_strings_and_comments(text: str, strings: bool = True) -> str:
    """Same length, with string contents and comments blanked, so braces inside them are not counted (``strings=False``
    blanks only the comments: what the code says, without the text a reader commented out)."""
    out, i, n = list(text), 0, len(text)
    while i < n:
        c = text[i]
        if text.startswith("//", i):
            j = text.find("\n", i)
            j = n if j < 0 else j
            out[i:j] = " " * (j - i)
            i = j
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            j = n if j < 0 else j + 2
            out[i:j] = [ch if ch == "\n" else " " for ch in text[i:j]]
            i = j
        elif c in "\"'`":
            j = i + 1
            while j < n and text[j] != c:
                j += 2 if text[j] == "\\" else 1
            if strings:
                out[i + 1:j] = " " * max(0, j - i - 1)
            i = j + 1
        else:
            i += 1
    return "".join(out)


def _top_level_items(clean: str, start: int, end: int) -> list[tuple[int, int]]:
    """Spans of the comma-separated items between ``start`` and ``end`` at bracket depth 0 (strings and comments
    already blanked in ``clean``), so a row that holds arrays or objects stays one row."""
    spans, depth, begin = [], 0, start
    for i in range(start, end):
        ch = clean[i]
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        elif ch == "," and depth == 0:
            spans.append((begin, i))
            begin = i + 1
    spans.append((begin, end))
    return [(a, b) for a, b in spans if clean[a:b].strip()]


def _calls(text: str, clean: str, name: str):
    """Each call ``name(...)`` in ``text``: (start, argument spans, index after the closing parenthesis). Found on
    ``clean`` (strings and comments blanked, same length) so parentheses inside strings do not count; the spans index
    both, and comparisons read ``text`` so that ``f("a")`` and ``f("b")`` stay different."""
    for m in re.finditer(rf"(?<![\w.$]){name}\s*\(", clean):
        found = _arguments(clean, m.end() - 1)
        if found is not None:
            yield m.start(), *found


PAREN = r"\((?:[^()]++|\((?:[^()]++|\((?:[^()]++|\([^()]*+\))*+\))*+\))*+\)"  # the arguments of a call, nested four deep
# what is chained to an object: a page object's methods return the object, `cart.open().expectTotal(3)`
CHAIN = rf"(?:\s*[?!]*\.\s*[\w$]+\s*{PAREN})*"
_CHAINED = re.compile(CHAIN)
ANY_OBJECT = rf"(?:[\w$]+(?:\s*{PAREN})?(?:\s*[?!]*\.\s*[\w$]+(?:\s*{PAREN})?)*?\s*[?!]*\.\s*)?"


def _arguments(clean: str, opening: int) -> tuple[list[tuple[int, int]], int] | None:
    """The argument spans of the parenthesis at ``opening`` and the index after its match (None when unbalanced)."""
    depth = 0
    for i in range(opening, len(clean)):
        depth += {"(": 1, ")": -1}.get(clean[i], 0)
        if depth == 0:
            return _top_level_items(clean, opening + 1, i), i + 1
    return None


# A check that compares a call with the same call (inline, or through a name assigned from it just before): it runs the
# code twice and fails only on nondeterminism. A marker between the smell readers and the fact builders, never a smell.
DETERMINISM_CHECK = "DETERMINISM_CHECK"


def _calls_code(text: str, span: tuple[int, int]) -> bool:
    return "(" in text[span[0]:span[1]]


def _determinism_oracles(oracles: list[str], smells: list[str], checks: int) -> tuple[list[str], list[str]]:
    """Python's reading (AG-05, AXF-03) for the lexical readers (DG-0101-09): when every check of the test is a
    determinism check, its oracle is DETERMINISM; the marker never reaches the reported smells."""
    marked = smells.count(DETERMINISM_CHECK)
    smells = [s for s in smells if s != DETERMINISM_CHECK]
    if marked and marked >= checks and set(oracles) <= {"VALUE"}:
        oracles = ["DETERMINISM"]
    return oracles, smells


def _same(text: str, a: tuple[int, int], b: tuple[int, int]) -> bool:
    return _norm(text[a[0]:a[1]]) == _norm(text[b[0]:b[1]])


def _expected_from_same_call(text: str, clean: str, start: int, actual: tuple[int, int], expected: tuple[int, int]) -> bool:
    """`const expected = total(cart)` (or `val`/`var`/a typed local) on the line just before an assertion of
    `total(cart)` against `expected`: the same call twice, a weak determinism check in every language (AXF-03 for
    Python, DG-0101-09 here)."""
    before = clean.rfind("\n", 0, start)
    previous = clean.rfind("\n", 0, max(before, 0))
    if before < 0:
        return False
    line = re.match(r"\s*(?:const|let|var|val|final\s+\w+|[A-Z]\w*(?:<[^>]*>)?)\s+(?P<name>\w+)\s*(?::\s*[\w<>?]+\s*)?=\s*(?P<value>.+?);?\s*$",
                    clean[previous + 1:before])
    if line is None or "(" not in line.group("value"):
        return False
    offset = previous + 1
    value = _norm(text[offset + line.start("value"):offset + line.end("value")].rstrip().rstrip(";"))
    name = line.group("name")
    sides = [_norm(text[a:b]) for a, b in (actual, expected)]
    return name in sides and value in sides and len(re.findall(rf"\b{name}\s*=[^=]", clean)) == 1


_BASIS = (
    ("PROPERTY", re.compile(r"@(?:hypothesis\.)?given\b|\bfc\.(?:assert|property|asyncProperty)\s*\(|@Property\b|@ForAll\b|\bcheckAll\b|\bforAll\s*[({<]")),
    ("SCHEMA", re.compile(r"\bjsonschema\.validate\s*\(|\bvalidate\(\s*instance\s*=|toMatchSchema\s*\(|toMatchJsonSchema\s*\(|matchesJsonSchema|JsonSchemaValidator")),
    ("SNAPSHOT", re.compile(r"toMatch(?:Inline)?Snapshot\s*\(|toThrowErrorMatchingSnapshot|toHaveScreenshot\s*\(|expectSelfie\s*\(|assert_match_snapshot\s*\(")),
    ("GOLDEN_FILE", re.compile(r"(?i)[\w./-]*(?:golden|approved|expected)[\w./-]*\.(?:json|txt|xml|html|csv|ya?ml|out)\b")),
    ("APPROVAL", re.compile(r"\bApprovals\.verify\w*\s*\(|\bverify_(?:as_json|all|file|xml|html)\s*\(")),
)


_DISPOSABLE = re.compile(r"[Tt]estcontainers|(?:Generic|Postgres|PostgreSQL|MySql|MySQL|MariaDB|Redis|Mongo|MongoDB|Kafka|LocalStack|Neo4j|Elasticsearch)Container\b|@Container\b|docker_compose|DockerCompose")
_INTERCEPT = re.compile(r"responses\.(?:activate|add)|respx\.|requests_mock|httpretty|\bnock\(|setupServer\(|setupWorker\(|"
                        r"\bpage\.route\(|\bcy\.intercept\(|msw")
_SIMULATOR = re.compile(r"MockWebServer|WireMock|MockEngine|:memory:|\bH2\b|jdbc:h2|inMemoryDatabaseBuilder|mongomock|fakeredis|"
                        r"\bmoto\b|mock_aws|@mock_|Robolectric|jsdom|happy-dom|\brender\(|\bmount\(")
_IN_PROCESS = re.compile(r"\bclient\.(?:get|post|put|patch|delete)\(|\bself\.client\.|TestClient\(|request\(\s*app\b|supertest|"
                         r"mockMvc|MockMvc|webTestClient|test_client\(")


def _rungs(text: str, boundaries, simulated) -> tuple[str, ...]:
    """Each boundary with the rung its code shows (``effectiveness.LADDER``): a disposable real service wins over a
    simulated one, interception over a plain double; a crossed boundary is IN_PROCESS for framework test clients."""
    out = []
    for boundary in sorted(boundaries):
        if boundary in ("BROWSER", "DEVICE"):
            rung = "SIMULATOR" if boundary in simulated else "REAL"
        elif _DISPOSABLE.search(text):
            rung = "DISPOSABLE_REAL"
        elif boundary in simulated:
            rung = "INTERCEPTED" if _INTERCEPT.search(text) else "SIMULATOR" if _SIMULATOR.search(text) else "DOUBLE"
        elif boundary in ("HTTP", "NETWORK") and _IN_PROCESS.search(text):
            rung = "IN_PROCESS"
        elif boundary == "DATABASE" and _SIMULATOR.search(text):
            rung = "SIMULATOR"
        else:
            rung = "REAL"
        out.append(f"{boundary}:{rung}")
    return tuple(out)


def _basis_signals(text: str) -> tuple[str, ...]:
    """Where a test's expected values visibly come from (see ``TestFacts.basis_signals``), read from its source."""
    return tuple(name for name, pattern in _BASIS if pattern.search(text))


# Chai: `expect(x).to.equal(3)`, `expect(x).to.be.true`, `x.should.equal(3)`. Words that only join the sentence, and
# methods that check nothing until they are called; any other word is a check, a plugin's or the project's own included.
_CHAI_WORDS = frozenset("to be been is that which and has have with at of same but does still also not deep nested own ordered any all "
                        "itself eventually".split())
_CHAI_METHODS = frozenset("equal equals eq eql eqls above gt greaterThan least gte below lt lessThan most lte within property lengthOf length "
                          "match matches string keys key throw throws instanceof instanceOf a an members oneOf closeTo approximately satisfy "
                          "satisfies include includes contain contains respondTo status calledWith rejectedWith".split())
_CHAI_AS = {**dict.fromkeys(("equal", "equals", "eq"), "toBe"), **dict.fromkeys(("eql", "eqls"), "toEqual"),
            **dict.fromkeys(("above", "gt", "greaterThan"), "toBeGreaterThan"), **dict.fromkeys(("least", "gte"), "toBeGreaterThanOrEqual"),
            **dict.fromkeys(("exist", "exists"), "toBeDefined"), "ok": "toBeTruthy", "matchSnapshot": "toMatchSnapshot",
            **dict.fromkeys(("throw", "throws", "rejected", "rejectedWith"), "toThrow")}


def _chai_checks(text: str, clean: str):
    """(start, whether it checks, end, [(value, matcher, expected span)]) of each Chai sentence, its checks named as their
    `expect` equivalents."""
    begins = [(start, args[0], after) for start, args, after in _calls(text, clean, "expect") if args]
    for m in re.finditer(r"(?P<value>(?<![\w$.\[\]])[\w$.\[\]]+(?:\([^()]*\))?)\s*\.\s*should\b(?=\s*\.)", clean):
        begins.append((m.start(), m.span("value"), m.end()))
    word = re.compile(r"\s*\.\s*(?P<word>[\w$]+)\s*(?P<call>\()?")
    for start, value, at in begins:
        checks, first = [], word.match(clean, at)
        if first is None or first.group("word") not in _CHAI_WORDS and clean[start:at].startswith("expect"):
            continue
        while m := word.match(clean, at):
            name, at, expected = m.group("word"), m.end("word"), None
            if re.match(r"to[A-Z]", name):  # `expect(x).not.toBe(3)`
                break
            if m.group("call"):
                found = _arguments(clean, m.end() - 1)
                if found is None:
                    break
                expected, at = (found[0][0] if found[0] else (at, at)), found[1]
            elif name in _CHAI_METHODS:
                continue
            if name not in _CHAI_WORDS:
                subject = text[value[0]:value[1]] + (".status" if name == "status" else "")
                matcher = "toHaveBeenCalled" if name.startswith("called") else "toBe" if name == "status" else _CHAI_AS.get(name, name)
                checks.append((subject, matcher, expected))
        else:
            yield start, bool(checks), at, checks


def _js_assertion_smells(text: str, clean: str, names: dict[str, str]) -> list[str]:
    """Assertions that cannot fail in Jest/Vitest-style `expect`: no matcher (`expect(x)` alone), a matcher named but
    not called (`expect(spy).toHaveBeenCalled`), the same expression on both sides, and an expected value computed by
    the same call just before."""
    smells = []
    chai = {start: checks for start, checked, _, checks in _chai_checks(text, clean) if checked}
    for start, args, after in _calls(text, clean, "expect"):
        if len(args) != 1:
            continue
        if start in chai:
            for _, matcher, expected in chai[start]:
                if expected and matcher in ("toBe", "toEqual") and _same(text, args[0], expected):
                    smells.append(DETERMINISM_CHECK if _calls_code(text, args[0]) else "TAUTOLOGY")
                elif expected and matcher in ("toBe", "toEqual") and _expected_from_same_call(text, clean, start, args[0], expected):
                    smells.append(DETERMINISM_CHECK)
            continue
        chain = re.match(r"\s*(?:\.\s*(?:not|resolves|rejects|soft)\b\s*)*(?:\.\s*(?P<matcher>\w+)\s*(?P<call>\()?)?", clean[after:])
        if chain.group("matcher") is None or chain.group("call") is None:
            smells.append("NO_OP_ASSERTION")
            continue
        if chain.group("matcher") in ("toBe", "toEqual", "toStrictEqual"):
            found = _arguments(clean, after + chain.start("call"))
            if found and len(found[0]) == 1:
                expected = found[0][0]
                if _same(text, args[0], expected):
                    smells.append(DETERMINISM_CHECK if _calls_code(text, args[0]) else "TAUTOLOGY")
                elif _expected_from_same_call(text, clean, start, args[0], expected):
                    smells.append(DETERMINISM_CHECK)
    for start, method, args in _node_assertions(text, clean, names):
        if method in _NODE_EQUALITY and len(args) >= 2:
            if _same(text, args[0], args[1]):
                smells.append(DETERMINISM_CHECK if _calls_code(text, args[0]) else "TAUTOLOGY")
            elif _expected_from_same_call(text, clean, start, args[0], args[1]):
                smells.append(DETERMINISM_CHECK)
        elif method in ("", "ok") and args and re.fullmatch(r"\s*(true|[1-9]\d*)\s*", text[args[0][0]:args[0][1]]):
            smells.append("TAUTOLOGY")
    return smells


# Node's own `assert` module, which `node --test` projects use instead of `expect` (also `t.assert` and `assert.strict`)
_NODE_EQUALITY = {"equal", "strictEqual", "deepEqual", "deepStrictEqual"}
_NODE_METHODS = _NODE_EQUALITY | {"ok", "notEqual", "notStrictEqual", "notDeepEqual", "notDeepStrictEqual", "partialDeepStrictEqual", "throws",
                                  "rejects", "doesNotThrow", "doesNotReject", "match", "doesNotMatch", "ifError", "fail"}
_NODE_MODULE = re.compile(r"(?:node:)?assert(?:/strict)?")
# Read on the code with strings and comments blanked, so an import inside either is not one; the module's name is then
# read from the text at the same place.
_JS_IMPORT = re.compile(r"\bimport\s+(?P<names>[^;\"'()=]+?)\s*\bfrom\s*(?P<q>[\"'])(?P<spec>[^\"']*)(?P=q)|"
                        r"\b(?:const|let|var)\s+(?P<bound>\{[^}]*\}|[\w$]+)\s*=\s*(?:require|await\s+import)\(\s*(?P<q2>[\"'])(?P<spec2>[^\"']*)(?P=q2)\s*\)"
                        r"(?:\.(?P<member>\w+))?")
_JS_DECLARED = re.compile(r"\b(?:const|let|var)\s+(?P<bound>\{[^}]*\}|[\w$]+)\s*=(?![=>])\s*")
# `const { equal } = assert` and `const same = assert.equal`: the whole right side is the module or one of its members
_NODE_TAKEN = re.compile(r"(?P<module>t\.assert\b|[\w$]+)(?:\.strict\b)?(?:\.(?P<member>\w+))?[ \t]*(?=[;,}\n]|$)")
_NODE_NAMES = {"assert": "", "t.assert": ""}  # local name -> the method it is, "" for the module itself


def _js_clause(clause: str) -> list[tuple[str, str]]:
    """(imported name, local name) of an import clause or of a `const` pattern; "default" and "*" for the module's own."""
    braces = re.search(r"\{([^}]*)\}", clause)
    pairs = []
    for item in braces.group(1).split(",") if braces else ():
        imported, *alias = re.split(r"\s+as\s+|\s*:\s*", item.strip())
        if imported:
            pairs.append((imported, alias[0] if alias else imported))
    whole = re.match(r"(?P<all>\*\s*as\s+)?(?P<name>[\w$]+)", clause)
    if whole:
        pairs.append(("*" if whole.group("all") else "default", whole.group("name")))
    return pairs


def _js_imports(text: str, clean: str, types: bool = False) -> list[tuple[int, str, list[tuple[str, str]]]]:
    """(position, module, [(imported, local)]) of each import and require; an import of types only brings no value, and
    is left out unless ``types``."""
    out = []
    for m in _JS_IMPORT.finditer(clean):
        clause = m.group("names") or m.group("bound")
        if of_types := re.match(r"type\s+(?=[\w${*])(?!from\b)", clause):
            if not types:
                continue
            clause = clause[of_types.end():]
        group = "spec" if m.group("names") else "spec2"
        pairs = _js_clause(clause)
        if m.group("bound"):  # `const name = require(...)` is the whole module, `require(...).name` one member of it
            pairs = [(m.group("member") or "*", local) if imported == "default" else (imported, local) for imported, local in pairs]
        out.append((m.start(), text[m.start(group):m.end(group)], pairs))
    return out


def _innermost_block(clean: str, blocks: list[tuple[int, int]], position: int) -> tuple[int, int]:
    """The smallest brace block around ``position``, or the whole file. ``blocks`` is filled once per file."""
    if not blocks:
        blocks.append((0, len(clean)))
        opened = []
        for m in re.finditer(r"[{}]", clean):
            if m.group() == "{":
                opened.append(m.start())
            elif opened:
                blocks.append((opened.pop(), m.end()))
    return min((b for b in blocks if b[0] <= position < b[1]), key=lambda b: b[1] - b[0])


def _in_scope(found: list[tuple], start: int, end: int) -> list[tuple]:
    """Of the ``(position, block, ...)`` entries, those a piece of code sees: declared around it, then inside it."""
    inside = [f for f in found if start <= f[0] < end]
    return [f for f in found if not start <= f[0] < end and f[1][0] <= start and end <= f[1][1]] + inside


def _node_bindings(clean: str, imports: list, blocks: list) -> list[tuple]:
    """(position, block, local name, method) of the names a file gives to Node's `assert` module ("") and to its methods.
    The method is None where a declaration gives such a name to something else."""
    found: list[tuple] = []

    def bind(position: int, pairs: list[tuple[str, str]]) -> None:
        for imported, local in pairs:
            method = "" if imported in ("*", "default", "strict") else imported if imported in _NODE_METHODS else None
            if method is not None or any(f[2] == local for f in found):
                found.append((position, _innermost_block(clean, blocks, position), local, method))

    imported_at = set()
    for position, module, pairs in imports:
        if _NODE_MODULE.fullmatch(module):
            imported_at.add(position)
            bind(position, pairs)
    if not found and not re.search(r"=\s*(?:t\.)?assert\b", clean):
        return found
    for m in _JS_DECLARED.finditer(clean):  # in source order: a name taken here can be the module of the next line
        if m.start() in imported_at:
            continue
        taken = _NODE_TAKEN.match(clean, m.end())
        pairs = _js_clause(m.group("bound"))
        if taken and _node_names(found, m.start(), m.start() + 1).get(taken.group("module")) == "":
            bind(m.start(), [(taken.group("member") or "*", local) if name == "default" else (name, local) for name, local in pairs])
        else:
            bind(m.start(), [("another value", local) for _, local in pairs])
    return found


def _node_names(bindings: list[tuple], start: int, end: int) -> dict[str, str]:
    """The names of Node's `assert` and of its methods in one piece of a file: a test, or a helper function."""
    names = dict(_NODE_NAMES)
    for _, _, local, method in _in_scope(bindings, start, end):
        if method is not None:
            names[local] = method
        elif local not in _NODE_NAMES:
            names.pop(local, None)
    return _NODE_NAMES if names == _NODE_NAMES else names


def _node_call(names: dict[str, str]) -> str:
    """The pattern of a call to any of ``names``: the module takes `.strict` and a method, a method is called as it is."""
    return "(?:" + "|".join(re.escape(n) + ("" if method else r"(?:\.strict\b)?(?:\.\w+)?") for n, method in names.items()) + ")"


def _node_assertions(text: str, clean: str, names: dict[str, str]):
    """Each `assert(...)` / `assert.method(...)` / imported `method(...)` call: (start, method or "", argument spans)."""
    for start, args, _ in _calls(text, clean, _node_call(names)):
        called = "t.assert" if re.compile(r"t\.assert\b").match(clean, start) else re.compile(r"[\w$]+").match(clean, start).group(0)
        member = re.compile(r"(?:\.strict\b)?\.?(\w*)").match(clean, start + len(called)).group(1)
        method = names[called] or member
        if method != "fail":
            yield start, method, args


def _node_as_expect(text: str, method: str, args: list[tuple[int, int]]) -> tuple[str, str, str]:
    """The (value, matcher, expected) that `expect` would use for the same check, so both styles share one reading."""
    actual, expected = ([text[a:b].strip() for a, b in args] + ["", ""])[:2]
    if method in _NODE_EQUALITY:
        return actual, "toBe", expected
    if method in ("throws", "rejects", "doesNotThrow", "doesNotReject"):
        return actual, "toThrow", expected
    if method in ("", "ok"):
        bound = re.match(r"(?P<value>.+?)\s*(?P<op>>=|>)\s*(?P<bound>-?\d+)$", actual, re.S)
        if bound:
            return bound.group("value"), "toBeGreaterThan" if bound.group("op") == ">" else "toBeGreaterThanOrEqual", bound.group("bound")
        compares = re.search(r"[=!]==?|(?<!=)[<>]", _strip_strings_and_comments(actual))
        return actual, "not" if compares else "toBeTruthy", ""
    return actual, "not", expected  # match, notEqual, ifError and the rest compare with a specific value


def _jvm_assertion_smells(text: str, clean: str) -> list[str]:
    """JUnit `assertEquals(a, a)` and AssertJ/Truth `assertThat(a).isEqualTo(a)` (the same expression both sides), an
    expected value computed by the same call just before, and a one-argument `assertThat(x)` with nothing chained,
    which checks nothing (Hamcrest's two-argument form is a complete assertion)."""
    smells = []
    for name in ("assertEquals", "assertSame"):
        for start, args, _ in _calls(text, clean, name):
            # JUnit 4 puts an optional message first, JUnit 5 last
            pair = args[1:3] if len(args) == 3 and text[args[0][0]:args[0][1]].strip().startswith('"') else args[:2]
            if len(pair) == 2 and _same(text, *pair):
                smells.append(DETERMINISM_CHECK if _calls_code(text, pair[0]) else "TAUTOLOGY")
            elif len(pair) == 2 and _expected_from_same_call(text, clean, start, pair[1], pair[0]):
                smells.append(DETERMINISM_CHECK)
    for start, args, after in _calls(text, clean, "assertThat"):
        if len(args) != 1:
            continue
        chain = re.match(r"\s*\.\s*(?P<matcher>\w+|`[^`]*`)\s*(?P<call>\()", clean[after:])
        if chain is None:
            smells.append("NO_OP_ASSERTION")
            continue
        if chain.group("matcher") in ("isEqualTo", "isSameAs"):
            found = _arguments(clean, after + chain.start("call"))
            if found and len(found[0]) == 1:
                if _same(text, args[0], found[0][0]):
                    smells.append(DETERMINISM_CHECK if _calls_code(text, args[0]) else "TAUTOLOGY")
                elif _expected_from_same_call(text, clean, start, args[0], found[0][0]):
                    smells.append(DETERMINISM_CHECK)
    return smells


_JS_LITERAL_WORDS = re.compile(r"\b(true|false|null|undefined|NaN|Infinity)\b")


def _js_row_is_literal(row_clean: str, row_text: str) -> bool:
    """A row written only with literals (numbers, strings, arrays, objects of literals): its values are fixed by the
    source. Anything that calls, names a variable or interpolates is computed when the test runs."""
    if "${" in row_text:
        return False
    keys_removed = re.sub(r"[A-Za-z_$][\w$]*\s*:", ":", row_clean)  # object keys are not values
    numbers_removed = re.sub(r"\b0[xXoObB][0-9a-fA-F_]+n?\b|\.?\b\d[\d_]*(\.\d*)?([eE][+-]?\d+)?n?\b", " ", keys_removed)
    return not re.search(r"[A-Za-z_$(]", _JS_LITERAL_WORDS.sub(" ", numbers_removed))


def _block(clean: str, start: int) -> tuple[int, int] | None:
    """Span of the brace block opening at or after ``start``."""
    open_at = clean.find("{", start)
    if open_at < 0:
        return None
    depth = 0
    for i in range(open_at, len(clean)):
        if clean[i] == "{":
            depth += 1
        elif clean[i] == "}":
            depth -= 1
            if depth == 0:
                return open_at, i + 1
    return None


# A function that says by its name that it checks is taken at its word; a class that stands in for something is not an oracle
CHECKS_BY_NAME = re.compile(r"(?i)check|assert|expect|verif|should|must|ensure|valid|confirm|compare|match")
STANDS_IN = re.compile(r"(?:^|_|(?<=[a-z0-9]))(?:Fake|Stub|Mock|Dummy|Spy|InMemory)(?![a-z])|^(?:fake|stub|mock|dummy|spy)(?![a-z])")


def _statements(clean: str, start: int, end: int) -> list[str]:
    """The statements of a body, by line breaks and `;` outside brackets; a line that starts with `.` goes on with the last."""
    out, depth, begin = [], 0, start
    for i in range(start, end):
        depth += {"(": 1, "[": 1, "{": 1, ")": -1, "]": -1, "}": -1}.get(clean[i], 0)
        if depth == 0 and (clean[i] == ";" or clean[i] == "\n" and clean[i:end].lstrip()[:1] != "."):
            out.append(clean[begin:i])
            begin = i + 1
    return [s.strip() for s in (*out, clean[begin:end]) if s.strip()]


_IN_RANGE = re.compile(r"(?<![=<>])[<>](?![<>])|\btypeof\b|\binstanceof\b|\b(?:toBeGreater|toBeLess|isAtLeast|isAtMost|isGreater|isLess|isPositive|isNotNegative)")


def _is_a_setting(name: str, statement: str, body: str) -> bool:
    """Whether a member of a stand-in says how it stands (`open = false`, `token = null`) or bounds an argument (`n <= limit`),
    and is not what it recorded of the product."""
    given = rf"(?<![\w$.])(?:this\s*\.\s*)?{re.escape(name)}\s*(?::[^=\n;,)]*)?=(?![=>])\s*"
    return bool(re.search(given + r"(?:true|false|null|undefined)\b", body) or
                re.search(r"(?<![=<>-])[<>](?![<>])", statement) and re.search(given + r"-?[\d.]", body))


def states_what_it_needs(clean: str, span: tuple[int, int], name: str, parameters: set[str], owner: str | None, assertion: re.Pattern,
                         body: str = "") -> bool:
    """Whether a method that asserts only states what it needs of its caller: one of a stand-in (`FakeClock`) that looks at
    nothing but its arguments, or at how it stands itself before it goes on (`assert(this.open); this.sent += n`), or one that
    checks the range or the type of an argument and then changes its own object (`assert(ms >= 0); this.now += ms`).
    ``owner``: the class, "" for an object without a name, None for a plain function; ``body``: the code of the class."""
    if owner is None or CHECKS_BY_NAME.search(name):
        return False
    start, end = span
    if clean[start:start + 1] == "{":
        start, end = start + 1, end - 1
    stands_in, changes, asserted, own_state = bool(STANDS_IN.search(owner)), False, False, False
    for statement in _statements(clean, start, end):
        if not assertion.search(statement):
            changes = changes or bool(re.search(r"(?:^|[{;\n])\s*(?:this\s*\.\s*)?#?[\w$]+\s*(?:[-+*/]?=(?![=>])|\+\+|--)", statement))
            continue
        if changes and not stands_in:
            return False
        asserted = True
        left = re.sub(r"(?<=\))(?:\s*\.\s*\w+(?=\s*[.(]))+", " ", assertion.sub("(", statement))
        if stands_in and body:
            before = changes

            def setting(m, statement=statement):
                known = m.group(2) not in parameters or m.group(1)
                return " " if known and _is_a_setting(m.group(2), statement, body) else m.group()

            kept = re.sub(r"(?<![\w$.])(this\s*\.\s*)?([A-Za-z_$][\w$]*)(?![\w$]|\s*[?!]*[.\[(])", setting, left)
            own_state = own_state or kept != left
            if own_state and before:
                return False
            left = kept
        read = re.findall(r"(?<![\w$.])([A-Za-z_$][\w$]*)(\s*[?!]*[.\[(])?", left)
        read = [(word, after) for word, after in read if word not in ("true", "false", "null", "undefined", "typeof", "is", "L")]
        if not read and not own_state or not {word for word, _ in read} <= parameters:
            return False
        if not stands_in and (any(after for _, after in read) or not _IN_RANGE.search(statement)):
            return False
    return asserted and (changes or stands_in and not own_state)


def _swallowed(clean_body: str, assertion: re.Pattern) -> bool:
    """An empty catch after a try that holds an assertion, or when no assertion is outside any try."""
    hits = [m.start() for m in assertion.finditer(clean_body)]
    for m in re.finditer(r"\btry\s*\{", clean_body):
        span = _block(clean_body, m.end() - 1)
        if span is None:
            continue
        handler = re.match(r"\s*catch\s*(\([^)]*\))?\s*\{\s*\}", clean_body[span[1]:])
        if handler and (any(span[0] <= h < span[1] for h in hits) or not any(not (span[0] <= h < span[1]) for h in hits)):
            return True
    return False


def _conditional_only(clean_body: str, assertion: re.Pattern) -> bool:
    """Every assertion of the body lies inside an `if` block."""
    hits = [m.start() for m in assertion.finditer(clean_body)]
    if not hits:
        return False
    spans = []
    for m in re.finditer(r"\bif\s*\(", clean_body):
        span = _block(clean_body, m.end())
        if span is None:
            continue
        other = re.match(r"\s*else\s*\{", clean_body[span[1]:])
        if other:  # an else branch that also checks (or fails) leaves no path without a check
            branch = _block(clean_body, span[1] + other.end() - 1)
            if branch and (any(branch[0] <= h < branch[1] for h in hits) or re.search(r"\b(fail|throw)\b", clean_body[branch[0]:branch[1]])):
                continue
        spans.append(span)
    return all(any(a <= h < b for a, b in spans) for h in hits)


# --- Python -----------------------------------------------------------------------------------

_PY_ORACLES = {"BEHAVIORAL_ASSERTION": "VALUE", "EXISTENCE_ONLY": "EXISTENCE", "HTTP_STATUS_ONLY": "STATUS_ONLY",
               "ERROR_STATUS_ONLY": "STATUS_ONLY", "BROAD_ERROR_EXPECTATION": "BROAD_ERROR", "EXPECTED_ERROR_CONTRACT": "SPECIFIC_ERROR",
               "INTERACTION_ASSERTION": "INTERACTION", "FORBIDDEN_CALL_GUARD": "GUARD", "HELPER_ASSERTION": "HELPER",
               "EXPLICIT_FAIL": "VALUE", "EXPECTED_WARNING": "SPECIFIC_ERROR",
               "NO_RAISE_CONTRACT": "NO_RAISE", "TYPED_ERROR_BOUNDARY": "TYPED_ERROR"}
_PY_NETWORK = ("requests", "httpx", "urllib", "urlopen", "socket", "smtplib", "boto", "aiohttp", "http.client")
_PY_DB = (".objects", "session", "cursor", "database", ".db.", "repository")


def _python_facts(root: Path) -> list[TestFacts]:
    from assertiva.adapters.python_test_classes import classify_classes
    from assertiva.pytest_audit import AssertionHelpers, _test_files, no_raise_contracts

    out = []
    for path in _test_files(root):
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        except (SyntaxError, UnicodeDecodeError, OSError):
            continue
        rel = path.relative_to(root).as_posix()
        helpers = AssertionHelpers(tree, path, root)
        contracts = no_raise_contracts(tree)
        kinds = classify_classes(tree)
        functions = []
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test"):
                functions.append((f"{rel}::{node.name}", node, helpers.of(node)))
            elif isinstance(node, ast.ClassDef) and kinds.get(node.name) is not None and kinds[node.name].value != "NOT_COLLECTED":
                for child in node.body:
                    if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) and child.name.startswith("test"):
                        functions.append((f"{rel}::{node.name}::{child.name}", child, helpers.of(child, node.name)))
        imported, names = _imported_files(tree, path, root), _module_names(tree)
        for test_id, node, scope in functions:
            facts = _python_test(test_id, rel, node, scope, node in contracts, names)
            used = {n.id for n in nodes(node) if isinstance(n, ast.Name)}
            out.append(replace(facts, subjects=tuple(sorted({imported[name] for name in used if name in imported}))))
    return out


def _module_file(base: Path, dotted: str, root: Path) -> str | None:
    parts = [p for p in dotted.split(".") if p]
    if not parts:
        return None
    for candidate in (base.joinpath(*parts).with_suffix(".py"), base.joinpath(*parts, "__init__.py")):
        if candidate.is_file() and (root == candidate.parent or root in candidate.parents):
            return candidate.relative_to(root).as_posix()
    return None


def _imported_files(tree, path: Path, root: Path) -> dict[str, str]:
    """Local name -> the project file it is imported from, for the imports of a test module that resolve inside the
    project (the test's directory and its parents up to the root, then `src/`, the way a rootdir-relative or
    `-t`-relative import would find them). Names from elsewhere (standard library, installed packages) are left out:
    they say nothing about which project code a test exercises (AXF-07)."""
    root = root.resolve()
    here = path.resolve().parent
    bases = [here, *[p for p in here.parents if p == root or root in p.parents], root / "src"]
    out: dict[str, str] = {}

    def find(dotted: str, level: int = 0) -> str | None:
        if level:
            base = here
            for _ in range(level - 1):
                base = base.parent
            return _module_file(base, dotted, root)
        return next((f for b in bases if (f := _module_file(b, dotted, root))), None)

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                target = find(alias.name if alias.asname else alias.name.split(".")[0])
                if target:
                    out[alias.asname or alias.name.split(".")[0]] = target
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                module = f"{node.module}.{alias.name}" if node.module else alias.name
                target = find(module, node.level) or (find(node.module, node.level) if node.module else None)
                if target:
                    out[alias.asname or alias.name] = target
    return out


_OUTPUT_CAPTURE = frozenset({"builtins.print", "print", "sys.stdout", "sys.stderr"})


def _in_uncalled_stub(item: ast.AST, node: ast.AST, parents: dict) -> bool:
    """Whether ``item`` sits in a function defined inside the test that the test never calls itself: it stands in for
    a slow or stuck collaborator handed to the code under test, so its sleep is the stimulus, not a wait."""
    called = {n.func.id for n in nodes(node) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    current = parents.get(item)
    while current is not None and current is not node:
        if isinstance(current, ast.Lambda):
            return True
        if isinstance(current, (ast.FunctionDef, ast.AsyncFunctionDef)):
            return current.name not in called
        current = parents.get(current)
    return False


def _module_names(tree: ast.Module) -> tuple[frozenset[str], frozenset[str]]:
    """What a module's own names say about whether a check runs: functions whose call alone runs nothing (coroutines,
    generators, context managers), and names bound once to a literal that is not empty."""
    lazy, bound = set(), {}
    for item in ast.walk(tree):
        if isinstance(item, ast.AsyncFunctionDef):
            lazy.add(item.name)
        elif isinstance(item, ast.FunctionDef):
            inner = {id(n) for f in ast.walk(item) if f is not item and isinstance(f, (*_FUNCTIONS, ast.Lambda)) for n in ast.walk(f)}
            if any(isinstance(n, (ast.Yield, ast.YieldFrom)) and id(n) not in inner for n in ast.walk(item)):
                lazy.add(item.name)
        elif isinstance(item, ast.Name) and isinstance(item.ctx, ast.Store):
            bound[item.id] = bound.get(item.id, 0) + 1
    filled = {t.id for item in tree.body if isinstance(item, ast.Assign) and _iterates(item.value, frozenset())
              for t in item.targets if isinstance(t, ast.Name) and bound[t.id] == 1}
    return frozenset(lazy), frozenset(filled)


_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)


def _iterates(value: ast.AST, filled: frozenset[str]) -> bool:
    """Whether iterating ``value`` is known to give at least one item: a literal with items, `range` over literals, a
    module name bound to such a literal, or one of those through `enumerate`, `sorted`, `list`, `tuple`, `reversed`."""
    if isinstance(value, ast.Name):
        return value.id in filled
    if isinstance(value, (ast.Tuple, ast.List, ast.Set)):
        return any(not isinstance(e, ast.Starred) for e in value.elts)
    if isinstance(value, ast.Dict):
        return any(k is not None for k in value.keys)
    if isinstance(value, ast.Call) and value.args:
        if isinstance(value.func, ast.Name) and value.func.id == "range":
            try:
                return len(range(*[ast.literal_eval(a) for a in value.args])) > 0
            except (ValueError, TypeError, SyntaxError):
                return False
        return isinstance(value.func, ast.Name) and value.func.id in {"enumerate", "sorted", "list", "tuple", "reversed"} \
            and _iterates(value.args[0], filled)
    return isinstance(value, ast.Call) and isinstance(value.func, ast.Attribute) and value.func.attr in {"items", "keys", "values"} \
        and _iterates(value.func.value, filled)


def _runs_on_every_visit(call: ast.Call, node, parents: dict, names: tuple[frozenset[str], frozenset[str]]) -> bool:
    """Whether a check made by a call (an expected exception, an asserting helper) is known to run whenever the test does.
    Syntax only: a branch, a loop that may be empty, or a `return` before it means "not known", never "no". `if` is the
    caller's question. An expectation that is created and never entered, and a coroutine or generator called as a bare
    statement, check nothing."""
    from assertiva.pytest_audit import _expected_failure_kind, _expr_name

    lazy, filled = names
    parent, leaf = parents.get(call), (_expr_name(call.func) or "").split(".")[-1]
    if _expected_failure_kind(call) and len(call.args) < 2:  # not the form that calls the function itself
        entered = isinstance(parent, ast.withitem) or (
            isinstance(parent, ast.Call) and (_expr_name(parent.func) or "").split(".")[-1] in {"enter_context", "enterContext"})
        if isinstance(parent, ast.Assign):
            kept = {t.id for t in parent.targets if isinstance(t, ast.Name)}
            entered = any(isinstance(w, ast.withitem) and isinstance(w.context_expr, ast.Name) and w.context_expr.id in kept
                          for w in nodes(node))
        if not entered:
            return False
    elif leaf in lazy and isinstance(parent, ast.Expr):
        return False
    child = call
    for p in _ancestors(call, parents, node):
        if p is node:
            break
        if isinstance(p, (*_FUNCTIONS, ast.Lambda, ast.match_case, ast.ExceptHandler, ast.comprehension,
                          ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
            return False
        if isinstance(p, ast.IfExp) and child is not p.test or isinstance(p, ast.BoolOp) and child is not p.values[0]:
            return False
        if isinstance(p, ast.While) and child is not p.test and not (isinstance(p.test, ast.Constant) and p.test.value):
            return False
        if isinstance(p, (ast.For, ast.AsyncFor)) and child is not p.iter and not _iterates(p.iter, filled):
            return False
        if isinstance(p, ast.Try) and child in p.orelse:
            return False
        child = p
    # a way out before the check: `return` anywhere earlier in the test's own body, `break`/`continue` earlier in its loop
    loop = next((p for p in _ancestors(call, parents, node) if isinstance(p, (ast.For, ast.AsyncFor, ast.While))), None)
    for item in nodes(node):
        leaves = isinstance(item, ast.Return) or (loop is not None and isinstance(item, (ast.Break, ast.Continue)) and loop in
                                                  _ancestors(item, parents, node))
        if leaves and item.lineno < call.lineno and not any(isinstance(p, (*_FUNCTIONS, ast.Lambda)) for p in
                                                            _ancestors(item, parents, node) if p is not node):
            return False
    return True


def _python_test(test_id: str, rel: str, node, helpers, no_raise: bool = False,
                 names: tuple[frozenset[str], frozenset[str]] = (frozenset(), frozenset())) -> TestFacts:
    from assertiva.pytest_audit import (
        _call_oracle, _expected_failure_kind, _expr_name, _function_assertions, negative_path_evidence, never_entered, waits_for_something,
    )

    kinds = [k for k in _function_assertions(node, helpers) if k != "NO_ASSERTION"] or (["NO_RAISE_CONTRACT"] if no_raise else [])
    waits = waits_for_something(node) if not kinds else []
    kinds += ["EXISTENCE_ONLY"] if waits else []
    oracles = tuple(dict.fromkeys(_PY_ORACLES.get(k, "VALUE") for k in kinds))
    parents = {child: parent for parent in nodes(node) for child in ast.iter_child_nodes(parent)}
    asserts, signature, doubles, smells = [], [ast.unparse(w) for w in waits], [], []
    replaced: set[str] = set()  # distinct things replaced, for EXCESSIVE_MOCKING (the same patch in two blocks is one)
    boundaries, simulated, surfaces = set(), set(), set()
    basis = _basis_signals(ast.unparse(node))
    # a snapshot fixture (syrupy, snapshottest) is a parameter; a local variable named snapshot is not one
    if "snapshot" in {a.arg for a in node.args.args} and re.search(r"==\s*snapshot\b|\bsnapshot\.assert_match\s*\(", ast.unparse(node)):
        basis = (*basis, "SNAPSHOT")
    repeated = _assigned_repetitions(node)
    idle = never_entered(node)
    for item in nodes(node):
        if _mock_no_op(item) or id(item) in idle:
            smells.append("NO_OP_ASSERTION")
        if isinstance(item, ast.Assert):
            asserts.append(item)
            signature.append(ast.unparse(item.test))
            if always_true(item.test):
                smells.append("TAUTOLOGY")
            if isinstance(item.test, ast.Compare) and len(item.test.comparators) == 1 and _same_value(item.test.left, item.test.comparators[0]):
                smells.append("TAUTOLOGY")
            if _vacuous(item.test):
                smells.append("VACUOUS_ASSERTION")
        elif isinstance(item, ast.Call):
            name = _expr_name(item.func) or ""
            leaf = name.split(".")[-1]
            if leaf.startswith("assert") and name.startswith("self.") and id(item) not in idle:
                asserts.append(item)
                signature.append(ast.unparse(item))
                if len(item.args) == 2 and _same_value(item.args[0], item.args[1]):
                    smells.append("TAUTOLOGY")
                if leaf in ("assertTrue",) and item.args and always_true(item.args[0]):
                    smells.append("TAUTOLOGY")
            if (name in ("time.sleep", "sleep", "asyncio.sleep") and not _time_is_subject(test_id, ast.unparse(node))
                    and not _in_uncalled_stub(item, node, parents)):
                smells.append("SLEEP")
            if leaf in ("patch", "object", "setattr") or name.endswith(("mock.patch", "mocker.patch")):
                target = ast.unparse(item.args[0]) if item.args else name
                doubles.append(target.strip("'\""))
                # `patch.object(mod, "A")` and `patch.object(mod, "B")` replace two things, not one `mod`
                attribute = item.args[1].value if leaf == "object" and len(item.args) > 1 and isinstance(item.args[1], ast.Constant) else None
                replaced.add(f"{target.strip(chr(39) + chr(34))}.{attribute}" if isinstance(attribute, str) else target.strip(chr(39) + chr(34)))
            lowered = name.lower()
            if re.search(r"(^|\.)(client|async_client|api_client)\.(get|post|put|patch|delete|head|options)$", lowered):
                boundaries.add("HTTP")
            if lowered.startswith(_PY_NETWORK):
                boundaries.add("NETWORK")
            if any(k in "." + lowered + "." for k in _PY_DB) or leaf in ("save", "refresh_from_db", "commit", "execute"):
                boundaries.add("DATABASE")
            if lowered.startswith(("page.", "driver.", "browser.", "self.selenium.")):
                boundaries.add("BROWSER")
            if lowered.startswith("subprocess."):
                boundaries.add("PROCESS")
            if leaf in ("open", "write_text", "read_text", "write_bytes", "mkdtemp"):
                boundaries.add("FILESYSTEM")
    for target in doubles:
        low = target.lower()
        if any(k in low for k in _PY_NETWORK) or "http" in low or "api" in low or "gateway" in low or "client" in low:
            simulated.add("NETWORK")
            boundaries.add("NETWORK")
        if any(k.strip(".") in low for k in _PY_DB):
            simulated.add("DATABASE")
            boundaries.add("DATABASE")
    for deco in getattr(node, "decorator_list", []):
        text = ast.unparse(deco)
        if "patch" in text:
            doubles.append(text)
            replaced.add(text)
        if re.search(r"responses\.activate|respx\.mock", text):
            simulated.add("NETWORK")
            boundaries.add("NETWORK")
    for item in asserts:
        text = ast.unparse(item)
        if "status_code" in text or ".status" in text:
            surfaces.add("RESPONSE_STATUS")
        if re.search(r"\.json\(\)|\.content|\.data\b|\.text\b|\.context", text):
            surfaces.add("RESPONSE_BODY")
        if re.search(r"refresh_from_db|\.objects\.|\.exists\(\)|\.count\(\)", text):
            surfaces.add("PERSISTENCE")
        if "assert_called" in text or "assert_not_called" in text:
            surfaces.add("INTERACTION")
    if "SPECIFIC_ERROR" in oracles or "BROAD_ERROR" in oracles:
        surfaces.add("EXCEPTION")
    if asserts and not surfaces:
        surfaces.add("RETURN")
    for item in nodes(node):  # an exception caught and ignored where it hides the behavior, not in cleanup
        if not isinstance(item, ast.Try) or any(isinstance(a, ast.Try) and _within(item, a.finalbody) for a in _ancestors(item, parents, node)):
            continue
        guarded = {id(n) for n in ast.walk(ast.Module(body=item.body, type_ignores=[]))}
        inside = any(id(a) in guarded for a in asserts)
        outside = any(id(a) not in guarded for a in asserts)
        for handler in item.handlers:
            ignores = all(isinstance(s, (ast.Pass, ast.Continue)) or (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant))
                          for s in handler.body)
            # a typed handler with no assertion inside the try is a limited error-type oracle (AXF-06): any other
            # exception still fails the test; `except Exception`, bare `except` and AssertionError swallow everything
            if ignores and (inside or not outside) and not _expects_error(item, handler) and not (typed_handler(handler) and not inside):
                smells.append("SWALLOWED_EXCEPTION")
    def fails(item):
        return isinstance(item, ast.Call) and _call_oracle(item, helpers) == "EXPLICIT_FAIL"

    def conditions(item):
        found = [p for p in _ancestors(item, parents, node)
                 if isinstance(p, ast.If) and not _checks(p.orelse) and not _within(item, [p.test])
                 and not _condition_holds(p, parents, node)]
        # `if total != 3: self.fail(...)`: that `if` is the check, not a condition on it
        return found[1:] if fails(item) else found

    calls = [c for c in nodes(node) if isinstance(c, ast.Call) and id(c) not in idle and (_expected_failure_kind(c) or _call_oracle(c, helpers))]
    # a test whose only check is a call: `else: parse(value)` accepts what the other branch refuses, so both are checked
    checks = asserts or [c for c in calls if not any(_runs_code(p.orelse) for p in conditions(c))]
    ways_out = _early_returns(node, parents)
    # leaving before a `self.fail(...)` is how such a test passes, not a way around its check
    guards = [conditions(a) + [p for p in ways_out if p.end_lineno < a.lineno and not fails(a)] for a in checks]
    listed = [not found and _in_a_listing(a, node, parents) for a, found in zip(checks, guards)]
    # an expected exception, or a helper that asserts, is a check too: when one is known to run on every visit, the test
    # never passes without checking, whatever an extra `if case == ...: assert ...` after it does
    if checks and (asserts or len(checks) == len(calls)) and all(g or empty for g, empty in zip(guards, listed)) and not any(
            not conditions(c) and _runs_on_every_visit(c, node, parents, names) for c in calls):
        # AXF-VN-02: a filter over loop data (`for case in CASES: if case.expected: assert ...`) usually protects the
        # behavior; its risk is vacuity (no case reaches the assertion), not the condition itself
        # a literal loop whose condition never holds is proven vacuous: that stays a plain conditional assertion
        # a loop over a directory listing has the same risk: with no file, nothing is checked
        in_loop = all(empty or any(any(isinstance(q, (ast.For, ast.AsyncFor)) for q in _ancestors(g, parents, node))
                                   and _condition_decided(g, parents, node) is None for g in found)
                      for found, empty in zip(guards, listed))
        smells.append("FILTERED_LOOP_ASSERTION" if in_loop else "CONDITIONAL_ASSERTION")
    if _mocks_subject(node):
        smells.append("MOCKED_SUBJECT")
    _, _, unobserved = negative_path_evidence(node)
    if unobserved:
        smells.append("UNAWAITED_ASYNC")
    # capturing or silencing output (print, sys.stdout, sys.stderr) replaces no collaborator of the code under test;
    # counted, a test that runs the real code with its output captured in three blocks looked over-mocked (AXF-DF-02)
    if len({r for r in replaced if r and r not in _OUTPUT_CAPTURE}) >= 4:
        smells.append("EXCESSIVE_MOCKING")
    if oracles == ("SNAPSHOT",):
        smells.append("SNAPSHOT_ONLY")
    if not oracles and "BROWSER" in boundaries and re.search(r"\.click\(", ast.unparse(node)):
        smells.append("ACTION_WITHOUT_CHECK")
    if asserts and all(_determinism(a) or id(a) in repeated for a in asserts) and set(oracles) <= {"VALUE"}:
        oracles = ("DETERMINISM",)  # every check compares a call with the same call: falsifiable, but only by nondeterminism
    markers = " ".join(ast.unparse(d) for d in getattr(node, "decorator_list", []))
    parameters, expressions = _python_rows(node, _expr_name)
    return TestFacts(test_id=test_id, path=rel, language="python", oracles=oracles, assertions=len(asserts), doubles=tuple(doubles),
                     boundaries=tuple(sorted(boundaries)), simulated=tuple(sorted(simulated)), surfaces=tuple(sorted(surfaces)),
                     smells=tuple(dict.fromkeys(smells)), declared_level=_level(rel, markers), basis_signals=basis,
                     rungs=_rungs(ast.unparse(node), boundaries, simulated),
                     oracle_signature=" ; ".join(sorted(_norm(s) for s in signature)), parameters=tuple(parameters),
                     parameter_expressions=tuple(expressions), body_signature=_python_body(node))


def always_true(test) -> bool:
    """An assertion expression that holds whatever the code does: a truthy literal, a non-empty tuple or collection
    display (`assert (check, "message")`), an f-string with literal text, `not` of a falsy literal, an `or` with any
    always-true operand (`assert add(1, 2) == 4 or True`: AXF-M2-01) and an `and` whose operands all are. The left
    side of an `or` still runs (it can raise), but no wrong value can make the assertion fail."""
    if isinstance(test, ast.Constant):
        return bool(test.value)
    if isinstance(test, (ast.Tuple, ast.List, ast.Set)):
        return bool(test.elts)
    if isinstance(test, ast.Dict):
        return bool(test.keys)
    if isinstance(test, ast.JoinedStr):
        return any(isinstance(v, ast.Constant) and v.value for v in test.values)
    if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
        return isinstance(test.operand, ast.Constant) and not test.operand.value
    if isinstance(test, ast.BoolOp):
        parts = [always_true(v) for v in test.values]
        return any(parts) if isinstance(test.op, ast.Or) else all(parts)
    return False


def _same_value(left, right) -> bool:
    """Both sides are the same expression and evaluating it twice cannot differ: a name, an attribute, a literal. A call
    compared with the same call (`render(a) == render(a)`) runs the code twice: a determinism check, weak but falsifiable."""
    return ast.dump(left) == ast.dump(right) and not any(isinstance(n, (ast.Call, ast.Await, ast.Yield)) for n in ast.walk(left))


def _determinism(check) -> bool:
    """`assert f(x) == f(x)` / `self.assertEqual(f(x), f(x))`: the same call on both sides."""
    if isinstance(check, ast.Assert):
        test = check.test
        pair = (test.left, test.comparators[0]) if isinstance(test, ast.Compare) and len(test.comparators) == 1 else None
    else:
        pair = tuple(check.args) if len(check.args) == 2 else None
    return bool(pair) and ast.dump(pair[0]) == ast.dump(pair[1]) and any(isinstance(n, ast.Call) for n in ast.walk(pair[0]))


_EMPTY_FACTORIES = frozenset({"set", "frozenset", "list", "tuple", "dict"})


def _empty(node) -> bool:
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)) and not node.elts or isinstance(node, ast.Dict) and not node.keys:
        return True
    return (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _EMPTY_FACTORIES
            and not node.args and not node.keywords)


def _vacuous(test) -> bool:
    """An assertion that holds for any code: an empty collection is a subset of everything (`set() <= x`,
    `frozenset().issubset(x)`)."""
    if isinstance(test, ast.Compare) and len(test.ops) == 1 and isinstance(test.ops[0], ast.LtE) and _empty(test.left):
        return True
    return (isinstance(test, ast.Call) and isinstance(test.func, ast.Attribute) and test.func.attr == "issubset"
            and _empty(test.func.value))


_ASSERTION_ERRORS = frozenset({"AssertionError", "Exception", "BaseException"})


def typed_handler(handler) -> bool:
    """`except (DecodeError, TypeError):` — named exception classes, none of which catches a failed assertion or every
    error (bare `except`, Exception, BaseException, AssertionError)."""
    from assertiva.pytest_audit import _expr_name

    if handler.type is None:
        return False
    caught = handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type]
    names = [(_expr_name(t) or "").split(".")[-1] for t in caught]
    return bool(names) and all(names) and not any(n in _ASSERTION_ERRORS for n in names)


def _expects_error(try_node, handler) -> bool:
    """`try: f(); assert False; except ValueError: pass`: the try ends in an unconditional failure and the handler does
    not catch AssertionError, so the test fails when f() does not raise. It is pytest.raises written by hand."""
    from assertiva.pytest_audit import _expr_name

    if handler.type is None:
        return False
    caught = handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type]
    if any((_expr_name(t) or "").split(".")[-1] in _ASSERTION_ERRORS for t in caught):
        return False
    last = try_node.body[-1] if try_node.body else None
    if isinstance(last, ast.Assert):
        return isinstance(last.test, ast.Constant) and not last.test.value
    if isinstance(last, ast.Raise) and last.exc is not None:
        target = last.exc.func if isinstance(last.exc, ast.Call) else last.exc
        return (_expr_name(target) or "").split(".")[-1] == "AssertionError"
    if isinstance(last, ast.Expr) and isinstance(last.value, ast.Call):
        return (_expr_name(last.value.func) or "") in {"pytest.fail", "self.fail", "fail"}
    return False


_LOOP_LIMIT = 10_000
_DECIDABLE = (ast.Expression, ast.Compare, ast.BinOp, ast.BoolOp, ast.UnaryOp, ast.Name, ast.Constant, ast.Load,
              ast.operator, ast.cmpop, ast.boolop, ast.unaryop)


def _condition_decided(if_node, parents, stop) -> bool | None:
    """For an `if` inside `for i in range(<literals>)` that tests only the loop variable and literals: whether it holds
    for at least one value (True: its assertions run on every execution, whatever the data; False: they never run).
    None when that cannot be decided from the source."""
    loop = next((p for p in _ancestors(if_node, parents, stop) if isinstance(p, ast.For)), None)
    if loop is None or not isinstance(loop.target, ast.Name) or not isinstance(loop.iter, ast.Call):
        return None
    if not (isinstance(loop.iter.func, ast.Name) and loop.iter.func.id == "range" and not loop.iter.keywords):
        return None
    try:
        values = range(*[ast.literal_eval(a) for a in loop.iter.args])
    except (ValueError, TypeError, SyntaxError):
        return None
    test = ast.Expression(body=if_node.test)
    if len(values) > _LOOP_LIMIT or not all(isinstance(n, _DECIDABLE) for n in ast.walk(test)):
        return None
    if any(isinstance(n, ast.Name) and n.id != loop.target.id for n in ast.walk(test)):
        return None
    code = compile(ast.fix_missing_locations(test), "<condition>", "eval")  # only the loop variable, literals, operators
    try:
        return any(eval(code, {"__builtins__": {}}, {loop.target.id: v}) for v in values)  # noqa: S307
    except (ArithmeticError, TypeError, ValueError):
        return None


def _condition_holds(if_node, parents, stop) -> bool:
    return _condition_decided(if_node, parents, stop) is True


def _patch_targets(node) -> set[tuple[str, str]]:
    """(owner, attribute) of every patch in a test: `patch("a.b.f")`, `patch.object(X, "f")`, `monkeypatch.setattr`."""
    from assertiva.pytest_audit import _expr_name

    targets = set()
    for item in nodes(node):
        if not isinstance(item, ast.Call) or not item.args:
            continue
        name = _expr_name(item.func) or ""
        leaf, first = name.split(".")[-1], item.args[0]
        dotted = first.value if isinstance(first, ast.Constant) and isinstance(first.value, str) and "." in first.value else None
        if leaf in ("patch", "setattr") and dotted:
            owner, _, attr = dotted.rpartition(".")
            targets.add((owner, attr))
        elif (name.endswith("patch.object") or leaf == "setattr") and len(item.args) >= 2 \
                and isinstance(item.args[1], ast.Constant) and isinstance(item.args[1].value, str):
            targets.add((ast.unparse(first), item.args[1].value))
    return targets


def _mocks_subject(node) -> bool:
    """A test that patches a function and then calls that same function through the patched name and checks it: the
    double answers, so the test verifies the double, not the code (`patch("shop.pricing.discount")` and then
    `assert pricing.discount(100) == 90`). Patching a dependency of the function called is legitimate; a call through a
    name imported before the patch reaches the original and is not counted."""
    from assertiva.pytest_audit import _expr_name

    targets = _patch_targets(node)
    if not targets:
        return False
    checked = [n for n in nodes(node) if isinstance(n, ast.Assert)] + [
        n for n in nodes(node) if isinstance(n, ast.Call) and (_expr_name(n.func) or "").startswith("self.assert")]
    for check in checked:
        for call in (n for n in ast.walk(check) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)):
            base = ast.unparse(call.func.value)
            if any(call.func.attr == attr and (base == owner or owner.endswith("." + base)) for owner, attr in targets):
                return True
    return False


def _python_rows(node, expr_name) -> tuple[list[str], list[str]]:
    """Literal rows of each ``parametrize`` table, and those of them computed when the test runs. Stacked tables
    multiply into a product (each row of one meets every row of the other), so with more than one table a row is
    identified by its argument names: the same value under different names is not a repetition."""
    tables = [deco for deco in getattr(node, "decorator_list", [])
              if isinstance(deco, ast.Call) and (expr_name(deco.func) or "").endswith("parametrize") and len(deco.args) >= 2
              and isinstance(deco.args[1], (ast.List, ast.Tuple))]
    rows, expressions = [], []
    for deco in tables:
        prefix = f"{ast.unparse(deco.args[0])}=" if len(tables) > 1 else ""
        for value in deco.args[1].elts:
            row = prefix + ast.unparse(value)
            rows.append(row)
            if not _literal_row(value, expr_name):
                expressions.append(row)
    return rows, expressions


def _literal_row(value, expr_name) -> bool:
    """Whether a parameter row is fixed by the source (literals, or ``pytest.param`` of literals)."""
    if isinstance(value, ast.Call) and (expr_name(value.func) or "").split(".")[-1] == "param":
        return all(_literal_row(arg, expr_name) for arg in value.args)
    try:
        ast.literal_eval(value)
    except (ValueError, TypeError, SyntaxError, MemoryError, RecursionError):
        return False
    return True


def _assigned_repetitions(node) -> set[int]:
    """Assertions comparing a name with the same call that produced it just before: `a = f(x)` immediately followed by
    `assert a == f(x)` runs f twice, exactly like `assert f(x) == f(x)`. Both are the same weak determinism oracle
    (falsifiable only by nondeterminism, never by a wrong value): AXF-03, consistent with AG-05. The same call before
    and after an action is a state check (a fingerprint before and after a run), not this; a name assigned more than
    once is not resolved. Returns the ids of those assertion nodes."""
    found: set[int] = set()
    def compared(statement):
        if isinstance(statement, ast.Assert) and isinstance(statement.test, ast.Compare) and len(statement.test.comparators) == 1 \
                and isinstance(statement.test.ops[0], (ast.Eq, ast.Is)):
            return statement.test.left, statement.test.comparators[0]
        call = statement.value if isinstance(statement, ast.Expr) else None
        if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and call.func.attr in ("assertEqual", "assertIs") \
                and len(call.args) == 2:
            return tuple(call.args)
        return None

    names = [s.targets[0].id for s in node.body if isinstance(s, ast.Assign) and len(s.targets) == 1 and isinstance(s.targets[0], ast.Name)]
    for first, second in zip(node.body, node.body[1:]):
        pair = compared(second)
        if not (pair and isinstance(first, ast.Assign) and len(first.targets) == 1 and isinstance(first.targets[0], ast.Name)
                and isinstance(first.value, ast.Call) and names.count(first.targets[0].id) == 1):
            continue
        name, value = first.targets[0].id, ast.dump(first.value)
        sides = [ast.dump(side) for side in pair]
        if any(isinstance(side, ast.Name) and side.id == name for side in pair) and value in sides:
            found.add(id(second.value if isinstance(second, ast.Expr) else second))
    return found


_MOCK_ASSERTS = frozenset({"assert_called", "assert_called_once", "assert_not_called", "assert_called_with",
                           "assert_called_once_with", "assert_any_call", "assert_has_calls", "assert_awaited",
                           "assert_awaited_once", "assert_awaited_with", "assert_awaited_once_with", "assert_any_await",
                           "assert_has_awaits", "assert_not_awaited"})


def _mock_no_op(item) -> bool:
    """A mock check that cannot fail: an assertion method referenced but not called (`m.assert_called_once`), or a
    misspelled one (`m.called_once_with(...)`) that a Mock answers with a new, always-truthy attribute. Python's own
    guard only rejects misspellings that start like `assert`, so `called_*` passes silently."""
    def misspelled(expr) -> bool:
        target = expr.func if isinstance(expr, ast.Call) else expr
        return isinstance(target, ast.Attribute) and target.attr.startswith("called_")
    if isinstance(item, ast.Expr):
        value = item.value
        return (isinstance(value, ast.Attribute) and value.attr in _MOCK_ASSERTS) or misspelled(value)
    return isinstance(item, ast.Assert) and misspelled(item.test)


_SAYS = {"print", "log", "debug", "info", "warning", "warn"}


def _runs_code(statements) -> bool:
    """Whether a branch calls something other than a message: running the code without an error is a check of its own."""
    from assertiva.pytest_audit import _expr_name

    return any(isinstance(n, ast.Call) and (_expr_name(n.func) or "").split(".")[-1] not in _SAYS for s in statements for n in ast.walk(s))


def _early_returns(node, parents) -> list[ast.If]:
    """The `if` statements of the test's own body that leave it with nothing checked, not even by running the code."""
    found = []
    for item in nodes(node):
        if not isinstance(item, ast.Return):
            continue
        above = []
        for p in _ancestors(item, parents, node):
            if p is node or isinstance(p, (*_FUNCTIONS, ast.Lambda)):
                break
            above.append(p)
        branch = next((a for a in above if isinstance(a, ast.If)), None)
        if p is node and branch is not None and not _runs_code(branch.body if _within(item, branch.body) else branch.orelse) \
                and not _condition_holds(branch, parents, node):
            found.append(branch)
    return found


_LISTINGS = {"glob", "rglob", "iterdir", "listdir", "scandir", "walk"}


def _in_a_listing(check, node, parents) -> bool:
    """Whether a check only runs inside a loop over a directory listing that nothing says has files."""
    from assertiva.pytest_audit import _expr_name

    def listing(value) -> bool:
        if isinstance(value, ast.Name):
            given = [a.value for a in nodes(node) if isinstance(a, ast.Assign) and any(isinstance(t, ast.Name) and t.id == value.id for t in a.targets)]
            return len(given) == 1 and not isinstance(given[0], ast.Name) and listing(given[0])
        if not isinstance(value, ast.Call):
            return False
        if isinstance(value.func, ast.Name) and value.func.id in {"enumerate", "sorted", "list", "tuple", "reversed", "set"} and value.args:
            return listing(value.args[0])
        return (_expr_name(value.func) or "").split(".")[-1] in _LISTINGS or isinstance(value.func, ast.Attribute) and value.func.attr in _LISTINGS

    if not any(isinstance(p, (ast.For, ast.AsyncFor)) and listing(p.iter) for p in _ancestors(check, parents, node)):
        return False
    return not any(isinstance(n, ast.If) and n.lineno < check.lineno and _checks(n.body) for n in nodes(node))


def _checks(statements) -> bool:
    """Whether a branch asserts, fails or raises on every visit (so the condition does not skip checking)."""
    from assertiva.pytest_audit import _expr_name

    for statement in statements:
        for item in ast.walk(statement):
            if isinstance(item, (ast.Assert, ast.Raise)):
                return True
            if isinstance(item, ast.Call):
                name = _expr_name(item.func) or ""
                leaf = name.split(".")[-1]
                if leaf.startswith(("assert", "fail")) or leaf in ("raises", "warns") or name in ("pytest.skip", "self.skipTest"):
                    return True
    return False


def _python_body(node) -> str:
    body = node.body[1:] if node.body and isinstance(node.body[0], ast.Expr) and isinstance(node.body[0].value, ast.Constant) else node.body
    return ast.dump(ast.Module(body=body, type_ignores=[]), annotate_fields=False)


def _within(node, statements) -> bool:
    return any(node is n for s in statements for n in ast.walk(s))


def _ancestors(node, parents, stop):
    while node in parents and node is not stop:
        node = parents[node]
        yield node


# --- JavaScript / TypeScript -------------------------------------------------------------------

_JS_FILE = re.compile(r"(\.(test|spec)\.[cm]?[jt]sx?$)|(/__tests__/.+\.[cm]?[jt]sx?$)|(/(e2e|cypress)/.+\.(cy\.)?[cm]?[jt]sx?$)")
_JS_TEST = re.compile(r"\b(?:test|it)(?:\.(?:only|concurrent|fails))?\s*\(\s*([\"'`])(?P<name>(?:(?!\1).)*)\1\s*,", re.S)
_JS_EACH = re.compile(r"\b(?:test|it)\.each\s*\(\s*\[", re.S)
_JS_BODY = re.compile(r"=>\s*\{|\bfunction\b[^{]*\{")
_JS_EXPECT = re.compile(r"\bexpect\s*\((?P<arg>[^;]*?)\)\s*(?:\.\s*(?:not|resolves|rejects|soft))*\s*\.\s*(?P<matcher>\w+)\s*\((?P<expected>[^;\n]*)")
_JS_EXPECT_CALL = re.compile(r"\bexpect(?:\s*\.\s*(?:poll|soft|element))?\s*\(")
_JS_ASSERTION = re.compile(rf"{_JS_EXPECT_CALL.pattern}|" r"\bassert(?:\.\w+){0,2}\s*\(|\bcy\.\w+\([^)]*\)\.should\(|\.should\.\w")
_JS_ORACLES = {
    "toBeDefined": "EXISTENCE", "toBeTruthy": "TRUTHY", "toBeFalsy": "TRUTHY", "toBeInTheDocument": "EXISTENCE", "toBeVisible": "EXISTENCE",
    "toBeAttached": "EXISTENCE", "toExist": "EXISTENCE", "toMatchSnapshot": "SNAPSHOT", "toMatchInlineSnapshot": "SNAPSHOT",
    "toHaveScreenshot": "SNAPSHOT", "toThrowErrorMatchingSnapshot": "SNAPSHOT", "toHaveBeenCalled": "INTERACTION",
    "toHaveBeenCalledWith": "INTERACTION", "toHaveBeenCalledTimes": "INTERACTION", "toHaveBeenLastCalledWith": "INTERACTION",
    "toHaveBeenNthCalledWith": "INTERACTION",
}


def _js_assertion(names: dict[str, str], helpers=()) -> re.Pattern:
    """Where an assertion is, in code that may give Node's `assert` other names and may call what asserts (``helpers``: the
    patterns of those calls)."""
    if names is _NODE_NAMES and not helpers:
        return _JS_ASSERTION
    called = "|".join([_node_call(names), *helpers])
    return re.compile(rf"{_JS_ASSERTION.pattern}|(?<![\w.$])(?:{called})\s*\(")


_JS_FUNCTION = re.compile(r"\b(?P<async>async\s+)?function\s+(?P<name>[\w$]+)\s*(?:<[^()]*?>)?\s*\(|"
                          r"\b(?:const|let|var)\s+(?P<bound>[\w$]+)\s*(?::[^=;]+)?=\s*(?P<lazy>async\s+)?"
                          r"(?:(?P<expression>function\b)\s*[\w$]*\s*)?(?:<[^()]*?>)?(?:\(|(?P<single>[\w$]+)\s*=>)")


def _js_functions(clean: str) -> list[tuple[int, str, bool, tuple[int, int]]]:
    """(position, name, whether it is async, body span) of each named function: a declaration, or a `const` that holds an
    arrow or a function. A generator is left out: calling it runs nothing."""
    out = []
    for m in _JS_FUNCTION.finditer(clean):
        after = m.end()
        if not m.group("single"):
            found = _arguments(clean, m.end() - 1)
            if found is None:
                continue
            opening = r"\s*(?::[^{;=]*)?(?=\{)" if m.group("name") or m.group("expression") else r"\s*(?::[^{;=]*)?=>"
            head = re.compile(opening).match(clean, found[1])
            if head is None:
                continue  # `const total = (a + b) * c`
            after = head.end()
        after += len(clean[after:]) - len(clean[after:].lstrip())
        span = _block(clean, after) if clean[after:after + 1] == "{" else (after, _expression_end(clean, after))
        if span is not None:
            out.append((m.start(), m.group("name") or m.group("bound"), bool(m.group("async") or m.group("lazy")), span))
    return out


def _expression_end(clean: str, start: int) -> int:
    """Where the expression of `=> expression` or `= expression` ends: `;` or a line break outside brackets."""
    depth = 0
    for i in range(start, len(clean)):
        depth += {"(": 1, "[": 1, "{": 1, ")": -1, "]": -1, "}": -1}.get(clean[i], 0)
        if depth < 0 or depth == 0 and clean[i] in ";\n":
            return i
    return len(clean)


_JS_MEMBER = re.compile(r"(?P<lazy>\basync\s+)?(?P<name>#?[\w$]+)\s*(?:<[^()]*?>)?\s*(?:(?P<method>\()|"
                        r"(?::[^=,(){}]*)?[:=]\s*(?P<lazy2>async\s+)?(?P<function>function\b\s*[\w$]*\s*)?(?:<[^()]*?>)?"
                        r"(?:(?P<arrow>\()|(?P<single>[\w$]+)\s*=>))")


def _js_members(clean: str, start: int, end: int) -> list[tuple[str, bool, tuple[int, int], tuple[int, int]]]:
    """(name, whether it is async, parameters span, body span) of the functions an object literal or a class body holds."""
    flat, depth = list(clean[:end]), 0  # what is inside a member blanked, its brackets kept
    for i in range(start, end):
        closing = clean[i] in ")]}"
        depth -= closing
        if depth > 0:
            flat[i] = " "
        depth += clean[i] in "([{"
    flat, out, at = "".join(flat), [], start
    while m := _JS_MEMBER.search(flat, at, end):
        at = m.end()
        opening = next((m.start(g) for g in ("method", "arrow") if m.group(g)), None)
        parameters = m.span("single")
        if opening is not None:
            found = _arguments(clean, opening)
            if found is None:
                break
            parameters, at = (opening + 1, found[1] - 1), found[1]
            head = re.compile(r"\s*(?::[^{;=]*)?(?=\{)" if m.group("method") or m.group("function") else r"\s*(?::[^{;=]*)?=>").match(clean, at, end)
            if head is None:
                continue
            at = head.end()
        at += len(clean[at:end]) - len(clean[at:end].lstrip())
        if clean[at:at + 1] == "{":
            body = _block(clean, at)
        else:
            stop = re.compile(r"[,;\n]").search(flat, at, end)
            body = (at, stop.start() if stop else end)
        if body is None:
            break
        out.append((m.group("name"), bool(m.group("lazy") or m.group("lazy2")), parameters, body))
        at = body[1]
    return out


_JS_MATCHER_FILE = re.compile(r"(?i)(?:setup|matcher|expect|extend)[^/]*\.[cm]?[jt]sx?$")


def _js_matchers(paths: list[Path]) -> dict[str, str]:
    """What the project's own `expect.extend` matchers compare, when their code says so: "" for one that always passes,
    EXISTENCE or TRUTHY for one that only looks at whether a value is there. The others check a value."""
    out: dict[str, str] = {}
    for path in paths:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if "expect.extend" not in text:
            continue
        clean = _strip_strings_and_comments(text)
        for _, args, _ in _calls(text, clean, r"expect\.extend"):
            low, high = args[0] if args else (0, 0)
            name = clean[low:high].strip()
            if re.fullmatch(r"[\w$]+", name):  # expect.extend(matchers)
                given = re.search(rf"\b(?:const|let|var)\s+{re.escape(name)}\s*(?::[^=]*)?=\s*(?=\{{)", clean)
                low, high = (_block(clean, given.end()) or (0, 0)) if given else (0, 0)
            opening = clean.find("{", low, high)
            for matcher, _, parameters, (start, end) in _js_members(clean, opening + 1, high - 1) if opening >= 0 else ():
                strength = _js_matcher_strength(clean[start:end], re.split(r"[^\w$]", clean[slice(*parameters)].strip(), maxsplit=1)[0])
                if strength is not None:
                    out[matcher] = strength
    return out


def _js_matcher_strength(code: str, received: str) -> str | None:
    if re.search(r"\bthrow\b", code):
        return None
    results = {_norm(m.group(1) or "pass") for m in re.finditer(r"\bpass\b(?:\s*:\s*([^,}\n]+))?(?=\s*[,}\n])", code)}
    if "pass" in results:  # `return { pass, message }`
        given = re.findall(r"\bpass\s*=(?!=)\s*([^;\n]+)", code)
        results = (results - {"pass"}) | {_norm(given[0]) if len(given) == 1 else "?"}
    if results == {"true"}:
        return ""
    name = re.escape(received)
    if received and results and all(re.fullmatch(rf"{name} !==? (?:undefined|null)", r) for r in results):
        return "EXISTENCE"
    if received and results and all(re.fullmatch(rf"Boolean\({name}\)|!!{name}", r) for r in results):
        return "TRUTHY"
    return None


# What fails when something does not happen in time. A test with no other check still says that it happened, and only that;
# the end of a load or a fixed time says nothing
_JS_WAITS = re.compile(r"\.\s*waitFor(?:URL|Selector|Event|Request|Response|Function|Navigation)?\s*\(|\bwaitForElementToBeRemoved\s*\(|"
                       r"\bcy\s*\.\s*wait\s*\(\s*[\"'`]")


def _chain_start(clean: str, dot: int) -> int:
    """Where the expression that goes on with the `.` at ``dot`` starts: `page.locator('#a')` of `page.locator('#a').waitFor()`."""
    at = dot
    while True:
        i = len(clean[:at].rstrip()) if clean[at - 1:at].isspace() else at
        while clean[i - 1:i] == ")":
            depth = 0
            while i > 0:
                i -= 1
                depth += {")": 1, "(": -1}.get(clean[i], 0)
                if depth == 0:
                    break
            else:
                return at
        word = i
        while word > 0 and (clean[word - 1].isalnum() or clean[word - 1] in "_$"):
            word -= 1
        if word == i:
            return at
        at = word
        before = clean[max(0, at - 200):at].rstrip()
        if not before.endswith("."):
            return at
        at -= len(clean[max(0, at - 200):at]) - len(before) + 1


def _js_waits(clean: str) -> list[tuple[int, int]]:
    out = []
    for m in _JS_WAITS.finditer(clean):
        start = _chain_start(clean, m.start()) if m.group().startswith(".") else m.start()
        found = _arguments(clean, clean.index("(", m.start()))
        if found and (m.group().startswith("cy") or _js_runs(clean, start)):
            out.append((m.start(), found[1]))
    return out


def _helper_calls(text: str, clean: str, helpers: dict[str, bool], blocks: bool = False) -> list[tuple[int, int]]:
    """(start, end) of each call that reaches a check, with what is chained to it. ``helpers``: pattern -> whether async;
    ``blocks``: whether a call may have only a block, as in Kotlin's `rejects { cart.pay() }`."""
    found: dict[int, int] = {}
    for lazy in (False, True):
        patterns = [p for p, is_lazy in helpers.items() if is_lazy == lazy]
        for start, _, end in _calls(text, clean, f"(?:{'|'.join(patterns)})") if patterns else ():
            if not lazy or _js_runs(clean, start):
                found.setdefault(start, end + _CHAINED.match(clean[end:]).end())
        for m in re.finditer(rf"(?<![\w.$])(?:{'|'.join(patterns)})\s*(?=\{{)", clean) if blocks and patterns else ():
            span = _block(clean, m.end())
            if span:
                found.setdefault(m.start(), span[1])
    return sorted(found.items())


def _js_runs(clean: str, start: int) -> bool:
    """Whether the result of an async call at ``start`` is used: awaited, returned, or handed to something else. A call
    that is a statement of its own ends after the test does, so its check cannot fail it."""
    return bool(re.search(r"(?:\b(?:await|return)|[,(\[=&|?:+>])\s*$", clean[max(0, start - 200):start]))


def _js_files(root: Path) -> tuple[list[Path], list[Path]]:
    """The test files, and the other files that by their name may register matchers."""
    found = _walk(root, lambda p: bool(_JS_FILE.search("/" + p.relative_to(root).as_posix()) or _JS_MATCHER_FILE.search(p.name)))
    tests = [p for p in found if _JS_FILE.search("/" + p.relative_to(root).as_posix())]
    return tests, [p for p in found if p not in set(tests)]


# An HTTP status as the expected value: a 1xx-5xx literal or a named status constant (StatusCodes.OK, HttpStatus.CREATED).
_JS_HTTP_STATUS = re.compile(r"^(?:[1-5]\d\d|[\w.]*(?:Status|HTTP|Http)\w*\.\w+)$")
# A size or position: the only arguments for which "> 0" / ">= 1" / "> -1" means "something is there".
_JS_COUNT_LIKE = re.compile(r"(?:\.(?:length|size|count|childElementCount)\b|\bcount\w*\s*\(|Count\b|\.(?:indexOf|lastIndexOf|findIndex|search)\s*\()")


def _js_oracle(arg: str, matcher: str, expected: str) -> str:
    if matcher in _JS_ORACLES:
        return _JS_ORACLES[matcher]
    if matcher in ("toThrow", "toThrowError"):
        return "SPECIFIC_ERROR" if expected.strip(" )") else "BROAD_ERROR"
    if matcher == "not" or matcher in ("toBeNull", "toBeUndefined"):
        return "VALUE"
    # `expect(res.status).toBe(200)` checks only the status; `expect(result.status).toBe('region-only')` checks a domain
    # state with a specific value (found dogfooding a TypeScript monorepo, where every such test was mislabeled)
    if (re.search(r"\.status(Code)?\s*(\(\))?\s*$", arg.strip()) and matcher in ("toBe", "toEqual", "toStrictEqual")
            and _JS_HTTP_STATUS.match(expected.strip(" )"))):
        return "STATUS_ONLY"
    # `expect(items.length).toBeGreaterThan(0)` only says something exists; `expect(screenX(p)).toBeLessThan(0)` or
    # `expect(signedArea(poly)).toBeGreaterThan(0)` is a sign contract and is classified like any other comparison
    bound = expected.strip(" )")
    if _JS_COUNT_LIKE.search(arg) and (
            (matcher == "toBeGreaterThan" and bound in ("0", "-1")) or (matcher == "toBeGreaterThanOrEqual" and bound in ("0", "1"))):
        return "EXISTENCE"
    return "VALUE"


def _javascript_facts(root: Path) -> list[TestFacts]:
    from .javascript_objects import Module

    out: list[TestFacts] = []
    modules: dict[Path, Module] = {}
    tests, setup = _js_files(root)
    matchers = _js_matchers(tests + setup)
    for path in tests:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        rel = path.relative_to(root).as_posix()
        module = modules.get(path) or Module(path, root, modules, text)
        clean = module.clean
        file_doubles = re.findall(r"\b(?:vi|jest)\.mock\(\s*[\"'`]([^\"'`]+)", text)
        file_level = _level(rel, "e2e" if re.search(r"@playwright/test|\bcy\.", text) else "")
        msw = bool(re.search(r"setupServer\(|setupWorker\(|from [\"']msw[\"']", text))
        retries = bool(re.search(r"retries\s*:\s*[1-9]|retryTimes\(|\.retry\(", text))
        for match in _JS_TEST.finditer(clean):
            name = text[match.start("name"):match.end("name")]
            header = _JS_BODY.search(clean, match.end(), match.end() + 400)  # `=> {` or `function (...) {`, not `({ page })`
            if header is None:
                continue
            span = _block(clean, header.end() - 1)
            if span is None:
                continue
            body, body_clean = text[span[0]:span[1]], clean[span[0]:span[1]]
            opening = clean.find("(", match.end(), header.end())
            given = _arguments(clean, opening) if opening >= 0 else None
            helpers = module.helpers(match.group().split("(")[0].split(".")[0].strip(), span, clean[opening + 1:given[1] - 1] if given else "")
            out.append(_js_test(f"{rel} › {name}", rel, body, body_clean, file_doubles, file_level, msw, retries,
                                _node_names(module.bindings, *span), helpers, matchers))
        uncommented = None
        for match in _JS_EACH.finditer(clean):  # the rows of test.each([...]): its top-level elements
            start = match.end() - 1
            depth, end = 0, None
            for i in range(start, len(clean)):
                depth += {"[": 1, "]": -1}.get(clean[i], 0)
                if depth == 0:
                    end = i
                    break
            if end is None:
                continue
            uncommented = uncommented or _strip_strings_and_comments(text, strings=False)
            spans = [(a, b) for a, b in _top_level_items(clean, start + 1, end) if clean[a:b].strip()[:1] in "[{"]
            rows = [_norm(uncommented[a:b]) for a, b in spans]
            expressions = [row for row, (a, b) in zip(rows, spans) if not _js_row_is_literal(clean[a:b], text[a:b])]
            if rows:
                out.append(TestFacts(test_id=f"{rel} › each@{text.count(chr(10), 0, start) + 1}", path=rel, language="javascript",
                                     oracles=("VALUE",), parameters=tuple(rows), parameter_expressions=tuple(expressions),
                                     declared_level=file_level))
    return out


_JS_MATCHED = re.compile(r"\s*(?:\.\s*(?:not|resolves|rejects)\s*)*\.\s*(?P<matcher>\w+)\s*(?P<call>\()")


def _js_expects(text: str, clean: str) -> list[tuple[int, str, str, str, str]]:
    """(start, value, matcher, expected, statement) of each `expect(value).matcher(expected)`; one in a comment or a text
    is not a check. `expect.poll`, `expect.soft` and a value that is a function with a body are read by their brackets."""
    read = [m for m in _JS_EXPECT.finditer(text) if clean.startswith("expect", m.start())]
    out = [(m.start(), m.group("arg"), m.group("matcher"), m.group("expected"), m.group(0)) for m in read]
    for m in _JS_EXPECT_CALL.finditer(clean):
        found = None if any(r.start() <= m.start() < r.end() for r in read) else _arguments(clean, m.end() - 1)
        matched = _JS_MATCHED.match(clean, found[1]) if found and found[0] else None
        given = _arguments(clean, matched.start("call")) if matched else None
        if given:
            out.append((m.start(), text[slice(*found[0][0])], matched.group("matcher"), text[matched.end():given[1] - 1], text[m.start():given[1]]))
    return sorted(out)


def _js_test(test_id, rel, body, body_clean, file_doubles, level, msw, retries, names, helpers, matchers=None) -> TestFacts:
    assertion = _js_assertion(names, helpers)
    oracles, signature, smells = [], [], []
    chai = list(_chai_checks(body, body_clean))
    expects = [found for found in _js_expects(body, body_clean) if found[0] not in {start for start, *_ in chai}]
    for _, value, matcher, expected, statement in expects:
        own = (matchers or {}).get(matcher)
        oracle = own or _js_oracle(value, matcher, expected)
        if own == "":
            smells.append("VACUOUS_ASSERTION")
        oracles.append(oracle)
        signature.append(_norm(statement))
        if re.fullmatch(r"\s*(true|false|\d+|[\"'][^\"']*[\"'])\s*", value) and matcher in ("toBe", "toEqual"):
            smells.append("TAUTOLOGY")
    node_checks = []
    for _, method, args in _node_assertions(body, body_clean, names):
        value, matcher, expected = _node_as_expect(body, method, args)
        oracles.append(_js_oracle(value, matcher, expected))
        signature.append(_norm(f"assert.{method or 'ok'}({', '.join(body[a:b].strip() for a, b in args)})"))
        node_checks.append((value, matcher))
    for start, checked, end, checks in chai:
        for value, matcher, expected in checks:
            oracles.append(_js_oracle(value, matcher, body[expected[0]:expected[1]] if expected else ""))
            node_checks.append((value, matcher))
        if checked:
            signature.append(_norm(body[start:end]))
    for start, end in _helper_calls(body, body_clean, helpers):
        oracles.append("HELPER")
        signature.append(_norm(body[start:end]))
    if re.search(r"\bgetBy\w+\(|\bfindBy\w+\(", body):
        oracles.append("EXISTENCE")  # Testing Library queries throw when the element is missing
    if re.search(r"\.should\(\s*[\"'](have\.text|contain|have\.value|eq|equal)", body):
        oracles.append("VALUE")
    elif re.search(r"\.should\(\s*[\"'](exist|be\.visible)", body):
        oracles.append("EXISTENCE")
    for start, end in _js_waits(body_clean) if not oracles else ():
        oracles.append("EXISTENCE")
        signature.append(_norm(body[start:end]))
    doubles = list(file_doubles) + re.findall(r"\b(?:vi|jest)\.spyOn\(\s*([\w.]+)\s*,\s*[\"'`](\w+)", body)
    doubles = [d if isinstance(d, str) else ".".join(d) for d in doubles]
    boundaries, simulated, surfaces = set(), set(), set()
    if re.search(r"\bpage\.|\bcy\.|\bbrowser\.", body):
        boundaries.add("BROWSER")
    if re.search(r"\brender\(|\bmount\(", body):
        boundaries.add("BROWSER")
        simulated.add("BROWSER")  # a simulated DOM (jsdom/happy-dom), not a real browser
    if re.search(r"\bfetch\(|\baxios\.|\brequest\(\s*app|\bsupertest|\brequest\.(get|post|put|patch|delete)\(", body):
        boundaries.add("HTTP")
    if re.search(r"\bpage\.route\(|\bcy\.intercept\([^)]*,", body) or msw or any(re.search(r"api|http|fetch|client|axios", d, re.I) for d in doubles):
        boundaries.add("HTTP")
        simulated.add("HTTP")
    for arg, matcher in [*((value, matcher) for _, value, matcher, *_ in expects), *node_checks]:
        if re.search(r"\.status(Code)?\b", arg):
            surfaces.add("RESPONSE_STATUS")
        elif re.search(r"\.body\b|\.json\(\)|\.data\b", arg):
            surfaces.add("RESPONSE_BODY")
        elif re.search(r"\bpage\b|locator|getBy|screen\.", arg):
            surfaces.add("UI")
        elif matcher.startswith("toHaveBeenCalled"):
            surfaces.add("INTERACTION")
        else:
            surfaces.add("RETURN")
    smells += _js_assertion_smells(body, body_clean, names)
    oracles, smells = _determinism_oracles(oracles, smells, len(signature))
    if _swallowed(body_clean, assertion):
        smells.append("SWALLOWED_EXCEPTION")
    if re.search(r"waitForTimeout\(|new Promise\(\s*\(?\w*\)?\s*=>\s*setTimeout", body) and not _time_is_subject(test_id, body):
        smells.append("FIXED_WAIT")
    if _conditional_only(body_clean, assertion):
        smells.append("CONDITIONAL_ASSERTION")
    for line in body.splitlines():
        if re.search(r"\.(resolves|rejects)\.", line) and not re.search(r"\b(await|return)\b", line):
            smells.append("UNAWAITED_ASYNC")
    if not oracles and re.search(r"\.(click|fill|press|type|check|tap)\(", body):
        smells.append("ACTION_WITHOUT_CHECK")
    if oracles and set(oracles) == {"SNAPSHOT"}:
        smells.append("SNAPSHOT_ONLY")
    if retries:
        smells.append("RETRY")
    if len(doubles) >= 4:
        smells.append("EXCESSIVE_MOCKING")
    return TestFacts(test_id=test_id, path=rel, language="javascript", oracles=tuple(dict.fromkeys(oracles)), assertions=len(signature),
                     doubles=tuple(doubles), boundaries=tuple(sorted(boundaries)), simulated=tuple(sorted(simulated)),
                     surfaces=tuple(sorted(surfaces)), smells=tuple(dict.fromkeys(smells)), declared_level=level,
                     oracle_signature=" ; ".join(sorted(signature)), body_signature=_norm(body), basis_signals=_basis_signals(body),
                     rungs=_rungs(body, boundaries, simulated | ({"HTTP"} if msw else set())))


# --- Kotlin / Java -----------------------------------------------------------------------------

_JVM_FILE = re.compile(r"/src/[A-Za-z]*[Tt]est[A-Za-z]*/.+\.(kt|java)$")
_JVM_TEST = re.compile(r"@(?:Test|ParameterizedTest|RepeatedTest|TestFactory|Property)\b(?:\([^)]*\))?[\s\S]*?\b(?:fun|void)\s+(?:`(?P<quoted>[^`]*)`|(?P<name>[^\s(`]+))\s*\(", re.M)
_KOTEST = re.compile(r"""(?:\b(?:test|should|it|scenario|then)\(\s*"(?P<a>[^"]+)"\s*\)|^\s*"(?P<b>[^"]+)"\s*)\s*\{""", re.M)
_JVM_SHOTS = r"captureRobo(?:Last|All)?Image|captureScreenRoboImage|compareScreenshot|assertAgainstGolden|expectSelfie|toMatchSnapshot|assertSnapshot"
_REST_CHECKS = ("statusCode", "statusLine", "body", "header", "headers", "cookie", "cookies", "contentType", "time", "spec")
_JVM_ASSERT = re.compile(r"\b(assert\w*|should\w*|verify|coVerify|fail|check|expectThat|expect|andExpect\w*|isEqualTo|containsExactly|"
                         rf"expect(?:Status|Header|Cookie|Body|BodyList|Message|Cause)|{_JVM_SHOTS})\b\s*[({{<]|"
                         rf"\bthen\(\s*\)(?=\s*\.\s*(?:assertThat|log|{'|'.join(_REST_CHECKS)})\b)|\bThen\s*(?=\{{)")
_JVM_ORACLES = [
    (re.compile(r"\bassertThrows\s*<\s*(?:java\.lang\.)?(Exception|Throwable|RuntimeException)\s*>|assertFailsWith\s*<\s*(Exception|Throwable)\s*>|"
                r"assertThrows\(\s*(Exception|Throwable|RuntimeException)(::class\.java|\.class)|shouldThrow\s*<\s*(Exception|Throwable)\s*>"), "BROAD_ERROR"),
    (re.compile(r"\bassertThrows\b|\bassertFailsWith\b|\bshouldThrow\b"), "SPECIFIC_ERROR"),
    (re.compile(r"\b((?:co)?[vV]erify(?:All|Order|Sequence|Count)?|verifyNoInteractions|verifyNoMoreInteractions|confirmVerified)\b"), "INTERACTION"),
    (re.compile(r"\bassertEquals\s*\(\s*\d{3}\s*,\s*[\w.()]*status\w*(\(\))?\s*\)|\bstatus\(\)\s*\.\s*is\w+\(\s*\)|"
                r"status(Code)?(\(\))?\s*\)?\s*\.isEqualTo\(\s*\d{3}\s*\)|status(Code)?\s+shouldBe\s+\d{3}"), "STATUS_ONLY"),
    # Compose UI test: a node found by its text or tag, then checked for state, count or absence, pins behavior
    (re.compile(r"\.assert(?:IsEnabled|IsNotEnabled|IsOn|IsOff|IsSelected|IsNotSelected|IsSelectable|IsToggleable|IsFocused|"
                r"IsNotFocused|HasClickAction|HasNoClickAction)\(\)"), "STATE"),
    (re.compile(r"\.assert(?:CountEquals|TextEquals|TextContains|ContentDescriptionEquals|ContentDescriptionContains|"
                r"ValueEquals|RangeInfoEquals)\(|\.assertDoesNotExist\(\)|\.assertIsNotDisplayed\(\)|\.assert\(\s*has\w+\("), "VALUE"),
    (re.compile(r"\bassertNotNull\b|\.isNotNull\(\)|shouldNotBeNull|assertExists\(\)|assertIsDisplayed\(\)|matches\(\s*isDisplayed\(\)\)"), "EXISTENCE"),
    (re.compile(r"\bassert(True|False)\s*\([^)]*(!=|==)\s*null|\bassert(True|False)\s*\(\s*null\s*(!=|==)"), "EXISTENCE"),
    # a predicate's boolean result checked exactly (assertTrue(accepts(x))) pins a value, like `assert accepts(x)`
    (re.compile(r"\bassert(True|False)\b|\.is(True|False)\(\)|shouldBe(True|False)"), "VALUE"),
    (re.compile(r"\bassert(Equals|Same|NotSame|ArrayEquals|ContentEquals|Null|NotEquals|Contains|LinesMatch|IterableEquals|InstanceOf|Is|IsNot)\b|"
                r"\bexpect(?:Clean|NoEvents|ErrorCount|WarningCount)\(|\.isEqualTo\(|containsExactly|"
                r"\.hasSize\(|\bshould(Be|Contain|HaveSize|Equal)\b|assertText(Equals|Contains)|withText\(|\bfail\("), "VALUE"),
]


_JVM_LIBRARY = re.compile(rf"\b(?P<shot>{_JVM_SHOTS})\s*(?:<[^()]*?>\s*)?(?=[({{])|\.\s*expect(?P<web>Status|Header|Cookie|Body|BodyList)\s*(?:<[^()]*?>\s*)?(?=\()|"
                          r"\.\s*run\s*\(\s*\)\s*\.\s*(?P<lint>expect\w*)\s*(?=\()|"  # what Android's lint() reports
                          r"\.\s*(?P<rest>then)\s*\(\s*\)|(?<![\w.])(?P<block>Then)\s*(?=\{)|(?<![\w$])(?P<old>expect)\s*\(\s*\)(?=\s*\.)")
_WEB_PRESENCE = frozenset("exists isNotEmpty isArray isMap isBoolean isNumber hasJsonPath".split())
_WEB_CHOOSE = frozenset("jsonPath xpath consumeWith and".split())


class _JvmRules(NamedTuple):
    """The names a file gives to its JUnit rules, as patterns."""

    shots: str = ""  # Paparazzi
    errors: str = ""  # ExpectedException


def _jvm_library_checks(body: str, clean: str, rules: _JvmRules = _JvmRules()):
    """(start, end, statement, oracle) of the checks a library of its own makes: a screenshot compared with the approved one,
    Spring's WebTestClient, REST-assured, Android's lint, an error JUnit 4 was told to expect."""
    for m in _JVM_LIBRARY.finditer(clean):
        if m.group("shot"):
            if re.search(r"\bfun\b[^\n]*$", clean[:m.start()]):
                continue  # its declaration
            yield m.start(), (_arguments(clean, m.end()) or (None, m.end()))[1], m.group("shot"), "SNAPSHOT"
        elif m.group("lint"):
            found = _arguments(clean, m.end()) if re.search(r"\blint\s*\(|\bTestLintTask\b", clean) else None
            if found:
                yield m.start(), found[1], f"lint().{body[m.start('lint'):found[1]]}", "VALUE"
        elif m.group("web"):
            found = _arguments(clean, m.end())
            asked, begin, choice = m.group("web"), m.start(), ""
            for name, args, start, end in _jvm_links(body, clean, found[1]) if found else ():
                if name.startswith("expect") or name == "returnResult":
                    break
                if name in _WEB_CHOOSE or name == "value" and args and (clean[args[0] - 1] == "{" or "->" in clean[slice(*args)]):
                    begin, choice = start, body[start:end]  # what to look at, or a block whose own checks are read by themselves
                    continue
                statement = f"expect{asked}{choice}{body[start:end]}"
                yield begin, end, statement, "STATUS_ONLY" if asked == "Status" else "EXISTENCE" if name in _WEB_PRESENCE or _JVM_PRESENCE.search(body[start:end]) else "VALUE"
                begin = end
        elif m.group("block"):
            span = _block(clean, m.end())
            for call in re.finditer(rf"(?<![\w.])(?:{'|'.join(_REST_CHECKS)})(?=\s*\()", clean[slice(*span)]) if span else ():
                start = span[0] + call.start()
                found = _arguments(clean, span[0] + call.end() + len(clean[span[0] + call.end():]) - len(clean[span[0] + call.end():].lstrip()))
                if found and found[0]:
                    yield start, found[1], f"then().{body[start:found[1]]}", _rest_oracle(call.group(), body[start:found[1]])
        else:
            for name, args, start, end in _jvm_links(body, clean, m.end()):
                if name in ("extract", "when", "block"):
                    break
                if name in _REST_CHECKS and args and clean[slice(*args)].strip():
                    yield start, end, f"then(){body[start:end].strip()}", _rest_oracle(name, body[start:end])
    for m in re.finditer(rf"(?<![\w.])(?:this\s*\.\s*)?(?:{rules.errors})\s*\.\s*expect(?:Message|Cause)?\s*(?=\()", clean) if rules.errors else ():
        found = _arguments(clean, m.end())
        if found and found[0]:
            broad = re.fullmatch(r"(?:Exception|Throwable|RuntimeException)(?:\.class|::class(?:\.java)?)", clean[slice(*found[0][0])].strip())
            yield m.start(), found[1], body[m.start():found[1]], "BROAD_ERROR" if broad else "SPECIFIC_ERROR"
    for m in re.finditer(rf"(?<![\w.])(?:this\s*\.\s*)?(?:{rules.shots or 'paparazzi'})\s*\.\s*(?:snapshot|gif)\s*(?=[({{])", clean):
        yield m.start(), (_arguments(clean, m.end()) or (None, m.end()))[1], "snapshot", "SNAPSHOT"


def _rest_oracle(name: str, call: str) -> str:
    return "STATUS_ONLY" if name.startswith("status") else "HELPER" if name == "spec" else "EXISTENCE" if _JVM_PRESENCE.search(call) else "VALUE"


def jvm_rules(clean: str) -> _JvmRules:
    return _JvmRules("|".join(sorted({"paparazzi", *re.findall(r"\b(\w+)\s*(?::\s*Paparazzi\s*)?=\s*(?:new\s+)?Paparazzi\s*\(", clean)})),
                     "|".join(sorted(set(re.findall(r"\b(\w+)\s*(?::\s*ExpectedException\s*)?=\s*ExpectedException\s*\.\s*none\b", clean)))))


def _jvm_checks(body: str, rules: _JvmRules = _JvmRules()):
    """(statement, oracle) of each statement that checks something."""
    read = []
    if _JVM_LIBRARY.search(body) or re.search(r"\.\s*(?:snapshot|gif)\s*[({]", body) or rules.errors and re.search(r"\.\s*expect", body):
        for start, end, statement, oracle in list(_jvm_library_checks(body, _strip_strings_and_comments(body), rules)):
            yield statement, oracle
            body = body[:start] + re.sub(r"[^\n]", " ", body[start:end]) + body[end:]  # read: not again below
    for m in re.finditer(r"(?<![^\n;])[^\n;]*(?:assert|should|[vV]erify|check\(|isEqualTo|containsExactly|fail\(|andExpect|expect(?:Clean|NoEvents|\w+Count)\()[^\n;]*", body):
        oracle = next((o for pattern, o in _JVM_ORACLES if pattern.search(m.group())), None)
        if oracle:
            read.append(m.span())
            yield m.group(), oracle
    for start, end, oracle in _jvm_matchers(body) if _JVM_MATCHER.search(body) else ():
        if not any(low < end and start < high for low, high in read):
            read.append((start, end))
            yield body[start:end], oracle


# What fails when something does not happen in time: Compose, Awaitility, Selenium, Turbine. A test with no other check still
# says that it happened, and only that
_JVM_WAITS = re.compile(rf"\bwaitUntil\w*\s*(?=[({{])|(?<![\w.])(?:Awaitility\s*\.\s*)?(?:await|given|with)\s*{PAREN}{CHAIN}\s*\.\s*until(?!Asserted)\w*\s*(?=[({{])|"
                        rf"(?<![\w.])await\s+at\w+\b[^\n;]*?\buntil(?!Asserted)\w*\s*(?=[({{])|\b(?:new\s+)?\w*[wW]ait\w*(?:\s*{PAREN})?\s*\.\s*until\s*(?=\()|"
                        r"\bawait(?:Item|Complete|Error)\s*(?=\()")
_JVM_ANNOTATED_ERROR = re.compile(r"@Test\s*\([^)]*?\bexpected(?:Exceptions)?\s*=\s*\{?\s*(?P<type>[\w.]+?)(?:\.class|::class)")


def _always_passes(body: str, clean: str, always: frozenset[str]) -> bool:
    """Whether one of the checks is made only with matchers that accept anything: the project's own (``always``: the names
    of those whose code says so), or Hamcrest's `anything()`."""
    names = "|".join(map(re.escape, sorted(always | {"anything"})))
    matcher = re.compile(rf"\s*(?:(?:is|allOf|both)\s*\(\s*)*(?:new\s+)?(?:\w+\s*\.\s*)*(?:{names})\s*(?:<[^()]*>\s*)?(?:{PAREN})?[\s)]*")
    for m in _JVM_MATCHER.finditer(clean):
        if m.group("infix") == "should":
            line_end = m.end() + re.match(r"[^\n;}]*", clean[m.end():]).end()
            if matcher.fullmatch(clean, m.end(), line_end):
                return True
        elif m.group("that") or m.group("given"):
            found = _arguments(clean, m.start("that" if m.group("that") else "given"))
            if not found or not found[0]:
                continue
            if m.group("given") or len(found[0]) > 1:
                if matcher.fullmatch(clean, *found[0][-1]):
                    return True
                continue
            checks = [name for name in _jvm_chain(body, clean, found[1])[0] if name not in _JVM_SETUP]
            if checks and always.issuperset(checks):
                return True
    return False


_JVM_MATCHER = re.compile(r"\b(?P<error>assertThat(?:ThrownBy|ExceptionOfType|\w*Exception))\s*(?P<thrown>\()|"
                          r"\b(?:assertThat|expectThat)\s*(?:<[^()]*?>\s*)?(?P<that>\()|\)\s*\.\s*(?:check|(?P<mvc>andExpect\w*))\s*(?P<given>\()|"
                          r"(?<=[\w)\]}\"'`?!])[ \t]+(?P<infix>should(?:Not)?)[ \t]+(?=[A-Za-z`])|"
                          r"\b(?P<word>should(?:Throw|(?:Not)?(?:Be|Contain|Have|Start|End|Match|Equal|Exist|Include))\w*)")
# what follows `assertThat(x)` and still checks nothing: a description, or the choice of what to look at
_JVM_SETUP = frozenset("as describedAs withFailMessage overridingErrorMessage withRepresentation extracting flatExtracting usingRecursiveComparison "
                       "usingComparator usingElementComparator usingDefaultComparator ignoringFields ignoringCollectionOrder filteredOn first last "
                       "element elements singleElement asString asList asInstanceOf get and map that".split())
_JVM_PRESENCE = re.compile(r"\b(?:notNullValue|exists|isNotEmpty|isPresent|isNotNull)\(")


def _jvm_matchers(body: str):
    """(start, end, oracle) of the checks made through a matcher: Hamcrest, AssertJ, Truth, Strikt, Kotest, Espresso and
    MockMvc, whatever the matcher's name, so the project's own ones count too."""
    clean = _strip_strings_and_comments(body)
    for m in _JVM_MATCHER.finditer(clean):
        line_end = m.end() + re.match(r"[^\n;]*", clean[m.end():]).end()
        if m.group("infix"):
            matcher = clean[m.end():line_end]
            yield m.start(), line_end, "EXISTENCE" if m.group("infix") == "shouldNot" and matcher.startswith("beNull") else "VALUE"
        elif m.group("word"):
            word = m.group("word")
            if re.search(r"\bfun\b[^\n]*$", clean[:m.start()]):
                continue  # its declaration
            thrown = word.startswith("shouldThrow")
            yield m.start(), line_end, ("BROAD_ERROR" if thrown and "Any" in word else "SPECIFIC_ERROR" if thrown else
                                        "EXISTENCE" if word == "shouldNotBeNull" else "VALUE")
        elif m.group("error"):
            thrown = _jvm_thrown(body, clean, m)
            if thrown:
                yield m.start(), *thrown
        else:
            group = "that" if m.group("that") else "given"
            found = _arguments(clean, m.start(group))
            if found is None or not found[0]:
                continue
            args, end = found
            given = body[slice(*args[-1])]
            if group == "given" or len(args) > 1:  # `.check(matcher)`, `.andExpect(matcher)`, `assertThat(value, matcher)`
                status = len(args) > 1 and "tatus" in body[slice(*args[-2])] and re.search(r"\b[1-5]\d\d\b", given)
                yield m.start(), end, "STATUS_ONLY" if status else "EXISTENCE" if _JVM_PRESENCE.search(given) else "VALUE"
                continue
            called, end = _jvm_chain(body, clean, end)
            checks = [name for name in called if name not in _JVM_SETUP]
            if checks:
                yield m.start(), end, "EXISTENCE" if all(_JVM_PRESENCE.search(name + "(") for name in checks) else "VALUE"


def _jvm_chain(body: str, clean: str, end: int) -> tuple[list[str], int]:
    """The methods chained from ``end`` on, and where the chain ends."""
    called = []
    for name, args, _, after in _jvm_links(body, clean, end):
        end = after
        called += [name] if args else []
    return called, end


_JVM_LINK = re.compile(r"\s*\??\.\s*(?P<name>\w+|`[^`]*`)[^\S\n]*(?:<[^()]*?>[^\S\n]*)?(?P<call>[({])?")


def _jvm_links(body: str, clean: str, end: int):
    """(name, span of its arguments or None when it is not called, start, end) of each member chained from ``end`` on."""
    while link := _JVM_LINK.match(clean, end):
        begin, end, args = link.start(), link.end("name"), None
        if link.group("call"):
            opening = link.end() - 1
            close = (_arguments(clean, opening) or (None, 0))[1] if link.group("call") == "(" else (_block(clean, opening) or (0, 0))[1]
            if not close:
                return
            args, end = (opening + 1, close - 1), close
        yield body[slice(*link.span("name"))].strip("`"), args, begin, end


_JVM_ANY_ERROR = re.compile(r"\b(?:Exception|Throwable|RuntimeException)(?:\.class|::class)")


def _jvm_thrown(body: str, clean: str, m: re.Match) -> tuple[int, str] | None:
    """AssertJ's `assertThatThrownBy(call)…` and `assertThatExceptionOfType(type).isThrownBy(call)…`: (end, oracle)."""
    found = _arguments(clean, m.start("thrown"))
    if found is None:
        return None
    called, end = _jvm_chain(body, clean, found[1])
    checks = [name for name in called if name not in _JVM_SETUP and name != "isThrownBy"]
    if m.group("error") == "assertThatThrownBy":
        broad = not checks or set(checks) == {"isInstanceOf"} and _JVM_ANY_ERROR.search(clean[found[1]:end])
    elif "isThrownBy" not in called:
        return None  # nothing was called yet
    else:
        broad = not checks and (m.group("error") == "assertThatException" or _JVM_ANY_ERROR.search(clean[m.start():found[1]]))
    return end, "BROAD_ERROR" if broad else "SPECIFIC_ERROR"


# a module made for tests (`core/screenshot-testing`, `e2e-tests`) keeps its helpers in its main sources
_JVM_SUPPORT = re.compile(r"/(?:[^/]*[-_.])?(?:test|tests|testing|testutils?|testkit|testlib)(?:[-_.][^/]*)?/src/(?:main|\w+Main)/.+\.(?:kt|java)$", re.I)
_JVM_TEST_LIBRARY = re.compile(r"(?m)^\s*import\s+(?:static\s+)?(?:org\.junit|junit\.|kotlin\.test|kotlinx\.coroutines\.test|org\.assertj|org\.hamcrest|io\.kotest|"
                               r"com\.google\.common\.truth|strikt|org\.mockito|io\.mockk|androidx\.(?:compose\.ui\.)?test\b|org\.robolectric|"
                               r"com\.github\.takahirom\.roborazzi|app\.cash\.(?:paparazzi|turbine)|io\.restassured|org\.springframework\.(?:\w+\.)*test\b|org\.testng)")


def _jvm_files(root: Path) -> tuple[list[Path], list[Path]]:
    """The files of the test source sets, and the main sources of the modules made for tests."""
    found = {p: "/" + p.relative_to(root).as_posix() for p in _walk(root, lambda p: p.suffix in (".kt", ".java"))}
    return [p for p, rel in found.items() if _JVM_FILE.search(rel)], [p for p, rel in found.items() if not _JVM_FILE.search(rel) and _JVM_SUPPORT.search(rel)]


def _jvm_facts(root: Path) -> list[TestFacts]:
    from .jvm_objects import TestSources

    out, texts = [], {}
    tests, support = _jvm_files(root)
    lent = set(support)
    for path in (*tests, *(support if tests else ())):
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if path in lent and not _JVM_TEST_LIBRARY.search(text):
            continue  # a product module that happens to be named after tests, or data it holds
        texts[path] = text
    sources = TestSources(texts)
    for path in tests:
        if path not in texts:
            continue
        text = texts[path]
        rel = path.relative_to(root).as_posix()
        clean = sources.files[path].clean
        instrumented = "/src/androidTest/" in "/" + rel
        level = "E2E" if instrumented else _level(rel, " ".join(re.findall(r"@Tag\(\s*\"(\w+)\"", text))) or (
            "INTEGRATION" if re.search(r"@SpringBootTest|@DataJpaTest|@Testcontainers", text) else None)
        class_doubles = re.findall(r"@(?:Mock|MockK|RelaxedMockK|SpyK|MockBean)\b[\s\S]{0,80}?\b(?:lateinit\s+var|val|var|private|[A-Z]\w*)\s+(\w+)", text)
        robolectric = "RobolectricTestRunner" in text or "@Config(" in text
        found = []
        for m in _JVM_TEST.finditer(clean):
            name = text[slice(*m.span("name" if m.group("name") else "quoted"))]
            depth, close = 1, None  # the parameter list, balanced; then `= expression` (Kotlin) or `{ block }`
            for i in range(m.end(), len(clean)):
                depth += {"(": 1, ")": -1}.get(clean[i], 0)
                if depth == 0:
                    close = i
                    break
            if close is None:
                continue
            rest = re.match(r"\s*(?::\s*[\w.<>?, ]+)?\s*(?:throws\s+[\w., ]+)?\s*(?P<open>[={])", clean[close + 1:])
            if rest is None:
                continue
            opener = close + 1 + rest.start("open")
            if clean[opener] == "=":
                first = opener + 1 + re.match(r"\s*", clean[opener + 1:]).end()  # `= runTest {`, on this line or the next
                end = _expression_end(clean, first)
                span = (opener + 1, end)
            else:
                span = _block(clean, opener)
                if span is None:
                    continue
            found.append((f"{rel}::{name}", span, clean[m.end():close], _csv_rows(text, clean, m.start(), m.end()), text[m.start():m.end()]))
        if "io.kotest" in text:
            for m in _KOTEST.finditer(clean):
                label = (m.group("a") or m.group("b") or "").strip()
                span = _block(clean, m.end() - 1)
                if span is None or not label:
                    continue
                found.append((f"{rel}::{label}", span, "", (), ""))
        for test_id, span, parameters, rows, header in found:
            out.append(_jvm_test(test_id, rel, text[slice(*span)], clean[slice(*span)], rows, class_doubles, level, instrumented, robolectric,
                                 header, sources.helpers(path, span, parameters), sources.files[path].rules, sources.always))
    return out


def _csv_rows(text: str, clean: str, start: int, end: int) -> tuple[str, ...]:
    """Rows of the ``@CsvSource`` among this test's own annotations: its string literals (a comma or parenthesis inside
    a row stays in it, a commented-out row is not a row) or the lines of its text block (``#`` lines are comments)."""
    rows: list[str] = []
    for m in re.finditer(r"@CsvSource\s*\(", clean[start:end]):
        open_at = start + m.end() - 1
        depth, close = 0, None
        for i in range(open_at, len(clean)):
            depth += {"(": 1, ")": -1}.get(clean[i], 0)
            if depth == 0:
                close = i
                break
        if close is None:
            continue
        for a, b in _top_level_items(clean, open_at + 1, close):
            attribute = re.match(r"\s*(\w+)\s*=", clean[a:b])
            if attribute and attribute.group(1) not in ("value", "textBlock"):
                continue  # delimiter, nullValues, emptyValue…: settings, not rows
            block = re.search(r'"""(.*?)"""', text[a:b], re.S)
            if block:
                rows += [_norm(line) for line in block.group(1).splitlines() if line.strip() and not line.strip().startswith("#")]
                continue
            for literal in re.finditer(r'"((?:[^"\\]|\\.)*)"', text[a:b]):
                if clean[a + literal.start()] == '"':  # the quote is code, not inside a comment
                    rows.append(_norm(literal.group(1)))
    return tuple(rows)


def _jvm_test(test_id, rel, body, body_clean, rows, class_doubles, level, instrumented, robolectric, header="",
              helpers: frozenset[str] = frozenset(), rules: _JvmRules = _JvmRules(), always: frozenset[str] = frozenset()) -> TestFacts:
    oracles, signature, smells = [], [], []
    expected = _JVM_ANNOTATED_ERROR.search(header)
    if expected:
        oracles.append("BROAD_ERROR" if expected.group("type").rpartition(".")[2] in ("Exception", "Throwable", "RuntimeException") else "SPECIFIC_ERROR")
        signature.append(f"expected = {expected.group('type')}")
    for statement, oracle in _jvm_checks(body, rules):
        oracles.append(oracle)
        signature.append(_norm(statement))
        if re.search(r"assertTrue\(\s*true\s*\)", statement):
            smells.append("TAUTOLOGY")
    assertion = _JVM_ASSERT
    if helpers:
        assertion = re.compile(rf"{_JVM_ASSERT.pattern}|(?<![\w.$])(?:{'|'.join(sorted(helpers))})\s*[({{]")
        for start, end in _helper_calls(body, body_clean, dict.fromkeys(sorted(helpers), False), blocks=True):
            if body_clean[end - 1] == "}" or not any(True for _ in _jvm_checks(body[start:end], rules)):  # a name that is itself a known assertion was read above
                oracles.append("HELPER")
                signature.append(_norm(body[start:end]))
    for wait in _JVM_WAITS.finditer(body_clean) if not oracles else ():
        oracles.append("EXISTENCE")
        signature.append(_norm(body[slice(*wait.span())]))
    if (always or "anything" in body_clean) and _always_passes(body, body_clean, always):
        smells.append("VACUOUS_ASSERTION")
    smells += _jvm_assertion_smells(body, body_clean)
    oracles, smells = _determinism_oracles(oracles, smells, len(signature))
    doubles = [*class_doubles, *re.findall(r"\bmockk<(\w+)>|\bmock\(\s*(\w+)(?:::class|\.class)", body)]
    doubles = [d if isinstance(d, str) else next(x for x in d if x) for d in doubles]
    boundaries, simulated, surfaces = set(), set(), set()
    if instrumented:
        boundaries.add("DEVICE")
    if robolectric:
        boundaries.add("DEVICE")
        simulated.add("DEVICE")  # Robolectric simulates the Android framework on the JVM
    if re.search(r"onNode|composeTestRule|onView\(", body):
        boundaries.add("DEVICE")
        if not instrumented:
            simulated.add("DEVICE")
    if re.search(r"MockWebServer|WireMock|MockEngine", body):
        boundaries.add("HTTP")
        simulated.add("HTTP")
    if re.search(r"\bmockMvc\.|[wW]ebTestClient|[rR]estTestClient|TestRestTemplate|\.exchange\(", body) or any(s.startswith("then()") for s in signature):
        boundaries.add("HTTP")
    if re.search(r"inMemoryDatabaseBuilder|Repository|EntityManager|jdbcTemplate|\.save\(", body):
        boundaries.add("DATABASE")
    if any(re.search(r"repo|dao|api|client|service|gateway", d, re.I) for d in doubles):
        for boundary, names in (("HTTP", r"api|client|gateway"), ("DATABASE", r"repo|dao")):
            if any(re.search(names, d, re.I) for d in doubles):
                simulated.add(boundary)
        boundaries.update(simulated)
    for statement in signature:
        if re.search(r"^expect(?:Body|Json)|^then\(\)\s*\.\s*body\(", statement):
            surfaces.add("RESPONSE_BODY")
        elif re.search(r"^expectHeader|^then\(\)\s*\.\s*(?:header|contentType)", statement):
            surfaces.add("RESPONSE_HEADER")
        elif re.search(r"status|isOk\(\)|is4xx|is5xx|^expectStatus", statement):
            surfaces.add("RESPONSE_STATUS")
        elif re.search(r"verify|coVerify", statement):
            surfaces.add("INTERACTION")
        elif re.search(r"onNode|onView|assertIsDisplayed|assertText|RoboImage|^snapshot$|compareScreenshot", statement):
            surfaces.add("UI")
        else:
            surfaces.add("RETURN")
    if "SPECIFIC_ERROR" in oracles or "BROAD_ERROR" in oracles:
        surfaces.add("EXCEPTION")
    if _swallowed(body_clean, assertion):
        smells.append("SWALLOWED_EXCEPTION")
    if re.search(r"Thread\.sleep\(|SystemClock\.sleep\(", body) and not _time_is_subject(test_id, body):
        smells.append("SLEEP")
    if _conditional_only(body_clean, assertion):
        smells.append("CONDITIONAL_ASSERTION")
    if re.search(r"GlobalScope\.launch|\blaunch\s*\{", body) and not re.search(r"\.join\(\)|advanceUntilIdle|runCurrent|awaitItem|\.await\(", body):
        smells.append("UNAWAITED_ASYNC")
    if not oracles and re.search(r"performClick\(\)|perform\(\s*click\(\)", body):
        smells.append("ACTION_WITHOUT_CHECK")
    if oracles and set(oracles) == {"SNAPSHOT"}:
        smells.append("SNAPSHOT_ONLY")
    if len(doubles) >= 4:
        smells.append("EXCESSIVE_MOCKING")
    # CSV rows are string literals: their values are fixed by the source, so no row is computed at run time
    return TestFacts(test_id=test_id, path=rel, language="jvm", oracles=tuple(dict.fromkeys(oracles)), assertions=len(signature),
                     doubles=tuple(doubles), boundaries=tuple(sorted(boundaries)), simulated=tuple(sorted(simulated)),
                     surfaces=tuple(sorted(surfaces)), smells=tuple(dict.fromkeys(smells)), declared_level=level,
                     oracle_signature=" ; ".join(sorted(signature)), parameters=rows, body_signature=_norm(body),
                     basis_signals=_basis_signals(header + body), rungs=_rungs(body, boundaries, simulated))


def collect(root: str | Path) -> tuple[list[TestFacts], dict[str, list[str]]]:
    """Facts for every language with tests in the project, and each extractor's limits."""

    root = Path(root)
    facts, limits = [], {}
    from .api_collections import LIMITS as COLLECTION_LIMITS, bruno_facts, insomnia_facts, postman_facts
    from .cpp_tests import LIMITS as CPP_LIMITS, cpp_facts
    from .csharp_tests import LIMITS as CSHARP_LIMITS, csharp_facts
    from .go_tests import LIMITS as GO_LIMITS, go_facts
    from .hurl import LIMITS as HURL_LIMITS, hurl_facts
    from .lua import LIMITS as LUA_LIMITS, lua_facts
    from .php_tests import LIMITS as PHP_LIMITS, php_facts
    from .ruby_tests import LIMITS as RUBY_LIMITS, ruby_facts
    from .rust_tests import LIMITS as RUST_LIMITS, rust_facts

    for language, extractor, language_limits in (("python", _python_facts, LIMITS["python"]), ("javascript", _javascript_facts, LIMITS["javascript"]),
                                                 ("jvm", _jvm_facts, LIMITS["jvm"]), ("lua", lua_facts, LUA_LIMITS), ("go", go_facts, GO_LIMITS),
                                                 ("csharp", csharp_facts, CSHARP_LIMITS), ("rust", rust_facts, RUST_LIMITS),
                                                 ("php", php_facts, PHP_LIMITS), ("ruby", ruby_facts, RUBY_LIMITS), ("cpp", cpp_facts, CPP_LIMITS),
                                                 ("hurl", hurl_facts, HURL_LIMITS),
                                                 ("bruno", bruno_facts, COLLECTION_LIMITS), ("postman", postman_facts, COLLECTION_LIMITS),
                                                 ("insomnia", insomnia_facts, COLLECTION_LIMITS)):
        found = extractor(root)
        if found:
            facts += found
            limits[language] = language_limits
    components: dict[str, str] = {}

    def component(rel: str) -> str:
        folder = (root / rel).parent
        key = folder.as_posix()
        if key not in components:
            here = folder
            while here != root and here != here.parent and not any((here / m).is_file() for m in _MANIFESTS):
                here = here.parent
            components[key] = here.relative_to(root).as_posix() if here != root else "."
        return components[key]

    return [replace(f, component=component(f.path)) for f in facts], limits
