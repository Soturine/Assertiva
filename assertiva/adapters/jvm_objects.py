"""Which calls of a Kotlin or Java test reach a check written elsewhere: a method of a page object or a robot, a function
of a base test, an extension or a top-level function, in any file of the project's test sources that the test's file can
name. An object a function returns is of the class the function declares, or makes. Lexical, like the reader that uses it: an
object whose class the code does not say is not followed."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from .test_facts import (_JVM_ASSERT, ANY_OBJECT, CHAIN, PAREN, _arguments, _block, _expression_end, _jvm_checks, _strip_strings_and_comments,
                         _top_level_items, jvm_rules, states_what_it_needs)

_IMPORT = re.compile(r"(?m)^\s*import\s+(?P<static>static\s+)?(?P<name>[\w.]+?)(?P<all>\.\*)?(?:\s+as\s+(?P<alias>\w+))?\s*;?\s*$")
_CLASS = re.compile(r"(?<![.:\w])(?P<companion>companion\s+)?(?:class|object|interface|record)\s+(?P<name>[A-Z]\w*)\s*(?:<[^{(]*?>)?"
                    r"(?:\s*(?:@\w+\s+|private\s+|internal\s+|protected\s+)*constructor)?\s*")
_BASES = re.compile(rf"\s*(?::|\bextends\b|\bimplements\b)(?P<bases>(?:\s*,?\s*(?:implements\s+)?[\w.]+(?:<[^{{}}()]*?>)?(?:\s*{PAREN})?(?:\s+by\s+\w+)?)+)")
_KOTLIN = re.compile(r"\bfun\s+(?:<[^>]*>\s*)?(?:(?P<receiver>[\w.]+)(?:<[^()]*?>)?\??\.)?`?(?P<name>\w+)`?\s*\(")
_JAVA = re.compile(r"(?<![\w.])(?P<type>[\w.]+(?:<[^;{}()=]*>)?(?:\[\])*)\s+(?P<name>\w+)\s*\(")
_NOT_A_TYPE = {"new", "return", "throw", "else", "case", "assert", "yield", "class", "record", "enum", "interface"}
# a check the project's test sources do not hold is known by its name, as in the Python reader; these hold others, or none
_NAMED = re.compile(r"\b(?!assert(?:That|All|Softly|DoesNotThrow)\b|assertThat)assert[A-Z]\w*(?=\s*\()")
_WORD = re.compile(r"\w+")
_MOST = 8  # classes one object may be of: past that, the code says nothing useful about it
_TYPE = r"(?P<type>[A-Z][\w.]*)(?:<[^;()=]*?>)?\??"
_KOTLIN_NAMES = re.compile(rf"\b(?:val|var)\s+(?P<name>\w+)\s*(?::\s*{_TYPE}|:[^=\n]*)?\s*(?P<given>=|by\s+lazy\s*(?:{PAREN})?\s*\{{)?")
_JAVA_NAMES = re.compile(rf"(?<![\w.]){_TYPE}\s+(?P<name>\w+)\s*(?=[=;])|\bvar\s+(?P<name2>\w+)\s*(?P<given>=)")
_FIRST = re.compile(r"\s*(?P<open>\()?\s*(?:this\s*\.\s*)?(?:new\s+)?(?P<name>\w+)[^\S\n]*(?:<[^()=;]*?>[^\S\n]*)?(?P<call>\()?")
_NEXT = re.compile(r"(?:!!|\s*\?)?\s*\.\s*(?P<name>\w+)[^\S\n]*(?:<[^()=;]*?>[^\S\n]*)?(?P<call>[({])?")
_SCOPE = re.compile(rf"(?<![\w.$])(?:with\s*\(\s*(?:this\.)?(?P<with>\w+)|(?:this\s*\.\s*)?(?P<on>\w+)(?:\s*{PAREN})?{CHAIN}\s*\??\.\s*(?:apply|run|also|let))\s*(?:{PAREN})?[^{{}}\n]*?\{{")


@dataclass(eq=False)
class Function:
    file: "_File"
    owner: "_Class | None"
    parameters: str
    span: tuple[int, int]
    name: str = ""
    result: str | None = None  # the type it declares
    block: str | None = None  # the class whose methods a lambda argument is written against: `fun cart(block: CartRobot.() -> Unit)`
    checks: bool = False
    calls: list["Function"] = field(default_factory=list)
    each: tuple["Function", ...] = ()  # one method in the classes an object may be of: which one runs is not known

    def asserts(self) -> bool:
        return all(f.asserts() for f in self.each) if self.each else self.checks


@dataclass(eq=False)
class _Class:
    file: "_File"
    name: str
    span: tuple[int, int]
    parameters: str = ""
    bases: tuple[str, ...] = ()
    methods: dict[str, Function] = field(default_factory=dict)
    fields: dict[str, "_Class | None"] | None = None
    every: dict[str, Function] | None = None
    parts: tuple["_Class", ...] = ()  # the classes an object may be of, when the code leaves that open

    def lineage(self) -> list["_Class"]:
        out, pending = [], [self]
        while pending:
            here = pending.pop(0)
            if here not in out:
                out.append(here)
                pending += [base for base in map(here.file.named, here.bases) if base]
        return out

    def own_methods(self) -> dict[str, Function]:
        return {name: f for owner in reversed(self.lineage()) for name, f in owner.methods.items()}

    def all_methods(self) -> dict[str, Function]:
        """Its methods and those it inherits. One it only declares (`interface Menu { fun isOpen() }`) is the one of the
        classes that have it: which one runs is not known, so it checks when all of them do."""
        if self.every is None:
            self.every = self.own_methods()
            heirs = self.file.sources.heirs(self)
            declared = set(re.findall(r"\b(\w+)\s*\(", " ".join(c.file.surface(c) for c in self.lineage()))) if heirs else set()
            self.every.update(_shared([c.own_methods() for c in heirs], self.file, declared - self.every.keys()))
        return self.every

    def all_fields(self) -> dict[str, "_Class | None"]:
        out: dict[str, _Class | None] = {}
        for owner in reversed(self.lineage()):
            if owner.fields is None:
                owner.fields = {}  # a field made by a function that reads the field
                owner.fields = owner.file.declared(owner.parameters) | owner.file.declared(owner.file.surface(owner), owner.span[0], owner)
            out.update(owner.fields)
        return out


def _shared(held: list[dict[str, Function]], file: "_File", names) -> dict[str, Function]:
    """The methods of objects of different classes, by name."""
    out = {}
    for name in names:
        each = tuple(methods[name] for methods in held if name in methods)
        if each:
            out[name] = each[0] if len(each) == 1 else Function(file, None, "", (0, 0), name, each=each)
    return out


class _File:
    def __init__(self, sources: "TestSources", path: Path, text: str):
        self.sources, self.path, self.text, self.clean = sources, path, text, _strip_strings_and_comments(text)
        self.kotlin, self.rules = path.suffix == ".kt", jvm_rules(self.clean)
        package = re.search(r"(?m)^\s*package\s+([\w.]+)", self.clean)
        self.package = package.group(1) if package else ""
        self.imported: dict[str, str] = {}
        self.packages = [self.package]
        for m in _IMPORT.finditer(self.clean):
            if m.group("all"):
                self.packages.append(m.group("name"))
            else:
                self.imported[m.group("alias") or m.group("name").rpartition(".")[2]] = m.group("name")
        self.classes: list[_Class] = []
        self.functions: list[tuple[str, Function]] = []
        for m in _CLASS.finditer(self.clean):
            if m.group("companion"):
                continue
            at, parameters = m.end(), ""
            if self.clean[at:at + 1] == "(" and (found := _arguments(self.clean, at)):
                parameters, at = self.clean[at + 1:found[1] - 1], found[1]
            bases = _BASES.match(self.clean, at)
            at = bases.end() if bases else at
            opening = re.compile(r"[^\S\n]*\n?\s*(?:permits[^{]*|where[^{]*)?(?=\{)").match(self.clean, at)
            named = re.sub(rf"<[^<>]*>|{PAREN}|\bimplements\b|\bby\s+\w+", " ", bases.group("bases")) if bases else ""
            self.classes.append(_Class(self, m.group("name"), (opening and _block(self.clean, opening.end())) or (at, at), parameters,
                                       tuple(re.findall(r"[\w.]+", named))))
        for m in (_KOTLIN if self.kotlin else _JAVA).finditer(self.clean):
            if not self.kotlin and m.group("type").split("<")[0] in _NOT_A_TYPE:
                continue
            found = _arguments(self.clean, m.end() - 1)
            opening = found and re.compile(r"\s*(?::\s*(?P<type>[\w.<>?, ]+))?\s*(?:throws\s+[\w., ]+)?\s*(?=[={])").match(self.clean, found[1])
            if not opening or self.clean[opening.end()] == "=" and not self.kotlin:
                continue
            at = opening.end()
            span = _block(self.clean, at) if self.clean[at] == "{" else (at + 1, self._end(at + 1))
            if span is None:
                continue
            parameters = self.clean[m.end():found[1] - 1]
            block = re.search(r":\s*(?:suspend\s+)?([A-Z][\w.]*)\.\(\s*\)\s*->", parameters)
            owner = min((c for c in self.classes if c.span[0] < m.start() < c.span[1]), key=lambda c: c.span[1] - c.span[0], default=None)
            result = (opening.group("type") or "").strip() if self.kotlin else m.group("type")
            f = Function(self, owner, parameters, span, m.group("name"), result.rstrip("?") or None, block and block.group(1))
            self.functions.append((m.group("name"), f))
            if self.kotlin and m.group("receiver"):
                sources.extensions.setdefault((self.package, m.group("name")), []).append(f)
                f.owner = None
            elif owner:
                owner.methods[m.group("name")] = f
            else:
                sources.top_level[self.package, m.group("name")] = f
        for c in self.classes:
            sources.classes.setdefault((self.package, c.name), c)

    def _end(self, start: int) -> int:
        """The end of `= expression`, which may start on the next line."""
        blank = re.compile(r"\s*").match(self.clean, start).end()
        return _expression_end(self.clean, blank)

    def surface(self, owner: _Class) -> str:
        """The body of a class with what its members hold blanked: its fields are left."""
        out, depth = [], 0
        for ch in self.clean[slice(*owner.span)]:
            depth -= ch == "}"
            out.append(ch if depth <= 1 or ch == "\n" else " ")
            depth += ch == "{"
        return "".join(out)

    def find(self, table: dict, name: str):
        """What a simple name is in this file, among the project's test sources."""
        if name in self.imported:
            package, _, simple = self.imported[name].rpartition(".")
            return table.get((package, simple))
        return next((table[p, name] for p in self.packages if (p, name) in table), None)

    def named(self, name: str) -> _Class | None:
        first, _, rest = name.partition(".")
        if rest and first[:1].islower():
            package, _, simple = name.rpartition(".")
            return self.sources.classes.get((package, simple))
        own = next((c for c in self.classes if c.name == name.rpartition(".")[2]), None)
        return own or self.find(self.sources.classes, name.rpartition(".")[2] if rest else name)

    def imported_member(self, name: str) -> Function | None:
        """`import static y.Checks.checkSame`, `import static y.Checks.*`, and Kotlin's import of a member of an object."""
        owners = [self.imported[name].rpartition(".")] if name in self.imported else [(p, ".", name) for p in self.packages]
        for owner, _, member in owners:
            package, _, simple = owner.rpartition(".")
            found = self.sources.classes.get((package, simple))
            if found and member in found.all_methods():
                return found.all_methods()[member]
        return None

    def result(self, f: Function) -> _Class | None:
        """The class of what a function returns: the one it declares, or that of the expression it is."""
        file = f.file
        if f.each:
            if id(f) not in self.sources.results:
                self.sources.results[id(f)] = None  # a method that returns itself through another
                self.sources.results[id(f)] = file.either([self.result(g) for g in f.each])
            return self.sources.results[id(f)]
        if f.result or not file.kotlin or file.clean[f.span[0]] == "{":
            return file.named(f.result) if f.result else None
        if id(f) not in self.sources.results:
            self.sources.results[id(f)] = None  # a function that returns itself through another
            if self.sources.depth < 20:  # one function after the other: nobody writes more
                self.sources.depth += 1
                self.sources.results[id(f)] = file.made(file.clean, f.span[0], file._parameters(f.parameters), f.owner)
                self.sources.depth -= 1
        return self.sources.results[id(f)]

    def function(self, name: str, owner: _Class | None) -> Function | None:
        """What a call by a simple name runs: a method of the class around it, or a function of the test sources."""
        return owner and owner.all_methods().get(name) or self.find(self.sources.top_level, name) or self.imported_member(name)

    def made(self, code: str, at: int, names: dict[str, _Class | None], owner: _Class | None) -> _Class | None:
        """The class of the object an expression gives: `CartRobot(rule).open()`, `createCart()`, `cart.checkout()`."""
        first = _FIRST.match(code, at)
        if first is None or first.group("name") in ("if", "when", "try", "switch"):
            return self.either([self.made(code, place, names, owner) for place in _choices(code, first.start("name"))]) if first else None
        name, end, sure = first.group("name"), first.end(), False
        if first.group("call"):
            found = _arguments(code, end - 1)
            f = None if name[:1].isupper() else self.function(name, owner)
            c, sure = self.named(name) if name[:1].isupper() else f and self.result(f), True
            end = found[1] if found else len(code)
        elif name[:1].isupper():
            c = self.named(name)
        else:
            c = names[name] if name in names else owner.all_fields().get(name) if owner else None
        if first.group("open"):
            end = (_arguments(code, first.start("open")) or (None, len(code)))[1]
        while link := _NEXT.match(code, end):
            name, end = link.group("name"), link.end()
            if link.group("call"):
                close = (_arguments(code, end - 1) or (None, None))[1] if link.group("call") == "(" else (_block(code, end - 1) or (None, None))[1]
                if close is None:
                    return None
                end = close
                if name in ("apply", "also"):
                    end = (_block(code, end) or (0, end))[1] if code[end:].lstrip()[:1] == "{" else end
                    continue
                f = c.all_methods().get(name) if c else None
                f = f or next(iter(self.find(self.sources.extensions, name) or ()), None)
                c = self.result(f) if f and (self.result(f) or not sure) else c if sure else None  # a page object's methods return the object
            else:
                c, sure = c.all_fields().get(name) if c else None, False
        return c

    def either(self, found: list[_Class | None]) -> _Class | None:
        """The class several expressions share, or one with the methods of all of them."""
        distinct = {id(c): c for c in found if c}
        if len(distinct) < 2:
            return next(iter(distinct.values()), None)
        parts = {id(p): p for c in distinct.values() for p in c.parts or (c,)}
        if len(parts) > _MOST:
            return None
        key = tuple(sorted(parts))
        if key not in self.sources.unions:
            held = [c.all_methods() for c in parts.values()]
            union = _Class(self, " | ".join(c.name for c in parts.values()), (0, 0), fields={}, parts=tuple(parts.values()))
            union.every = _shared(held, self, dict.fromkeys(n for methods in held for n in methods))
            self.sources.unions[key] = union
        return self.sources.unions[key]

    def declared(self, code: str, at: int | None = None, owner: _Class | None = None) -> dict[str, _Class | None]:
        """Name -> class of the variables or parameters ``code`` declares; None for one that is something else. ``at`` is
        where the code is in the file, when its brackets were blanked."""
        out: dict[str, _Class | None] = {}
        whole, base = (self.clean, at) if at is not None else (code, 0)
        for m in (_KOTLIN_NAMES if self.kotlin else _JAVA_NAMES).finditer(code):
            typed = m.group("type")
            out[m.group("name") or m.group("name2")] = (self.named(typed) if typed else
                                                       self.made(whole, base + m.end(), out, owner) if m.group("given") else None)
        return out

    def _parameters(self, code: str) -> dict[str, _Class | None]:
        out = {}
        for low, high in _top_level_items(code, 0, len(code)):
            m = re.search(rf"(?P<name>\w+)\s*:\s*{_TYPE}\s*(?:=|$)" if self.kotlin else rf"{_TYPE}\s+(?P<name>\w+)\s*$", code[low:high].strip())
            if m:
                out[m.group("name")] = self.named(m.group("type"))
        return out

    def given_names(self, parameters: str) -> set[str]:
        found = (re.search(r"(\w+)\s*:" if self.kotlin else r"(\w+)\s*$", parameters[low:high]) for low, high in _top_level_items(parameters, 0, len(parameters)))
        return {m.group(1) for m in found if m}

    def reached(self, span: tuple[int, int], parameters: str, owner: _Class | None) -> list[tuple[str, Function]]:
        """(pattern of a call, function) for each function of the test sources the code of ``span`` can call by a name it has."""
        code = self.clean[slice(*span)]
        words = set(_WORD.findall(code))
        fields = owner.all_fields() if owner else {}
        names = {name: c for name, c in {**fields, **self._parameters(parameters), **self.declared(code, span[0], owner)}.items() if name in words}
        types = {word: c for word in words if word[:1].isupper() and (c := self.named(word)) is not None}
        out: list[tuple[str, Function]] = []

        def through(at: str, c: _Class, depth: int = 0) -> None:
            for name, f in c.all_methods().items():
                if name in words:
                    out.append((rf"{at}\s*[?!]*\.\s*{name}", f))
                    returned(rf"{at}\s*[?!]*\.\s*{name}", f, c, depth)
            for name, part in c.all_fields().items() if depth < 2 else ():
                if part and name in words:
                    through(rf"{at}\s*[?!]*\.\s*{name}", part, depth + 1)

        def returned(at: str, f: Function, c: _Class | None = None, depth: int = 0) -> None:
            """`createCart().checkTotal(3)`, `cart.checkout().checkDone()`: the methods of what a function returns."""
            made = self.result(f) if depth < 3 else None
            if made and made is not c:
                through(rf"{at}\s*{PAREN}{CHAIN}?", made, depth + 1)

        for name, c in names.items():
            if c:
                through(rf"(?:this\s*\.\s*)?{name}{CHAIN}?", c)
        for name, c in types.items():
            through(rf"(?:new\s+)?{name}(?:\s*(?:<[^()]*?>)?\s*{PAREN})?{CHAIN}?", c)
        # inside `with(cart) { … }`, `cart.apply { … }` and `cartRobot { … }` its methods are called by their own names
        inside = [owner] if owner else []
        for m in _SCOPE.finditer(code) if self.kotlin else ():
            on = m.group("with") or m.group("on")
            f = self.function(on, owner) if on not in names and on not in types else None
            c = names.get(on) or types.get(on) or f and self.result(f)
            if c:
                inside.append(c)
                if "it" in words:
                    through("it", c)
        seen: list[_Class] = []
        blocks = [f for word in words if (f := self.find(self.sources.top_level, word)) and f.block]
        while inside or blocks:
            for f in blocks:
                c = f.file.named(f.block)
                inside += [c] if c else []
            c, blocks = inside.pop(0) if inside else None, []
            if c is None or c in seen:
                continue
            seen.append(c)
            methods = c.all_methods()
            for name, f in methods.items():
                if name in words:
                    out.append((rf"(?:this\s*\.\s*)?{name}", f))
                    returned(rf"(?:this\s*\.\s*)?{name}", f, c)
            blocks = [f for name, f in methods.items() if name in words and f.block]
        for word in words:
            f = self.find(self.sources.top_level, word) or self.imported_member(word)
            if f:
                out.append((word, f))
                returned(word, f)
            for f in self.find(self.sources.extensions, word) or ():
                returned(rf"\w+(?:\s*{PAREN})?{CHAIN}?\s*[?!]*\.\s*{word}", f)
                out += [(rf"\w+(?:\s*{PAREN})?(?:\s*[?!]*\.\s*\w+(?:\s*{PAREN})?)*?\s*[?!]*\.\s*{word}", f), (word, f)]  # `cart.isRight()`, or `isRight()` on the scope it runs in
        return out


def _is_true(code: str) -> bool:
    return bool(re.fullmatch(r"\{?\s*(?:return\s+)?true\s*;?\s*\}?\s*", code))


def _choices(code: str, at: int) -> list[int]:
    """Where each value of `if (small) Phone() else Desk()` or `when (kind) { 1 -> Phone() else -> Desk() }` starts."""
    word = re.compile(r"\w+").match(code, at)
    if word.group() == "when":
        span = _block(code, word.end())
        depth, out = 0, []
        for i in range(span[0], span[1]) if span else ():
            depth += {"{": 1, "(": 1, "}": -1, ")": -1}.get(code[i], 0)
            if depth == 1 and code.startswith("->", i):
                out.append(i + 2)
    elif word.group() == "if":
        condition = _arguments(code, word.end() + len(code[word.end():]) - len(code[word.end():].lstrip()))
        if condition is None:
            return []
        out, depth = [condition[1]], 0
        for i in range(condition[1], min(len(code), condition[1] + 2000)):
            depth += {"{": 1, "(": 1, "}": -1, ")": -1}.get(code[i], 0)
            if depth < 0:
                break
            if depth == 0 and re.compile(r"(?<!\w)else\b").match(code, i):
                out.append(i + 4)
                break
    else:
        return []
    return [re.compile(r"\s*\{?\s*").match(code, i).end() for i in out]


class TestSources:
    """Every Kotlin and Java file of the project's test source sets, and which of their functions assert."""

    __test__ = False

    def __init__(self, texts: dict[Path, str]):
        self.classes: dict[tuple[str, str], _Class] = {}
        self.top_level: dict[tuple[str, str], Function] = {}
        self.extensions: dict[tuple[str, str], list[Function]] = {}
        self.results: dict[int, _Class | None] = {}
        self.depth = 0
        self.unions: dict[tuple[int, ...], _Class] = {}
        self.children: dict[int, list[_Class]] | None = None
        self.files = {path: _File(self, path, text) for path, text in texts.items()}
        functions = [f for file in self.files.values() for _, f in file.functions]
        for f in functions:
            f.checks = (any(True for _ in _jvm_checks(f.file.text[slice(*f.span)], f.file.rules)) and not
                        states_what_it_needs(f.file.clean, f.span, f.name, f.file.given_names(f.parameters), f.owner.name if f.owner else None, _JVM_ASSERT,
                                             f.file.clean[slice(*f.owner.span)] if f.owner else ""))
        for f in functions:
            if not f.checks:
                f.calls = [g for pattern, g in f.file.reached(f.span, f.parameters, f.owner)
                           if re.compile(rf"(?<![\w.$]){pattern}\s*[({{]").search(f.file.clean, *f.span)]
        changed = True
        while changed:
            changed = False
            for f in functions:
                if not f.checks and any(g.asserts() for g in f.calls):
                    f.checks = changed = True
        self.always = self._always()

    def heirs(self, c: _Class) -> list[_Class]:
        """The classes of the test sources that extend or implement ``c``, directly or not."""
        if self.children is None:
            self.children = {}
            for file in self.files.values():
                for each in file.classes:
                    for base in filter(None, map(file.named, each.bases)):
                        self.children.setdefault(id(base), []).append(each)
        out, pending = [], [*self.children.get(id(c), ())]
        while pending:
            here = pending.pop(0)
            if here not in out and here is not c:
                out.append(here)
                pending += self.children.get(id(here), ())
        return out

    def _always(self) -> frozenset[str]:
        """The names of the project's own matchers whose code accepts anything: Hamcrest's `matchesSafely` that returns
        true, Kotest's `MatcherResult(true, …)`, a method of an AssertJ class that only hands the object back. A name that
        also stands for something else is left out."""
        always, others = set(), set()
        for file in self.files.values():
            clean = file.clean
            if not re.search(r"Matcher|AbstractAssert|Subject", clean):
                continue
            looks = [f for _, f in file.functions if f.name in ("matches", "matchesSafely", "test")]
            for c in file.classes:
                if any(re.search(r"Matcher$", base) for base in c.bases) and (own := [f for f in looks if f.owner is c]):
                    (always if all(_is_true(clean[slice(*f.span)]) for f in own) else others).add(c.name)
                elif any(re.search(r"(?:^Abstract\w*Assert|Subject)$", base) for base in c.bases):
                    for name, f in c.methods.items():
                        idle = re.fullmatch(r"\{?\s*(?:return\s+)?(?:this|myself)\s*;?\s*\}?", clean[slice(*f.span)])
                        (always if idle and re.match(r"(?:has|is|are|contains|does|matches|starts|ends)(?=[A-Z])", name) else others).add(name)
            given = [(m.group(1), (m.end(), file._end(m.end()))) for m in re.finditer(r"\bval\s+(\w+)\b[^=\n]*=\s*(?=object\s*:\s*\w*Matcher|Matcher\b)", clean)]
            for name, (start, end) in [*((f.name, f.span) for _, f in file.functions if f not in looks), *given]:
                code = clean[start:end]
                if re.search(r"\bMatcherResult\s*\(", code):
                    results = re.findall(r"\bMatcherResult(?:\s*\.\s*invoke)?\s*\(\s*([^,]*),", code)
                    (always if results and all(r.strip() == "true" for r in results) else others).add(name)
                elif re.search(r"\b(?:new|object\s*:)\s*(?:\w+\s*\.\s*)*\w*Matcher\b", code):
                    own = [f for f in looks if start <= f.span[0] < end]
                    (always if own and all(_is_true(clean[slice(*f.span)]) for f in own) else others).add(name)
        for file in self.files.values():  # `Matcher<Cart> full() { return new IsFull(); }`
            for name, f in file.functions if always else ():
                made = re.fullmatch(rf"\{{?\s*(?:return\s+)?(?:new\s+)?(\w+)\s*{PAREN}\s*;?\s*\}}?\s*", file.clean[slice(*f.span)])
                if made and made.group(1) in always - others:
                    always.add(name)
        return frozenset(always - others)

    def helpers(self, path: Path, span: tuple[int, int], parameters: str) -> frozenset[str]:
        """The patterns of the calls of a test that reach a check."""
        file = self.files[path]
        owner = min((c for c in file.classes if c.span[0] <= span[0] < c.span[1]), key=lambda c: c.span[1] - c.span[0], default=None)
        reached = file.reached(span, parameters, owner)
        named = set(_NAMED.findall(file.clean, *span)) - {name for name, _ in file.functions}
        named = {name for name in named if not any(pattern.endswith(name) for pattern, _ in reached)}
        return frozenset({pattern for pattern, f in reached if f.asserts()} | {f"{ANY_OBJECT}{name}" for name in named})
