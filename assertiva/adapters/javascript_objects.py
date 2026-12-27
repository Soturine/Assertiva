"""Which calls of a JavaScript or TypeScript test reach a check written elsewhere: a function, a method of a page object,
a member of a group of helpers, in the test file or in the test-support files it imports (``javascript_imports``). What a function returns is read from its `return`, or from the type it declares. Lexical, like the
reader that uses it: a value whose origin the code does not name (an element of an array) is not followed."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from .javascript_imports import named_file
from .test_facts import (ANY_OBJECT, CHAIN, PAREN, _TEST_DIRS, _arguments, _block, _innermost_block, _js_assertion, _js_clause, _js_functions, _js_imports,
                         _js_members, _node_bindings, _node_names, _strip_strings_and_comments, _top_level_items, states_what_it_needs)

_SUPPORT_DIRS = _TEST_DIRS | {"testing", "e2e", "cypress", "__helpers__", "test-utils", "test-helpers"}
_LIBRARY = re.compile(r"(?:\bfrom|\brequire\()\s*[\"'](?:@playwright/test|@jest/globals|vitest|chai|cypress)[\"']")
_FROM = re.compile(r"\bexport\s*(?P<names>\{[^}]*\}|\*(?:\s*as\s+(?P<alias>[\w$]+))?)\s*from\s*(?P<q>[\"'])(?P<spec>[^\"']*)(?P=q)")
_CLASS = re.compile(r"(?<![\w$.])class\b(?:\s+(?!extends\b)(?P<name>[\w$]+))?\s*(?:<[^{]*?>)?\s*(?:extends\s+(?P<base>[\w$.]+)[^{(]*?)?"
                    r"(?:\bimplements\b[^{]*)?(?=\{)")
_DECLARED = re.compile(r"\b(?:const|let|var)\s+(?P<bound>\{[^}]*\}|[\w$]+)\s*(?::[^=;\n]+)?=(?![=>])\s*")
_TYPE = r"(?P<type>[\w$.]+)(?:<[^=;()]*>)?(?:\s*\|\s*(?:undefined|null))*\s*"
_TYPED = re.compile(rf"\b(?:const|let|var)\s+(?P<name>[\w$]+)\s*!?:\s*{_TYPE}(?=[=;,\n)])")
_FIELD = re.compile(r"(?m)^\s*(?:(?:private|public|protected|readonly|declare|override)\s+)*(?P<name>#?[\w$]+)\s*[!?]?"
                    rf"(?::\s*{_TYPE})?(?:(?P<given>=)(?![=>])\s*|;|$)")
_PROPERTY = re.compile(rf"\b(?:private|public|protected|readonly)\s+(?P<name>[\w$]+)\s*[!?]?:\s*{_TYPE}(?=[,)=])")

# a check whose origin the code does not say is known by its name, as in the Python reader; these check types only
_NAMED = re.compile(r"(?<![\w$])(?!assert(?:Type|TypeOf|Never)\b)assert[A-Z][\w$]*(?=\s*\()")
_WORD = re.compile(r"[\w$]+")
_DEEP = 20  # functions that return what another one does, one after the other: nobody writes more
_MOST = 8  # classes one object may be of: past that, the code says nothing useful about it
_CALLED = r"[^\S\n]*(?:<[^()=;]*?>[^\S\n]*)?(?P<call>\()?"
_NAME, _MEMBER = re.compile(rf"(?P<name>[\w$]+){_CALLED}"), re.compile(rf"!?\s*\??\.\s*(?P<name>#?[\w$]+){_CALLED}")
_RETURNED = re.compile(r"\s*:\s*(?:Promise\s*<\s*)?(?P<type>[\w$.]+)")
_FUNCTION_BLOCK = re.compile(r"(?:=>|(?P<head>\))\s*(?::[^{};=()]*)?)\s*$")


@dataclass(eq=False)
class Function:
    """A function or a method; ``checks`` once it is known to assert, directly or through another."""

    lazy: bool
    span: tuple[int, int]
    home: object
    name: str = ""
    parameters: str = ""
    this: dict = field(default_factory=dict)
    result: str | None = None  # the type it declares
    checks: bool = False
    calls: list["Function"] = field(default_factory=list)
    each: tuple["Function", ...] = ()  # one method of objects of different classes: which one runs is not known

    def asserts(self) -> bool:
        return all(f.asserts() for f in self.each) if self.each else self.checks


@dataclass(eq=False)
class _Class:
    name: str
    span: tuple[int, int]
    home: object
    base: str | None
    parent: "_Class | None" = None
    methods: dict[str, Function] = field(default_factory=dict)
    statics: dict[str, Function] = field(default_factory=dict)
    fields: dict[str, object] = field(default_factory=dict)
    parts: tuple["_Class", ...] = ()  # the classes an object may be of, when the code leaves that open

    def all(self, kind: str) -> dict:
        lineage, here = [], self
        while here is not None and here not in lineage:
            lineage.append(here)
            here = here.parent
        return {name: value for owner in reversed(lineage) for name, value in getattr(owner, kind).items()}


@dataclass(eq=False)
class _Object:
    of: _Class


class _Space(dict):
    """Names that belong together: an object literal, or what a module exports."""

    span, home = (0, 0), None


@dataclass(eq=False)
class _Later:
    """An expression that needs what a function returns: read once the names of the file are, or in the code that uses it."""

    home: "Module"
    position: int
    part: str | None = None  # `const { cart } = await setup()`
    assigned: bool = False  # `cart = await setup()`, for a variable declared elsewhere, whose declaration may say more
    busy: bool = False


class _Fixtures(dict):
    """What `test.extend({...})` hands to a test that asks for it by name."""


def settle(functions) -> None:
    """Marks every function that asserts through another."""
    changed = True
    while changed:
        changed = False
        for f in functions:
            if not f.checks and any(c.asserts() for c in f.calls):
                f.checks = changed = True


def _reach(at: str, value, words: set[str], depth: int = 0):
    """(pattern of a call, the function it reaches) for what a name stands for, among the words the code has."""
    if isinstance(value, Function):
        yield from _called(rf"(?<!function ){at}", value, None, words, depth)
    elif isinstance(value, _Class):
        made = rf"new\s+{at}\s*(?:<[^()]*?>\s*)?{PAREN}{CHAIN}?"
        for start, functions, on in ((at, value.all("statics"), None), (made, value.all("methods"), _Object(value))):
            for name, f in functions.items():
                if name in words:
                    yield from _called(rf"{start}\s*[?!]?\.\s*{re.escape(name)}", f, on, words, depth)
    elif isinstance(value, _Object):
        for name, f in value.of.all("methods").items():
            if name.lstrip("#") in words:
                yield from _called(rf"{at}{CHAIN}?\s*[?!]?\.\s*{re.escape(name)}", f, value, words, depth)
        yield from _inside(at, value.of.all("fields"), words, depth)
    elif isinstance(value, _Space):
        yield from _inside(at, value, words, depth)


def _called(at: str, f: Function, on: "_Object | None", words: set[str], depth: int):
    """A call, and those made on what it returns: `createCart().expectTotal(3)`, `(await cart.checkout()).expectDone()`."""
    yield at, f
    made = f.home.returned(f, on) if depth < 3 else None
    if made is not None and not (on and isinstance(made, _Object) and made.of is on.of):
        yield from _reach(rf"(?:{at}\s*{PAREN}|\(\s*await\s+{at}\s*{PAREN}\s*\))", made, words, depth + 1)


def _inside(at: str, values: dict, words: set[str], depth: int):
    for name, value in values.items() if depth < 3 else ():
        if name.lstrip("#") in words:
            yield from _reach(rf"{at}\s*[?!]?\.\s*{re.escape(name)}", value, words, depth + 1)


class Module:
    """One file: the names it declares or imports, and which of its functions assert."""

    def __init__(self, path: Path, root: Path, cache: dict, text: str | None = None):
        cache[path] = self  # a file that imports itself through another sees what is known so far
        self.path, self.root, self.cache, self.exports = path, root, cache, _Space()
        if text is None:
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                text = ""
        self.text, self.clean, self.blocks = text, _strip_strings_and_comments(text), []
        self.whole = (0, len(self.clean))
        self.bindings = _node_bindings(self.clean, _js_imports(text, self.clean), self.blocks)
        self.entries: dict[str, list[tuple]] = {}
        self.functions: list[Function] = []
        self.depth = 0  # how many expressions are being read, one inside another
        self.ready, self.known, self.results = False, {}, {}  # whether the names are read; values by position; what functions return
        self.later: list[tuple[dict, str, dict]] = []  # (a group or the fields of a class, the name, what `this` is) to read at the end
        self.classes: dict[int, _Class] = {}
        self.fixtures: list[tuple[_Fixtures, str, int, tuple[int, int]]] = []
        self.used = _Fixtures()  # `test.use({...})`: for every test of the file
        for m in re.finditer(r"\btest\s*\.\s*use\s*\((?=\s*\{)", self.clean):
            given = _arguments(self.clean, m.end() - 1)
            if given:
                self.fixtures.append((self.used, "", m.start(), given[0][0]))
        self._read_names()
        self._read_members()
        self._read_returned()
        self._read_fixtures()
        self._read_exports()
        for f in self.functions:  # what a function returns may be read only now, and hold functions
            start, end = f.span
            code = self._own_code(f)
            assertion = _js_assertion(_node_names(self.bindings, start, end))
            owner, body = self._around(f)
            f.checks = bool(assertion.search(code, start, end)) and not states_what_it_needs(
                code, f.span, f.name, set(self._parameters(f.parameters, start)), owner, assertion, body)
            if not f.checks:
                f.calls = [g for pattern, g in self.reached(f.span, f.parameters, f.this)
                           if re.compile(rf"(?<![\w.$]){pattern}\s*\(").search(code, start, end)]
        settle(self.functions)

    def _around(self, f: Function) -> tuple[str | None, str]:
        """The name of the class a function belongs to ("" for an object without one, None for a plain function), and its code."""
        if "this" not in f.this:
            return None, ""
        of = getattr(f.this["this"], "of", None)
        return (of.name, self.clean[slice(*of.span)]) if of is not None and of.home is self else (getattr(of, "name", ""), "")

    def _own_code(self, f: Function) -> str:
        """The code of the file without the functions that ``f`` only hands back: `return { expectTotal(n) { … } }` checks
        nothing until somebody calls it."""
        made, code = self.returned(f), self.clean
        held = made.values() if isinstance(made, _Space) else made.of.all("methods").values() if isinstance(made, _Object) else (made,)
        for g in held:
            if isinstance(g, Function) and g.home is self and f.span[0] <= g.span[0] < g.span[1] <= f.span[1] and g is not f:
                low, high = g.span
                without = code[:low] + re.sub(r"[^\n]", " ", code[low:high]) + code[high:]
                if not re.compile(rf"(?<![\w$.])(?<!function ){re.escape(g.name)}\s*\(").search(without, *f.span) or isinstance(made, _Space) and made.span[0] <= low < made.span[1]:
                    code = without
        return code

    # what the names of the file stand for

    def _add(self, name: str, position: int, value, block: tuple[int, int] | None = None) -> None:
        self.entries.setdefault(name, []).append((position, block or _innermost_block(self.clean, self.blocks, position), value))

    def lookup(self, name: str, start: int, end: int):
        """What a name is for one piece of the file: what it declares itself, or else the closest declaration around it."""
        found = self.entries.get(name, ())
        inside = [e for e in found if start <= e[0] < end]
        around = [e for e in found if e[1][0] <= start and end <= e[1][1]]
        return inside[-1][2] if inside else max(around, key=lambda e: (e[1][0], e[0]))[2] if around else None

    def _dotted(self, name: str, position: int, given: dict | None = None):
        first, *rest = name.split(".")
        value = given[first] if given and first in given else self.lookup(first, position, position + 1)
        value = self._now(value, given)
        for part in rest:
            value = self._member(value, part)
        return value

    def _member(self, value, name: str):
        if isinstance(value, _Space):
            return self._now(value.get(name))
        if isinstance(value, _Object):
            return self._now(value.of.all("fields").get(name) or value.of.all("methods").get(name))
        return value.all("statics").get(name) if isinstance(value, _Class) else None

    def _now(self, value, given: dict | None = None):
        """A value that waited for what a function returns; ``given`` is what the code around it was handed, by name."""
        if not isinstance(value, _Later):
            return value
        if value.busy or not value.home.ready:
            return None
        value.busy = True  # `const cart = open(cart)`
        found = value.home._value(value.position, given)
        value.busy = False
        return self._member(found, value.part) if value.part and isinstance(found, _Space) else None if value.part else found

    def returned(self, f: Function, on: "_Object | None" = None):
        """What a call of ``f`` gives, on the object it is called on: the one value its `return`s name, or its type."""
        if f.each:
            if ("returned", id(f)) not in self.cache:
                self.cache["returned", id(f)] = None  # a method that returns itself through another
                self.cache["returned", id(f)] = self._either([g.home.returned(g) for g in f.each])
            return self.cache["returned", id(f)]
        if f.home is not self:
            return f.home.returned(f, on)
        on = on or f.this.get("this")
        key = (id(f), id(on.of) if isinstance(on, _Object) else 0)
        if not self.ready or key in self.results:
            return self.results.get(key)
        self.results[key] = None  # a function that returns itself through another
        start, end = f.span
        given = {**self._parameters(f.parameters, start), "this": on}
        if self.clean[start:start + 1] == "{":
            starts = [m.end() for m in re.compile(r"(?<![\w$.])return\b(?=[^\S\n]*[^\s;}])").finditer(self.clean, start, end)
                      if self._returns_from(m.start(), start)]
        else:
            starts = [start]
        either = self._either([self._value(at, given) for first in starts for at in self._branches(first)])
        if either is not None:
            self.results[key] = either
        elif f.result and isinstance(of := self._dotted(f.result, start), _Class):
            self.results[key] = _Object(of)
        return self.results[key]

    def _either(self, found: list):
        """The one value several places name; for objects of different classes, an object with the methods of all of them:
        a call checks when it does in every class that has the method."""
        distinct = {id(v.of) if isinstance(v, _Object) else id(v): v for v in found if v is not None}
        if len(distinct) < 2 or not all(isinstance(v, _Object) for v in distinct.values()):
            return next(iter(distinct.values())) if len(distinct) == 1 else None
        parts = {id(c): c for v in distinct.values() for c in v.of.parts or (v.of,)}
        if len(parts) > _MOST:
            return None
        key = ("either", *sorted(parts))
        if key not in self.cache:
            held = [c.all("methods") for c in parts.values()]
            made = _Class(" | ".join(c.name for c in parts.values()), (0, 0), self, None, parts=tuple(parts.values()))
            for name in dict.fromkeys(n for methods in held for n in methods):
                each = tuple(methods[name] for methods in held if name in methods)
                made.methods[name] = each[0] if len(each) == 1 else Function(any(f.lazy for f in each), (0, 0), self, name, each=each)
            self.cache[key] = _Object(made)
        return self.cache[key]

    def _branches(self, at: int, depth: int = 0) -> list[int]:
        """Where each value of `small ? new Phone() : new Desk()` starts; ``at`` itself when there is no such choice."""
        clean, choice, inside = self.clean, None, 0
        at += len(clean[at:at + 200]) - len(clean[at:at + 200].lstrip())
        for i in range(at, min(len(clean), at + 2000)):
            ch = clean[i]
            if ch in "([{":
                inside += 1
            elif ch in ")]}":
                inside -= 1
                if inside < 0:
                    break
            elif inside:
                continue
            elif ch in ";," or clean.startswith("=>", i) or ch == "\n" and clean[i:i + 200].lstrip()[:1] not in ("?", ":", "."):
                break
            elif ch == "?" and clean[i + 1:i + 2] not in (".", "?") and clean[i - 1] != "?" and depth < 5:
                choice = i
                break
        if choice is None:
            return [at]
        nested = 0
        for i in range(choice + 1, min(len(clean), choice + 2000)):
            ch = clean[i]
            inside += {"(": 1, "[": 1, "{": 1, ")": -1, "]": -1, "}": -1}.get(ch, 0)
            if inside < 0 or not inside and ch == ";":
                break
            if not inside and ch in "?:":
                nested += 1 if ch == "?" and clean[i + 1:i + 2] not in (".", "?") and clean[i - 1] != "?" else -1 if ch == ":" else 0
                if nested < 0:
                    return [*self._branches(choice + 1, depth + 1), *self._branches(i + 1, depth + 1)]
        return [at]

    def _returns_from(self, position: int, start: int) -> bool:
        """Whether the closest function around ``position`` is the one whose body starts at ``start``."""
        _innermost_block(self.clean, self.blocks, position)
        for low, _ in sorted((b for b in self.blocks if start <= b[0] <= position < b[1]), reverse=True):
            head = _FUNCTION_BLOCK.search(self.clean, max(0, low - 200), low) if low != start else None
            if low == start:
                return True
            if head and not (head.group("head") and self._is_control(head.start("head"))):
                return False
        return False

    def _is_control(self, close: int) -> bool:
        """Whether the parenthesis that closes at ``close`` belongs to `if`, `for`, `while`, `switch`, `catch` or `with`."""
        depth = 0
        for i in range(close, -1, -1):
            depth += {")": 1, "(": -1}.get(self.clean[i], 0)
            if depth == 0:
                return bool(re.search(r"\b(?:if|for|while|switch|catch|with|await)\s*$", self.clean[max(0, i - 12):i]))
        return False

    def _expression(self, at: int, given: dict | None):
        """(what `createCart()`, `cart.checkout()`, `(await setup()).cart` or `new CartPage(page).open()` is, where it ends,
        whether an object made on the spot starts it: the methods of a page object return the object)."""
        if self.depth > _DEEP:
            return None, at, False
        self.depth += 1
        found = self._read_expression(at, given)
        self.depth -= 1
        return found

    def _read_expression(self, at: int, given: dict | None):
        clean = self.clean
        at = re.compile(r"\s*(?:await\s+)?").match(clean, at).end()
        if clean[at:at + 1] == "(":
            found = _arguments(clean, at)
            if found is None or clean[found[1]:].lstrip()[:2] == "=>":
                return None, at, False
            value, _, made = self._expression(at + 1, given)
            end = found[1]
        elif new := re.compile(r"new\s+([\w$.]+)\s*(?:<[^()]*?>\s*)?(?P<call>\()?").match(clean, at):
            of, made = self._dotted(new.group(1), at, given), True
            value = _Object(of) if isinstance(of, _Class) else None
            end = (_arguments(clean, new.start("call")) or (None, new.end()))[1] if new.group("call") else new.end()
        elif name := _NAME.match(clean, at):
            value, made, end = self._dotted(name.group("name"), at, given), False, name.end("name")
            if name.group("call"):
                value, end = self._call(value, None, name.start("call"))
        else:
            return None, at, False
        while member := _MEMBER.match(clean, end):
            on, value, end = value, self._member(value, member.group("name")), member.end("name")
            if member.group("call"):
                value, end = self._call(value, on if isinstance(on, _Object) else None, member.start("call"))
                value = on if value is None and made else value
            else:
                made = False
        if typed := re.compile(r"[^\S\n]+as\s+([\w$.]+)").match(clean, end):
            of = self._dotted(typed.group(1), at)
            value, end = _Object(of) if isinstance(of, _Class) else value, typed.end()
        return value, end, made

    def _call(self, f, on: "_Object | None", opening: int):
        found = _arguments(self.clean, opening)
        return self.returned(f, on) if isinstance(f, Function) else None, found[1] if found else len(self.clean)

    def _value(self, position: int, given: dict | None = None):
        """What the expression at ``position`` is, when it says so. ``given``: what the code around it was handed, by name."""
        clean = self.clean
        at = re.compile(r"\s*(?:await\s+)?(?:Object\.freeze\(\s*)?").match(clean, position).end()
        if boxed := re.compile(r"\(\s*(?=\{)").match(clean, at):  # `=> ({ … })`
            at = boxed.end()
        if clean[at:at + 1] == "{":
            if at not in self.known:
                self.known[at] = self._literal(at)
            return self.known[at]
        if at in self.classes:
            return self.classes[at]
        if at in self.known:
            return self.known[at]
        if extended := re.compile(r"([\w$.]+?)\s*\.\s*extend\b\s*").match(clean, at):
            opening = _after_generics(clean, extended.end())
            items = _arguments(clean, opening) if clean[opening:opening + 1] == "(" else None
            if items and items[0] and clean[slice(*items[0][0])].lstrip()[:1] == "{":
                out = self.known[at] = _Fixtures()
                self.fixtures.append((out, extended.group(1), at, items[0][0]))
                return out
            return None
        if named := re.compile(r"(?:async\s+)?function\s+(?P<name>[\w$]+)\s*(?=\()").match(clean, at):
            return self._dotted(named.group("name"), at)
        value, end, made = self._expression(at, given)
        if not self.ready and value is None and "(" in clean[at:end]:
            return _Later(self, position)
        return value if made or re.compile(r"\s*(?:as\s+const\s*)?(?:[;,\n)}]|$)|\s*\n").match(clean, end) else None

    def _literal(self, opening: int) -> _Space | None:
        span = _block(self.clean, opening)
        if span is None:
            return None
        out = _Space()
        out.span, out.home = span, self
        for name, lazy, parameters, body in _js_members(self.clean, span[0] + 1, span[1] - 1):
            out[name] = self._function(name, lazy, body, parameters, {"this": out})
        for low, high in _top_level_items(self.clean, span[0] + 1, span[1] - 1):
            item = self.clean[low:high]
            if one := re.fullmatch(r"\s*(?P<all>\.\.\.)?(?P<name>[\w$.]+)\s*", item):
                value = self._dotted(one.group("name"), low)
                if one.group("all"):
                    out.update(value if isinstance(value, _Space) else {})
                elif value is not None:
                    out.setdefault(one.group("name"), value)
            elif (key := re.match(r"\s*([\w$]+)\s*:", item)) and key.group(1) not in out:
                value = self._value(low + key.end())
                if value is not None:
                    out[key.group(1)] = value
                    self.later += [(out, key.group(1), {})] if isinstance(value, _Later) else []
        return out

    def _function(self, name: str, lazy: bool, span: tuple[int, int], parameters: tuple[int, int], this: dict) -> Function:
        typed = _RETURNED.match(self.clean, parameters[1] + 1, span[0]) if parameters[1] else None
        f = Function(lazy, span, self, name, self.clean[slice(*parameters)], this, typed and typed.group("type"))
        self.functions.append(f)
        return f

    def _read_names(self) -> None:
        clean = self.clean
        taken = set()
        for position, module, pairs in _js_imports(self.text, clean, types=True):
            exported = self._module(module)
            if exported is not None:
                taken.add(position)
                for imported, local in pairs:
                    value = exported.get("=", exported) if imported == "*" else exported.get(imported.removeprefix("type ").strip())
                    self._add(local.removeprefix("type ").strip(), position, value, self.whole)
        for position, name, lazy, span in _js_functions(clean):
            taken.add(position)
            opening = clean.find("(", position, span[0])
            found = _arguments(clean, opening) if opening >= 0 else None
            self._add(name, position, self._function(name, lazy, span, (opening + 1, found[1] - 1) if found else (0, 0), {}))
        for m in _CLASS.finditer(clean):
            span = _block(clean, m.end())
            if span is None:
                continue
            made = self.classes[m.start()] = _Class(m.group("name") or "", span, self, m.group("base"))
            if m.group("name"):
                self._add(m.group("name"), m.start(), made)
        for m in _DECLARED.finditer(clean):  # in source order: a name given here can be used by the next line
            if m.start() in taken:
                continue
            value = self._value(m.end())
            for imported, local in _js_clause(m.group("bound")) if value is not None else ():
                found = (value if imported == "default" else value.get(imported) if isinstance(value, _Space) else
                         _Later(self, m.end(), imported) if isinstance(value, _Later) else None)
                if found is not None:
                    taken.add(m.start())
                    self._add(local, m.start(), found)
        for m in _TYPED.finditer(clean):
            of = self._dotted(m.group("type"), m.start()) if m.start() not in taken else None
            if isinstance(of, _Class):
                taken.add(m.start())
                self._add(m.group("name"), m.start(), _Object(of))
        variables: dict[str, list[int]] = {}
        for m in re.finditer(r"\b(?:let|var)\s+([\w$]+)", clean):
            variables.setdefault(m.group(1), []).append(m.start())
        for m in re.finditer(r"(?<![\w$.])(?P<name>[\w$]+)\s*=\s*(?=(?:await\s+)?[\w$.]+\s*[\w$.]*\s*[(<])", clean) if variables else ():
            if m.group("name") not in variables or re.search(r"\b(?:const|let|var)\s+$", clean[max(0, m.start() - 8):m.start()]):
                continue
            declared = [_innermost_block(clean, self.blocks, d) for d in variables[m.group("name")]]
            around = [b for b in declared if b[0] <= m.start() < b[1]]
            value = self._value(m.end()) if around else None
            if isinstance(value, _Later):
                value.assigned = True
            if value is not None:  # `cart = new CartPage(page)` before each test: the block is the one that declares it
                self._add(m.group("name"), m.start(), value, max(around))
        for m in re.finditer(r"\b(?:const|let|var)\s+(?P<bound>\{[^}]*\}|\[[^\]]*\]|[\w$]+)", clean) if self.entries else ():
            if m.start() not in taken:
                for local in set(_WORD.findall(m.group("bound"))) & self.entries.keys():
                    self._add(local, m.start(), None)
        for found in self.entries.values():
            found.sort(key=lambda e: e[0])

    def _read_members(self) -> None:
        clean = self.clean
        for position, made in self.classes.items():
            parent = self._dotted(made.base, position) if made.base else None
            made.parent = parent if isinstance(parent, _Class) else None
            start, end = made.span
            this, own = {"this": _Object(made), "super": _Object(made.parent) if made.parent else None}, {"this": made}
            for name, lazy, parameters, body in _js_members(clean, start + 1, end - 1):
                static = re.search(rf"\bstatic\s+(?:async\s+)?{re.escape(name)}\s*(?:<[^()]*>)?\s*(?:[:=][^;{{}}]*)?\(?$", clean[start:parameters[0]])
                f = self._function(name, lazy, body, parameters, own if static else this)
                (made.statics if static else made.methods)[name] = f
            for m in [*re.finditer(r"\bthis\.(?P<name>#?[\w$]+)\s*(?P<given>=)(?![=>])\s*", clean[start:end]), *_FIELD.finditer(clean[start:end]),
                      *_PROPERTY.finditer(clean[start:end])]:
                typed = self._dotted(m.group("type"), position) if m.groupdict().get("type") else None
                value = _Object(typed) if isinstance(typed, _Class) else self._value(start + m.end()) if m.groupdict().get("given") else None
                if isinstance(value, (_Object, _Space, _Later)) and m.group("name") not in made.methods:
                    if not isinstance(value, _Later) or m.group("name") not in made.fields:
                        made.fields[m.group("name")] = value
                    self.later += [(made.fields, m.group("name"), this)] if isinstance(value, _Later) else []

    def _read_returned(self) -> None:
        """Reads what waited for the functions of the file to be known. What is still unknown may depend on what the code
        that holds it is handed, and stays for ``reached``."""
        self.ready = True
        for held, name, this in self.later:
            value = self._now(held.get(name), this)
            if value is None:
                held.pop(name, None)
            else:
                held[name] = value
        for assigned in (True, False):
            for found in self.entries.values():
                for i, (at, block, value) in reversed([*enumerate(found)]):
                    if isinstance(value, _Later) and value.home is self and value.assigned == assigned:
                        known = self._now(value)
                        if known is not None:
                            found[i] = (at, block, known)
                        elif assigned:
                            del found[i]

    def _read_fixtures(self) -> None:
        clean = self.clean
        for out, base, position, (low, high) in self.fixtures:
            inherited = self._dotted(base, position)
            out.update(inherited if out is not self.used and isinstance(inherited, _Fixtures) else {})
            opening = clean.index("{", low)
            for a, b in _top_level_items(clean, opening + 1, clean.rindex("}", low, high)):
                key = re.match(r"\s*(?:async\s+)?([\w$]+)\s*[:(]", clean[a:b])
                use = re.search(r",\s*([\w$]+)\s*(?::[^)]*)?\)\s*(?:=>|\{)", clean[a:b])
                handed = use and re.search(rf"(?<![\w$.]){re.escape(use.group(1))}\s*\(", clean[a + use.end():b])
                if key and handed:
                    value = self._value(a + use.end() + handed.end())
                    if value is not None:
                        out[key.group(1)] = value

    # what the file offers another

    def _module(self, spec: str) -> _Space | None:
        path = support_file(self.path.parent, spec, self.root, self.cache)
        if path is None:
            return None
        return (self.cache.get(path) or Module(path, self.root, self.cache)).exports

    def _read_exports(self) -> None:
        clean, out = self.clean, self.exports
        for name, found in self.entries.items():
            top = [e[2] for e in found if e[1] == self.whole and not isinstance(e[2], _Later)]
            if top and top[-1] is not None:
                out[name] = top[-1]
        for m in _FROM.finditer(clean):
            offered = self._module(self.text[m.start("spec"):m.end("spec")])
            if offered is None:
                continue
            if m.group("alias"):
                out[m.group("alias")] = offered
            elif m.group("names") == "*":
                out.update({k: v for k, v in offered.items() if k not in ("default", "=")})
            else:
                out.update({alias: offered[name] for name, alias in _js_clause(m.group("names")) if name in offered})
        for m in re.finditer(r"\bexport\s*(\{[^}]*\})(?!\s*from\b)", clean):
            out.update({alias: out[name] for name, alias in _js_clause(m.group(1)) if name in out})
        for m in re.finditer(r"\bexport\s+default\s+|(?<![\w$.])(?:module\.exports|exports|export(?=\s*=))(?:\.(?P<name>[\w$]+))?\s*=(?![=>])\s*", clean):
            value = self._value(m.end())
            if value is None:
                continue
            if m.group("name"):
                out[m.group("name")] = value
            elif "=" in m.group():  # `module.exports = value`: the module is the value
                out.update(value if isinstance(value, _Space) else {})
                out["="] = value
                out.setdefault("default", value)
            else:
                out["default"] = value

    # what a piece of code reaches

    def reached(self, span: tuple[int, int], parameters: str = "", this: dict | None = None, handed: dict | None = None) -> list[tuple[str, Function]]:
        """(pattern of a call, function) for each function the code of ``span`` can call by a name it has. ``handed`` is
        what a runner gives by parameter name. What the code declares itself is read in place, with the code."""
        start, end = span
        words = set(_WORD.findall(self.clean, start, end))
        given = {**self._parameters(parameters, start, handed), **(this or {})}
        names = {name: self.lookup(name, start, end) for name in words & self.entries.keys()}
        out = []
        for name, value in {**names, **given}.items():
            value = self._now(value, given)
            origin = value.of if isinstance(value, _Object) else value
            if name in words and not (name != "this" and getattr(origin, "home", None) is self and start <= origin.span[0] < end):
                out += _reach(re.escape(name), value, words)
        return out

    def _parameters(self, parameters: str, position: int, handed: dict | None = None) -> dict:
        """What the parameters of a function stand for: an object of the class a type names, or what the runner hands over."""
        out: dict = {}
        for low, high in _top_level_items(parameters, 0, len(parameters)):
            item = parameters[low:high].strip()
            if item.startswith("{"):
                out.update({local: (handed or {}).get(asked) for asked, local in _js_clause(re.sub(r"=[^,}]*", "", item))})
            elif one := re.match(rf"(?:(?:private|public|protected|readonly)\s+)*([\w$]+)\s*\??(?::\s*{_TYPE})?", item):
                typed = self._dotted(one.group("type"), position) if one.group("type") else None
                out[one.group(1)] = _Object(typed) if isinstance(typed, _Class) else None
        return out

    def helpers(self, test: str, span: tuple[int, int], parameters: str) -> dict[str, bool]:
        """Pattern of a call -> whether it is async, for the calls of a test that reach a check. ``test`` is the name of
        the function that declares it, which may hand it fixtures."""
        runner = self.lookup(test, *span)
        found = self.reached(span, parameters, handed={**(runner if isinstance(runner, _Fixtures) else {}), **self.used})
        out = {pattern: f.lazy for pattern, f in found if f.asserts()}
        for name in set(_NAMED.findall(self.clean, *span)):
            if self.lookup(name, *span) is None and not any(pattern.endswith(name) for pattern, _ in found):
                out[f"{ANY_OBJECT}{name}"] = False
        return out


def _after_generics(clean: str, position: int) -> int:
    if clean[position:position + 1] != "<":
        return position
    depth = 0
    for i in range(position, len(clean)):
        depth += {"<": 1, ">": -1 if clean[i - 1] != "=" else 0}.get(clean[i], 0)
        if depth == 0:
            return i + 1 + len(clean[i + 1:]) - len(clean[i + 1:].lstrip())
    return len(clean)


def support_file(folder: Path, spec: str, root: Path, cache: dict) -> Path | None:
    """The project's test-support file an import names, or None: a file in a test folder, one named after tests, or one
    that takes something from a test library. Product modules are not followed: a product function that asserts an
    invariant is not an oracle of the test that calls it (as in the Python reader)."""
    found = named_file(folder, spec, root, cache)
    try:
        parts = found.relative_to(root).parts if found else ()
    except ValueError:
        return None
    if not parts:
        return None
    return found if _SUPPORT_DIRS & set(parts[:-1]) or re.match(r"test|spec", parts[-1], re.I) or _uses_a_test_library(found, root, cache) else None


def _uses_a_test_library(path: Path, root: Path, cache: dict, depth: int = 0) -> bool:
    """Whether a file imports a test library, itself or through the page object it extends or hands over."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    if _LIBRARY.search(text):
        return True
    if depth > 2 or not (_FROM.search(text) or re.search(r"\bclass\s[^{]*\bextends\b", text)):
        return False
    specs = re.findall(r"(?:\bfrom|\brequire\()\s*[\"']([^\"']+)[\"']", text)
    return any(_uses_a_test_library(found, root, cache, depth + 1) for found in (named_file(path.parent, spec, root, cache) for spec in specs) if found)
