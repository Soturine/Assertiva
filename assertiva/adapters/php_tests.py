"""PHP tests read without PHP: PHPUnit classes and Pest functions, with Mockery, Prophecy and the assertions of Laravel and Symfony.

What a test checks comes from its own body and from the methods of the project's test files that check something, followed by
their name. The reading is lexical: comments and the text of strings are blanked, brackets are paired.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from assertiva.effectiveness import TestFacts

from .lexical import Check, Source, blank, inside, outermost, pair
from .lexical_facts import Words, fact, helpers_of, may_not_run, surface, text

LIMITS = [
    "PHP tests are read lexically: helper methods are followed by their name in the project's test files; methods of installed "
    "packages, tests a loop makes and tests a class inherits are not seen",
]

_HIDE = re.compile(r"//[^\n]*|#(?!\[)[^\n]*|/\*.*?(?:\*/|\Z)|<<<[ \t]*(?P<q>['\"]?)(?P<tag>\w+)(?P=q)\r?\n.*?(?:^[ \t]*(?P=tag)\b|\Z)|\"(?:\\.|[^\"\\])*\"?|'(?:\\.|[^'\\])*'?", re.S | re.M)
_CLASS = re.compile(r"(?<![\w$:>])(?P<abstract>abstract\s+)?(?:(?:final|readonly)\s+)*(?:class|trait)\s+(?P<name>\w+)(?:\s+extends\s+(?P<base>[\w\\]+))?[^{};()]*(?=\{)")
_METHOD = re.compile(r"(?<![\w$>])function\s+&?\s*(?P<name>\w+)\s*(?=\()")
_OPENS = re.compile(r"[^{;]*(?P<opens>[{;])")
_IS_TEST_CLASS = re.compile(r"Test(?:Case|s)?$|TestCase\w*$|^Test")
_CALLED = re.compile(r"(?<![\w$\\])\w+(?=\s*\()")
_CALL = re.compile(r"(?<![\w$\\])(?P<name>\w+)\s*(?:\)\s*)?(?=\()")
_ASSERT = re.compile(r"(?<![\w$>:])(?:\$this\s*->\s*|(?P<owner>[\w\\]+)\s*::\s*)?(?P<name>assert\w+|expect(?:Exception\w*|NotToPerformAssertions|Output\w+|Deprecation\w*|User\w+)|fail|addToAssertionCount)\s*(?=\()")
_FLUENT = re.compile(r"->\s*(?P<name>assert\w*)\s*(?=\()")
_WAIT = re.compile(r"->\s*(?:(?P<value>waitFor(?:Text\w*|Script|Location|Route|Title\w*|Input|Event|Dialog)|waitUntil|waitForReload)|waitFor|waitUntil(?:Missing\w*|Enabled|Disabled)|waitForLink)\s*(?=\()")
_INTERACTION = re.compile(r"->\s*(?:expects\s*\(\s*(?:\$this\s*->|\w+\s*::)?\s*(?:(?:once|never|exactly|atLeast\w*|atMost)\s*(?=\()|\$\w+\s*\))"
                          r"|(?:once|twice|times|never)\s*(?=\()|should(?:Not)?(?:Have)?(?:Been|Be)(?:Called|Received)\w*\s*(?=\()|should(?:Not)?(?:Have)?Received?\s*(?=\())")
_PLANNED = re.compile(r"->\s*shouldReceive\s*\(|\bshouldReceive\b|\bexpects\s*\(")
_FAKES = re.compile(r"(?:Pushed|Sent|Dispatched|Queued|Broadcast\w*|Listening|Nothing\w*|SentTo|Batched|Chained|Reported)\w*$")
_STATUS_NAMES = frozenset("ok successful status created accepted nocontent notfound forbidden unauthorized unprocessable badrequest conflict gone found servererror "
                          "internalservererror notmodified methodnotallowed movedpermanently paymentrequired requesttimeout toomanyrequests "
                          "serviceunavailable unsupportedmediatype responseissuccessful responsestatuscodesame statuscode".split())
_THERE = re.compile(r"(?:Not(?:Null|Empty|False)|Is(?:Not)?(?:Array|Bool|Callable|Float|Int|Iterable|Numeric|Object|Resource|Scalar|String|ClosedResource)|(?:Not)?InstanceOf|"
                    r"(?:Array|Object|Class|Collection)?Has(?:Key|Property|Attribute|StaticAttribute)|ArrayHasKey|FileExists|DirectoryExists|FileIsReadable|ContainsOnly\w*)$")
_EXISTS = r"(?:isset|is_(?!null\b)[a-z]+|method_exists|property_exists|class_exists|interface_exists|function_exists|file_exists|array_key_exists|defined|is_file|is_dir)"
_STATUS = re.compile(r"(?:getStatusCode|status|getStatus)\s*\(\s*\)\s*\Z|->\s*status(?:Code)?\s*\Z")
_CODE = re.compile(r"(?:[1-5]\d\d|[\w\\]*::HTTP_\w+|[\w\\]*::STATUS_\w+)\Z")
_BROAD = frozenset({"Exception", "Throwable", "Error", "RuntimeException", "ErrorException"})
_PEST = re.compile(r"(?m)(?:^|(?<=[{};]))[ \t]*(?P<kind>test|it|describe)\s*(?=\()")
_CLOSURE = re.compile(r"(?:static\s+)?(?P<kind>function|fn)\s*&?\s*(?=\()")
_EXPECT = re.compile(r"(?<![\w$:\\])expect\s*(?=\()")
_LINK = re.compile(r"\s*\??->\s*(?P<name>\w+)\s*")
_PEST_THERE = re.compile(r"toBe(?:InstanceOf|Array|String|Int|Integer|Float|Bool|Numeric|Object|Callable|Iterable|Resource|Scalar|File|Directory|ReadableFile|WritableFile|ReadableDirectory|WritableDirectory)$")
_LOOSE = re.compile(r"->\s*(?P<name>to(?:Be|Equal|Have|Contain|Match|Throw|StartWith|EndWith)\w*)\s*(?=\()")
_KEPT = re.compile(r"\$this\s*->\s*(?P<name>\w+)\s*=\s*(?=(?:static\s+)?(?:function|fn)\b)")
_SKIPS = re.compile(r"\s*(?:\$this\s*->|\w+\s*::)\s*markTest(?:Skipped|Incomplete)\s*(?=\()")
_BRANCH = re.compile(r"\b(?P<kind>if|catch)\s*(?=\()")
_ELSE = re.compile(r"\s*else\b")
_TRY = re.compile(r"\btry\s*(?=\{)")
_CATCH = re.compile(r"\s*catch\s*(?=\()")
_ROWS = re.compile(r"#\[\s*(?:[\w\\]*\\)?TestWith\s*\((?P<row>.*?)\)\s*\]|@testWith\s+(?P<doc>\[[^\n]*\])")
_AROUND = re.compile(r"\b(?:RefreshDatabase|DatabaseTransactions|DatabaseMigrations|LazilyRefreshDatabase)\b")

WORDS = Words(
    "php",
    re.compile(r"->\s*(?:createMock|createStub|createPartialMock|createConfiguredMock|getMockBuilder|prophesize|mock|partialMock|spy)\s*\(\s*([\w\\]+)::class"
               r"|\bMockery::(?:mock|spy)\s*\(\s*([\w\\]+)::class|\bnew\s+((?:Fake|Stub|Mock|InMemory|Dummy)[A-Z]\w*|\w+(?:Fake|Stub|Mock|Spy))\b"),
    (("HTTP", re.compile(r"\$this\s*->\s*(?:get|post|put|patch|delete|json|call)(?:Json)?\s*\(|\bcreateClient\s*\(|\bnew\s+(?:\\?GuzzleHttp\\)?Client\b|\bHttp::|\bcurl_\w+\s*\(")),
     ("DATABASE", re.compile(r"\bassertDatabase\w+\s*\(|\bnew\s+\\?PDO\b|\bEntityManager(?:Interface)?::class|\bDB::|::factory\s*\(|\bRefreshDatabase\b|\bDatabase(?:Transactions|Migrations)\b")),
     ("BROWSER", re.compile(r"\$this\s*->\s*browse\s*\(|\bcreatePantherClient\s*\(|\bLivewire::visit\s*\(|(?<![\w>:$])visit\s*\(")),
     ("FILESYSTEM", re.compile(r"(?<![\w>:])(?:file_put_contents|file_get_contents|fopen|unlink|mkdir|tempnam|sys_get_temp_dir|touch|rmdir)\s*\(|\bStorage::")),
     ("PROCESS", re.compile(r"(?<![\w>:$])(?:exec|shell_exec|proc_open|passthru)\s*\(|\bnew\s+Process\s*\(|\bProcess::(?:run|start|fromShellCommandline)\s*\("))),
    (("HTTP", re.compile(r"\bHttp::fake\s*\(|\bMockHandler\b|\bMockHttpClient\b|\bMockResponse\b")), ("FILESYSTEM", re.compile(r"\bStorage::fake\s*\(|\bvfsStream\b"))),
    re.compile(r"(?<![\w>:$])u?sleep\s*\("))


@dataclass
class Test:
    name: str  # as the runner shows it, without the file
    short: str
    body: tuple[int, int]
    rows: tuple[str, ...] = ()
    level: str = ""
    pest: bool = False
    shared: bool = False  # of an abstract class or a trait: other classes run it
    given: frozenset[str] = frozenset()  # its parameters: a row of a provider
    after: tuple[int, int] = (0, 0)  # what Pest chains after the function: `->throws(…)`


@dataclass
class File:
    rel: str
    source: Source
    tests: list[Test] = field(default_factory=list)
    helpers: list[tuple[str, tuple[int, int]]] = field(default_factory=list)


def read(raw: str) -> Source:
    def hidden(match: re.Match) -> str:
        found = match.group()
        return blank(found) if found.startswith(("/", "#")) or len(found) < 2 else '"' + blank(found[1:-1]) + '"'

    return pair(raw, _HIDE.sub(hidden, raw))


def _function(source: Source, at: int) -> tuple[int, int] | None:
    """The body of the function whose parameters open at ``at``; None for one that is only declared."""
    end = source.end(at)
    opened = _OPENS.match(source.code, end) if end else None
    if not opened or opened["opens"] == ";" or not (closes := source.end(opened.start("opens"))):
        return None
    return opened.start("opens") + 1, closes - 1


def _parameters(source: Source, at: int) -> frozenset[str]:
    opens = source.code.find("(", at)
    return frozenset(re.findall(r"\$\w+", source.code[opens:source.end(opens) or opens])) if opens >= 0 else frozenset()


def _header(source: Source, at: int, start: int) -> str:
    """What is written over a method: its comment and its attributes."""
    before = [m for m in re.compile(r"[{};]").finditer(source.code, start, at)]
    return source.raw[before[-1].end() if before else start:at]


def parse(raw: str, rel: str) -> File:
    file = File(rel, source := read(raw))
    for made in _CLASS.finditer(source.code):
        end = source.end(made.end())
        if end is None:
            continue
        of_tests = bool(_IS_TEST_CLASS.search(made["name"]) or made["base"] and _IS_TEST_CLASS.search(made["base"].rpartition("\\")[2]) and rel.endswith("Test.php"))
        of_tests = of_tests and bool(made["base"] or "trait" in made.group())
        at = made.end() + 1
        while found := _METHOD.search(source.code, at, end):
            body = _function(source, found.end())
            if body is None:
                at = found.end()
                continue
            header = _header(source, found.start(), at)
            hidden = re.search(r"\b(?:private|protected)\b", source.code[found.start() - 60 if found.start() > 60 else 0:found.start()].rpartition("}")[2].rpartition(";")[2])
            marked = re.search(r"@test(?![\w-])", header) or re.search(r"#\[(?:[^\]]*,)?\s*(?:[\w\\]*\\)?Test\s*[\],(]", header)
            if of_tests and not hidden and (found["name"].lower().startswith("test") or marked):
                rows = tuple(text for m in _ROWS.finditer(header) if (text := (m["row"] or m["doc"]).strip()))
                groups = " ".join([a or b for a, b in re.findall(r"@group\s+(\S+)|Group\(\s*['\"]([^'\"]+)", header)])
                file.tests.append(Test(f"{made['name']}::{found['name']}", found["name"], body, rows, groups, shared=bool(made["abstract"] or re.search(r"\btrait\s", made.group())), given=_parameters(source, found.end())))
            else:
                file.helpers.append((found["name"], body))
            at = body[1] + 1
    _pest(file)
    for kept in _KEPT.finditer(source.code):  # `$this->same = function () { … }`, called as `($this->same)()`
        if body := _closure(source, (kept.end(), _statement(source, kept.end()))):
            file.helpers.append((kept["name"], body))
    return file


def _pest(file: File) -> None:
    source, blocks = file.source, []  # the `describe` blocks: span and name
    classes = [(m.end(), source.end(m.end()) or m.end()) for m in _CLASS.finditer(source.code)]
    for found in _PEST.finditer(source.code):
        end = source.end(found.end())
        args = source.split(found.end() + 1, end - 1) if end else []
        if not args or inside(found.start(), classes) or not (named := re.fullmatch(r"(['\"])(?P<name>.*)\1", source.raw[slice(*args[0])], re.S)):
            continue
        body = _closure(source, args[1]) if len(args) > 1 else None
        name = re.sub(r"\\(['\"\\])", r"\1", named["name"])
        within = [n for a, b, n in blocks if a <= found.start() < b]
        if found["kind"] == "describe":
            if body:
                blocks.append((*body, name))
            continue
        after = (end, _statement(source, end))
        if body is None and "expect" not in source.code[slice(*after)]:
            continue  # `it('waits')->todo()`
        shown = f"it {name}" if found["kind"] == "it" else name
        rows = re.compile(r"->\s*with\s*(?=\()").search(source.code, *after)
        given = source.split(rows.end() + 1, source.end(rows.end()) - 1) if rows and source.end(rows.end()) else []
        listed = source.split(given[0][0] + 1, given[0][1] - 1) if len(given) == 1 and source.code[given[0][0]] == "[" else []
        file.tests.append(Test(" → ".join([*(f"`{n}`" for n in within), shown]), name, body or after, tuple(text(source, *r) for r in listed), pest=True, given=_parameters(source, args[1][0]) if body else frozenset(), after=after))


def _closure(source: Source, span: tuple[int, int]) -> tuple[int, int] | None:
    found = _CLOSURE.match(source.code, span[0])
    if not found or not (end := source.end(found.end())):
        return None
    if found["kind"] == "fn":
        arrow = source.code.find("=>", end, span[1])
        return (arrow + 2, span[1]) if arrow >= 0 else None
    return _function(source, found.end())


def _statement(source: Source, at: int) -> int:
    return next((m.start() for m in source.outside(re.compile(";"), at, len(source.code))), at)


# --- checks ----------------------------------------------------------------------------------------------------------

def _error(source: Source, span: tuple[int, int]) -> str:
    name = source.code[slice(*span)].strip()
    named = re.match(r"\\?(?:[\w\\]*\\)?(?P<name>\w+)\s*::\s*class\Z", name)
    return "BROAD_ERROR" if named and named["name"] in _BROAD else "SPECIFIC_ERROR"


def _condition(code: str, holds: bool) -> tuple[str, str | None]:
    """What `assertTrue(condition)` proves: an exact boolean, unless it only asks whether something is there."""
    code = code.strip()
    while code.startswith("!") and not code.startswith("!="):
        code, holds = code[1:].strip(), not holds
    if code.lower() in ("true", "false"):
        return "VALUE", "TAUTOLOGY" if (code.lower() == "true") == holds else None
    if re.fullmatch(rf"\\?{_EXISTS}\s*\(.*\)", code, re.S) or re.fullmatch(r"[^&|]*\binstanceof\s+[\w\\$]+", code):
        return ("EXISTENCE" if holds else "VALUE"), None
    if re.fullmatch(r"\\?(?:empty|is_null)\s*\(.*\)", code, re.S):
        return ("VALUE" if holds else "EXISTENCE"), None
    if missing := re.fullmatch(r"[^&|]*?([!=])==?\s*null|null\s*([!=])==?[^&|]*", code, re.I):
        return ("EXISTENCE" if ((missing[1] or missing[2]) == "!") == holds else "VALUE"), None
    return "VALUE", None


def _assertion(source: Source, name: str, args: list[tuple[int, int]]) -> tuple[str, str | None] | None:
    code, raw = [source.code[slice(*a)].strip() for a in args], [text(source, *a) for a in args]
    if name == "fail":
        return "GUARD", None
    if name in ("expectNotToPerformAssertions", "addToAssertionCount"):
        return "NO_ERROR", None
    if name == "expectException":
        return (_error(source, args[0]) if args else "BROAD_ERROR"), None
    if name.startswith("expect"):
        return ("VALUE" if "Output" in name else "SPECIFIC_ERROR"), None
    word = name.removeprefix("assert")
    if word in ("True", "False") and args:
        return _condition(code[0], word == "True")
    if "Snapshot" in word:
        return "SNAPSHOT", None
    if word.lower() in _STATUS_NAMES or word in ("ResponseRedirects", "Redirect") and not args:
        return "STATUS_ONLY", None
    if _THERE.fullmatch(word):
        return "EXISTENCE", None
    if word in ("Same", "Equals", "NotSame", "NotEquals", "EqualsCanonicalizing", "JsonStringEqualsJsonString") and len(args) > 1:
        if word.startswith("Not") and "null" in (code[0].lower(), code[1].lower()):
            return "EXISTENCE", None
        if raw[0] == raw[1] and not word.startswith("Not"):
            return ("DETERMINISM", None) if "(" in raw[0] else ("VALUE", "TAUTOLOGY")
        if any(_STATUS.search(a) and _CODE.match(b) for a, b in (code[:2], code[1::-1])):
            return "STATUS_ONLY", None
    return "VALUE", None


def _checks(source: Source, helpers: set[str]) -> list[Check]:
    out = []

    def add(start: int, end: int, oracle: str, smell: str | None = None) -> None:
        out.append(Check(start, end, oracle, surface(oracle), text(source, start, end), smell))

    for call in _ASSERT.finditer(source.code):
        end = source.end(call.end())
        if end is None or re.search(r"\bfunction\s+&?\s*\Z", source.code[max(0, call.start() - 20):call.start()]):
            continue
        owner, name = (call["owner"] or "").rpartition("\\")[2], call["name"]
        if owner and owner not in ("self", "static", "parent", "Assert", "TestCase", "PHPUnit"):
            if name.startswith("assert"):
                add(call.start(), end, "INTERACTION" if _FAKES.search(name) else "HELPER")
        elif name in helpers:
            add(call.start(), end, "HELPER")
        else:
            add(call.start(), end, *_assertion(source, name, source.split(call.end() + 1, end - 1)))
    for call in _FLUENT.finditer(source.code):
        end = source.end(call.end())
        if end and not re.search(r"\$this\s*\Z", source.code[max(0, call.start() - 12):call.start()]):
            add(call.start(), end, *_assertion(source, call["name"], source.split(call.end() + 1, end - 1)))
    if "waitFor" in source.code or "waitUntil" in source.code:  # Laravel Dusk: a wait that runs out of time fails the test
        for call in _WAIT.finditer(source.code):
            if end := source.end(call.end()):
                add(call.start(), end, "VALUE" if call["value"] else "EXISTENCE")
    if _PLANNED.search(source.code) or "should" in source.code:
        for call in _INTERACTION.finditer(source.code):
            if end := source.end(call.end()) or call.group().endswith(")") and call.end():
                add(call.start(), end, "INTERACTION")
    for call in _EXPECT.finditer(source.code):
        out += _chain(source, call)
    if _EXPECT.search(source.code):  # `->sequence(fn ($book) => $book->title->toBe('x'))`
        for call in _LOOSE.finditer(source.code):
            if end := source.end(call.end()):
                add(call.start("name"), end, _pest_oracle(source, call["name"], source.split(call.end() + 1, end - 1), "", False))
    return outermost(out)


def _chain(source: Source, call: re.Match) -> list[Check]:
    """`expect($x)->not->toBeNull()->toBe(3)->and($y)->…`: a check for each link that is one."""
    out, end = [], source.end(call.end())
    if end is None:
        return out
    subject, negated, at = source.code[call.end() + 1:end - 1].strip(), False, end
    while link := _LINK.match(source.code, at):
        name, opens = link["name"], source.code[link.end():link.end() + 1] == "("
        end = source.end(link.end()) if opens else link.end()
        if end is None:
            break
        args = source.split(link.end() + 1, end - 1) if opens else []
        if name == "not":
            negated = not negated
        elif name == "and":
            subject, negated = source.code[link.end() + 1:end - 1].strip(), False
        elif re.match(r"to[A-Z]", name):
            oracle = _pest_oracle(source, name, args, subject, negated)
            out.append(Check(link.start("name"), end, oracle, surface(oracle), f"{subject} {'not ' * negated}{text(source, link.start('name'), end)}"))
            negated = False
        at = end
    return out


def _pest_oracle(source: Source, name: str, args: list[tuple[int, int]], subject: str, negated: bool) -> str:
    if name == "toThrow":
        if negated:
            return "NO_ERROR"
        return "BROAD_ERROR" if not args else "SPECIFIC_ERROR" if len(args) > 1 else _error(source, args[0])
    if "Snapshot" in name:
        return "SNAPSHOT"
    if name in ("toBeTruthy", "toBeFalsy"):
        return "TRUTHY"
    if name in ("toBeNull", "toBeEmpty"):
        return "EXISTENCE" if negated else "VALUE"
    if _PEST_THERE.match(name) or name in ("toHaveKey", "toHaveProperty") and len(args) == 1 and not negated:
        return "EXISTENCE"
    if name in ("toBe", "toEqual") and args and _STATUS.search(subject) and _CODE.match(source.code[slice(*args[0])].strip()):
        return "STATUS_ONLY"
    return "VALUE"


def _branches(source: Source, body: tuple[int, int], given: frozenset[str]) -> list[tuple[tuple[int, int], int | None]]:
    out, code = [], source.code[slice(*body)]
    # a condition on the row of a provider, or on what is made of it, chooses the case
    given = given | {m[1] for m in re.finditer(r"(\$\w+)\s*=(?!=)([^;]*)", code) if given & set(re.findall(r"\$\w+", m[2]))}
    for found in _BRANCH.finditer(source.code, *body):
        end = source.end(found.end())
        if end and found["kind"] == "if" and given & set(re.findall(r"\$\w+", source.code[found.end():end])):
            continue
        opened = re.compile(r"\s*(?=\{)").match(source.code, end) if end else None
        closes = source.end(opened.end()) if opened else None
        if closes:
            other = _ELSE.match(source.code, closes) if found["kind"] == "if" else None
            out.append(((opened.end(), closes), other.end() if other else None))
    return out


def _swallowed(source: Source, body: tuple[int, int], checks: list[Check]) -> bool:
    """Every check is in a `try` whose handler catches any error, a failed assertion included, and drops it."""
    for found in _TRY.finditer(source.code, *body):
        end = source.end(found.end())
        caught = _CATCH.match(source.code, end) if end else None
        after = source.end(caught.end()) if caught else None
        block = re.compile(r"\s*(?=\{)").match(source.code, after) if after else None
        closes = source.end(block.end()) if block else None
        if closes and not source.code[block.end() + 1:closes - 1].strip():
            kinds = {k.strip().rpartition("\\")[2] for k in re.sub(r"\$\w+", "", source.code[caught.end() + 1:after - 1]).split("|")}
            if not checks or kinds & {"Throwable", "Exception"} and all(found.end() <= c.start < end for c in checks):
                return True
    return False


# --- the project -----------------------------------------------------------------------------------------------------

def is_test_file(rel: str) -> bool:
    return bool(rel.endswith("Test.php") or re.search(r"(?:^|/)[Tt]ests?/", rel) and rel.endswith(".php"))


def sources(root: Path) -> list[Path]:
    from .test_facts import _walk

    return [p for p in _walk(root, lambda p: p.suffix == ".php" and is_test_file(p.relative_to(root).as_posix())) if "vendor" not in p.relative_to(root).parts]


def php_facts(root: str | Path) -> list[TestFacts]:
    root = Path(root)
    files = [parse(p.read_text(encoding="utf-8", errors="replace"), p.relative_to(root).as_posix()) for p in sources(root)]
    if not any(f.tests for f in files):
        return []
    given = [(bool(file.tests), [(name, any(body[0] <= c.start < body[1] and c.oracle != "GUARD" for c in checks), file.source.code[slice(*body)])
                                 for name, body in [*file.helpers, *((t.short, t.body) for t in file.tests if not t.pest)]
                                 if f"parent::{name}" not in file.source.code[slice(*body)]])  # what its base class does
             for file in files for checks in [_checks(file.source, set())]]
    out = []
    for file, helpers in zip(files, helpers_of(given, _CALLED)):
        if not file.tests:
            continue
        source, checks = file.source, _checks(file.source, helpers)
        around = " ".join(_AROUND.findall(source.code))
        for test in file.tests:
            own = [c for c in checks if test.body[0] <= c.start < test.body[1]]
            called = [Check(m.start(), end, "HELPER", "RETURN", text(source, m.start(), end)) for m in _CALL.finditer(source.code, *test.body)
                      if m["name"] in helpers and (end := source.end(m.end())) and not any(c.start <= m.start() < c.end for c in own) and not source.code.endswith(("function ", "new "), 0, m.start())]
            mine, smells = outermost([*own, *called]), []
            if not mine and (skipped := _SKIPS.match(source.code, *test.body)):
                mine = [Check(skipped.start(), skipped.end(), "GUARD", "RETURN", text(source, skipped.start(), skipped.end()))]
            if test.pest and (thrown := re.compile(r"->\s*throws(?:If|Unless)?\s*(?=\()").search(source.code, *test.after)) and source.end(thrown.end()):
                given = source.split(thrown.end() + 1, source.end(thrown.end()) - 1)
                oracle = "SPECIFIC_ERROR" if len(given) > 1 else _error(source, given[0]) if given else "BROAD_ERROR"
                mine.append(Check(thrown.start(), source.end(thrown.end()), oracle, "EXCEPTION", text(source, thrown.start(), source.end(thrown.end()))))
            messages = any(c.oracle == "SPECIFIC_ERROR" and "expectException" in c.text for c in mine)
            if messages:  # the class and the message of one expected error are one check
                mine = [c for c in mine if c.oracle != "BROAD_ERROR"]
            if _swallowed(source, test.body, mine):
                smells.append("SWALLOWED_EXCEPTION")
            if may_not_run(mine, _branches(source, test.body, test.given)):
                smells.append("CONDITIONAL_ASSERTION")
            out.append(fact(WORDS, source, test.body, f"{file.rel}::{test.name}", file.rel, test.short, mine, smells, test.rows, test.level, around, test.shared))
    return sorted(out, key=lambda f: f.path)
