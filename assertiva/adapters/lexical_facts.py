"""One test read by its text, as facts: what the readers of PHP, Ruby and C++ share once each has found the tests and their
checks. The words of a language (its doubles, its boundaries, how it sleeps) are given in ``Words``."""

from __future__ import annotations

import re
from dataclasses import dataclass

from assertiva.effectiveness import TestFacts

from .lexical import Check, Source, checking, inside

_REMOTE, _STORE = re.compile(r"api|http|client|gateway", re.I), re.compile(r"repositor|\bdao|store|database|entitymanager", re.I)


@dataclass(frozen=True)
class Words:
    language: str
    doubles: re.Pattern  # a named group per way to make one
    boundaries: tuple[tuple[str, re.Pattern], ...]
    simulated: tuple[tuple[str, re.Pattern], ...]
    sleep: re.Pattern


def text(source: Source, start: int, end: int) -> str:
    return re.sub(r"\s+", " ", source.raw[start:end]).strip()


def surface(oracle: str) -> str:
    return "EXCEPTION" if oracle.endswith("ERROR") else "RESPONSE_STATUS" if oracle == "STATUS_ONLY" else "INTERACTION" if oracle == "INTERACTION" else "RETURN"


def may_not_run(checks: list[Check], branches: list[tuple[tuple[int, int], int | None]]) -> bool:
    """Every check sits in a branch (its span, and where the other side starts, if any) whose other side checks nothing."""
    alone = [span for span, other in branches if other is None or not any(c.start >= other for c in checks)]
    return bool(checks) and all(c.oracle != "GUARD" and inside(c.start, alone) for c in checks)


def fact(words: Words, source: Source, body: tuple[int, int], test_id: str, path: str, name: str, checks: list[Check], smells: list[str],
         rows: tuple[str, ...] = (), level: str = "", around: str = "", shared: bool = False) -> TestFacts:
    """``around`` is what the file sets up for its tests, for the boundaries it crosses."""
    from .test_facts import _basis_signals, _determinism_oracles, _level, _norm, _rungs, _time_is_subject

    raw, code = source.raw[slice(*body)], source.code[slice(*body)]
    oracles, found = _determinism_oracles([c.oracle for c in checks], [c.smell for c in checks if c.smell], len(checks))
    smells = [*found, *smells]
    if words.sleep.search(code) and not _time_is_subject(name, raw):
        smells.append("SLEEP")
    doubles = tuple(dict.fromkeys(re.split(r"\\|::|\.", next(filter(None, m.groups())))[-1] for m in words.doubles.finditer(raw) if source.code[m.start() + body[0]].strip()))
    if len(doubles) >= 4:
        smells.append("EXCESSIVE_MOCKING")
    if checks and {c.oracle for c in checks} == {"SNAPSHOT"}:
        smells.append("SNAPSHOT_ONLY")
    seen = code + "\n" + around
    simulated = {n for n, p in words.simulated if p.search(seen)} | {n for n, p in (("HTTP", _REMOTE), ("DATABASE", _STORE)) if any(p.search(d) for d in doubles)}
    boundaries = {n for n, p in words.boundaries if p.search(seen)} | simulated
    return TestFacts(test_id=test_id, path=path, language=words.language, oracles=tuple(dict.fromkeys(oracles)), assertions=len(checks), doubles=doubles,
                     boundaries=tuple(sorted(boundaries)), simulated=tuple(sorted(simulated)), surfaces=tuple(sorted({c.surface for c in checks})),
                     smells=tuple(dict.fromkeys(smells)), declared_level=_level(re.sub(r"(?<=[a-z])(?=[A-Z])", "-", path), level),
                     oracle_signature=" ; ".join(sorted(c.text for c in checks)), body_signature=_norm(raw), parameters=rows,
                     basis_signals=_basis_signals(raw), rungs=_rungs(raw + "\n" + around, boundaries, simulated), shared=shared)


def helpers_of(files: list[tuple[bool, list[tuple[str, bool, str]]]], called: re.Pattern) -> list[set[str]]:
    """For each file, given as (whether it has tests, its functions as ``checking`` takes them), the names that check something
    when it calls them: its own function first, then one of a file without tests, then one of any file."""
    support = [f for tests, functions in files if not tests for f in functions]
    shared = {name for name, _, _ in support}
    known = checking([*support, *(f for tests, functions in files if tests for f in functions if f[0] not in shared)], called)
    out = []
    for _, functions in files:
        own = {name for name, _, _ in functions}
        out.append(checking([*functions, *((name, True, "") for name in known - own)], called) if own else known)
    return out
