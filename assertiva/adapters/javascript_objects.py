"""Which calls of a JavaScript or TypeScript test reach a check written elsewhere: a function, a method of a page object,
a member of a group of helpers, in the test file or in the test-support files it imports. Lexical, like the reader that
uses it: a value whose origin the code does not name (what a function returns, an element of an array) is not followed."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from .test_facts import (ANY_OBJECT, CHAIN, PAREN, _TEST_DIRS, _arguments, _block, _innermost_block, _js_assertion, _js_clause, _js_functions, _js_imports,
                         _js_members, _node_bindings, _node_names, _strip_strings_and_comments, _top_level_items)

_SUFFIXES = (".js", ".mjs", ".cjs", ".jsx", ".ts", ".mts", ".cts", ".tsx")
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


@dataclass(eq=False)
class Function:
    """A function or a method; ``checks`` once it is known to assert, directly or through another."""

    lazy: bool
    span: tuple[int, int]
    home: object
    checks: bool = False
    calls: list["Function"] = field(default_factory=list)


@dataclass(eq=False)
class _Class:
    span: tuple[int, int]
    home: object
    base: str | None
    parent: "_Class | None" = None
    methods: dict[str, Function] = field(default_factory=dict)
    statics: dict[str, Function] = field(default_factory=dict)
    fields: dict[str, object] = field(default_factory=dict)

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


class _Fixtures(dict):
    """What `test.extend({...})` hands to a test that asks for it by name."""


def settle(functions) -> None:
    """Marks every function that asserts through another."""
    changed = True
    while changed:
        changed = False
        for f in functions:
            if not f.checks and any(c.checks for c in f.calls):
                f.checks = changed = True


def _reach(at: str, value, words: set[str], depth: int = 0):
    """(pattern of a call, the function it reaches) for what a name stands for, among the words the code has."""
    if isinstance(value, Function):
        yield rf"(?<!function ){at}", value
    elif isinstance(value, _Class):
        for start, functions in ((at, value.all("statics")), (rf"new\s+{at}\s*(?:<[^()]*?>\s*)?{PAREN}{CHAIN}?", value.all("methods"))):
            yield from ((rf"{start}\s*[?!]?\.\s*{re.escape(name)}", f) for name, f in functions.items() if name in words)
    elif isinstance(value, _Object):
        for name, f in value.of.all("methods").items():
            if name.lstrip("#") in words:
                yield rf"{at}{CHAIN}?\s*[?!]?\.\s*{re.escape(name)}", f
        yield from _inside(at, value.of.all("fields"), words, depth)
    elif isinstance(value, _Space):
        yield from _inside(at, value, words, depth)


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
        self.functions: list[tuple[Function, str, dict]] = []  # with its parameters and what `this` is
        self.classes: dict[int, _Class] = {}
        self.fixtures: list[tuple[_Fixtures, str, int, tuple[int, int]]] = []
        self.used = _Fixtures()  # `test.use({...})`: for every test of the file
        for m in re.finditer(r"\btest\s*\.\s*use\s*\((?=\s*\{)", self.clean):
            given = _arguments(self.clean, m.end() - 1)
            if given:
                self.fixtures.append((self.used, "", m.start(), given[0][0]))
        self._read_names()
        self._read_members()
        self._read_exports()
        for f, parameters, this in self.functions:
            start, end = f.span
            f.checks = f.checks or bool(_js_assertion(_node_names(self.bindings, start, end)).search(self.clean, start, end))
            if not f.checks:
                f.calls = [g for pattern, g in self.reached(f.span, parameters, this)
                           if re.compile(rf"(?<![\w.$]){pattern}\s*\(").search(self.clean, start, end)]
        settle([f for f, *_ in self.functions])

    # what the names of the file stand for

    def _add(self, name: str, position: int, value, block: tuple[int, int] | None = None) -> None:
        self.entries.setdefault(name, []).append((position, block or _innermost_block(self.clean, self.blocks, position), value))

    def lookup(self, name: str, start: int, end: int):
        """What a name is for one piece of the file: what it declares itself, or else the closest declaration around it."""
        found = self.entries.get(name, ())
        inside = [e for e in found if start <= e[0] < end]
        around = [e for e in found if e[1][0] <= start and end <= e[1][1]]
        return inside[-1][2] if inside else max(around, key=lambda e: (e[1][0], e[0]))[2] if around else None

    def _dotted(self, name: str, position: int):
        first, *rest = name.split(".")
        value = self.lookup(first, position, position + 1)
        for part in rest:
            value = value.get(part) if isinstance(value, _Space) else value.of.all("fields").get(part) if isinstance(value, _Object) else None
        return value

    def _value(self, position: int):
        """What the expression at ``position`` is, when it says so."""
        clean = self.clean
        at = re.compile(r"\s*(?:await\s+)?(?:Object\.freeze\(\s*)?").match(clean, position).end()
        if clean[at:at + 1] == "{":
            return self._literal(at)
        if at in self.classes:
            return self.classes[at]
        if made := re.compile(r"new\s+([\w$.]+)").match(clean, at):
            of = self._dotted(made.group(1), at)
            return _Object(of) if isinstance(of, _Class) else None
        if extended := re.compile(r"([\w$.]+?)\s*\.\s*extend\b\s*").match(clean, at):
            opening = _after_generics(clean, extended.end())
            items = _arguments(clean, opening) if clean[opening:opening + 1] == "(" else None
            if items and items[0] and clean[slice(*items[0][0])].lstrip()[:1] == "{":
                out = _Fixtures()
                self.fixtures.append((out, extended.group(1), at, items[0][0]))
                return out
            return None
        named = re.compile(r"(?:(?:async\s+)?function\s+)?(?P<name>[\w$.]+)\s*(?:as\s+const\s*)?(?=[;,\n)}(]|$)").match(clean, at)
        if named and (clean[named.end():named.end() + 1] != "(" or "function" in named.group()):
            return self._dotted(named.group("name"), at)
        return None

    def _literal(self, opening: int) -> _Space | None:
        span = _block(self.clean, opening)
        if span is None:
            return None
        out = _Space()
        out.span, out.home = span, self
        for name, lazy, parameters, body in _js_members(self.clean, span[0] + 1, span[1] - 1):
            out[name] = self._function(lazy, body, self.clean[slice(*parameters)], {"this": out})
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
        return out

    def _function(self, lazy: bool, span: tuple[int, int], parameters: str, this: dict) -> Function:
        f = Function(lazy, span, self)
        self.functions.append((f, parameters, this))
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
            self._add(name, position, self._function(lazy, span, clean[opening + 1:found[1] - 1] if found else "", {}))
        for m in _CLASS.finditer(clean):
            span = _block(clean, m.end())
            if span is None:
                continue
            made = self.classes[m.start()] = _Class(span, self, m.group("base"))
            if m.group("name"):
                self._add(m.group("name"), m.start(), made)
        for m in _DECLARED.finditer(clean):  # in source order: a name given here can be used by the next line
            if m.start() in taken:
                continue
            value = self._value(m.end())
            for imported, local in _js_clause(m.group("bound")) if value is not None else ():
                found = value if imported == "default" else value.get(imported) if isinstance(value, _Space) else None
                if found is not None:
                    taken.add(m.start())
                    self._add(local, m.start(), found)
        for m in _TYPED.finditer(clean):
            of = self._dotted(m.group("type"), m.start()) if m.start() not in taken else None
            if isinstance(of, _Class):
                taken.add(m.start())
                self._add(m.group("name"), m.start(), _Object(of))
        for m in re.finditer(r"(?<![\w$.])(?P<name>[\w$]+)\s*=\s*(?=(?:await\s+)?new\s)", clean):
            before = clean[max(0, m.start() - 8):m.start()]
            if re.search(r"\b(?:const|let|var)\s+$", before):
                continue
            declared = [_innermost_block(clean, self.blocks, d.start()) for d in re.finditer(rf"\b(?:let|var)\s+{re.escape(m.group('name'))}\b", clean)]
            around = [b for b in declared if b[0] <= m.start() < b[1]]
            value = self._value(m.end()) if around else None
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
                f = self._function(lazy, body, clean[slice(*parameters)], own if static else this)
                (made.statics if static else made.methods)[name] = f
            for m in [*re.finditer(r"\bthis\.(?P<name>#?[\w$]+)\s*(?P<given>=)(?![=>])\s*", clean[start:end]), *_FIELD.finditer(clean[start:end]),
                      *_PROPERTY.finditer(clean[start:end])]:
                typed = self._dotted(m.group("type"), position) if m.groupdict().get("type") else None
                value = _Object(typed) if isinstance(typed, _Class) else self._value(start + m.end()) if m.groupdict().get("given") else None
                if isinstance(value, (_Object, _Space)) and m.group("name") not in made.methods:
                    made.fields[m.group("name")] = value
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
        path = support_file(self.path.parent, spec, self.root) if spec.startswith(".") else None
        if path is None:
            return None
        return (self.cache.get(path) or Module(path, self.root, self.cache)).exports

    def _read_exports(self) -> None:
        clean, out = self.clean, self.exports
        for name, found in self.entries.items():
            top = [e[2] for e in found if e[1] == self.whole]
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
        names = {name: self.lookup(name, start, end) for name in words & self.entries.keys()}
        for low, high in _top_level_items(parameters, 0, len(parameters)):
            item = parameters[low:high].strip()
            if item.startswith("{"):
                names.update({local: (handed or {}).get(asked) for asked, local in _js_clause(re.sub(r"=[^,}]*", "", item))})
            elif one := re.match(rf"(?:(?:private|public|protected|readonly)\s+)*([\w$]+)\s*\??(?::\s*{_TYPE})?", item):
                typed = self._dotted(one.group("type"), start) if one.group("type") else None
                names[one.group(1)] = _Object(typed) if isinstance(typed, _Class) else None
        out = []
        for name, value in {**names, **(this or {})}.items():
            origin = value.of if isinstance(value, _Object) else value
            if name in words and not (name != "this" and getattr(origin, "home", None) is self and start <= origin.span[0] < end):
                out += _reach(re.escape(name), value, words)
        return out

    def helpers(self, test: str, span: tuple[int, int], parameters: str) -> dict[str, bool]:
        """Pattern of a call -> whether it is async, for the calls of a test that reach a check. ``test`` is the name of
        the function that declares it, which may hand it fixtures."""
        runner = self.lookup(test, *span)
        found = self.reached(span, parameters, handed={**(runner if isinstance(runner, _Fixtures) else {}), **self.used})
        out = {pattern: f.lazy for pattern, f in found if f.checks}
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


def _file(folder: Path, spec: str) -> Path | None:
    base = Path(os.path.normpath(folder / spec))
    stem = base.with_suffix("") if base.suffix in _SUFFIXES else base  # TypeScript writes `./x.js` for `x.ts`
    candidates = (base, *(stem.with_name(stem.name + suffix) for suffix in _SUFFIXES), *(base / f"index{suffix}" for suffix in _SUFFIXES))
    return next((c for c in candidates if c.suffix in _SUFFIXES and c.is_file()), None)


def support_file(folder: Path, spec: str, root: Path) -> Path | None:
    """The project's test-support file a relative import names, or None: a file in a test folder, one named after tests,
    or one that takes something from a test library. Product modules are not followed: a product function that asserts an
    invariant is not an oracle of the test that calls it (as in the Python reader)."""
    found = _file(folder, spec)
    try:
        parts = found.relative_to(root).parts if found else ()
    except ValueError:
        return None
    if not parts:
        return None
    return found if _SUPPORT_DIRS & set(parts[:-1]) or re.match(r"test|spec", parts[-1], re.I) or _uses_a_test_library(found) else None


def _uses_a_test_library(path: Path, depth: int = 0) -> bool:
    """Whether a file imports a test library, itself or through the page object it extends or hands over."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    if _LIBRARY.search(text):
        return True
    if depth > 2 or not (_FROM.search(text) or re.search(r"\bclass\s[^{]*\bextends\b", text)):
        return False
    specs = re.findall(r"(?:\bfrom|\brequire\()\s*[\"'](\.[^\"']*)[\"']", text)
    return any(_uses_a_test_library(found, depth + 1) for found in (_file(path.parent, spec) for spec in specs) if found)
