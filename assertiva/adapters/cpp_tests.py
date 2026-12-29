"""C++ tests as test facts: GoogleTest, Catch2, doctest and Boost.Test, read from the files.

A test has the name the framework gives it, the one CTest shows when the project registers its tests one by one
(`gtest_discover_tests`, `catch_discover_tests`, `doctest_discover_tests`). Functions and macros of the project that check
something are followed by their name. Nothing is preprocessed, built or run here.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from assertiva.effectiveness import TestFacts

from .lexical import Check, Source, blank, inside, outermost, pair
from .lexical_facts import Words, fact, helpers_of, may_not_run, surface, text

LIMITS = [
    "C++ tests (GoogleTest, Catch2, doctest, Boost.Test) are read lexically, without the preprocessor: functions and macros are "
    "followed by their name in the project's test files; tests a macro makes, libraries outside the project and test programs "
    "that use no framework are not read",
]

_HIDE = re.compile(r"//(?:\\\n|[^\n])*|/\*.*?(?:\*/|\Z)|\bR\"(?P<tag>[^\s()\\]{0,16})\(.*?(?:\)(?P=tag)\"|\Z)|\"(?:\\.|[^\"\\\n])*\"?|(?<![0-9a-fA-F])'(?:\\.|[^'\\\n])+'|^[ \t]*#(?:\\\r?\n|[^\n])*", re.S | re.M)
_DEFINE = re.compile(r"^[ \t]*#[ \t]*define[ \t]+(?P<name>\w+)\([^)]*\)(?P<body>(?:\\\r?\n|[^\n])*)", re.M)
_TEST = re.compile(r"(?<!\w)(?P<kind>(?:GTEST_)?TEST(?:_F|_P)?|TYPED_TEST(?:_P)?|TEST_CASE(?:_METHOD|(?:_PERSISTENT)?_FIXTURE|_TEMPLATE(?:_DEFINE)?)?|(?:TEMPLATE_(?:PRODUCT_|LIST_)?)TEST_CASE(?:_METHOD)?(?:_SIG)?|"
                   r"SCENARIO(?:_METHOD)?|BOOST_(?:AUTO|FIXTURE|DATA)_TEST_CASE(?:_F|_TEMPLATE)?)\s*(?=\()")
_SUITE = re.compile(r"(?<!\w)BOOST_(?:AUTO|FIXTURE)_TEST_SUITE(?P<ends>_END)?\s*\(\s*(?P<name>\w*)")
_GIVEN = re.compile(r"\bINSTANTIATE_TEST_(?:SUITE|CASE)_P\s*(?=\()")
_FUNCTION = re.compile(r"(?<![\w.>])(?P<name>\w+)\s*(?=\()")
_OPENS = re.compile(r"\s*(?:(?:const|noexcept|override|final|mutable|try|[A-Z][A-Z0-9_]+)\b\s*(?:\([^()]*\)\s*)?|&{1,2}\s*|->\s*[\w:<>,&*\s]+?(?=\s*\{))*(?P<open>[{:;=]|\Z)")
_LAMBDA = re.compile(r"\b(?P<name>\w+)\s*=\s*(?=\[)")
_NOT_NAMES = frozenset("if for while switch catch return sizeof decltype alignof defined noexcept static_assert assert new delete throw operator constexpr".split())
_CALLED = re.compile(r"(?:(?<=this->)|(?<![\w.>]))\w+(?=\s*(?:<[\w:,\s*&]*>\s*)?\()")
_CALL = re.compile(r"(?:(?<=this->)|(?<![\w.>]))(?P<name>\w+)\s*(?:<[\w:,\s*&]*>\s*)?(?=\()")
_CHECK = re.compile(r"(?<![\w.>])(?P<name>(?:EXPECT|ASSERT|CHECK|REQUIRE|BOOST_(?:CHECK|REQUIRE|TEST))(?:_\w+)?|STATIC_(?:REQUIRE|CHECK)(?:_FALSE)?|static_assert|assert|FAIL|FAIL_CHECK|ADD_FAILURE(?:_AT)?|GTEST_FAIL|"
                    r"BOOST_(?:FAIL|ERROR)|SUCCEED|GTEST_SUCCEED|GTEST_SKIP|SKIP|[A-Z]\w*_(?:EXPECT|ASSERT|CHECK|REQUIRE)_[A-Z]\w*)\s*(?=\()")
_SAME_TYPE = re.compile(r"\bStaticAssertTypeEq\s*<")
_PREFIX = re.compile(r"(?:EXPECT|ASSERT|CHECK|REQUIRE|BOOST_(?:CHECK|REQUIRE|TEST|WARN)|STATIC_(?:REQUIRE|CHECK))_?")
_NULL = re.compile(r"(?:nullptr|NULL)\Z")
_MATCHER = re.compile(r"(?:::)?(?:\w+::)*(?P<name>\w+)")
_BROAD = frozenset({"exception", "runtime_error", "logic_error", "Exception"})
_STATUS = re.compile(r"(?:\.|->)\s*(?:status|status_code|statusCode|StatusCode)\s*(?:\(\s*\))?\s*\Z")
_CODE = re.compile(r"(?:[1-5]\d\d|[\w:]*(?:HTTP|StatusCode|status)[\w:]*)\Z")
_COMPARED = re.compile(r"[=!]=|<=>|(?<![<\-])[<>]=?(?![<>])")
_BRANCH = re.compile(r"(?<!\w)(?P<kind>if|catch)\s*(?:constexpr\s*)?(?=\()")
_LOOP = re.compile(r"(?<!\w)for\s*(?=\()")
_TRY = re.compile(r"(?<!\w)try\s*(?=\{)")
_EXTENSIONS = (".cc", ".cpp", ".cxx", ".c++", ".h", ".hpp", ".hh", ".hxx", ".ipp", ".inl")
_OUTSIDE = {"third_party", "third-party", "thirdparty", "3rdparty", "extern", "external", "externals", "vendor", "vendored", "_deps", "deps", "build", "subprojects", "contrib", "bundled"}
_NAMED = re.compile(r"(?:^|[_\-.])(?:unit|gtest)?tests?(?:[_\-.]|$)|(?<=[a-z0-9])Tests?\.|^Test[A-Z]|unittest|test(?:er|ing|util|lib)|_spec\.", re.I)

WORDS = Words(
    "cpp",
    re.compile(r"\b((?:Mock|Fake|Stub)[A-Z]\w*)\b(?!\s*::)|\b\w*?((?<=[a-z])(?:Mock|Fake|Stub))\b(?=\s+\w)"),
    (("HTTP", re.compile(r"\bhttplib::(?:SSL)?Client\b|\bcurl_easy_\w+|\bcpr::(?:Get|Post|Put|Delete)\b|\bhttp::(?:async_)?(?:read|write)\s*\(")),
     ("DATABASE", re.compile(r"\bsqlite3_open\w*\s*\(|\bPQconnect\w*\s*\(|\bpqxx::connection\b|\bmysql_real_connect\b")),
     ("FILESYSTEM", re.compile(r"\bstd::(?:o|i)?fstream\b|(?<![\w.>])(?:fopen|mkstemp|mkdtemp|tmpfile|remove|unlink)\s*\(|\b(?:std::filesystem|fs)::(?:create_\w+|remove\w*|temp_directory_path|copy\w*|rename)\b")),
     ("PROCESS", re.compile(r"(?<![\w.>])(?:fork|popen|system|execv\w*|posix_spawn\w*)\s*\("))),
    (),
    re.compile(r"\bsleep_(?:for|until)\s*\(|(?<![\w.>])u?sleep\s*\(|(?<![\w.>])Sleep\s*\(|\bSleepFor\s*\("))


@dataclass
class Test:
    name: str
    short: str
    body: tuple[int, int]
    suite: str = ""


@dataclass
class File:
    rel: str
    source: Source
    tests: list[Test] = field(default_factory=list)
    helpers: list[tuple[str, tuple[int, int]]] = field(default_factory=list)
    macros: list[tuple[str, str]] = field(default_factory=list)
    rows: dict[str, tuple[str, ...]] = field(default_factory=dict)  # of each suite: the values given to its TEST_P


def read(raw: str) -> Source:
    def hidden(match: re.Match) -> str:
        found = match.group()
        if found.startswith(("/", "#", " ", "\t")) or len(found) < 2:
            return blank(found)
        return '"' + blank(found[1:-1]).replace("\n", " ") + '"'

    return pair(raw, _HIDE.sub(hidden, raw))


def _words(source: Source, span: tuple[int, int]) -> str:
    """The text of string literals written one after the other."""
    parts = re.findall(r"R\"(?P<t>[^\s()\\]{0,16})\((.*?)\)(?P=t)\"|\"((?:\\.|[^\"\\])*)\"", source.raw[slice(*span)], re.S)
    return "".join(raw or re.sub(r"\\(.)", r"\1", plain) for _, raw, plain in parts)


def _body(source: Source, at: int) -> tuple[int, int] | None:
    """The body of a function whose parameters end at ``at``, after its qualifiers and what it initializes."""
    found = _OPENS.match(source.code, at)
    opens = found.start("open") if found and found["open"] == "{" else None
    if found and found["open"] == ":":  # `CartTest() : cart(1), fee{2} {`
        opens = next((m.start() for m in re.compile(r"\{").finditer(source.code, found.end())
                      if re.search(r"[)}]\s*\Z", source.code[max(0, m.start() - 40):m.start()]) or not re.search(r"\w\s*\Z", source.code[max(0, m.start() - 40):m.start()])), None)
        if opens is not None and ";" in source.code[found.end():opens]:
            opens = None
    end = source.end(opens) if opens is not None else None
    return (opens + 1, end - 1) if end else None


def parse(raw: str, rel: str) -> File:
    file = File(rel, source := read(raw))
    code = source.code
    suites = [(m.start(), m["name"], bool(m["ends"])) for m in _SUITE.finditer(code)]
    inside_of: list[tuple[int, int]] = []
    for found in _TEST.finditer(code):
        end = source.end(found.end())
        body = _body(source, end) if end else None
        if body is None:
            continue
        args, kind = source.split(found.end() + 1, end - 1), found["kind"]
        said = [raw[slice(*a)].strip() for a in args]
        suite = ""
        if kind.startswith("BOOST"):
            if not said:
                continue
            path: list[str] = []
            for at, name, ends in suites:
                if at < found.start():
                    path = path[:-1] if ends else [*path, name]
            name = "/".join([*path, said[0]])
        elif "TEST_CASE" in kind or kind.startswith("SCENARIO"):
            named = next((a for a in args[:2] if '"' in code[slice(*a)]), None)
            if named is None and said:
                continue  # `TEST_CASE(name)` of an older GoogleTest macro of the project
            name = ("Scenario: " if kind.startswith("SCENARIO") else "") + (_words(source, named) if named else f"(line {code.count(chr(10), 0, found.start()) + 1})")
        elif len(said) >= 2 and re.fullmatch(r"\w+", said[0]) and re.fullmatch(r"\w+", said[1]):
            suite, name = said[0], f"{said[0]}.{said[1]}"
        else:
            continue
        file.tests.append(Test(" ".join(name.split()), " ".join(name.split()), body, suite))
        inside_of.append(body)
    for given in _GIVEN.finditer(code):
        end = source.end(given.end())
        args = source.split(given.end() + 1, end - 1) if end else []
        values = re.match(r"(?:::)?(?:testing::)?Values\s*(?=\()", code[slice(*args[2])]) if len(args) > 2 else None
        if values and (closes := source.end(args[2][0] + values.end())):
            rows = tuple(text(source, *a) for a in source.split(args[2][0] + values.end() + 1, closes - 1))
            suite = raw[slice(*args[1])].strip()
            file.rows[suite] = file.rows.get(suite, ()) + rows
    at = 0
    while found := _FUNCTION.search(code, at):
        at = found.end()
        end = source.end(at)
        if found["name"] in _NOT_NAMES or end is None or inside(found.start(), inside_of) or _TEST.match(code, found.start()):
            continue
        if body := _body(source, end):
            file.helpers.append((found["name"], body))
    for found in _LAMBDA.finditer(code):
        end = source.end(found.end())
        opens = re.compile(r"\s*(?=\()").match(code, end) if end else None
        after = source.end(opens.end()) if opens else end
        if after and not inside(found.start(), inside_of) and (body := _body(source, after)):
            file.helpers.append((found["name"], body))
    file.macros = [(m["name"], m["body"]) for m in _DEFINE.finditer(raw)]
    return file


# --- checks ----------------------------------------------------------------------------------------------------------

def _error(kind: str) -> str:
    named = re.sub(r"\bconst\b|[&*\s]", "", kind).rpartition("::")[2]
    return "BROAD_ERROR" if not named or named in _BROAD or kind.strip() == "..." else "SPECIFIC_ERROR"


def _condition(source: Source, span: tuple[int, int], holds: bool) -> tuple[str, str | None]:
    """What `EXPECT_TRUE(condition)` proves: an exact boolean, unless it only asks whether something is there."""
    start, end = span
    code = source.code[start:end]
    while True:
        lead = len(code) - len(code.lstrip())
        if (stripped := code.lstrip()).startswith("!") and not stripped.startswith("!="):
            start, holds = start + lead + 1, not holds
        elif stripped.startswith("(") and source.end(start + lead) == start + len(code.rstrip()):
            start, end = start + lead + 1, start + len(code.rstrip()) - 1
        else:
            break
        code = source.code[start:end]
    code = code.strip()
    if code in ("true", "false", "0", "1"):
        return "VALUE", "TAUTOLOGY" if (code in ("true", "1")) == holds else None
    compared = next(source.outside(re.compile(r"[=!]=|&&|\|\|"), start, end), None)
    if compared and compared.group() in ("==", "!="):
        left, right = source.code[start:compared.start()].strip(), source.code[compared.end():end].strip()
        if _NULL.match(left) or _NULL.match(right):
            return ("EXISTENCE" if (compared.group() == "!=") == holds else "VALUE"), None
        if compared.group() == "==" and holds:
            return _equal(source, (start, compared.start()), (compared.end(), end))
        return "VALUE", None
    if compared:
        return "VALUE", None
    if re.search(r"(?:\.|->)\s*(?:has_value|get|lock|is_open|good|exists)\s*\(\s*\)\Z", code):
        return ("EXISTENCE" if holds else "VALUE"), None
    if re.search(r"(?:\.|->)\s*(?:ok|Ok|IsOk|is_ok|IsOK)\s*\(\s*\)\Z", code):
        return ("NO_ERROR" if holds else "BROAD_ERROR"), None
    if re.fullmatch(r"\w+", code) and holds:
        declared = re.findall(rf"((?:[\w>]\s*\*\s*(?:const\s+)?|(?<!return)(?<!delete)[\w>]\s+)&?){code}\s*(?:=(?!=)|;|\{{|\(|\[|,|\))\s*([\w:]*)", source.code[max(0, start - 3000):start])
        kind = re.search(rf"(?:_ptr|\boptional)\s*<[^;=]*>\s+{code}\b", source.code[max(0, start - 3000):start])
        if kind or declared and ("*" in declared[-1][0] or re.search(r"(?:make_unique|make_shared|dynamic_cast|\bnew)$", declared[-1][1])):
            return "EXISTENCE", None
    return "VALUE", None


def _equal(source: Source, left: tuple[int, int], right: tuple[int, int]) -> tuple[str, str | None]:
    a, b = source.code[slice(*left)].strip(), source.code[slice(*right)].strip()
    if text(source, *left) == text(source, *right):
        if "(" in a:
            return "DETERMINISM", None
        return "VALUE", "TAUTOLOGY" if re.fullmatch(r"[\d.]+\w*|\"\s*\"|true|false|nullptr", a) else None
    if _STATUS.search(a) and _CODE.match(b) or _STATUS.search(b) and _CODE.match(a):
        return "STATUS_ONLY", None
    return "VALUE", None


def _assertion(source: Source, name: str, args: list[tuple[int, int]]) -> tuple[str, str | None] | None:
    code = [source.code[slice(*a)].strip() for a in args]
    if name in ("FAIL", "FAIL_CHECK", "ADD_FAILURE", "ADD_FAILURE_AT", "GTEST_FAIL", "BOOST_FAIL", "BOOST_ERROR", "GTEST_SKIP", "SKIP"):
        return "GUARD", None
    if name in ("SUCCEED", "GTEST_SUCCEED"):
        return "NO_ERROR", None
    word = "" if name in ("static_assert", "assert", "BOOST_TEST") else _PREFIX.sub("", name, count=1)
    word = word.removeprefix("DEBUG_") if "DEATH" in word else word
    word = re.sub(r"_(?:MESSAGE|MSG|IF_SUPPORTED|DEBUG_ONLY)$|^MESSAGE$", "", word)
    if not args:
        return None
    if word in ("", "TRUE", "UNARY", "FALSE", "UNARY_FALSE"):
        return _condition(source, args[0], "FALSE" not in word)
    if word in ("EQ", "EQUAL", "NE", "STREQ", "STRNE") and len(args) > 1:
        if any(_NULL.match(c) for c in code[:2]):
            return ("EXISTENCE" if "NE" in word else "VALUE"), None
        return ("VALUE", None) if "NE" in word else _equal(source, args[0], args[1])
    if word in ("THROW", "THROWS_AS", "EXCEPTION"):
        return (_error(code[1]) if len(code) > 1 else "BROAD_ERROR"), None
    if word in ("ANY_THROW", "THROWS"):
        return "BROAD_ERROR", None
    if word in ("NO_THROW", "NOTHROW", "OK", "OK_AND_ASSIGN", "OK_AND_ASSIGN_VALUE") or word.endswith("_OK"):
        return "NO_ERROR", None
    if word.startswith(("THROWS_", "DEATH", "EXIT")):
        last = args[-1] if word.startswith(("DEATH", "EXIT")) else args[1] if len(args) > 1 else None
        return ("BROAD_ERROR" if last is None or source.raw[slice(*last)].strip() in ('""', '".*"') else "SPECIFIC_ERROR"), None
    if word == "CALL":
        return "INTERACTION", None
    if word == "THAT" and len(code) > 1:
        denied = bool(re.match(r"(?:::)?(?:testing::)?Not\s*\(", code[1]))
        matcher = _MATCHER.match(re.sub(r"^(?:::)?(?:testing::)?Not\s*\(\s*", "", code[1]))
        named = matcher["name"] if matcher else ""
        if named in ("NotNull", "IsNull", "IsNil"):
            return ("EXISTENCE" if (named == "NotNull") != denied else "VALUE"), None
        if named in ("IsOk", "Ok", "IsOkStatus"):
            return ("BROAD_ERROR" if denied else "NO_ERROR"), None
        if named in ("StatusIs", "Throws", "ThrowsMessage", "ThrowsMessageHasSubstr"):
            return "SPECIFIC_ERROR", None
        return ("EXISTENCE" if named in ("_", "A", "An") and not denied else "VALUE"), None
    return ("VALUE" if word in _KNOWN else "HELPER"), None


_KNOWN = frozenset("NE LT LE GT GE STRCASEEQ STRCASENE FLOAT_EQ DOUBLE_EQ NEAR THAT PRED1 PRED2 PRED3 PRED4 PRED5 PRED_FORMAT1 PRED_FORMAT2 PRED_FORMAT3 HRESULT_SUCCEEDED HRESULT_FAILED "
                   "BINARY CLOSE CLOSE_FRACTION SMALL EQUAL_COLLECTIONS PREDICATE BITWISE_EQUAL IF ELSE NO_FATAL_FAILURE FATAL_FAILURE NONFATAL_FAILURE".split())


def _checks(source: Source, helpers: set[str]) -> list[Check]:
    out = []
    for call in _CHECK.finditer(source.code):
        end = source.end(call.end())
        if end is None:
            continue
        name = call["name"]
        found = ("HELPER", None) if name in helpers and name not in _FRAMEWORK else _assertion(source, name, source.split(call.end() + 1, end - 1))
        if found:
            out.append(Check(call.start(), end, found[0], surface(found[0]), text(source, call.start(), end), found[1]))
    for call in _SAME_TYPE.finditer(source.code):
        end = source.code.find(";", call.end())
        if end > 0:
            out.append(Check(call.start(), end, "VALUE", "RETURN", text(source, call.start(), end)))
    return outermost(out)


_FRAMEWORK = frozenset({"EXPECT_EQ", "EXPECT_TRUE", "ASSERT_EQ", "ASSERT_TRUE", "CHECK", "REQUIRE", "EXPECT_THROW", "assert", "static_assert"})  # a macro with this name means the same


def _branches(source: Source, body: tuple[int, int]) -> list[tuple[tuple[int, int], int | None]]:
    out, code = [], source.code
    # a condition on the parameter of the test, or on the row of a loop, chooses the case
    given: set[str] = set()
    for loop in _LOOP.finditer(code, *body):
        if end := source.end(loop.end()):
            given |= set(re.findall(r"\w+", re.split(r"(?<!:):(?!:)|=", code[loop.end():end])[0])) - {"auto", "const", "int", "size_t", "std", "for"}
    for found in re.finditer(r"(?P<names>\w+|\[[^\]]*\])\s*(?:=|\(|\{)\s*(?P<from>[^;]*);", code[slice(*body)]):
        if "GetParam" in found["from"] or given & set(re.findall(r"\w+", found["from"])) and "=" in found.group()[:len(found["names"]) + 3]:
            given |= set(re.findall(r"\w+", found["names"]))
    given |= {"GetParam", "TypeParam", "TestType"}
    for found in _BRANCH.finditer(code, *body):
        end = source.end(found.end())
        if end is None or found["kind"] == "if" and given & set(re.findall(r"\w+", code[found.end():end])):
            continue
        if re.fullmatch(r"\(\s*!?\s*[A-Z][A-Z0-9_]+\s*\)", code[found.end():end]):
            continue  # a constant of the build: `if (!SHOP_WINDOWS)`
        starts = end + len(code[end:]) - len(code[end:].lstrip())
        closes = source.end(starts) if code[starts:starts + 1] == "{" else next((m.end() for m in source.outside(re.compile(";"), starts, body[1])), None)
        if closes:
            other = re.compile(r"\s*else\b").match(code, closes) if found["kind"] == "if" else None
            out.append(((starts, closes), other.end() if other else None))
    return out


def _swallowed(source: Source, body: tuple[int, int], checks: list[Check]) -> bool:
    """Nothing is checked and any error is caught and dropped."""
    for found in _TRY.finditer(source.code, *body):
        end = source.end(found.end())
        caught = re.compile(r"\s*catch\s*\((?P<kind>[^()]*)\)\s*\{\s*\}").match(source.code, end) if end else None
        if caught and not checks and _error(caught["kind"].strip() if "..." in caught["kind"] else re.sub(r"[&*]?\s*\w+\s*\Z", "", caught["kind"]) or caught["kind"]) == "BROAD_ERROR":
            return True
    return False


# --- the project -----------------------------------------------------------------------------------------------------

def is_test_file(rel: str) -> bool:
    folders, _, name = rel.rpartition("/")
    return name.endswith(_EXTENSIONS) and not _OUTSIDE & set(folders.lower().split("/")) and bool(_NAMED.search(name) or re.search(r"(?:^|/)(?:\w+[_-])?(?:unit)?test(?:s|ing)?(?:/|$)", folders, re.I))


def sources(root: Path) -> list[Path]:
    from .test_facts import _walk

    return _walk(root, lambda p: p.suffix.lower() in _EXTENSIONS and is_test_file(p.relative_to(root).as_posix()))


def cpp_facts(root: str | Path) -> list[TestFacts]:
    root = Path(root)
    files = [parse(p.read_text(encoding="utf-8", errors="replace"), p.relative_to(root).as_posix()) for p in sources(root)]
    if not any(f.tests for f in files):
        return []
    given = []
    for file in files:
        checks = _checks(file.source, set())
        functions = [(name, any(body[0] <= c.start < body[1] and c.oracle != "GUARD" for c in checks), file.source.code[slice(*body)]) for name, body in file.helpers]
        functions += [(name, bool(_CHECK.search(body)) and not re.search(r"\b(?:GTEST_)?TEST(?:_F|_P)?\s*\(", body), body) for name, body in file.macros if name not in _FRAMEWORK]
        given.append((bool(file.tests), functions))
    rows: dict[str, tuple[str, ...]] = {}
    for file in files:
        for suite, values in file.rows.items():
            rows[suite] = rows.get(suite, ()) + values
    out = []
    for file, helpers in zip(files, helpers_of(given, _CALLED)):
        source, checks = file.source, _checks(file.source, helpers) if file.tests else []
        for test in file.tests:
            own = [c for c in checks if test.body[0] <= c.start < test.body[1]]
            called = [Check(m.start(), end, "HELPER", "RETURN", text(source, m.start(), end)) for m in _CALL.finditer(source.code, *test.body)
                      if m["name"] in helpers and (end := source.end(m.end())) and not any(c.start <= m.start() < c.end for c in own)]
            mine, smells = outermost([*own, *called]), []
            if _swallowed(source, test.body, mine):
                smells.append("SWALLOWED_EXCEPTION")
            if may_not_run(mine, _branches(source, test.body)):
                smells.append("CONDITIONAL_ASSERTION")
            out.append(fact(WORDS, source, test.body, f"{file.rel}::{test.name}", file.rel, test.short, mine, smells, rows.get(test.suite, ())))
    return sorted(out, key=lambda f: f.path)
