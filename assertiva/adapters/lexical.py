"""Source read by its brackets and blocks, shared by the readers of languages Assertiva has no parser for.

A reader blanks comments and the text of strings (same length, so positions stay true) and gives the pairs of its
language; every bracket and block is then paired in one pass. What a test contains comes from that structure, never from
a pattern over the whole text.
"""

from __future__ import annotations

import re
from bisect import bisect_left
from collections.abc import Iterator
from dataclasses import dataclass, field

_COMMA = re.compile(",")
BRACKETS = re.compile(r"[()\[\]{}]")
_CLOSES = {")": ("(",), "]": ("[",), "}": ("{",)}


@dataclass
class Source:
    raw: str
    code: str  # the same length, with comments and the text of strings blanked
    pairs: dict[int, int] = field(default_factory=dict)  # where each block or bracket opens: where it ends
    paired: re.Pattern = BRACKETS

    def end(self, start: int) -> int | None:
        return self.pairs.get(start)

    def outside(self, pattern: re.Pattern, start: int, end: int) -> Iterator[re.Match]:
        """Matches of ``pattern`` between ``start`` and ``end`` that are not inside a nested bracket or block."""
        at = start
        while at < end:
            found = pattern.search(self.code, at, end)
            opened = self.paired.search(self.code, at, found.start() if found else end)
            if opened:
                at = max(self.end(opened.start()) or opened.end(), opened.end())
            elif found:
                yield found
                at = max(found.end(), found.start() + 1)
            else:
                return

    def split(self, start: int, end: int) -> list[tuple[int, int]]:
        """The arguments between two positions, as positions without the surrounding spaces."""
        if not self.code[start:end].strip():
            return []
        cuts = [start, *(m.end() for m in self.outside(_COMMA, start, end)), end + 1]
        out = []
        for a, b in zip(cuts, cuts[1:]):
            text = self.raw[a:b - 1]
            out.append((a + len(text) - len(text.lstrip()), a + len(text.rstrip())))
        return out


def pair(raw: str, code: str, paired: re.Pattern = BRACKETS, closes: dict[str, tuple[str, ...]] = _CLOSES) -> Source:
    source = Source(raw, code, paired=paired)
    stack: list[tuple[str, int]] = []
    for match in paired.finditer(code):
        token = match.group()
        if token not in closes:
            stack.append((token, match.start()))
        elif stack and stack[-1][0] in closes[token]:
            source.pairs[stack.pop()[1]] = match.end()
    return source


def blank(text: str) -> str:
    return re.sub(r"[^\n]", " ", text)


@dataclass(frozen=True)
class Check:
    """One verification of a test: where it is, what it compares with (``oracle``) and what it looks at (``surface``)."""

    start: int
    end: int
    oracle: str
    surface: str
    text: str
    smell: str | None = None
    setup: bool = False  # a precondition of the test when it checks something else: `local f = assert(io.open(p))`


def outermost(checks: list[Check]) -> list[Check]:
    """The checks in order, without those inside another: what an expected error's function asserts is part of it."""
    out: list[Check] = []
    for check in sorted(checks, key=lambda c: (c.start, -c.end)):
        if not (out and check.start < out[-1].end):
            out.append(check)
    return out


def between(items: list, starts: list[int], start: int, end: int) -> list:
    """The items whose start (``starts``, sorted) is in the range."""
    return items[bisect_left(starts, start):bisect_left(starts, end)]


def inside(position: int, spans: list[tuple[int, int]]) -> bool:
    return any(start <= position < end for start, end in spans)


def checking(functions: list[tuple[str, bool, str]], called: re.Pattern) -> set[str]:
    """The names, of functions given as (name, whether it checks by itself, its code), that check something: also through
    another one of them. ``called`` finds the names a piece of code calls."""
    known = {name for name, itself, _ in functions if itself}
    callers: dict[str, set[str]] = {}
    for name, itself, code in functions:
        if not itself:
            for other in set(called.findall(code)):
                callers.setdefault(other, set()).add(name)
    pending = list(known)
    while pending:
        for name in callers.get(pending.pop(), ()):
            if name not in known:
                known.add(name)
                pending.append(name)
    return known
