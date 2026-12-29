"""Ruby tests as test facts: RSpec, Minitest (test methods and specs), test-unit and Rails, read from the files.

An example has the id the runner gives it: the file and the full description for RSpec, the file and `Class#method` for
Minitest. Helpers are followed by their name in the project's test files. Nothing runs here.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from assertiva.effectiveness import TestFacts

from .lexical import Check, Source, inside, outermost
from .lexical_facts import Words, fact, helpers_of, may_not_run, surface, text
from .ruby_source import endless, read, statement

LIMITS = [
    "Ruby tests are read lexically: helper methods are followed by their name in the project's test files; methods of installed "
    "gems are not read, and an example whose name is computed is not matched to its result",
]

_GROUP = r"describe|context|feature|example_group|shared_examples|shared_examples_for|shared_context"
_BLOCK = re.compile(rf"(?<![\w.:@$])(?:(?:::)?RSpec\s*\.\s*)?(?P<kind>{_GROUP}|it|specify|example|scenario|its|should|test)\b(?![?!:]|\s*[=.,)&|])")
_CLASS = re.compile(r"(?<![\w.:@$])(?P<kind>class|module)\s+(?P<name>[A-Z][\w:]*)(?:\s*<\s*(?P<base>[\w:]+))?")
_DEF = re.compile(r"(?<![\w.:@$])def\s+(?P<self>self\.)?(?P<name>\w+[?!]?)")
_TEST_BASE = re.compile(r"(?:^|::)(?:Test|TestCase|\w+TestCase|IntegrationTest|SystemTest|Spec)$")
_SPEC_WORDS = re.compile(r"\.\s*(?:must|wont)_\w+|[\"']minitest\b|\bMinitest\b")
_CALLED = re.compile(r"(?:(?<=self\.)|(?<![\w$@:.]))\w+[?!]?(?!\s*[=:](?!=|:))")
_CALL = re.compile(r"(?<![\w$@:.])(?:self\.)?(?P<name>[a-z_]\w*[?!]?)")
_EXPECT = re.compile(r"(?<![\w.:@$])(?P<kind>is_expected|expect_any_instance_of|expect)\b(?![?!:]|\s*[=,])")
_TO = re.compile(r"\s*&?\.\s*(?P<to>to|not_to|to_not)\b[ \t]*")
_SHOULD = re.compile(r"(?:(?P<dot>\.)\s*|(?<![\w.:@$]))should(?P<no>_not)?\b(?![?!:]|\s*[=,](?![=~]))[ \t]*")
_WRAPPED = re.compile(r"(?m)(?:^|[;{])[ \t]*(?P<name>\w+)(?=\.(?:to|not_to|to_not)[ (][a-z(])")
_AFTER = re.compile(r"(?<![\w.:@$])(?:after|append_after|prepend_after|teardown)\b(?![?!:.]|\s*=)")
_MUST = re.compile(r"\.\s*(?P<name>(?P<kind>must|wont)_\w+)\b[ \t]*")
_ASSERT = re.compile(r"(?<![\w.:@$])(?:self\.)?(?P<name>(?:assert|refute)(?:_\w+)?[?!]?|flunk|pass|skip|fail)\b(?!:|\s*[=.](?!=))[ \t]*")
_LIBRARY = re.compile(r"(?<![\w.:@$])(?P<name>expect_(?!any_instance)\w+)\b[ \t]*(?=[(\"<\w])")
_MOCKED = re.compile(r"\.\s*(?:expects\s*\(|verify(?:_\w*calls\w*|_all)?!?(?![\w?])(?![ \t]*[(\w:\"@]))|(?<![\w.:@$])assert_mock\b")
_STATUS = re.compile(r"(?:^|\.)\s*(?:status|status_code|response_code|code)\s*\Z")
_CODE = re.compile(r"(?:[1-5]\d\d|:\w+)\Z")
_RESPONSE = re.compile(r"(?:^|[._@])(?:response|res|resp)\b[^.]*\Z")
_STATUS_WORDS = frozenset("ok successful success not_found redirect redirection forbidden unauthorized created no_content bad_request server_error client_error unprocessable "
                          "unprocessable_entity error missing accepted".split())
_THERE = r"(?:is_a|kind_of|instance_of|respond_to|key|has_key|exist|exists|present|method_defined|const_defined|file|directory|any)"
_BROAD = frozenset({"StandardError", "Exception", "RuntimeError"})
_BRANCH = re.compile(r"(?<![\w.:@$])(?P<kind>if|unless|case)\b(?![?!:])")
_RESCUE = re.compile(r"(?<![\w.:@$])rescue\b(?![?!:])[ \t]*(?P<kinds>[^\n;]*?)(?:\s*=>\s*\w+)?[ \t]*(?:then\b|[\n;])")
_OPEN = re.compile(r"\{|\bdo\b")
_FAKES = re.compile(r"_(?:enqueued|performed|emails?|broadcasts?)(?:_|$)|_enqueued_with")
_LOOP = re.compile(r"(?:\bdo|\{)\s*\|(?P<names>[^|\n]*)\|")
_NAME = re.compile(r"[A-Z][\w:]*\Z")
_FOLDERS = {"spec", "specs", "test", "tests"}

WORDS = Words(
    "ruby",
    re.compile(r"(?<![\w.:])(?:instance_double|class_double|object_double|instance_spy|class_spy|double|spy|mock|stub)\b\s*\(?\s*[\"':]?([A-Za-z_][\w:]*)|\ballow(?:_any_instance_of)?\s*\(\s*([A-Z][\w:]*)|"
               r"\b(\w+)\s*=\s*(?:Minitest::)?Mock\.new\b|\b([A-Z][\w:]*)\.(?:stubs|expects|any_instance)\b"),
    (("HTTP", re.compile(r"(?m)^\s*(?:get|post|put|patch|delete)\s*\(?\s*[\"':]|\bNet::HTTP\b|\bFaraday\.(?:new|get|post)\b|\bHTTParty\b|\bRestClient\b")),
     ("DATABASE", re.compile(r"\bFactory(?:Bot|Girl)\.create\b|(?<![\w.])create(?:_list)?\s*\(?\s*:\w+|\b[A-Z]\w*\.create!?\s*[({ ]|\.reload\b|\bActiveRecord::Base\.connection\b")),
     ("BROWSER", re.compile(r"(?<![\w.])visit\s*\(?\s*[\"'\w]|\bpage\.driver\b")),
     ("FILESYSTEM", re.compile(r"\bFile\.(?:write|open|read|delete)\b|\bFileUtils\.|\bTempfile\b|\bDir\.(?:mktmpdir|mkdir)\b")),
     ("PROCESS", re.compile(r"\bOpen3\.|\bProcess\.(?:spawn|wait)|(?<![\w.])(?:system|spawn)\s*\("))),
    (("HTTP", re.compile(r"\bstub_request\b|\bWebMock\b|\bVCR\.|\bFaraday::Adapter::Test\b")), ("FILESYSTEM", re.compile(r"\bFakeFS\b"))),
    re.compile(r"(?<![\w.:@$])(?:Kernel\.)?sleep\b\s*[(\d.]"))


@dataclass
class Test:
    name: str
    short: str
    body: tuple[int, int]
    given: frozenset[str] = frozenset()  # what the loops around it give: it chooses the case
    level: str = ""
    shared: bool = False  # of a shared group: it runs in the groups that use it


@dataclass
class File:
    rel: str
    source: Source
    tests: list[Test] = field(default_factory=list)
    helpers: list[tuple[str, tuple[int, int]]] = field(default_factory=list)
    after: list[tuple[tuple[int, int], tuple[int, int]]] = field(default_factory=list)  # a hook that runs after each test: of which block, its body
    bases: dict[str, str] = field(default_factory=dict)  # each class and the one it comes from


@dataclass
class _Group:
    span: tuple[int, int]
    kind: str  # class, module or describe
    name: str  # for RSpec, its full description
    of_class: bool = False  # its last argument is a class: `Cart` and `#pay` join as `Cart#pay`
    level: str = ""
    shared: bool = False
    count: int = 0


def _arguments(source: Source, at: int) -> tuple[list[tuple[int, int]], int, tuple[int, int] | None]:
    """The arguments of a call whose name ends at ``at``, where the call ends, and the body of its block."""
    code, end = source.code, None
    at += len(code[at:]) - len(code[at:].lstrip(" \t")) if code[at:at + 1] in " \t" else 0
    if code[at:at + 1] == "(" and (end := source.end(at)):
        args, after = source.split(at + 1, end - 1), end
        opened = re.compile(r"[ \t]*(?P<open>do\b|\{)").match(code, after)
    else:
        stop = statement(source, at)
        opened = next(iter(source.outside(re.compile(r"(?P<open>(?<![\w.:@$])do\b)"), at, stop)), None) or _block(source, at, stop)
        cut = opened.start("open") if opened else stop
        args, after = source.split(at, cut), stop
    block = None
    if opened and (closes := source.end(opened.start("open"))):
        long = opened["open"] == "do"
        start = opened.end("open")
        if given := re.compile(r"\s*\|[^|]*\|").match(code, start):
            start = given.end()
        block, after = (start, closes - (3 if long else 1)), closes
    return args, after, block


def _block(source: Source, at: int, stop: int) -> re.Match | None:
    """`do` or `{` at the end of a call without parentheses. `outside` skips blocks, so they are looked for one by one."""
    word, last = re.compile(r"(?P<open>(?<![\w.:@$])do\b|\{)|[(\[]"), None
    while found := word.search(source.code, at, stop):
        if found["open"] == "do":
            return found
        if found["open"] and not re.search(r"[,(=>|]\s*\Z|->[^\n]*\Z", source.code[max(0, found.start() - 30):found.start()]):
            last = found
        at = max(source.end(found.start()) or 0, found.end())
    return last


def _described(source: Source, args: list[tuple[int, int]]) -> tuple[list[str], bool, bool]:
    """What the arguments of `describe` say, whether the first one is a class, and whether the last one is."""
    said, classes = [], []
    for start, end in args:
        code, raw = source.code[start:end], source.raw[start:end]
        if code.startswith(":") and not code.startswith("::") or re.match(r"\w+:(?!:)|\"\s*\"\s*(?:=>|:)|\*", code):
            break  # metadata: `:focus`, `type: :model`
        literal = re.fullmatch(r"\"\s*\"(?:\.freeze)?", code)
        if literal:
            named = re.match(r"(?P<q>[\"'])(?P<text>.*)(?P=q)", raw, re.S) or re.match(r"%[qQ]?[^\w\s](?P<text>.*)[^\w\s]", raw, re.S)
            said.append(re.sub(r"\\([\"'\\#])", r"\1", named["text"]) if named else raw)
        else:
            said.append(raw if _NAME.match(raw) or raw[:1].isdigit() else f"#{{{raw}}}")  # computed when the file loads
        classes.append(bool(_NAME.match(raw)))
    return said, bool(classes and classes[0]), bool(classes and classes[-1])


def _joined(said: list[str], first_is_class: bool) -> str:
    """RSpec joins the first two parts of a name."""
    return said[0] + ("" if first_is_class and re.match(r"#(?!\{)|::|\.", said[1]) else " ") + said[1] if len(said) > 1 else said[0] if said else ""


def parse(raw: str, rel: str) -> File:
    source = read(raw)
    file, code = File(rel, source), source.code
    rspec = (rel.endswith("_spec.rb") or "spec" in rel.split("/")[:-1]) and not _SPEC_WORDS.search(raw) or "RSpec" in code
    groups: list[_Group] = []
    loops = [(m.start(), source.end(m.start()) or 0, frozenset(re.findall(r"\w+", m["names"]))) for m in _LOOP.finditer(code)]
    methods: list[tuple[int, int]] = []
    found = [*_CLASS.finditer(code), *_DEF.finditer(code), *_BLOCK.finditer(code), *_AFTER.finditer(code)]
    for made in sorted(found, key=lambda m: m.start()):
        around = [g for g in groups if g.span[0] <= made.start() < g.span[1]]
        if made.re is _CLASS:
            end = source.end(made.start("kind"))
            if end and not inside(made.start(), methods):
                full = "::".join([*[g.name for g in around if g.kind != "describe"][-1:], made["name"]])
                groups.append(_Group((made.end(), end - 3), made["kind"], full))
                if made["base"]:
                    file.bases[full] = made["base"]
        elif made.re is _DEF:
            _method(file, made, around, methods)
        elif inside(made.start(), methods):
            continue
        elif made.re is _AFTER:
            args, _, body = _arguments(source, made.end())
            if body and around and not any(code[a:b] in (":all", ":suite", ":context") for a, b in args):
                file.after.append((around[-1].span, body))
        else:
            _block_of(file, made, around, groups, methods, rspec, loops)
    return file


def _method(file: File, made: re.Match, around: list[_Group], methods: list[tuple[int, int]]) -> None:
    source = file.source
    starts, end = endless(source, made.start()), source.end(made.start())
    if starts is not None:
        body = (starts, statement(source, starts))
    elif end:
        opens = re.compile(r"[ \t]*(?=\()").match(source.code, made.end())
        body = (source.end(opens.end()) or made.end() if opens else made.end(), end - 3)
    else:
        return
    nested = inside(made.start(), methods)
    methods.append(body)
    owner = next((g for g in reversed(around) if g.kind == "class"), None)
    if made["name"].startswith("test_") and owner and not made["self"] and not nested:
        file.tests.append(Test(f"{owner.name}#{made['name']}", made["name"], body))
    else:
        file.helpers.append((made["name"], body))
        if made["name"] == "teardown" and owner:
            file.after.append((owner.span, body))


def _block_of(file: File, made: re.Match, around: list[_Group], groups: list[_Group], methods: list[tuple[int, int]], rspec: bool,
              loops: list[tuple[int, int, frozenset[str]]]) -> None:
    source, kind = file.source, made["kind"]
    if kind == "should" and made.group() == "should" and rspec:
        return  # `its(:size) { should eq 1 }`
    args, _, body = _arguments(source, made.end())
    if body is None:
        return
    said, first, last = _described(source, args)
    level = " ".join([*(g.level for g in around if g.level), *(re.findall(r"\btype(?::|\s*=>)\s*:(\w+)", source.code[args[0][0]:args[-1][1]]) if args else [])][-1:])
    described = [g for g in around if g.kind == "describe"]
    if kind in _GROUP.split("|"):
        name = _joined(said, first)
        if described and rspec:
            name = described[-1].name + ("" if described[-1].of_class and re.match(r"#(?!\{)|::|\.", name) else " ") + name
        elif not rspec:
            name = "::".join([*(g.name for g in around[-1:]), name])
        groups.append(_Group(body, "describe", name, last, level, kind.startswith("shared") or any(g.shared for g in around)))
        return
    name = " ".join((said[0] if said else "").split())
    line = 0 if name and kind != "its" else source.code.count("\n", 0, made.start()) + 1
    if kind == "test" or kind == "should":
        owner = next((g for g in reversed(around) if g.kind == "class"), None)
        if not owner or not name:
            return
        if kind == "should":
            shown = f"{owner.name}#test: " + " ".join([*(g.name.rpartition("::")[2] for g in described), "should", name])
        else:
            shown = f"{owner.name}#test_{'_'.join(name.split())}"
    elif rspec:
        shown = " ".join(filter(None, [described[-1].name if described else "", f"(line {line})" if line else name]))
    else:
        if not around:
            return
        around[-1].count += 1
        shown = f"{around[-1].name}#test_{around[-1].count:04d}_{name or 'anonymous'}"
    methods.append(body)
    file.tests.append(Test(" ".join(shown.split()), name or f"line {line}", body, frozenset(n for a, b, names in loops if a < made.start() < b for n in names), level, any(g.shared for g in around)))


# --- checks ----------------------------------------------------------------------------------------------------------

def _asked(word: str, about: str, holds: bool) -> str:
    """What the answer of `about.word?` proves."""
    if word in ("nil", "blank", "empty"):
        return "VALUE" if holds else "EXISTENCE"
    if word in _STATUS_WORDS and _RESPONSE.search(about):
        return "STATUS_ONLY"
    return "EXISTENCE" if holds and re.fullmatch(_THERE, word) else "VALUE"


def _condition(source: Source, span: tuple[int, int], holds: bool, exact: bool = False) -> tuple[str, str | None]:
    """What `assert condition` proves. ``exact``: the check wants true or false itself, not something that counts as true."""
    code = source.code[slice(*span)].strip()
    while (found := re.match(r"!(?![=~])\s*|not\b\s*", code)) or code.startswith("(") and source.end(span[0] + source.code[slice(*span)].index("(")) == span[1]:
        if found:
            code, holds = code[found.end():], not holds
        else:
            code = code[1:-1].strip()
            break
    if code in ("true", "false"):
        return "VALUE", "TAUTOLOGY" if (code == "true") == holds else None
    ends = re.sub(r"\s*\{.*\}\Z", "", code, flags=re.S)
    if asked := re.search(r"&?\.(\w+)\?\s*(?:\([^()]*\)|\s[^&|]*)?\Z", ends):
        return _asked(asked[1], ends[:asked.start()], holds), None
    if re.match(r"defined\?", code):
        return ("EXISTENCE" if holds else "VALUE"), None
    if re.fullmatch(r"[^&|]*[^!=]==\s*nil", ends, re.S):
        return ("VALUE" if holds else "EXISTENCE"), None
    if re.fullmatch(r"[^&|]*!=\s*nil", ends, re.S):
        return ("EXISTENCE" if holds else "VALUE"), None
    said = re.search(r"\w\?(?:\s*\(.*\)|\s+[^&|]*)?\Z", ends, re.S) or next(source.outside(re.compile(r"[=!]=|=~|!~|(?<![=\-<])[<>](?![<>])=?"), *span), None)
    return "VALUE" if said or exact else "TRUTHY", None


def _error(names: list[str]) -> str:
    given = [n for n in names if n]
    if not given:
        return "BROAD_ERROR"
    said = [n for n in given if not re.match(r"(?:::)?[A-Z][\w:]*\Z", n)]  # a message or a pattern
    return "SPECIFIC_ERROR" if said or any(n.rpartition("::")[2] not in _BROAD for n in given) else "BROAD_ERROR"


def _matcher(source: Source, span: tuple[int, int], subject: tuple[int, int], negated: bool) -> tuple[str, str | None]:
    """What `expect(subject).to matcher` proves."""
    code = source.code
    start, end = span
    while code[start:start + 1] == "(" and source.end(start) == end:
        inner = source.split(start + 1, end - 1)
        if not inner:
            break
        start, end = inner[0]
    if compared := re.match(r"(?:==|=~|===|[<>]=?)\s*", code[start:end]):
        return ("EXISTENCE" if negated and code[start + compared.end():end].strip() == "nil" else "VALUE"), None
    named = re.compile(r"(?P<name>[A-Za-z_]\w*[?!]?)").match(code, start, end)
    if not named:
        return "VALUE", None
    name, args = named["name"], [a for a in _arguments(source, named.end())[0] if a[0] < end]
    given = [code[a:min(b, end)].strip() for a, b in args]
    about = code[slice(*subject)].strip()
    if name in ("raise_error", "raise_exception", "raise_errors"):
        return ("NO_ERROR" if negated else _error(given)), None
    if name in ("receive", "have_received", "receive_messages", "receive_message_chain", "have_enqueued_job", "have_enqueued_mail", "have_been_enqueued", "have_been_requested", "have_been_made",
                "have_requested", "have_broadcasted_to", "enqueue_job", "enqueue_mail", "enqueue_sidekiq_job", "have_enqueued_sidekiq_job"):
        return "INTERACTION", None
    if "snapshot" in name:
        return "SNAPSHOT", None
    if name in ("have_http_status", "respond_with"):
        return "STATUS_ONLY", None
    if name.startswith("be_") and name[3:] in _STATUS_WORDS and re.search(r"response|\bres\b|\bresp\b", about):
        return "STATUS_ONLY", None
    if name in ("be_truthy", "be_falsey", "be_falsy") or name == "be" and not given and not re.match(r"\s*(?:[<>=!]|\.\w)", code[named.end():end]):
        return _condition(source, subject, (name in ("be_truthy", "be")) != negated)
    if name in ("eq", "eql", "equal", "be", "be_nil", "be_empty", "be_blank") and (name.startswith("be_") or given[:1] == ["nil"]):
        return ("EXISTENCE" if negated else "VALUE"), None
    if name in ("be_a", "be_an", "be_a_kind_of", "be_kind_of", "be_an_instance_of", "be_instance_of", "respond_to", "exist", "be_present", "be_any", "be_file", "be_exist", "be_directory") and not negated:
        return "EXISTENCE", None
    if name in ("eq", "eql", "equal", "be") and given:
        if given[0] in ("true", "false"):
            return _condition(source, subject, (given[0] == "true") != negated, exact=True)
        if _STATUS.search(about) and _CODE.match(given[0]):
            return "STATUS_ONLY", None
        if about == given[0] and re.search(r"[(.]", about) and text(source, *subject) == text(source, args[0][0], min(args[0][1], end)):
            return "DETERMINISM", None
    return "VALUE", None


def _assertion(source: Source, name: str, args: list[tuple[int, int]], raw: list[str]) -> tuple[str, str | None]:
    code = [source.code[slice(*a)].strip() for a in args]
    if name in ("flunk", "skip", "fail"):
        return "GUARD", None
    if name == "pass" or name in ("assert_nothing_raised", "assert_no_exception"):
        return "NO_ERROR", None
    if name in ("assert", "refute", "assert_not", "assert_true", "assert_false"):
        return _condition(source, args[0], name in ("assert", "assert_true"), exact=name in ("assert_true", "assert_false")) if args else ("TRUTHY", None)
    refuted, word = bool(re.match(r"refute_|assert_not_|assert_no_", name)), re.sub(r"^(?:refute|assert)_(?:not_|no_)?", "", name)
    if word in ("raises", "raise", "raise_with_message", "raise_kind_of", "raises_with_message", "raise_message", "raises_error"):
        return _error([c for c in code if c]), None
    if word in ("response", "redirected", "http_status"):
        return "STATUS_ONLY", None
    if "snapshot" in word:
        return "SNAPSHOT", None
    if _FAKES.search(name) or word in ("mock", "requested", "called", "received", "performed_with", "broadcast_on"):
        return "INTERACTION", None
    if word in ("nil", "empty", "blank"):
        return ("EXISTENCE" if refuted else "VALUE"), None
    if word in ("instance_of", "kind_of", "respond_to", "present", "file_exists", "path_exists", "path_exist", "directory_exists", "const_defined", "template") and not refuted:
        return "EXISTENCE", None
    if word in ("equal", "same", "eql") and len(code) > 1:
        if refuted and "nil" in code[:2]:
            return "EXISTENCE", None
        if raw[0] == raw[1] and not refuted:
            return ("DETERMINISM", None) if re.search(r"[(.]", code[0]) else ("VALUE", "TAUTOLOGY" if re.fullmatch(r"[\d.]+|:\w+|\"\s*\"|nil|true|false", code[0]) else None)
        if any(_STATUS.search(a) and _CODE.match(b) for a, b in (code[:2], code[1::-1])):
            return "STATUS_ONLY", None
    if word == "predicate" and len(code) > 1 and (asked := re.fullmatch(r":(\w+)\?", code[1])):
        return _asked(asked[1], code[0], not refuted), None
    if word == "operator" and len(code) > 2 and refuted and code[2] == "nil":
        return "EXISTENCE", None
    return ("VALUE" if word in _KNOWN else "HELPER"), None


_KNOWN = frozenset("equal same eql match matches includes include in_delta in_epsilon operator predicate output silent throws throw instance_of kind_of respond_to present path_exists path_exist difference "
                   "changes select css_select dom_equal redirected_to template recognizes generates routing boolean compare const_defined alias_method block all all_ include? cookies text button field link "
                   "selector css xpath content current_path title checked_field queries queries_count query valid_json xml_equal match_array nothing_thrown send not_send no_match".split())
_MUST_NAMES = {"be": "", "equal": "equal", "be_nil": "nil", "be_empty": "empty", "be_kind_of": "kind_of", "be_instance_of": "instance_of", "respond_to": "respond_to", "raise": "raises", "be_same_as": "same"}


def _checks(source: Source, helpers: set[str]) -> list[Check]:
    out, code = [], source.code

    def add(start: int, end: int, found: tuple[str, str | None]) -> None:
        out.append(Check(start, end, found[0], surface(found[0]), text(source, start, end), found[1]))

    for call in _EXPECT.finditer(code):
        opens = re.compile(r"[ \t]*(?=\(|\{|do\b)").match(code, call.end())
        end = call.end() if call["kind"] == "is_expected" else source.end(opens.end()) if opens else None
        if end is None:
            continue
        subject = next(iter(source.split(opens.end() + 1, end - 1)), (end, end)) if opens and code[opens.end()] == "(" else (call.start(), end)
        if link := _TO.match(code, end):
            stop = statement(source, link.end())
            add(call.start(), stop, _matcher(source, (link.end(), link.end() + len(code[link.end():stop].rstrip())), subject, link["to"] != "to"))
    for call in _WRAPPED.finditer(code):  # `shown.to eq 3`, where `shown` is an `expect(…)`
        link = _TO.match(code, call.end())
        stop = statement(source, link.end())
        if call["name"] != "is_expected" and re.match(r"\(?(?:receive|raise_error|be|eq|eql|equal|match|include|output|change|have|contain|start|end|all|throw|yield)(?:_\w+)?\b", code[link.end():stop]):
            add(call.start("name"), stop, _matcher(source, (link.end(), link.end() + len(code[link.end():stop].rstrip())), (call.start("name"), call.end()), link["to"] != "to"))
    for call in _SHOULD.finditer(code):
        start = code.rfind("\n", 0, call.start()) + 1
        start += len(code[start:]) - len(code[start:].lstrip())
        stop = statement(source, call.end())
        if call["dot"] or re.search(r"[{\n;]\s*\Z|\bdo\s*\Z", code[:call.start()][-60:]) and not re.match(r"\"", code[call.end():]):
            subject = (start, call.start()) if call["dot"] else (call.start(), call.start())
            add(max(start, 0) if call["dot"] else call.start(), stop, _matcher(source, (call.end(), call.end() + len(code[call.end():stop].rstrip())), subject, bool(call["no"])))
    for call in _MUST.finditer(code):
        start = code.rfind("\n", 0, call.start()) + 1
        start = max(start + len(code[start:call.start()]) - len(code[start:call.start()].lstrip()), max(code.rfind(m, start, call.start()) + 1 for m in (";", " do ")))
        before = code[start:call.start()].rstrip()
        wrapped = re.match(r"(?:_|value|expect)\s*(?=\()", before)
        subject = (start + wrapped.end() + 1, start + len(before) - 1) if wrapped and source.end(start + wrapped.end()) == start + len(before) else (start, start + len(before))
        args, end, _ = _arguments(source, call.end())
        word = call["name"].partition("_")[2]
        name = ("assert" if call["kind"] == "must" else "refute") + (f"_{n}" if (n := _MUST_NAMES.get(word, "match")) else "")
        if word == "be" and args:
            name += "_predicate" if len(args) == 1 else "_operator"
        around = [subject, *args] if word == "be" else args if word == "raise" else [*args[:1], subject] if word in ("equal", "be_same_as") else [subject]
        add(start, end, _assertion(source, name, around, [text(source, *a) for a in around]))
    for call in _ASSERT.finditer(code):
        name = call["name"]
        if re.search(r"\b(?:def|alias|alias_method|undef)\s+:?\Z", code[max(0, call.start() - 20):call.start()]):
            continue
        args, end, _ = _arguments(source, call.end())
        if name == "fail" and args and re.match(r"[A-Z]", code[args[0][0]]):
            continue  # it raises an error of the product
        add(call.start(), end, ("HELPER", None) if name in helpers else _assertion(source, name, args, [text(source, *a) for a in args]))
    for call in _LIBRARY.finditer(code):  # `expect_offense(…)` of a gem
        if not re.search(r"\bdef\s+\Z", code[max(0, call.start() - 8):call.start()]):
            add(call.start(), statement(source, call.end()), ("HELPER", None))
    for call in _MOCKED.finditer(code):
        add(call.start(), statement(source, call.end()), ("INTERACTION", None))
    return outermost(out)


def _branches(source: Source, body: tuple[int, int], given: frozenset[str]) -> list[tuple[tuple[int, int], int | None]]:
    out, code = [], source.code
    for found in _BRANCH.finditer(code, *body):
        end = source.end(found.start())
        line = code.find("\n", found.end())
        if given & set(re.findall(r"\w+", code[found.end():line if line >= 0 else body[1]])):
            continue  # a condition on what the loop gives chooses the case
        if end is None:  # `expect(fee).to eq 3 if ready?`
            start = max(code.rfind("\n", 0, found.start()) + 1, body[0])
            start = max([start, *(m.start() for m in _OPEN.finditer(code, start, found.start()) if (source.end(m.start()) or 0) > found.start())])
            out.append(((start, found.start()), None))
        elif found["kind"] != "case":
            other = next(source.outside(re.compile(r"(?<![\w.:@$])(?:else|elsif)\b(?!:)"), found.end(), end), None)
            out.append(((found.start(), end), other.end() if other else None))
    for found in _RESCUE.finditer(code, *body):
        opened = [(a, b) for a, b in source.pairs.items() if a < found.start() < b and code.startswith(("begin", "do", "def"), a)]
        end = min((b for _, b in opened), default=body[1])
        begun = max((a for a, _ in opened), default=body[0])
        if re.search(r"(?m)^\s*(?:raise|fail|flunk)\b(?!\s+[A-Z])", code[max(begun, body[0]):found.start()]):
            continue  # not to raise is a failure
        if not re.search(r"(?<![\w.:@$])(?:else|ensure)\b", code[found.end():end]) and code[max(begun, code.rfind("\n", 0, found.start()) + 1):found.start()].strip(" \t;") == "":
            out.append(((found.start(), end), None))
    return out


def _swallowed(source: Source, body: tuple[int, int], checks: list[Check]) -> bool:
    """Every check is where an empty `rescue Exception` drops its failure, or nothing is checked and any error is dropped."""
    for found in _RESCUE.finditer(source.code, *body):
        rest = source.code[found.end() - 1:body[1]].strip()
        if rest and not re.match(r"end\b|(?:nil\s+)?end\b", rest):
            continue
        kinds = {k.strip().rpartition("::")[2] for k in found["kinds"].split(",") if k.strip()}
        if not checks and (not kinds or kinds & _BROAD) or checks and "Exception" in kinds and all(c.end <= found.start() for c in checks):
            return True
    return False


# --- the project -----------------------------------------------------------------------------------------------------

def is_test_file(rel: str) -> bool:
    name = rel.rpartition("/")[2]
    return name.endswith((".rb",)) and bool(_FOLDERS & set(rel.split("/")[:-1]) or name.endswith(("_spec.rb", "_test.rb")) or name.startswith("test_"))


def sources(root: Path) -> list[Path]:
    from .test_facts import _walk

    return [p for p in _walk(root, lambda p: p.suffix == ".rb" and is_test_file(p.relative_to(root).as_posix())) if "vendor" not in p.relative_to(root).parts]


def _is_of_tests(name: str, bases: dict[str, str]) -> bool:
    seen: set[str] = set()
    while name not in seen:
        seen.add(name)
        base = bases.get(name) or bases.get(name.rpartition("::")[2])
        if base is None:
            return False
        if _TEST_BASE.search(base):
            return True
        name = base
    return False


def ruby_facts(root: str | Path) -> list[TestFacts]:
    root = Path(root)
    files = [parse(p.read_text(encoding="utf-8", errors="replace"), p.relative_to(root).as_posix()) for p in sources(root)]
    bases = {k: v for f in files for name, v in f.bases.items() for k in (name, name.rpartition("::")[2])}
    for file in files:
        file.tests = [t for t in file.tests if "#test_" not in t.name or t.name.partition("#")[0] not in file.bases or _is_of_tests(t.name.partition("#")[0], bases)]
        plain = {m["name"] for m in _CLASS.finditer(file.source.code) if m["kind"] == "class" and not m["base"]}
        file.tests = [t for t in file.tests if not (t.short.startswith("test_") and t.name.partition("#")[0].rpartition("::")[2] in plain)]
    if not any(f.tests for f in files):
        return []
    given = [(bool(file.tests), [(name, any(body[0] <= c.start < body[1] and c.oracle != "GUARD" for c in checks), file.source.code[slice(*body)])
                                 for name, body in file.helpers if name not in ("setup", "teardown", "initialize")])
             for file in files for checks in [_checks(file.source, set())]]
    out = []
    for file, helpers in zip(files, helpers_of(given, _CALLED)):
        source, checks = file.source, _checks(file.source, helpers) if file.tests else []
        for test in file.tests:
            own = [c for c in checks if test.body[0] <= c.start < test.body[1]]
            after = [c for of, body in file.after if of[0] <= test.body[0] < of[1] for c in checks if body[0] <= c.start < body[1]]
            called = [Check(m.start(), end, "HELPER", "RETURN", text(source, m.start(), end))
                      for m in _CALL.finditer(source.code, *test.body)
                      if m["name"] in helpers and not any(c.start <= m.start() < c.end for c in own) and not re.match(r":(?!:)|\s*=(?![=~])", source.code[m.end():m.end() + 4])
                      for end in [next((c.start for c in own if m.end() <= c.start < statement(source, m.end())), statement(source, m.end()))]]
            mine, smells = outermost([*own, *called]), []
            if not after and _swallowed(source, test.body, mine):
                smells.append("SWALLOWED_EXCEPTION")
            if not after and may_not_run(mine, _branches(source, test.body, test.given)):
                smells.append("CONDITIONAL_ASSERTION")
            out.append(fact(WORDS, source, test.body, f"{file.rel}::{test.name}", file.rel, test.short, [*mine, *after], smells, (), test.level, shared=test.shared))
    return sorted(out, key=lambda f: f.path)
