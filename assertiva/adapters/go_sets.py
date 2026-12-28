"""Whether a Go test that looks a name up in a map asks a whole question: `_, ok := seen[name]`.

In a set (`map[string]struct{}`) there is nothing but the members, and a map of what the test expects says which names are
due; in any other map there was a value to look at. The type of the map is found as a reader would find it, through the
variable, the field or the function it comes from, in the file, in its package and in the project's own packages. A name
declared in more than one way counts only when every declaration says the same. What is not found is not a set.

A library is read where the project keeps it (`vendor`); a few well-known ones are known by what they declare. The modules
installed in the computer are not read: the same project would then get another answer in another computer.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import PurePosixPath
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .go_tests import _File, _Function

_EXPECTED = re.compile(r"(?i)(?:want|expect|allowed)\w*")
_NAME = re.compile(r"[A-Za-z_][\w.]*")
_MAP = re.compile(r"map\s*(?=\[)")
_NOTHING = re.compile(r"\s*struct\s*\{\s*\}")
_ENDS = re.compile(r"[\n;]")
_LOOKED_UP = re.compile(r"[ \t]*(?:[\n;{]|\Z)")
_TYPE = r"(?=[A-Za-z_\[*(.<])"  # where a type can start
_STEPS = 8  # from a variable to the function it comes from, to the type that function returns…

_Type = tuple["_File", int]  # where a type is written


def _sets_of(name: str, key: str, *functions: str) -> str:
    """The declarations of a type of set: its functions, and the methods that give another."""
    methods = ("Insert", "Delete", "Clear", "Clone", "Difference", "SymmetricDifference", "Union", "Intersection")
    return "\n".join([f"type {name} map[{key}]Empty", *(f"func {f}() {name} {{}}" for f in functions), *(f"func (s {name}) {m}() {name} {{}}" for m in methods)])


_KNOWN = "known:"  # where the declarations below are, instead of a folder
LIBRARIES = {_KNOWN + path: f"package {path.rpartition('/')[2]}\n\ntype Empty struct{{}}\n\n{text}\n" for path, text in {
    "k8s.io/apimachinery/pkg/util/sets": "\n".join([
        _sets_of("Set", "T", "New", "KeySet", "Insert"),
        *(_sets_of(kind, kind.lower(), f"New{kind}", f"{kind}KeySet") for kind in ("String", "Int", "Int32", "Int64", "Byte"))]),
    "k8s.io/utils/set": _sets_of("Set", "E", "New", "KeySet"),
    "github.com/minio/minio-go/v7/pkg/set": "\n".join([
        _sets_of("Set", "T", "New", "Create", "Copy"), _sets_of("StringSet", "string", "NewStringSet", "CreateStringSet", "CopyStringSet")]),
    "github.com/samber/lo": "func Keyify() map[T]struct{} {}",
}.items()}


def known(path: str) -> str | None:
    return _KNOWN + path if _KNOWN + path in LIBRARIES else None


class Sets:
    def __init__(self, files: Callable[[str, str], list[_File]], folder: Callable[[_File, str], str | None]):
        self.files, self.folder = files, folder  # the files of a folder that have a word; the folder of what a file imports

    def member(self, file: _File, at: int) -> bool:
        """Whether the lookup written at ``at`` asks if something belongs."""
        code, name = file.source.code, _NAME.match(file.source.code, at)
        if not name:
            return False
        call = code[name.end():name.end() + 1] == "("
        end, keys = file.source.end(name.end()) if call else name.end(), 0
        while end and code[end:end + 1] == "[":
            end, keys = file.source.end(end), keys + 1
        if not end or not keys or not _LOOKED_UP.match(code, end):
            return False
        if not call and _EXPECTED.fullmatch(name.group().rpartition(".")[2]):
            return True
        if keys > 1:
            return False  # what is looked up is inside something else
        return self._all_sets(self._returned(file, name.group(), 0, at, _STEPS) if call else self._named(file, name.group(), at, _STEPS), _STEPS)

    # --- types ---

    def _all_sets(self, types: list[_Type], steps: int) -> bool:
        return bool(types) and all(self._is_set(*t, steps) for t in types)

    def _is_set(self, file: _File, at: int, steps: int) -> bool:
        code = file.source.code
        if found := _MAP.match(code, at):
            end = file.source.end(found.end())
            return end is not None and self._is_nothing(file, end, steps)
        name = _NAME.match(code, at)
        return bool(name and steps) and self._all_sets(self._types(file, name.group()), steps - 1)

    def _is_nothing(self, file: _File, at: int, steps: int) -> bool:
        if _NOTHING.match(file.source.code, at):
            return True
        name = _NAME.match(file.source.code, at)
        declared = self._types(file, name.group()) if name and steps else []
        return bool(declared) and all(self._is_nothing(*t, steps - 1) for t in declared)

    def _types(self, file: _File, name: str) -> list[_Type]:
        """Where the type of a name is written, in this package or in the one it is taken from."""
        owner, _, name = name.rpartition(".")
        return self._declared(file, owner, name, rf"type[ \t]+{name}(?:\[[^\n]*?\])?[ \t]*=?[ \t]*{_TYPE}", "type", rf"{name}(?:\[[^\n]*?\])?[ \t]*=?[ \t]*{_TYPE}")

    def _declared(self, file: _File, owner: str, name: str, alone: str, word: str, grouped: str) -> list[_Type]:
        """The declarations of a package, alone or in a group (`var ( … )`); those of the same file come first."""
        for files in [[file], self._package(file, name)] if not owner else [self._imported(file, owner, name)]:
            out = []
            for other in files:
                code = other.source.code
                out += [(other, m.end()) for m in re.finditer(rf"^[ \t]*{alone}" if word == "type" else rf"^{alone}", code, re.M)]
                for group in re.finditer(rf"^{word}[ \t]*(?=\()", code, re.M):
                    if end := other.source.end(group.end()):
                        out += [(other, m.end()) for m in other.source.outside(re.compile(rf"(?<![\w.,]){grouped}"), group.end() + 1, end) if not code[code.rfind("\n", 0, m.start()) + 1:m.start()].strip()]
            if out:
                return out
        return []

    def _package(self, file: _File, name: str) -> list[_File]:
        parent = str(PurePosixPath(file.rel).parent)
        return self.files("" if parent == "." else parent, name)

    def _imported(self, file: _File, owner: str, name: str) -> list[_File]:
        folder = self.folder(file, file.imports[owner]) if owner in file.imports else None
        return [f for f in self.files(folder, name) if not f.rel.endswith("_test.go")] if folder is not None else []

    def _around(self, file: _File, name: str) -> list[list[_File]]:
        """Where a field or a method can be declared, from the nearest: the package, then the project's packages it uses."""
        return [self._package(file, name), [f for owner in file.imports for f in self._imported(file, owner, name)]]

    # --- where a value gets its type ---

    def _named(self, file: _File, name: str, before: int, steps: int) -> list[_Type]:
        """The type of a variable or of a field."""
        owner, _, last = name.rpartition(".")
        if not owner:
            within = _within(file, before)
            return self._local(file, within, last, before, steps) if within and _declaration(file, within, last, before) else self._global(file, "", last, steps)
        if self._is_package(file, owner, before):
            return self._global(file, owner, last, steps)
        return self._field(file, last, before)

    def _is_package(self, file: _File, owner: str, before: int) -> bool:
        within = _within(file, before)
        return owner in file.imports and not (within and _declaration(file, within, owner, before))

    def _local(self, file: _File, within: _Function, name: str, before: int, steps: int) -> list[_Type]:
        found = _declaration(file, within, name, before)
        if found is None:
            return []
        if not found["is"] and not found["given"]:
            return [(file, found.end())]
        return self._value(file, found.end(), found["first"].count(",") if found["first"] else 0, steps)

    def _global(self, file: _File, owner: str, name: str, steps: int) -> list[_Type]:
        out = []
        for other, at in self._declared(file, owner, name, rf"var[ \t]+{name}[ \t]+(?==|{_TYPE})", "var", rf"{name}[ \t]+(?==|{_TYPE})"):
            value = re.compile(r"=[ \t]*").match(other.source.code, at)
            found = self._value(other, value.end(), 0, steps) if value else [(other, at)]
            if not found:
                return []
            out += found
        return out

    def _field(self, file: _File, name: str, before: int) -> list[_Type]:
        written = re.compile(rf"(?:^[ \t]+|[{{;][ \t]*)(?:\w+[ \t]*,[ \t]*)*{name}(?:[ \t]*,[ \t]*\w+)*[ \t]+{_TYPE}"
                             rf"|(?<![\w.]){name}[ \t]*:[ \t]*(?:make\([ \t]*)?(?=map\[|[A-Za-z_][\w.]*\{{)", re.M)
        here = [m.end() for m in written.finditer(file.source.code)]
        if here:
            return [(file, next((at for at in reversed(here) if at < before), here[0]))]
        for files in self._around(file, name):
            if out := [(f, m.end()) for f in files for m in written.finditer(f.source.code) if ":" not in m.group()]:
                return out
        return []

    def _value(self, file: _File, at: int, place: int, steps: int) -> list[_Type]:
        """The type of what is assigned at ``at``; ``place`` is the position of the name, in `seen, err := load()`."""
        source, code = file.source, file.source.code
        end = next((m.start() for m in source.outside(_ENDS, at, len(code))), len(code))
        values = source.split(at, end)
        if not steps or not values or len(values) > 1 and place >= len(values):
            return []
        at, end = values[place] if len(values) > 1 else values[0]
        alone = place == 0 or len(values) > 1
        if _MAP.match(code, at):
            return [(file, at)] if alone else []
        if made := re.compile(r"make\([ \t]*").match(code, at):
            return [(file, made.end())] if alone else []
        name = _NAME.match(code, at)
        if not name:
            return []
        after = name.end()
        if code[after:after + 1] == "[":  # `group[string]{}`; an element of something is not followed
            after = source.end(after) or end
            if code[after:after + 1] not in ("{", "("):
                return []
        if after >= end:
            return self._named(file, name.group(), at, steps - 1) if alone else []
        if source.end(after) != end:
            return []
        if code[after] == "{":
            return [(file, at)] if alone else []
        return self._returned(file, name.group(), 0 if len(values) > 1 else place, at, steps - 1) if code[after] == "(" else []

    def _returned(self, file: _File, name: str, place: int, before: int, steps: int) -> list[_Type]:
        """What a function, or every method of that name, returns in that position; or the type of a conversion."""
        owner, _, last = name.rpartition(".")
        if owner and not self._is_package(file, owner, before):
            found = next((found for files in self._around(file, last) if (found := [(f, g) for f in files for g in f.functions if g.name == last and g.receiver])), [])
        else:
            found = [(f, g) for f in (self._imported(file, owner, last) if owner else self._package(file, last)) for g in f.functions if g.name == last and not g.receiver]
            if not found:
                return self._types(file, name) if place == 0 else []
        out = [_result(f, g, place) for f, g in found]
        return [t for t in out if t] if all(out) else []


def _within(file: _File, at: int) -> _Function | None:
    return next((f for f in file.functions if f.body[0] < at < f.body[1]), None)


def _declaration(file: _File, within: _Function, name: str, before: int) -> re.Match | None:
    """The last declaration of a name before a place of its function: `:=`, `var` or a parameter. A later `=` cannot change
    the type of a variable."""
    pattern = (rf"(?<![\w.])(?P<first>(?:\w+[ \t]*,[ \t]*)*){name}(?:[ \t]*,[ \t]*\w+)*[ \t]*(?P<is>:=)[ \t]*"
               rf"|\bvar[ \t]+(?:\w+[ \t]*,[ \t]*)*{name}(?:[ \t]*,[ \t]*\w+)*[ \t]+(?:(?P<given>=[ \t]*)|{_TYPE})"
               rf"|[(,]\s*{name}(?:[ \t]*,[ \t]*\w+)*[ \t]+{_TYPE}")
    found = None
    for found in re.compile(pattern).finditer(file.source.code, within.signature[0], before):
        pass
    return found


def _result(file: _File, function: _Function, place: int) -> _Type | None:
    source, (start, end) = file.source, (function.signature[1], function.body[0])
    start += len(source.code[start:end]) - len(source.code[start:end].lstrip())
    if source.code[start:start + 1] != "(":
        return (file, start) if place == 0 and start < end else None
    items = source.split(start + 1, (source.end(start) or end) - 1)
    named = [re.compile(rf"(?!map\b|func\b|chan\b|struct\b|interface\b)\w+[ \t]+{_TYPE}").match(source.code, a, b) for a, b in items]
    if place >= len(items):
        return None
    if any(named):  # `(found names, err error)`, `(seen, left names)`
        return next(((file, m.end()) for m in named[place:] if m), None)
    return file, items[place][0]
