"""Go tests as test facts: `testing` (tests, examples, fuzz targets), testify and its suites, gomega, Ginkgo and others.

Read from the files, without Go: comments and strings are blanked, brackets are paired, and each `if`, `for`, `switch` and
`select` is read with its header. In Go the condition before `t.Error` or `t.Fatal` is the check, so that condition says
what is compared; a guard that only asks whether an error came back is a check only when the test has no other. Helpers
are followed in the package and in the project's own packages. Nothing runs here.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from assertiva.effectiveness import TestFacts

from .go_project import folder_of, ignored, is_test_name, modules
from .lexical import BRACKETS, Check, Source, between, blank, inside, outermost, pair

LIMITS = [
    "Go tests are read lexically: helper functions are followed in the same package and in the project's own packages; "
    "modules outside the project, generated code that is not in the repository and checks built when the test runs are not",
]

_HIDE = re.compile(r"//[^\n]*|/\*.*?(?:\*/|\Z)|\"(?:\\.|[^\"\\\n])*\"?|`[^`]*`?|'(?:\\.|[^'\\\n])*'?", re.S)
_DECLARED = re.compile(r"^func[ \t]+(?:\((?P<recv>[^)\n]*)\)[ \t]*)?(?P<name>\w+)[ \t]*(?:\[[^\n]*?\][ \t]*)?(?=\()", re.M)
_CONTROL = re.compile(r"\b(?:if|for|switch|select)\b")
_ELSE = re.compile(r"\s*else\b\s*")
_IMPORT_BLOCK = re.compile(r"^import\s*\(([^)]*)\)|^import\s+([^\n(]+)", re.M)
_IMPORT = re.compile(r"(?:(?P<name>[\w.]+)\s+)?[\"`](?P<path>[^\"`]+)[\"`]")
_TESTER = r"\*?\s*(?:testing\.(?:T|B|F|TB)\b|\w+\.TestingT\b|TestingT\b)"
_TAKES_T = re.compile(rf"\b(?P<names>\w+(?:\s*,\s*\w+)*)\s+{_TESTER}")
_FAIL = "Error|Errorf|Fatal|Fatalf|Fail|FailNow"
_COMPARES = re.compile(r"==|!=|<=|>=|<(?![-<])|(?<![->])>(?!>)")
_JOINS = re.compile(r"\|\||&&")
_SEMICOLON = re.compile(";")
_CASE = re.compile(r"\b(?:case\b(?P<label>[^\n]*?):|default\s*:)(?=\s|$)", re.M)
_ERROR_NAME = re.compile(r"^(?:[\w.]+\.)?(?:e|er|[eE]rr(?:or)?\w*|\w*(?:Err|Error))(?:\(\))?$")
_STATUS = re.compile(r"(?:^|\.)(?:StatusCode(?:\(\))?|Code|[sS]tatus|statusCode)$")
_STATUS_VALUE = re.compile(r"^(?:[1-5]\d\d|(?:\w+\.)?Status\w+|[\w.]*(?:[sS]tatus|[cC]ode)\w*)$")
_COMPARING = re.compile(r"(?:Equal|Contains|HasPrefix|HasSuffix|Match|Diff|Compare|Before|After|Subset|Same|EqualFold)\w*$")
_COUNTED = re.compile(r"(?i)call|invo|times|count|fired|notified|recorded$")
_NAMED_CHECK = re.compile(r"(?i)check|assert|expect|verif|should|must|ensure|require|compare|match")
_STANDS_IN = re.compile(r"(?:^|_|(?<=[a-z0-9]))(?:Fake|Stub|Mock|Dummy|Spy|InMemory)(?![a-z])|^(?:fake|stub|mock|dummy|spy)(?![a-z])")
_MAY_STAND_IN = re.compile(r"(?i)fake|stub|mock|dummy|spy|inmemory")
_MADE = re.compile(r"(?:&|\bnew\(\s*|(?<![\w.]))(?P<type>(?:\w+\.)?\w+)\s*(?=[{)])")
_MOCK_CONSTRUCTOR = re.compile(r"(?<!\w)New(?P<type>(?:Mock|Fake|Stub)\w+)\s*\(")
_CALL = re.compile(r"(?<![\w.])(?:(?P<owner>\w+)\s*\.\s*)?(?P<name>\w+)\s*(?:\[[\w., *\[\]]*\]\s*)?\(")
_CHAINED_CALL = re.compile(r"\.\s*(?P<name>\w+)\s*\(")
_SLEEP = re.compile(r"\btime\.Sleep\s*\(")
_INTERACTION = re.compile(r"\.\s*Assert(?:Expectations(?:ForObjects)?|Called|NotCalled|NumberOfCalls)\s*(?=\()")
_EXPECT = re.compile(r"\.\s*EXPECT\s*\(\s*\)")
_GOMEGA = re.compile(r"(?<![\w.])(?:\w+\.)?(?:Expect(?:WithOffset)?|Ω|Eventually(?:WithOffset)?|Consistently(?:WithOffset)?)\s*(?=\()")
_GOMEGA_VERB = re.compile(r"\s*\.\s*(?P<verb>\w+)\s*(?=\()")
_CHECKER = re.compile(r"(?<![\w.])(?P<owner>\w+)\s*\.\s*(?:Assert|Check)\s*(?=\()")
_SO = re.compile(r"(?<![\w.])(?:convey\.)?So\s*(?=\()")
_OUTPUT = re.compile(r"^[ \t]*//[ \t]*(?:unordered )?output:", re.M | re.I)
_TAG = re.compile(r"^//go:build\s+(?P<tags>[^\n]+)", re.M)
_SPEC = re.compile(r"(?<![\w.])(?:ginkgo\.)?[FP]?(?P<kind>Describe|Context|When|It|Specify|DescribeTable|DescribeTableSubtree)\s*(?=\()")
_SPECS = ("It", "Specify", "DescribeTable")
_RETURN = re.compile(r"\breturn\b")
_BOUNDARIES = (
    ("HTTP", re.compile(r"\bhttptest\.New(?:Server|TLSServer|UnstartedServer|Recorder)\b|\.ServeHTTP\s*\(|\bhttp\.(?:Get|Post|PostForm|Head|DefaultClient)\b|\bresty\.New\b|\.(?:Client|client)\(?\)?\.(?:Do|Get|Post)\s*\(")),
    ("DATABASE", re.compile(r"\bsql\.Open\s*\(|\bpgx(?:pool)?\.(?:Connect|New)\w*\s*\(|\bgorm\.Open\s*\(|\bsqlx\.(?:Open|Connect)\s*\(|\bmongo\.Connect\s*\(|"
                            r"\bredis\.NewClient\s*\(|\bsqlmock\.New|\b(?:db|DB|tx|conn|pool)\.(?:Exec|Query|QueryRow|Begin|Create|Find|First)\w*\s*\(")),
    ("FILESYSTEM", re.compile(r"\bos\.(?:WriteFile|ReadFile|Create|Open|OpenFile|MkdirTemp|Mkdir|MkdirAll|Remove|RemoveAll|Rename|Stat)\s*\(|\bioutil\.\w+\s*\(|\.TempDir\s*\(")),
    ("PROCESS", re.compile(r"\bexec\.Command(?:Context)?\s*\(")),
    ("NETWORK", re.compile(r"\bnet\.(?:Listen|Dial)\w*\s*\(|\bgrpc\.(?:Dial|NewClient)\w*\s*\(")))
_SIMULATED = (("DATABASE", re.compile(r"\bsqlmock\.New|\bminiredis\.\w+\(|\bmtest\.New")),
              ("HTTP", re.compile(r"\bhttpmock\.Activate|\bgock\.New\(")),
              ("NETWORK", re.compile(r"\bbufconn\.Listen\(")))
_REMOTE = re.compile(r"api|http|client|transport|roundtrip", re.I)

# what each assertion of testify, gotest.tools, is and similar checks, by its name without the `f` of the formatted form
_NAMES = {
    **dict.fromkeys(("noerror", "noerr", "nilerror", "notpanics"), "NO_ERROR"),
    **dict.fromkeys(("error", "panics"), "BROAD_ERROR"),
    **dict.fromkeys(("erroris", "noterroris", "erroras", "errorcontains", "equalerror", "errortype", "panicswithvalue", "panicswitherror",
                     "panicmatches"), "SPECIFIC_ERROR"),
    **dict.fromkeys(("notnil", "notempty", "notzero", "fileexists", "direxists", "istype", "implements"), "EXISTENCE"),
    **dict.fromkeys(("httpsuccess", "httperror", "httpredirect", "httpstatuscode"), "STATUS_ONLY"),
    **dict.fromkeys(("true", "false", "assert", "check", "condition", "that"), "CONDITION"),
    **dict.fromkeys(("eventually", "never", "eventuallywitht"), "WAIT"),
    **dict.fromkeys("equal equalvalues equalexportedvalues exactly same notsame notequal notequalvalues len contains notcontains subset "
                    "notsubset elementsmatch notelementsmatch jsoneq yamleq greater greaterorequal less lessorequal positive negative "
                    "indelta indeltaslice indeltamapvalues inepsilon inepsilonslice withinduration withinrange regexp notregexp empty "
                    "zero increasing nonincreasing decreasing nondecreasing deepequal httpbodycontains httpbodynotcontains nofileexists "
                    "nodirexists isincreasing isdecreasing golden".split(), "VALUE"),
    "nil": "NIL",
}
_LIBRARIES = (("testify/assert", "testify"), ("testify/require", "testify"), ("matryer/is", "is"), ("quicktest", "qt"), ("go-quicktest/qt", "qt"),
              ("alecthomas/assert", "testify"), ("go-playground/assert", "testify"), ("shoenig/test", "testify"), ("gopkg.in/check", "check"), ("go-check/check", "check"))
_STRENGTH = {name: rank for rank, name in enumerate(("NO_ERROR", "TRUTHY", "EXISTENCE", "BROAD_ERROR", "STATUS_ONLY", "INTERACTION", "VALUE",
                                                     "SPECIFIC_ERROR"))}
# A condition is a `bool`, so checking one compares with an exact value. Two kinds of name are not that check: the second
# result that only says whether the first is there, and the flag of a table that says whether an error is due.
_PRESENT = re.compile(r"(?i)(?:is|was)?(?:ok|okay|found|exists?|existed|present|loaded)\d*")
_LOOKED_UP = re.compile(r"[\w.\[\]\"]+(?:\([^\n]*\))?(?:\[[^\n]*\]|\.\([^\n()]*\))\s*(?:$|[;{])|<-")
_IN_A_MAP = re.compile(r"(?P<map>[\w.]+)(?P<keys>(?:\[(?:[^\[\]\n]|\[[^\[\]\n]*\])*\])+)\s*(?:$|[;{])")
_SET = r"map\[(?:[^\[\]\n]|\[\w*\])+\]\s*struct\s*\{\s*\}"
_SET_TYPE = re.compile(rf"\btype\s+(\w+)\s*=?\s*{_SET}")
_EXPECTED = re.compile(r"(?i)(?:want|expect|allowed)\w*")
_ERROR_DUE = re.compile(r"(?i)(?:[\w.\[\]]+\.)?(?:should|want|expect|must|exp)\w*(?:err|fail|panic)\w*")
_MATCHERS = (("NO_ERROR", re.compile(r"^(?:gomega\.)?(?:Succeed)\b")), ("ERROR", re.compile(r"^(?:gomega\.)?HaveOccurred\b")),
             ("SPECIFIC_ERROR", re.compile(r"^(?:gomega\.)?(?:MatchError|PanicWith)\b")), ("BROAD_ERROR", re.compile(r"^(?:gomega\.)?Panic\b")),
             ("NIL", re.compile(r"^(?:gomega\.)?BeNil\b")), ("STATUS_ONLY", re.compile(r"^(?:gomega\.)?HaveHTTPStatus\b")),
             ("EXISTENCE", re.compile(r"^(?:gomega\.)?(?:BeAnExistingFile|BeARegularFile|BeADirectory|BeAssignableToTypeOf|Receive\(\s*\))")),
             ("TRUTHY", re.compile(r"^(?:gomega\.)?(?:BeTrue|BeFalse|BeClosed)\b")))


@dataclass(frozen=True)
class _Block:
    kind: str
    start: int
    header: tuple[int, int]
    body: tuple[int, int]
    otherwise: tuple[int, int] | None = None  # the `else { … }` of an `if`


@dataclass(frozen=True)
class _Function:
    name: str
    start: int
    signature: tuple[int, int]
    body: tuple[int, int]
    receiver: str = ""  # the receiver's type
    self: str = ""  # its name


@dataclass
class _File:
    rel: str
    source: Source
    imports: dict[str, str]
    functions: list[_Function]
    blocks: list[_Block]
    checks: list[Check] = field(default_factory=list)


@dataclass
class _Package:
    files: list[_File]
    suites: set[str] = field(default_factory=set)
    runs: dict[str, str] = field(default_factory=dict)  # suite -> the test that runs it
    checking: set[str] = field(default_factory=set)  # functions that verify something


def _read(raw: str) -> Source:
    def hide(match: re.Match) -> str:
        text = match.group()
        return blank(text) if text.startswith("/") else text[0] + blank(text[1:-1]) + text[-1] if len(text) > 1 else text

    return pair(raw, _HIDE.sub(hide, raw))


def _body(source: Source, at: int, declaration: bool = False) -> tuple[int, int] | None:
    """The block that follows a header starting at ``at``: the first `{` that does not open a value or a type. gofmt puts
    a space before a block and none before the braces of a value."""
    code, resume = source.code, at
    while found := BRACKETS.search(code, resume):
        end = source.end(found.start())
        if end is None:
            return None
        if found.group() == "{":
            before = code[resume:found.start()]
            typed = re.search(r"\b(?:struct|interface)\s*$", before) or not declaration and re.search(r"\bfunc\b[^{]*$", code[max(at, code.rfind("func", at, found.start())):found.start()])
            if before[-1:].isspace() and not typed or found.start() == resume == at:
                return found.start(), end
        resume = end
    return None


def _blocks(source: Source) -> list[_Block]:
    out = []
    for match in _CONTROL.finditer(source.code):
        body = _body(source, match.end())
        if body is None:
            continue
        otherwise = None
        if match.group() == "if" and (following := _ELSE.match(source.code, body[1])) and source.code[following.end():following.end() + 1] == "{":
            otherwise = (following.end(), source.end(following.end()) or following.end())
        out.append(_Block(match.group(), match.start(), (match.end(), body[0]), body, otherwise))
    return out


def _imports(raw: str) -> dict[str, str]:
    """local name -> import path; a dot import is kept under its path."""
    out = {}
    for block in _IMPORT_BLOCK.finditer(raw):
        for line in _IMPORT.finditer(block[1] or block[2] or ""):
            parts = line["path"].split("/")
            last = parts[-2] if len(parts) > 1 and re.fullmatch(r"v\d+", parts[-1]) else parts[-1]
            out[line["path"] if line["name"] in (".", "_") else line["name"] or re.sub(r"\.v\d+$", "", last)] = line["path"]
    return out


def _file(rel: str, raw: str) -> _File:
    source = _read(raw)
    functions = []
    for match in _DECLARED.finditer(source.code):
        opens = match.end()
        closes = source.end(opens)
        body = _body(source, closes, declaration=True) if closes else None
        if body:
            receiver = (match["recv"] or "").split()
            kind = re.sub(r"\[.*", "", receiver[-1].lstrip("*")) if receiver else ""
            functions.append(_Function(match["name"], match.start(), (opens, closes), body, kind, receiver[0] if len(receiver) > 1 else ""))
    return _File(rel, source, _imports(raw), functions, _blocks(source))


def _text(source: Source, start: int, end: int) -> str:
    return re.sub(r"\s+", " ", source.raw[start:end]).strip()


class _Reader:
    """The checks of one file, read once."""

    def __init__(self, file: _File, suites: set[str]):
        self.file, self.source, self.suites = file, file.source, suites
        self.assertions: dict[str, tuple[str, bool]] = {}  # name -> (library, whether the first argument is t)
        for name, path in file.imports.items():
            kind = next((k for part, k in _LIBRARIES if part in path), "gotest" if re.search(r"gotest\.tools/(?:v\d+/)?assert$", path) else None)
            if kind:
                self.assertions[name] = (kind, True)
        self.dotted = next((self.assertions.pop(name)[0] for name in [*self.assertions] if "/" in name), None)  # `. "…/assert"`
        self.gomega = any("onsi/gomega" in path for path in file.imports.values())
        self.convey = any("smartystreets/goconvey" in path for path in file.imports.values())
        self.testers = {n.strip() for m in _TAKES_T.finditer(self.source.code) for n in m["names"].split(",")}

    def read(self) -> list[Check]:
        found = [*self._failures(), *self._library(), *self._interactions()]
        if self.gomega:
            found += self._gomega()
        if self.convey:
            found += [self._compared(m, self.source.split(m.end() + 1, self.source.end(m.end()) - 1)) for m in _SO.finditer(self.source.code) if self.source.end(m.end())]
        return outermost([c for c in found if c])

    # --- `if …{ t.Fatal() }` ---

    def _failing(self) -> list[int]:
        code = self.source.code
        owners = [rf"(?<!\w){re.escape(n)}" for n in self.testers] + [r"(?<![\w.])\w+\.T\(\)"]
        calls = [m.start() for m in re.finditer(rf"(?:{'|'.join(owners)})\s*\.\s*(?:{_FAIL})\s*(?=\()", code)]
        libraries = [re.escape(n) for n in self.assertions]
        if libraries:
            calls += [m.start() for m in re.finditer(rf"(?<![\w.])(?:{'|'.join(libraries)})\s*\.\s*Fail(?:f|Now|Nowf)?\s*(?=\()", code)]
        return sorted(calls)

    def _failures(self) -> list[Check]:
        out: dict[int, Check] = {}
        failing = self._failing()
        for at in failing:
            around = sorted((b for b in self.file.blocks if b.body[0] < at < b.body[1] or b.otherwise and b.otherwise[0] < at < b.otherwise[1]), key=lambda b: b.start)
            while len(around) > 1 and around[-1].otherwise and all(any(a < f < b for f in failing) for a, b in (around[-1].body, around[-1].otherwise)):
                around.pop()  # it only chooses the message
            block = around[-1] if around else None
            if block is None:
                block = self._decided_before(at)
                if block is None:
                    if must_panic := self._must_panic(at):
                        out.setdefault(must_panic, Check(must_panic, at, "BROAD_ERROR", "EXCEPTION", "recover()"))
                    continue  # nothing decides it: a branch that must not be reached
                check = self._condition(block, holds=True)
            elif block.kind == "if":
                check = self._condition(block, holds=not block.body[0] < at < block.body[1])
            elif block.kind == "select":
                check = self._check(block, "EXISTENCE", "STATE")
            elif block.kind == "switch":
                check = self._switch(block, at)
            else:
                check = self._condition(before, holds=True) if (before := self._decided_before(at, block)) else self._check(block, "NO_ERROR", "RETURN", setup=True)
            out.setdefault(block.start, check)
        return list(out.values())

    def _must_panic(self, at: int) -> int | None:
        """`defer func() { recover() }()` and a failure after the call: the call must panic."""
        function = next((f for f in self.file.functions if f.body[0] < at < f.body[1]), None)
        found = re.search(r"\bdefer\s+func\(\)\s*\{[^\n]*\brecover\(\)", self.source.code[function.body[0]:at]) if function else None
        return function.body[0] + found.start() if found else None

    def _decided_before(self, at: int, around: _Block | None = None) -> _Block | None:
        """`if got == want { return }` followed by a failure: the condition is before it, in the same block."""
        for block in sorted((b for b in self.file.blocks if b.body[1] <= at), key=lambda b: -b.start):
            between_them = self.source.code[block.body[1]:at]
            if BRACKETS.search(between_them.replace("(", "").replace(")", "")):
                return None
            if block.kind == "if" and re.search(r"\b(?:return|continue|break)\b", self.source.code[slice(*block.body)]) \
                    and (around is None or block.start > around.start):
                return block
        return None

    def _check(self, block: _Block, oracle: str, surface: str, smell: str | None = None, setup: bool = False) -> Check:
        return Check(block.start, block.body[1], oracle, surface, _text(self.source, block.start, block.header[1]), smell, setup)

    def _condition(self, block: _Block, holds: bool) -> Check:
        """What an `if` checks. ``holds``: the test fails when the condition is false."""
        start, end = block.header
        for cut in self.source.outside(_SEMICOLON, start, end):
            start = cut.end()
        header = self.source.code[slice(*block.header)]
        if "ExpectationsWereMet" in header:
            return self._check(block, "INTERACTION", "INTERACTION")
        oracle, surface, smell = self.judge(start, end, holds, header, block.start)
        return self._check(block, oracle, surface, smell, setup=oracle == "NO_ERROR")

    def _switch(self, block: _Block, at: int) -> Check:
        labels = [m for m in self.source.outside(_CASE, block.body[0] + 1, at)]
        tag = self.source.code[slice(*block.header)].strip()
        if not tag and labels and labels[-1]["label"]:
            oracle, surface, smell = self.judge(*labels[-1].span("label"), False, "", block.start)
            return self._check(block, oracle, surface, smell, setup=oracle == "NO_ERROR")
        return self._check(block, "STATUS_ONLY" if _STATUS.search(tag) else "VALUE", "RETURN")

    # --- conditions ---

    def judge(self, start: int, end: int, holds: bool, header: str = "", before: int = 0) -> tuple[str, str, str | None]:
        """(oracle, surface, smell) of a condition: the strongest of what it joins."""
        source = self.source
        while True:
            text = source.code[start:end]
            start, end = start + len(text) - len(text.lstrip()), end - len(text) + len(text.rstrip())
            negated = source.code[start:start + 1] == "!" and source.code[start + 1:start + 2] != "="
            opened = start + negated
            if source.code[opened:opened + 1] == "(" and source.end(opened) == end:
                start, end, holds = opened + 1, end - 1, holds != negated
            else:
                break
        cuts = [start, *(p for m in source.outside(_JOINS, start, end) for p in m.span()), end]
        judged = [self._part(a, b, holds, header, before) for a, b in zip(cuts[::2], cuts[1::2])]
        if not holds and len(judged) > 1 and not any(m.group() == "||" for m in source.outside(_JOINS, start, end)):
            # `if tt.strict && got == nil { t.Fatal() }`: the flag says when the check applies
            judged = [j for j in judged if j[0] != "TRUTHY"] or judged
        judged = [("VALUE", *j[1:]) if j[0] == "TRUTHY" and not j[2] else j for j in judged]
        oracle, surface, smell = max(judged, key=lambda j: _STRENGTH.get(j[0], 0))
        return oracle, surface, smell if len(judged) == 1 else None

    def _part(self, start: int, end: int, holds: bool, header: str, before: int) -> tuple[str, str, str | None]:
        from .test_facts import DETERMINISM_CHECK

        source = self.source
        text = source.raw[start:end].strip()
        surface = "RESPONSE_BODY" if re.search(r"\b[bB]ody\b", source.code[start:end]) else "RETURN"
        compared = next(source.outside(_COMPARES, start, end), None)
        if compared is None:
            name = text.lstrip("!( ")
            called = re.match(r"[\w.\[\]]+(?=\s*\()", name)
            if re.match(r"errors\.(?:Is|As)|os\.Is\w+|\w*\.?Is\w*Err", name):
                return "SPECIFIC_ERROR", "EXCEPTION", None
            if called and _COMPARING.search(called.group()):
                return ("SPECIFIC_ERROR", "EXCEPTION", None) if ".Error()" in name else ("VALUE", surface, None)
            if not called and self._counts(name, before):
                return "INTERACTION", "INTERACTION", None
            if re.fullmatch(r"true|false", name):
                return "TRUTHY", surface, "TAUTOLOGY"
            must_be_true = holds != (text[:len(text) - len(name)].count("!") % 2 == 1)
            if not called and _ERROR_DUE.fullmatch(name):
                return ("NO_ERROR" if must_be_true else "BROAD_ERROR"), "EXCEPTION", None
            if not called and (assigned := self._assigned(name, start, must_be_true)):
                return assigned
            return "TRUTHY", surface, None
        left, right = (_text(source, *span) for span in ((start, compared.start()), (compared.end(), end)))
        operator = compared.group()
        if "nil" in (left, right):
            other = right if left == "nil" else left
            fails_when_nil = (operator == "==") != holds
            if _ERROR_NAME.match(other) or "recover()" in other or "recover()" in header and re.search(rf"\b{re.escape(other)}\b", header):
                return ("BROAD_ERROR" if fails_when_nil else "NO_ERROR"), "EXCEPTION", None
            return ("EXISTENCE" if fails_when_nil else "VALUE"), surface, None
        if re.search(r"\b\w*[eE]rr\w*\s*[!=]=\s*nil", left + " " + right):
            return "BROAD_ERROR", "EXCEPTION", None  # `(err != nil) != tt.wantErr`: whether there was an error, not which
        if any(".Error()" in side for side in (left, right)) or operator in ("==", "!=") and any(map(_ERROR_NAME.match, (left, right))) \
                and all(re.fullmatch(r"[\w.]+", side) for side in (left, right)):
            return "SPECIFIC_ERROR", "EXCEPTION", None
        if any(_STATUS.search(a) and _STATUS_VALUE.match(b) for a, b in ((left, right), (right, left))):
            return "STATUS_ONLY", "RESPONSE_STATUS", None
        if left == right:
            return "VALUE", surface, DETERMINISM_CHECK if "(" in left else "TAUTOLOGY"
        if any(self._counts(side, before) for side in (left, right)):
            return "INTERACTION", "INTERACTION", None
        return "VALUE", surface, None

    def _counts(self, name: str, before: int) -> bool:
        """`mock.called`, `spy.calls`: what a stand-in remembers about being called."""
        owner, dot, member = name.partition(".")
        if not dot or not _COUNTED.search(member.split("(")[0]) or "[" in member:
            return False
        made = [m for m in re.finditer(rf"\b{re.escape(owner)}\s*(?:,\s*\w+\s*)?:?=\s*(?:&|new\(\s*)?(?P<type>[\w.]+)", self.source.code[:before])]
        return bool(_STANDS_IN.search(owner) or made and _STANDS_IN.search(made[-1]["type"].rpartition(".")[2]))

    def _assigned(self, name: str, before: int, must_be_true: bool) -> tuple[str, str, str | None] | None:
        """`same := got == want` before `if !same`; `item, ok := items[k]` before `if !ok`, which only says it is there."""
        if not re.fullmatch(r"\w+", name):
            return None
        found = None
        since = max((f.body[0] for f in self.file.functions if f.body[0] < before < f.body[1]), default=0)
        for found in re.finditer(rf"\b{name}(?P<more>(?:\s*,\s*[\w.]+)*)\s*:?=(?!=)\s*(?P<value>[^\n]+)", self.source.code[since:before]):
            pass
        if not found or found["more"] or before - since - found.start() > 4000:
            return None
        value = found["value"]
        if must_be_true and re.search(r"[\w.\])][ \t]*,[ \t]*$", self.source.code[:since + found.start()]) and (_PRESENT.fullmatch(name) or _LOOKED_UP.match(value)):
            return "VALUE" if self._member(value, before) else "EXISTENCE", "RETURN", None
        if re.match(r"[\w.]+(?=\()", value) and _COMPARING.search(re.match(r"[\w.]+", value).group()) or not re.match(r"[\w.]+\(", value) and _COMPARES.search(value):
            return "VALUE", "RETURN", None
        return None

    def _member(self, value: str, before: int) -> bool:
        """Whether a lookup asks if something belongs: in a set, which holds nothing else, or among what the test expects."""
        looked = _IN_A_MAP.match(value)
        if not looked:
            return False
        name, code = looked["map"].rpartition(".")[2], self.source.code
        if _EXPECTED.fullmatch(name):
            return True
        if re.search(r"\]\[", looked["keys"]):
            return False  # what is looked up is inside something else
        # where the name gets its type: the last time before the lookup, or the field of a struct declared after it
        given = [m for m in re.finditer(rf"(?<![\w.]){re.escape(name)}(?:\s*:?=\s*(?:make\(\s*)?|[ \t]+|\s*:\s*)(?=(?:map\[|\[\]|[A-Za-z_]\w*[{{),\n]))", code)]
        if not given:
            return False
        nearest = next((m for m in reversed(given) if m.end() < before), given[0])
        if name == looked["map"]:  # a variable: of this function, or of the package
            here = next((f for f in self.file.functions if f.body[0] < before < f.body[1]), None)
            since = here.signature[0] if here else 0
            given = [m for m in given if since <= m.start() < before or not any(f.signature[0] <= m.start() < f.body[1] for f in self.file.functions)]
            assigned = [m.start() for m in re.finditer(rf"(?<![\w.]){re.escape(name)}\s*:?=(?!=)", code[since:before])]
            nearest = next((m for m in reversed(given) if since <= m.start() < before), given[0] if given else None)
            if nearest is None or assigned and nearest.start() < since + assigned[-1]:
                return False
        sets = [_SET, *(rf"{re.escape(t)}\b" for t in _SET_TYPE.findall(code))]
        return bool(re.match("|".join(sets), code[nearest.end():]))

    # --- assertion libraries ---

    def _objects(self) -> dict[str, tuple[str, bool]]:
        """`check := assert.New(t)`: the same assertions, without t."""
        names = {}
        for name, (kind, _) in self.assertions.items():
            for made in re.finditer(rf"(?<![\w.])(\w+)\s*:?=\s*{re.escape(name)}\.(?:New|NewRelaxed)\s*\(", self.source.code):
                names[made[1]] = (kind, False)
        return names

    def _library(self) -> list[Check]:
        source, out = self.source, []
        owners = {**self.assertions, **self._objects()}
        for name, (kind, takes_t) in owners.items():
            for call in re.finditer(rf"(?<![\w.]){re.escape(name)}\s*\.\s*(?P<method>[A-Z]\w*)\s*(?:\[[\w., *\[\]]*\]\s*)?(?=\()", source.code):
                out.append(self._assertion(call, kind, takes_t))
        if self.dotted:
            out += [self._assertion(m, self.dotted, True, known=True) for m in re.finditer(r"(?<![\w.])(?P<method>[A-Z]\w*)\s*(?=\()", source.code)]
        for function in self.file.functions:
            if function.receiver in self.suites and function.self:
                call = re.compile(rf"(?<![\w.]){re.escape(function.self)}\s*\.\s*(?:(?:Require|Assert)\(\)\s*\.\s*|Assertions\s*\.\s*)?(?P<method>[A-Z]\w*)\s*(?=\()")
                out += [self._assertion(m, "testify", False, known=True) for m in call.finditer(source.code, *function.body)]
        if any(kind == "check" for kind, _ in self.assertions.values()):
            for call in _CHECKER.finditer(source.code):
                if call["owner"] not in owners and (end := source.end(call.end())):
                    out.append(self._compared(call, source.split(call.end() + 1, end - 1)))
        return [c for c in out if c]

    def _assertion(self, call: re.Match, kind: str, takes_t: bool, known: bool = False) -> Check | None:
        source, opens = self.source, call.end()
        end = source.end(opens)
        if end is None:
            return None
        args = source.split(opens + 1, end - 1)
        if takes_t:
            args = args[1:]
        name = call["method"]
        if kind == "qt" and name in ("Assert", "Check"):
            return self._compared(call, args)
        word = name.lower()
        rule = _NAMES.get(word) or _NAMES.get(word.removesuffix("f"))
        if rule is None or known and rule == "CONDITION" and word in ("assert", "check", "that", "condition"):
            return None  # `assert.New`, `s.T()`, a method of the suite's own
        text = _text(source, call.start(), end)
        texts = [_text(source, *a) for a in args]
        if rule == "CONDITION":
            if not args:
                return None
            if word in ("assert", "check", "that") and len(args) == 1 and (inner := re.match(r"(?:\w+\.)?(\w+)\(", texts[0])) and inner[1].lower() in _NAMES:
                return Check(call.start(), end, "VALUE" if _NAMES[inner[1].lower()] in ("CONDITION", "WAIT", "NIL") else _NAMES[inner[1].lower()], "RETURN", text)
            oracle, surface, smell = self.judge(*args[0], word not in ("false", "falsef"), "", call.start())
            return Check(call.start(), end, oracle, surface, text, smell, setup=oracle == "NO_ERROR")
        if rule == "WAIT":
            return Check(call.start(), end, "VALUE", "STATE", text)
        if rule == "NIL":
            rule = "NO_ERROR" if texts and _ERROR_NAME.match(texts[0]) else "VALUE"
        if rule == "BROAD_ERROR" and kind == "gotest" and len(args) > 1:
            rule = "SPECIFIC_ERROR"  # gotest.tools compares the message
        smell = None
        if rule == "VALUE" and len(texts) > 1 and "nil" in texts[:2]:
            other = texts[1] if texts[0] == "nil" else texts[0]
            if word.startswith("not"):
                rule = "BROAD_ERROR" if _ERROR_NAME.match(other) or "Err" in other else "EXISTENCE"
            elif _ERROR_NAME.match(other):
                rule = "NO_ERROR"
        if rule == "VALUE" and len(texts) > 1:
            if any(_STATUS.search(a) and _STATUS_VALUE.match(b) for a, b in (texts[:2], texts[1::-1])):
                return Check(call.start(), end, "STATUS_ONLY", "RESPONSE_STATUS", text)
            if texts[0] == texts[1] and word.removesuffix("f") in ("equal", "equalvalues", "exactly", "deepequal", "same", "jsoneq"):
                from .test_facts import DETERMINISM_CHECK

                smell = DETERMINISM_CHECK if "(" in texts[0] else "TAUTOLOGY"
        surface = "EXCEPTION" if rule.endswith("ERROR") else "RESPONSE_STATUS" if rule == "STATUS_ONLY" else \
            "RESPONSE_BODY" if any(re.search(r"\b[bB]ody\b", t) for t in texts) else "RETURN"
        return Check(call.start(), end, rule, surface, text, smell, setup=rule == "NO_ERROR")

    def _compared(self, call: re.Match, args: list[tuple[int, int]]) -> Check | None:
        """`c.Assert(got, qt.Equals, want)`, `So(got, ShouldEqual, want)`: the second argument names the comparison."""
        if not args:
            return None
        source, end = self.source, self.source.end(call.end())
        texts = [_text(source, *a) for a in args]
        word = (texts[1] if len(texts) > 1 else re.sub(r"\(.*", "", texts[0], flags=re.S)).rpartition(".")[2].lower()
        if word in ("istrue", "isfalse", "shouldbetrue", "shouldbefalse"):
            oracle, surface, smell = self.judge(*args[0], word.endswith("true"), "", call.start())
            return Check(call.start(), end, oracle, surface, _text(source, call.start(), end), smell, setup=oracle == "NO_ERROR")
        about_error = bool(_ERROR_NAME.match(texts[0]))
        rule = ("SPECIFIC_ERROR" if re.search(r"error(?:is|as|matches)|panicmatches", word) else
                "BROAD_ERROR" if word in ("shouldpanic", "isnotnil") and about_error else
                "NO_ERROR" if about_error and word in ("isnil", "shouldbenil") else
                "EXISTENCE" if word in ("isnotnil", "shouldnotbenil") else "VALUE")
        return Check(call.start(), end, rule, "EXCEPTION" if rule.endswith("ERROR") else "RETURN", _text(source, call.start(), end), setup=rule == "NO_ERROR")

    def _interactions(self) -> list[Check]:
        source = self.source
        out = [Check(m.start(), source.end(m.end()) or m.end(), "INTERACTION", "INTERACTION", _text(source, m.start(), source.end(m.end()) or m.end()))
               for m in _INTERACTION.finditer(source.code)]
        for match in _EXPECT.finditer(source.code):
            line = source.code[match.start():source.code.find("\n\n", match.end()) if "\n\n" in source.code[match.end():] else len(source.code)]
            statement = re.match(r"(?:[^\n]|\.\n)*", line).group()
            if ".AnyTimes()" not in statement:
                out.append(Check(match.start(), match.start() + len(statement), "INTERACTION", "INTERACTION", re.sub(r"\s+", " ", statement)))
        return out

    def _gomega(self) -> list[Check]:
        source, out = self.source, []
        for match in _GOMEGA.finditer(source.code):
            subject = source.end(match.end())
            verb = _GOMEGA_VERB.match(source.code, subject) if subject else None
            while verb and verb["verb"] in ("WithTimeout", "WithPolling", "WithContext", "WithArguments", "ProbeEvery", "Within"):
                verb = _GOMEGA_VERB.match(source.code, source.end(verb.end()) or verb.end())
            if not verb or verb["verb"] not in ("To", "NotTo", "ToNot", "Should", "ShouldNot"):
                continue
            end = source.end(verb.end())
            args = source.split(verb.end() + 1, end - 1) if end else []
            if not args:
                continue
            negated, matcher = verb["verb"] in ("NotTo", "ToNot", "ShouldNot"), _text(source, *args[0])
            if matcher.startswith("Not("):
                negated, matcher = not negated, matcher[4:]
            given = _text(source, match.end() + 1, subject - 1)
            rule = next((r for r, p in _MATCHERS if p.search(matcher)), "VALUE")
            if rule == "ERROR":
                rule = "NO_ERROR" if negated else "BROAD_ERROR"
            elif rule == "NIL":
                rule = "EXISTENCE" if negated else "NO_ERROR" if _ERROR_NAME.match(given) else "VALUE"
            elif rule == "BROAD_ERROR" and negated:
                rule = "NO_ERROR"
            elif rule == "VALUE" and _STATUS.search(given) and re.match(r"(?:gomega\.)?(?:Equal|BeEquivalentTo|BeNumerically)\b", matcher):
                rule = "STATUS_ONLY"
            elif rule == "TRUTHY":
                opened = source.split(match.end() + 1, subject - 1)
                rule = self.judge(*opened[0], ("BeFalse" in matcher) == negated, "", match.start())[0] if opened else "VALUE"
            smell = "TAUTOLOGY" if matcher in (f"Equal({given})", f"BeEquivalentTo({given})") and "(" not in given else None
            out.append(Check(match.start(), end, rule, "EXCEPTION" if rule.endswith("ERROR") else "RETURN", _text(source, match.start(), end), smell,
                             setup=rule == "NO_ERROR"))
        return out


# --- packages: suites and helpers ------------------------------------------------------------------------------------

class _Project:
    def __init__(self, root: Path):
        self.root = root
        self.modules = modules(root)
        self.packages: dict[str, _Package] = {}
        self.outside: dict[str, set[tuple[str, str]]] = {}

    def package(self, folder: str) -> _Package:
        """The files of a folder that can hold tests or their helpers, with what each checks."""
        if folder in self.packages:
            return self.packages[folder]
        found = self.packages[folder] = _Package([])  # packages whose helpers use each other
        for path in sorted((self.root / folder).glob("*.go")):
            raw = path.read_text(encoding="utf-8", errors="replace")
            if path.name.endswith("_test.go") or re.search(r"[\"`](?:testing|github\.com/(?:stretchr/testify|onsi/gomega)[^\"`]*)[\"`]", raw):
                found.files.append(_file(path.relative_to(self.root).as_posix(), raw))
        found.suites, found.runs = _suites(found.files), _runs(found.files)
        for file in found.files:
            file.checks = _Reader(file, found.suites).read()
        found.checking = self._checking(found)
        return found

    def _checking(self, package: _Package) -> set[str]:
        direct, callers = set(), {}
        for file in package.files:
            starts = [c.start for c in file.checks]
            outside = self.imported(file)
            for function in file.functions:
                if function.name.startswith(("Test", "Benchmark", "Fuzz", "Example")) and not function.receiver:
                    continue
                if any(not c.setup for c in between(file.checks, starts, *function.body)):
                    direct.add(function.name)
                for call in _CALL.finditer(file.source.code, *function.body):
                    if call["owner"] and (call["owner"], call["name"]) in outside:
                        direct.add(function.name)
                    callers.setdefault(call["name"], set()).add(function.name)
        seen, queue = set(direct), list(direct)
        while queue:
            for caller in callers.get(queue.pop(), ()):
                if caller not in seen:
                    seen.add(caller)
                    queue.append(caller)
        return seen

    def imported(self, file: _File) -> set[tuple[str, str]]:
        """(name of the package, function) for every checking function of the project's packages a file imports."""
        if file.rel in self.outside:
            return self.outside[file.rel]
        out = set()
        for name, path in file.imports.items():
            folder = folder_of(self.modules, path)
            if folder is not None and (self.root / folder).is_dir():
                out |= {(name, function) for function in self.package(folder).checking}
        self.outside[file.rel] = out
        return out


def _suites(files: list[_File]) -> set[str]:
    """The struct types that embed testify's `suite.Suite`, directly or through another."""
    holds = {}
    for file in files:
        for found in re.finditer(r"^type\s+(\w+)(?:\[[^\n]*?\])?\s+struct\s*(?=\{)", file.source.code, re.M):
            end = file.source.end(found.end()) or found.end()
            holds[found[1]] = set(re.findall(r"^\s*\*?([\w.]+)\s*(?:`[^\n]*)?$", file.source.code[found.end() + 1:end - 1], re.M))
    seen = {name for name, embedded in holds.items() if "suite.Suite" in embedded}
    while more := {name for name, embedded in holds.items() if name not in seen and embedded & seen}:
        seen |= more
    return seen


def _runs(files: list[_File]) -> dict[str, str]:
    runs = {}
    for file in files:
        for run in re.finditer(r"\bsuite\.Run\s*\(\s*\w+\s*,\s*(?:new\(\s*(\w+)|&?(\w+)\s*\{)", file.source.code):
            within = next((f.name for f in file.functions if f.body[0] < run.start() < f.body[1]), None)
            if within:
                runs.setdefault(run[1] or run[2], within)
    return runs


# --- facts -----------------------------------------------------------------------------------------------------------

def _tests(file: _File, package: _Package) -> list[tuple[str, tuple[int, int], tuple[int, int]]]:
    """(name, signature, body) of what the go command runs as a test, the methods of a suite and Ginkgo's specs."""
    source, runs, out = file.source, package.runs, []
    for function in file.functions:
        if function.receiver in package.suites and is_test_name(function.name):
            out.append((f"{runs[function.receiver]}/{function.name}" if function.receiver in runs else f"{function.receiver}.{function.name}",
                        function.signature, function.body))
        elif function.receiver:
            continue
        elif is_test_name(function.name) and _TAKES_T.search(source.code, *function.signature) or is_test_name(function.name, "Fuzz"):
            out.append((function.name, function.signature, function.body))
        elif is_test_name(function.name, "Example") and _OUTPUT.search(source.raw, *function.body):
            out.append((function.name, function.signature, function.body))
    if any("onsi/ginkgo" in path for path in file.imports.values()):
        out += _specs(source)
    return out


def _specs(source: Source) -> list[tuple[str, tuple[int, int], tuple[int, int]]]:
    groups: list[tuple[int, str]] = []
    out = []
    for match in _SPEC.finditer(source.code):
        end = source.end(match.end())
        args = source.split(match.end() + 1, end - 1) if end else []
        if len(args) < 2:
            continue
        while groups and groups[-1][0] <= match.start():
            groups.pop()
        name = _text(source, *args[0]).strip("\"`")
        if match["kind"] in _SPECS:
            out.append((" ".join([*(g for _, g in groups), name]), (match.end(), match.end()), (match.end(), end)))
        else:
            groups.append((end, name))
    return out


def _opened(source: Source, start: int, end: int, loop: _Block) -> int | None:
    """Where the table a loop goes over opens, when it is written in the test."""
    over = re.search(r"\brange\s+(?P<name>\w+)\s*$", source.code[slice(*loop.header)])
    table = None
    if over:
        for made in re.finditer(rf"\b{over['name']}\s*(?::?=|\s[^\n=]*=)\s*(?=\[|map\b)", source.code[start:loop.start]):
            table = start + made.end()
    elif literal := re.search(r"\brange\s+(?=\[|map\b)", source.code[slice(*loop.header)]):
        table = loop.header[0] + literal.end()
    return _table(source, table, end) if table is not None else None


def _rows(source: Source, start: int, end: int, loops: list[_Block]) -> tuple[list[str], list[str]]:
    """(rows, rows computed when the test runs) of the tables a loop goes over."""
    rows, computed = [], []
    for loop in loops:
        opened = _opened(source, start, end, loop)
        if not opened:
            continue
        for a, b in source.split(opened + 1, source.end(opened) - 1):
            row = _text(source, a, b)
            if not row:
                continue  # after the last comma
            rows.append(row)
            if re.search(r"\w\(", source.code[a:b]):
                computed.append(row)
    return rows, computed


def _table(source: Source, at: int, end: int) -> int | None:
    """Where the values of `[]struct{ … }{`, `[]T{` or `map[string]T{` open."""
    while found := BRACKETS.search(source.code, at, end):
        closes = source.end(found.start())
        if closes is None:
            return None
        if found.group() == "{" and not re.search(r"\b(?:struct|interface)\s*$", source.code[max(0, found.start() - 12):found.start()]):
            return found.start()
        at = closes
    return None


def _may_not_run(file: _File, package: _Package, body: tuple[int, int], checks: list[Check]) -> str | None:
    """The smell of a test whose every check may be skipped: behind a condition, after an early return, or in a loop over
    something the code returned, which checks nothing when it is empty."""
    source, starts, every = file.source, [c.start for c in checks], [c.start for c in file.checks]
    blocks = [b for b in file.blocks if body[0] < b.start < body[1]]
    rows = {name for b in blocks if b.kind == "for" and _opened(source, *body, b)
            for name in re.findall(r"\w+", source.code[slice(*b.header)].partition(":=")[0]) if name != "_"}
    partial = []
    for block in blocks:
        if block.kind == "if" and block.start not in starts and between(checks, starts, *block.body):
            if rows & set(re.findall(r"(?<!\.)\b\w+", source.code[slice(*block.header)])) or between(file.checks, every, *block.header):
                continue  # the row of a table chooses the check, or the condition is a check itself
            if not (block.otherwise and between(checks, starts, *block.otherwise)):
                partial.append(block.body)
    if partial and all(inside(s, partial) for s in starts):
        loops = [b.body for b in blocks if b.kind == "for"]
        return "FILTERED_LOOP_ASSERTION" if all(inside(a, loops) for a, _ in partial) else "CONDITIONAL_ASSERTION"
    made = {f.name for o in package.files if o.rel.endswith("_test.go") for f in o.functions}
    uncertain = [b.body for b in blocks if b.kind == "for" and _may_be_empty(source, b, body[0], made) and ".Run(" not in source.code[slice(*b.body)]]
    if uncertain and all(inside(s, uncertain) for s in starts):
        return "FILTERED_LOOP_ASSERTION"
    closures = [span for m in re.finditer(r"\bfunc\s*(?=\()", source.code[slice(*body)]) if (span := _body(source, body[0] + m.end()))]
    for block in blocks:
        if block.kind == "if" and block.body[1] <= starts[0] and not inside(block.start, closures) and not any(o.body[0] < block.start < o.body[1] for o in blocks):
            text = source.code[slice(*block.body)]
            if next(source.outside(_RETURN, block.body[0] + 1, block.body[1] - 1), None) and not re.search(r"\.(?:Skip\w*|Fatal\w*|Error\w*|FailNow)\(", text):
                return "CONDITIONAL_ASSERTION"
    return None


_NEVER_EMPTY = re.compile(r"^(?:strings\.Split\w*|append|make|slices\.\w+|maps\.\w+|\[\]\w+|\w*[cC]ases|\w*[tT]ests)$")


def _may_be_empty(source: Source, loop: _Block, start: int, own: set[str]) -> bool:
    over = re.search(r"\brange\s+(?P<value>.+?)\s*$", source.code[slice(*loop.header)], re.S)
    if not over:
        return False
    value = over["value"]
    if re.fullmatch(r"\w+", value):
        made = [m["made"] for m in re.finditer(rf"\b{value}\s*(?:,\s*\w+\s*)*:?=(?!=)\s*(?P<made>[^\n]+)", source.code[start:loop.start])]
        value = made[-1] if made else ""
    called = re.match(r"(?P<name>[\w.\[\]]+)\s*\(", value)
    return bool(called and value.rstrip().endswith((")", "),", ") {")) and not _NEVER_EMPTY.match(called["name"]) and called["name"] not in own)


def _calls(file: _File, project: _Project, package: _Package, start: int, end: int) -> list[Check]:
    """Calls to what checks elsewhere: helpers of the package and of the project, suites, and a name that says so given `t`."""
    source, outside, out = file.source, project.imported(file), []
    known, elsewhere = package.checking, {n for _, n in outside}
    dotted = {n for o, n in outside if "/" in o}

    def add(at: int, stop: int) -> None:
        out.append(Check(at, stop, "HELPER", "RETURN", _text(source, at, source.code.find("(", at, stop) if "(" in source.code[at:stop] else stop) + "(…)"))

    for call in _CALL.finditer(source.code, start, end):
        owner, name = call["owner"], call["name"]
        stop = source.end(call.end() - 1) or call.end()
        given = source.code[call.end():stop]
        if (not owner and (name in known or name in dotted)) or (owner, name) in outside or (owner, name) == ("suite", "Run") or name == "RunSpecs":
            add(call.start(), stop)
        elif owner and (name in known or name in elsewhere) and owner not in file.imports:
            add(call.start(), stop)  # a method of a helper of the project
        elif owner in file.imports and _NAMED_CHECK.search(name) and re.match(r"\s*(?:t|tb|b|f)\s*[,)]", given) \
                and folder_of(project.modules, file.imports[owner]) is None and name.lower().removesuffix("f") not in _NAMES:
            add(call.start(), stop)
        elif name == "Run" and (passed := re.search(r",\s*(\w+)\s*\)$", source.code[call.end():stop])) and passed[1] in known:
            add(call.start(), stop)
    return out


def _fact(file: _File, project: _Project, package: _Package, name: str, signature: tuple[int, int], body: tuple[int, int]) -> TestFacts:
    from .test_facts import _basis_signals, _determinism_oracles, _level, _norm, _rungs, _time_is_subject

    source, (start, end) = file.source, body
    code, raw = source.code[start:end], source.raw[start:end]
    checks = between(file.checks, [c.start for c in file.checks], start, end)
    strong = [c for c in checks if not c.setup]
    checks = outermost([*(strong or checks), *(calls := _calls(file, project, package, start, end))])
    if calls and not strong:
        checks = [c for c in checks if not c.setup]
    if is_test_name(name, "Example") and (output := _OUTPUT.search(source.raw, start, end)):
        checks = [Check(output.start(), end, "VALUE", "RETURN", _norm(source.raw[output.start():end]))]
    smell = _may_not_run(file, package, body, checks) if checks and not is_test_name(name, "Example") else None
    oracles, smells = _determinism_oracles([c.oracle for c in checks], [c.smell for c in checks if c.smell], len(checks))
    if smell:
        smells.append(smell)
    if _SLEEP.search(code) and not _time_is_subject(name, raw):
        smells.append("SLEEP")
    doubles = []
    if _MAY_STAND_IN.search(code):
        doubles = [m["type"].rpartition(".")[2] for m in _MADE.finditer(code) if _STANDS_IN.search(m["type"].rpartition(".")[2])]
        doubles += [m["type"] for m in _MOCK_CONSTRUCTOR.finditer(code)]
    doubles = list(dict.fromkeys(doubles))
    if len(doubles) >= 4:
        smells.append("EXCESSIVE_MOCKING")
    simulated = {name_ for name_, pattern in _SIMULATED if pattern.search(code)} | ({"HTTP"} if any(_REMOTE.search(d) for d in doubles) else set())
    boundaries = {name_ for name_, pattern in _BOUNDARIES if pattern.search(code)} | simulated
    rows, computed = _rows(source, start, end, [b for b in file.blocks if b.kind == "for" and start < b.start < end])
    tags = " ".join(m["tags"] for m in _TAG.finditer(source.raw[:4000]))
    subjects = {str(PurePosixPath(file.rel).parent)} | {f for path in file.imports.values() if (f := folder_of(project.modules, path)) is not None}
    return TestFacts(test_id=f"{file.rel}::{name}", path=file.rel, language="go", oracles=tuple(dict.fromkeys(oracles)), assertions=len(checks),
                     doubles=tuple(doubles), boundaries=tuple(sorted(boundaries)), simulated=tuple(sorted(simulated)),
                     surfaces=tuple(sorted({c.surface for c in checks})), smells=tuple(dict.fromkeys(smells)),
                     declared_level=_level(file.rel, re.sub(r"[!&|()]", " ", tags)), oracle_signature=" ; ".join(sorted(c.text for c in checks)),
                     body_signature=_norm(raw), parameters=tuple(rows), parameter_expressions=tuple(computed), basis_signals=_basis_signals(raw),
                     rungs=_rungs(raw, boundaries, simulated), subjects=tuple(sorted(subjects)))


def go_facts(root: str | Path) -> list[TestFacts]:
    from .test_facts import _walk

    root = Path(root)
    tests = [p for p in _walk(root, lambda p: p.name.endswith("_test.go")) if not ignored(p.relative_to(root).as_posix())]
    if not tests:
        return []
    project, out = _Project(root), []
    for folder in sorted({p.parent for p in tests}):
        rel = folder.relative_to(root).as_posix()
        package = project.package("" if rel == "." else rel)
        for file in package.files:
            if file.rel.endswith("_test.go"):
                out += [_fact(file, project, package, *test) for test in _tests(file, package)]
    return sorted(out, key=lambda f: f.path)
