"""C# tests read without .NET: xUnit, NUnit and MSTest, with Shouldly, FluentAssertions, Moq, NSubstitute and FakeItEasy.

A test is a method with a test attribute. What it checks comes from its own body and from the helper methods of the same test
project that check something. The reading is lexical: comments and the text of strings are blanked, brackets are paired.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from assertiva.effectiveness import TestFacts

from .lexical import Check, Source, blank, checking, inside, outermost, pair
from .native_run import IGNORED

LIMITS = [
    "C# tests are read lexically: helper methods are followed inside the same test project by their name; base classes of packages, "
    "tests made when the suite runs and F# or Visual Basic tests are not read",
]

_HIDE = re.compile(r"//[^\n]*|/\*.*?(?:\*/|\Z)|\$*(?P<raw>\"{3,}).*?(?P=raw)|(?:\$@|@\$?)\"(?:\"\"|[^\"])*\"?|\$?\"(?:\\.|[^\"\\\n])*\"?|'(?:\\.|[^'\\\n])+'", re.S)
_ATTRIBUTE = re.compile(r"(?<![\w\])>])\[\s*(?:\w+\s*:\s*)?(?=[A-Za-z_])")
_TEST = re.compile(r"(?:[\w.]+\.)?(?:\w*Fact|\w*Theory|Test|TestCase|TestCaseSource|TestMethod|DataTestMethod)(?:Attribute)?\Z")
_ROWS = re.compile(r"(?:InlineData|TestCase|DataRow|Arguments)\Z")
_NAMESPACE = re.compile(r"\bnamespace\s+(?P<name>[\w.]+)\s*(?P<opens>[;{])")
_CALLED = re.compile(r"(?<!\bnew\s)\b\w+(?=\s*(?:<[^()]*?>)?\s*\()")
_TYPE = re.compile(r"\b(?:class|struct|record(?:\s+(?:class|struct))?)\s+(?P<name>\w+)[^;{}()]*(?:\([^{};]*\)[^;{}]*)?(?=\{)")
_METHOD = re.compile(r"(?P<name>\w+)\s*(?:<[^()<>]*>)?\s*(?=\()")
_DECLARED = re.compile(r"(?m)^[ \t]*(?:\[[^\n]*\][ \t]*)*(?:(?:public|private|protected|internal|static|async|virtual|override|sealed|new)\s+)+"
                       r"[\w.<>,\[\]?() \t]+?\s(?P<name>\w+)\s*(?:<[^()<>]*>)?\s*(?=\()")
_LIB = re.compile(r"(?<![\w.])(?:Xunit\s*\.\s*|NUnit\s*\.\s*Framework\s*\.\s*)?(?P<owner>(?:Classic)?Assert|StringAssert|CollectionAssert|FileAssert|DirectoryAssert)\s*\.\s*(?P<name>\w+)\s*(?P<types><[^()]*?>)?\s*(?=\()")
_OTHER = re.compile(r"(?<![\w.])(?!(?:Classic|String|Collection|File|Directory)Assert\b)(?:\w+Assert\s*\.\s*\w+|Verify\w*\s*\.\s*Verify\w+)\s*(?:<[^()]*?>)?\s*(?=\()")  # another library's
_SHOULD = re.compile(r"\.\s*Should\s*\(\s*\)\s*\.\s*(?P<name>\w+)\s*(?P<types><[^()]*?>)?\s*(?=\()")
_SHOULDLY = re.compile(r"\.\s*(?P<name>Should(?!\s*\()\w+)\s*(?P<types><[^()]*?>)?\s*(?=\()|(?<![\w.])Should\s*\.\s*(?P<static>\w+)\s*(?P<of><[^()]*?>)?\s*(?=\()")
_INTERACTION = re.compile(r"\.\s*(?:Verify(?:All|NoOtherCalls|Set|Get|Add)?|(?:DidNot)?Receive(?:d)?(?:WithAnyArgs)?|MustHaveHappened\w*|MustNotHaveHappened)\s*(?=\()")
_SNAPSHOT = re.compile(r"(?<![\w.])(?:Verifier\s*\.\s*)?Verify(?:Json|Xml|File|Directory|Throws\w*)?\s*(?=\()|\.\s*(?:ShouldMatchApproved|MatchSnapshot)\s*(?=\()")
_STATUS_OK = re.compile(r"\.\s*EnsureSuccessStatusCode\s*(?=\()")
_THROW = re.compile(r"\bthrow\s+new\s+\w*(?:Assert|Xunit|Xunit\w*|TestFailed)\w*Exception\b")
_COMPARES = re.compile(r"(?<!=)==(?!=)|!=|<=|>=|(?<![<\w])<(?![\w<][\w.,<>\[\]?]*>)|(?<![=\->])>(?!>)|\bis\s+(?:not\s+)?[\w\"'{]|\.(?:Equals|Contains|StartsWith|EndsWith|Any|All|SequenceEqual|IsMatch)\s*\(")
_STATUS = re.compile(r"\bStatusCode\b")
_BROAD = {"Exception", "SystemException", "AggregateException"}
_EXISTS = {"notnull", "isnotnull", "notempty", "isnotempty", "notbenull", "notbeempty", "notbenullorempty", "notbenullorwhitespace", "shouldnotbenull",
           "shouldnotbeempty", "shouldnotbenullorempty", "shouldnotbenullorwhitespace", "istype", "isassignablefrom", "isinstanceoftype", "isinstanceof",
           "beoftype", "beassignableto", "shouldbeoftype", "shouldbeassignableto", "exists"}
_TRUTH = {"true", "false", "istrue", "isfalse", "betrue", "befalse", "shouldbetrue", "shouldbefalse"}
_NO_ERROR = {"doesnotthrow", "doesnotthrowasync", "notthrow", "notthrowasync", "shouldnotthrow", "shouldnotthrowasync"}
_GROUP = {"multiple", "multipleasync", "enterscope", "scope"}  # what is inside is what checks
_GUARD = {"fail", "inconclusive", "ignore", "skip", "skipwhen", "skipunless", "pass", "warn"}
_AWAITED = re.compile(r"(?:\bawait|\breturn|=>?)\s*(?:[\w.]+\s*\(\s*)?\Z")
_DOUBLE = re.compile(r"\bnew\s+Mock\s*<\s*(?P<a>[\w.]+)|\bSubstitute\s*\.\s*For\s*<\s*(?P<b>[\w.]+)|\bA\s*\.\s*Fake\s*<\s*(?P<c>[\w.]+)|\bMock\s*\.\s*Of\s*<\s*(?P<d>[\w.]+)")
_SLEEP = re.compile(r"\bThread\s*\.\s*Sleep\s*\(|\bTask\s*\.\s*Delay\s*\(")
_BOUNDARIES = (("HTTP", re.compile(r"\bWebApplicationFactory\b|\bTestServer\b|\bCreateClient\s*\(|\bnew\s+HttpClient\b|\b\w*[cC]lient\s*\.\s*(?:Get|Post|Put|Patch|Delete|Send)\w*Async\s*\(")),
               ("DATABASE", re.compile(r"\bDbContext\b|\bUse(?:SqlServer|Npgsql|Sqlite|MySql|InMemoryDatabase)\s*\(|\bSaveChanges(?:Async)?\s*\(|\bnew\s+(?:Sql|Npgsql|Sqlite|MySql)Connection\b")),
               ("BROWSER", re.compile(r"\bPage\s*\.\s*(?:GotoAsync|Locator|GetBy\w+)\b|\bIWebDriver\b|\bnew\s+(?:Chrome|Firefox|Edge)Driver\b")),
               ("FILESYSTEM", re.compile(r"\b(?:File|Directory)\s*\.\s*(?:Write|Read|Create|Delete|Open|Copy|Move|AppendAll)\w*\s*\(")),
               ("PROCESS", re.compile(r"\bProcess\s*\.\s*Start\s*\(")))
_SIMULATED = (("HTTP", re.compile(r"\bMockHttpMessageHandler\b|\bWireMockServer\b|\bHttpMessageHandler\b")), ("DATABASE", re.compile(r"\bUseInMemoryDatabase\s*\(")))
_REMOTE, _STORE = re.compile(r"api|http|client|gateway", re.I), re.compile(r"repositor|\bdao|store|dbcontext", re.I)


@dataclass
class Method:
    name: str
    signature: tuple[int, int]
    body: tuple[int, int]
    owner: str  # the class, with the outer ones: `Outer+Inner`
    attributes: list[tuple[str, int, int]] = field(default_factory=list)  # name, where it starts and ends


@dataclass
class File:
    rel: str
    source: Source
    tests: list[Method]
    methods: list[Method]


def read(raw: str) -> Source:
    def hidden(match: re.Match) -> str:
        text = match.group()
        return blank(text) if text.startswith(("//", "/*")) else '"' + blank(text[1:-1]) + '"' if len(text) > 1 else text

    return pair(raw, _without_directives(_HIDE.sub(hidden, raw)))


def _without_directives(code: str) -> str:
    """The code without its directives. Both branches of an `#if` stay, except when they open a block twice (two headers
    for one class): then only the first one does."""
    if "#" not in code:
        return code
    lines, regions = code.split("\n"), []
    for index, line in enumerate(lines):
        directive = re.match(r"\s*#\s*(\w+)", line)
        if not directive:
            continue
        if directive[1] == "if":
            regions.append([index])
        elif directive[1] in ("else", "elif") and regions:
            regions[-1].append(index)
        elif directive[1] == "endif" and regions:
            starts = [*regions.pop(), index]
            branches = ["".join(lines[a + 1:b]) for a, b in zip(starts, starts[1:])]
            if any(text.count(opens) != text.count(closes) for text in branches for opens, closes in ("{}", "()", "[]")):
                for other in range(starts[1], index):
                    lines[other] = " " * len(lines[other])
        lines[index] = " " * len(line)
    return "\n".join(lines)


def _body(source: Source, at: int) -> tuple[int, int] | None:
    """The block or the expression after a parameter list that opens at ``at``."""
    end = source.end(at)
    if end is None:
        return None
    rest = re.compile(r"\s*(?:where\b[^{;=]*)?(?P<opens>\{|=>)").match(source.code, end)
    if not rest:
        return None
    if rest["opens"] == "{":
        closes = source.end(rest.start("opens"))
        return (rest.start("opens") + 1, closes - 1) if closes else None
    stop = next(source.outside(re.compile(";"), rest.end(), len(source.code)), None)
    return (rest.end(), stop.start()) if stop else None


def _types(source: Source) -> list[tuple[int, int, str]]:
    """(start, end, name) of each type; the name carries its namespace and the types around it."""
    spaces = []
    for match in _NAMESPACE.finditer(source.code):
        end = source.end(match.start("opens")) if match["opens"] == "{" else len(source.code)
        spaces.append((match.end(), end or len(source.code), match["name"]))
    found = [(m.end(), source.end(m.end()), m["name"]) for m in _TYPE.finditer(source.code) if source.end(m.end())]
    out = []
    for start, end, name in found:
        around = [n for a, b, n in found if a < start and end <= b and (a, b) != (start, end)]
        space = ".".join(n for a, b, n in spaces if a <= start < b)
        out.append((start, end, ".".join(filter(None, (space, "+".join([*around, name]))))))
    return out


def parse(raw: str, rel: str) -> File:
    source = read(raw)
    types = _types(source)

    def owner(at: int) -> str:
        return next((n for a, b, n in sorted(types, key=lambda t: t[1] - t[0]) if a <= at < b), "")

    attributes, tests, at = {}, [], 0
    for opened in _ATTRIBUTE.finditer(source.code):
        end = source.end(opened.start())
        if end is None or opened.start() < at:
            continue
        names = []
        for a, b in source.split(opened.end(), end - 1):
            name = re.match(r"[\w.]+", source.code[a:b])
            if name:
                names.append((name.group(), a, b))
        attributes[opened.start()] = (end, names)
    starts = sorted(attributes)
    index = 0
    while index < len(starts):
        end, found = attributes[starts[index]]
        found = list(found)
        while index + 1 < len(starts) and not source.code[end:starts[index + 1]].strip():
            index += 1
            end, more = attributes[starts[index]]
            found += more
        index += 1
        if not any(_TEST.match(n) for n, _, _ in found):
            continue
        method = _METHOD.search(source.code, end)
        if method is None or re.search(r"[;{}]", source.code[end:method.start()]):
            continue
        body = _body(source, method.end())
        if body:
            tests.append(Method(method["name"], (method.end(), source.end(method.end()) or method.end()), body, owner(method.start()), found))
    known = {t.body for t in tests}
    methods = [Method(m["name"], (m.end(), source.end(m.end()) or m.end()), body, owner(m.start()))
               for m in _DECLARED.finditer(source.code) if (body := _body(source, m.end())) and body not in known]
    return File(rel, source, tests, methods)


def _truth(source: Source, args: list[tuple[int, int]]) -> tuple[str, str | None]:
    """What a check of `true` or `false` proves: a comparison is a value, a bare value only its truth."""
    code = source.code[slice(*args[0])] if args else ""
    if code.strip() in ("true", "false"):
        return "TRUTHY", "TAUTOLOGY"
    return ("STATUS_ONLY" if re.search(r"\bIsSuccessStatusCode\b", code) else "VALUE" if _COMPARES.search(code) else "TRUTHY"), None


def _error(types: str) -> str:
    name = re.sub(r"[<>\s]", "", types).split(",")[0].rpartition(".")[2]
    return "BROAD_ERROR" if not name or name in _BROAD else "SPECIFIC_ERROR"


def _constraint(source: Source, args: list[tuple[int, int]]) -> tuple[str, str | None]:
    """NUnit's `Assert.That(actual, constraint)`."""
    if len(args) < 2 or not re.match(r"\s*(?:!?\s*)?(?:Is|Has|Does|Contains|Throws|new)\b", source.code[slice(*args[1])]):
        return _truth(source, args)
    code = re.sub(r"\s+", "", source.code[slice(*args[1])])
    if code.startswith("Throws"):
        named = re.search(r"(?:TypeOf|InstanceOf)<(?P<type>[\w.]+)>|typeof\((?P<of>[\w.]+)\)|Throws\.(?P<short>\w+Exception)\b", code)
        return ("NO_ERROR" if code.startswith("Throws.Nothing") else _error((named["type"] or named["of"] or named["short"]) if named else "")), None
    if re.fullmatch(r"Is\.(?:Not\.(?:Null|Empty)(?:\.And\.Not\.(?:Null|Empty))?|(?:TypeOf|InstanceOf|AssignableTo)(?:<.*>\(\)|\(.*\)))", code):
        return "EXISTENCE", None
    if code in ("Is.True", "Is.False"):
        return _truth(source, args)
    return "VALUE", None


def _strength(source: Source, name: str, types: str, args: list[tuple[int, int]], subject: str) -> tuple[str, str | None]:
    """(oracle, smell) of an assertion by its name, its type arguments and what it looks at."""
    word = name.lower()
    if name == "That":
        return _constraint(source, args)
    if "throw" in word and word not in _NO_ERROR:
        given = re.search(r"typeof\s*\(\s*([\w.]+)", source.code[slice(*args[0])]) if args and not types else None
        return _error(types or (given[1] if given else "")), None
    if word in _NO_ERROR:
        return "NO_ERROR", None
    if word in _EXISTS:
        return "EXISTENCE", None
    if word in _TRUTH:
        return _truth(source, args) if not subject else (("VALUE" if _COMPARES.search(subject) else "TRUTHY"), None)
    if word in _GUARD:
        return "GUARD", None
    return "VALUE", None


def _receiver(source: Source, dot: int) -> int:
    """Where the expression before a dot starts: `Shipping.Fee(1)` in `Shipping.Fee(1).Should()`."""
    opens = {end: start for start, end in source.pairs.items()}
    at = dot
    while at > 0:
        before = source.code[:at].rstrip()
        if not before:
            break
        if len(before) in opens and before[-1] in ")]}>":
            at = opens[len(before)]
        elif found := re.search(r"[\w\"?!.]+\Z", before[-200:]):
            at = len(before) - len(found.group())
        else:
            break
        if re.search(r"(?:^|[^\w.])(?:await|return|new)\s*\Z", source.code[:at][-20:]) or not re.search(r"[\w\])>\"?!.]\s*\Z", source.code[:at][-40:]) \
                or (source.code[at:at + 1] not in "([{." and "\n" in source.code[len(source.code[:at].rstrip()):at] and source.code[at] != "."):
            break
    return at


def _checks(source: Source, asynchronous: bool) -> tuple[list[Check], list[tuple[int, int]]]:
    """Every check of a file, and the ones started and never awaited. ``asynchronous``: the library's asynchronous checks
    return a task that must be awaited (xUnit, MSTest, FluentAssertions; NUnit waits for them itself)."""
    out, lost = [], []

    def add(start: int, end: int, oracle: str, smell: str | None = None, surface: str = "RETURN") -> None:
        out.append(Check(start, end, oracle, surface, re.sub(r"\s+", " ", source.raw[start:end]).strip(), smell))

    for match in _LIB.finditer(source.code):
        end = source.end(match.end())
        if end is None or match["name"].lower() in _GROUP:
            continue
        args = source.split(match.end() + 1, end - 1)
        oracle, smell = _strength(source, match["name"], match["types"] or "", args, "")
        texts = [re.sub(r"\s+", "", source.raw[slice(*a)]) for a in args[:2]]
        if oracle == "VALUE" and len(texts) == 2 and texts[0] == texts[1] and match["name"] != "That":
            oracle, smell = ("DETERMINISM", None) if "(" in texts[0] else ("VALUE", "TAUTOLOGY")
        shown = source.code[match.end():end]
        surface = "EXCEPTION" if oracle.endswith("ERROR") else "RESPONSE_STATUS" if _STATUS.search(shown) else "RETURN"
        if surface == "RESPONSE_STATUS" and oracle == "VALUE" and any(re.search(r"\bStatusCode\s*\Z", source.code[slice(*a)]) for a in args):
            oracle = "STATUS_ONLY"
        add(match.start(), end, oracle, smell, surface)
        if asynchronous and match["name"].endswith("Async") and not _AWAITED.search(source.code[max(0, match.start() - 200):match.start()]):
            lost.append((match.start(), end))
    for match in _SHOULD.finditer(source.code):
        end, start = source.end(match.end()), _receiver(source, match.start())
        if end is None:
            continue
        subject = source.code[start:match.start()]
        oracle, smell = _strength(source, match["name"], match["types"] or "", source.split(match.end() + 1, end - 1), subject)
        if oracle == "VALUE" and re.search(r"\bStatusCode\s*\Z", subject):
            oracle = "STATUS_ONLY"
        add(start, end, oracle, smell, "EXCEPTION" if oracle.endswith("ERROR") else "RESPONSE_STATUS" if _STATUS.search(subject) else "RETURN")
        if match["name"].endswith("Async") and not _AWAITED.search(source.code[max(0, start - 200):start]):
            lost.append((start, end))
    for match in _SHOULDLY.finditer(source.code):
        end = source.end(match.end())
        if end is None:
            continue
        name, types = match["name"] or match["static"], match["types"] or match["of"] or ""
        start = match.start() if match["static"] else _receiver(source, match.start())
        subject = "" if match["static"] else source.code[start:match.start()]
        oracle, smell = _strength(source, name, types, source.split(match.end() + 1, end - 1), subject)
        add(start, end, oracle, smell, "EXCEPTION" if oracle.endswith("ERROR") else "RETURN")
    for match in _OTHER.finditer(source.code):
        if end := source.end(match.end()):
            add(match.start(), end, "HELPER")
    for pattern, oracle, surface in ((_INTERACTION, "INTERACTION", "INTERACTION"), (_SNAPSHOT, "SNAPSHOT", "RETURN"), (_STATUS_OK, "STATUS_ONLY", "RESPONSE_STATUS")):
        for match in pattern.finditer(source.code):
            if end := source.end(match.end()):
                add(match.start(), end, oracle, None, surface)
    for match in _THROW.finditer(source.code):
        add(match.start(), match.end(), "GUARD")
    return outermost(out), lost


class Project:
    """The C# files of one test project, read once."""

    def __init__(self, root: Path, folder: str):
        self.files: list[File] = []
        self.checks: dict[str, list[Check]] = {}
        self.lost: dict[str, list[tuple[int, int]]] = {}
        for path in _sources(Path(root) / folder):
            rel = path.relative_to(root).as_posix()
            file = parse(path.read_text(encoding="utf-8-sig", errors="replace"), rel)
            self.files.append(file)
            self.checks[rel], self.lost[rel] = _checks(file.source, not re.search(r"\busing\s+(?:static\s+)?NUnit\b", file.source.code))
        self.helpers = self._helpers()

    def _helpers(self) -> set[str]:
        return checking([(m.name, any(m.body[0] <= c.start < m.body[1] and c.oracle != "GUARD" for c in self.checks[f.rel]), f.source.code[slice(*m.body)])
                         for f in self.files for m in f.methods], _CALLED)


def _sources(folder: Path) -> list[Path]:
    out, pending = [], [folder]
    while pending:
        for entry in pending.pop().iterdir():
            if entry.is_dir() and not entry.is_symlink():
                if entry.name.lower() not in IGNORED and not entry.name.startswith(".") and not any(entry.glob("*.csproj")):
                    pending.append(entry)
            elif entry.suffix == ".cs" and not entry.name.endswith((".g.cs", ".Designer.cs")):
                out.append(entry)
    return sorted(out)


def _called(source: Source, body: tuple[int, int], names: set[str]) -> list[tuple[int, int]]:
    """Calls to the project's own helpers: `Check(…)`, `this.Check(…)`, `Expect.Order(…)`."""
    if not names:
        return []
    call = re.compile(rf"(?<!\bnew\s)(?<!\w)(?P<name>{'|'.join(sorted(map(re.escape, names)))})\s*(?:<[^()]*?>)?\s*(?=\()")
    return [(m.start(), end) for m in call.finditer(source.code, *body) if (end := source.end(m.end()))]


def _tries(source: Source, body: tuple[int, int]):
    """(block, caught type, handler block) of each `try` with a handler."""
    for match in re.finditer(r"\btry\s*(?=\{)", source.code[slice(*body)]):
        opened = body[0] + match.end()
        end = source.end(opened)
        handler = re.compile(r"\s*catch\s*(?:\(\s*(?P<type>[\w.]+)[^)]*\))?\s*(?P<when>when\s*\([^{]*\)\s*)?(?=\{)").match(source.code, end or body[1])
        if end and handler and source.end(handler.end()):
            yield (opened, end), "when" if handler["when"] else (handler["type"] or "").rpartition(".")[2], (handler.end(), source.end(handler.end()))


def _expected(source: Source, body: tuple[int, int], checks: list[Check]) -> str | None:
    """`try { act(); throw …; } catch (Expected) { }`: the older way to expect an error."""
    if checks:
        return None
    for block, caught, _ in _tries(source, body):
        last = source.code[slice(*block)].rstrip(" \n\r\t}").rpartition(";")[0].rpartition(";")[2]
        if caught and caught not in _BROAD and re.search(r"\bthrow\b|\bAssert\s*\.\s*Fail\b", last):
            return "SPECIFIC_ERROR"
    return None


def _ignored(source: Source, body: tuple[int, int], checks: list[Check]) -> bool:
    """An error that is caught and dropped: with every check inside it when it catches anything, or with no check at all."""
    for block, caught, handler in _tries(source, body):
        if source.code[handler[0] + 1:handler[1] - 1].strip():
            continue
        if not checks or ((not caught or caught in _BROAD) and all(inside(c.start, [block]) for c in checks)):
            return True
    return False


def _may_not_run(source: Source, test: Method, checks: list[Check]) -> bool:
    """Every check sits in an `if` without a checked `else`. A check that fails inside its own condition (`if (x) Fail()`)
    always runs, and a condition on the row of a theory chooses the case."""
    parameters = set(re.findall(r"\w+(?=\s*(?:,|=|\Z))", source.code[test.signature[0] + 1:test.signature[1] - 1]))
    spans = []
    for match in re.finditer(r"\bif\s*(?=\()", source.code[slice(*test.body)]):
        condition = test.body[0] + match.end()
        block = re.compile(r"\s*(?=\{)").match(source.code, source.end(condition) or test.body[1])
        end = source.end(block.end()) if block else None
        if not end or parameters & set(re.findall(r"\w+", source.code[condition:source.end(condition)])):
            continue
        other = re.compile(r"\s*else\b").match(source.code, end)
        if not other or not any(c.start > other.end() for c in checks):
            spans.append((block.end(), end))
    return all(c.oracle != "GUARD" and inside(c.start, spans) for c in checks)


def _fact(file: File, project: Project, test: Method) -> TestFacts:
    from .test_facts import _basis_signals, _determinism_oracles, _level, _norm, _rungs, _time_is_subject

    source, (start, end) = file.source, test.body
    code, raw = source.code[start:end], source.raw[start:end]
    own = [c for c in project.checks[file.rel] if start <= c.start < end]
    calls = [Check(a, b, "HELPER", "RETURN", _norm(source.raw[a:b])) for a, b in _called(source, test.body, project.helpers)
             if not any(c.start <= a < c.end for c in own)]
    checks = outermost([*own, *calls])
    header = " ".join(source.raw[a:b] for _, a, b in test.attributes)
    if expected := re.search(r"\bExpectedException\s*\(\s*typeof\s*\(\s*([\w.]+)", header):
        checks.append(Check(start, start, _error(expected[1]), "EXCEPTION", _norm(expected.group())))
    oracles, smells = _determinism_oracles([c.oracle for c in checks], [c.smell for c in checks if c.smell], len(checks))
    lost = [span for span in project.lost[file.rel] if start <= span[0] < end]
    # `async` is needed to await: a body that is a single expression returns the task it makes
    if lost and not (code.strip() and source.code[start - 2:start] == "=>" and "async" not in source.code[max(0, test.signature[0] - 120):test.signature[0]]):
        smells.append("UNAWAITED_ASYNC")
    if thrown := _expected(source, test.body, [c for c in checks if c.oracle != "GUARD"]):
        oracles = [o for o in oracles if o != "GUARD"] + [thrown]
    elif _ignored(source, test.body, checks):
        smells.append("SWALLOWED_EXCEPTION")
    if checks and _may_not_run(source, test, checks):
        smells.append("CONDITIONAL_ASSERTION")
    if _SLEEP.search(code) and not _time_is_subject(test.name, raw):
        smells.append("SLEEP")
    doubles = list(dict.fromkeys(next(filter(None, m.groups())).rpartition(".")[2] for m in _DOUBLE.finditer(code)))
    if len(doubles) >= 4:
        smells.append("EXCESSIVE_MOCKING")
    if checks and {c.oracle for c in checks} == {"SNAPSHOT"}:
        smells.append("SNAPSHOT_ONLY")
    simulated = {n for n, p in _SIMULATED if p.search(code)} | {n for n, p in (("HTTP", _REMOTE), ("DATABASE", _STORE)) if any(p.search(d) for d in doubles)}
    boundaries = {n for n, p in _BOUNDARIES if p.search(code)} | simulated
    rows = tuple(_norm(source.raw[a:b].partition("(")[2].rpartition(")")[0]) for n, a, b in test.attributes if _ROWS.search(n) and "(" in source.raw[a:b])
    traits = " ".join(re.findall(r"\"([^\"]*)\"", " ".join(source.raw[a:b] for n, a, b in test.attributes if re.search(r"Trait|Category", n))))
    return TestFacts(test_id=f"{file.rel}::{short(test)}", path=file.rel, language="csharp", oracles=tuple(dict.fromkeys(oracles)), assertions=len(checks),
                     doubles=tuple(doubles), boundaries=tuple(sorted(boundaries)), simulated=tuple(sorted(simulated)),
                     surfaces=tuple(sorted({c.surface for c in checks})), smells=tuple(dict.fromkeys(smells)),
                     declared_level=_level(re.sub(r"(?<=[a-z])(?=[A-Z])", "-", file.rel), traits), oracle_signature=" ; ".join(sorted(c.text for c in checks)),
                     body_signature=_norm(raw), parameters=rows, basis_signals=_basis_signals(raw), rungs=_rungs(raw, boundaries, simulated))


def short(test: Method) -> str:
    """`ShippingTests.FeeByTotal`: the class without its namespace."""
    return f"{test.owner.rpartition('.')[2]}.{test.name}"


def projects(root: Path) -> dict[str, list[str]]:
    """Folder of each C# project (the folder of its `.csproj`), with the project files in it."""
    from .native_run import folders_with

    return {f: sorted(p.name for p in (Path(root) / f).glob("*.csproj")) for f in folders_with(Path(root), lambda n: n.endswith(".csproj"))}


def declared(root: Path, folder: str) -> dict[str, str]:
    """`Namespace.Class.Method` of each test of a project: its file and short name."""
    out = {}
    for path in _sources(Path(root) / folder):
        rel = path.relative_to(root).as_posix()
        for test in parse(path.read_text(encoding="utf-8-sig", errors="replace"), rel).tests:
            out[f"{test.owner}.{test.name}"] = f"{rel}::{short(test)}"
    return out


def csharp_facts(root: str | Path) -> list[TestFacts]:
    root, out = Path(root), []
    for folder in projects(root):
        if not any(re.search(r"\[\s*(?:\w+\.)*(?:\w*Fact|\w*Theory|Test\w*|DataTestMethod)\b", p.read_text(encoding="utf-8-sig", errors="replace")) for p in _sources(root / folder)):
            continue
        project = Project(root, folder)
        out += [_fact(file, project, test) for file in project.files for test in file.tests]
    return sorted(out, key=lambda f: PurePosixPath(f.path))
