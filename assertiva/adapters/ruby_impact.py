"""Ruby impact edges between test files; a change anywhere else selects the full suite.

What a Ruby test runs is not in its text: `require` loads whole libraries, and plugins, hooks and `const_get` join the rest while the
program runs. Measured against the coverage of each test file of public gems, a graph by names chose nearly every test and still
missed some, so none is made. A changed test file is different: it runs by itself, and it matters to another one only through a
constant that one mentions, a `require`, or something it adds for every test (a method outside every class, a class of the project or of
Ruby it reopens, shared examples, settings of the tool).
"""

from __future__ import annotations

import re
from pathlib import Path, PurePosixPath

from assertiva.impact import ImpactContribution, ImpactEdge, Relation, UnknownRelation

from .ruby_source import read
from .ruby_tests import _CLASS, _DEF, is_test_file

ONLY_TESTS = "a Ruby change outside the test files selects the full suite: what a Ruby test runs is known only when it runs"
_SKIP = {"vendor", "node_modules", ".git", ".bundle"}
_NAMED = re.compile(r"(?:_spec|_test)\.rb$|(?:^|/)test_\w+\.rb$")
_HELPER = re.compile(r"(?:^|/)(?:\w+_)?(?:spec|test)_helper\.rb$|(?:^|/)test_case\.rb$")
_NAME = re.compile(r"(?<![\w$@])[A-Z]\w*")
_ASSIGNED = re.compile(r"(?m)(?:^|;)[ \t]*(?P<name>[A-Z]\w*)[ \t]*(?:\|\|)?=(?![=~>])")
_TEXT = re.compile(r"'[^'\n]*'|\"[^\"\n]*\"")
_LOADS = re.compile(r"\b(?:require|require_relative|load|autoload)\b[^\n]*?[\"'](?:[^\"'\n]*/)?(?P<name>[\w.-]+?)(?:\.rb)?[\"']")
_FOR_ALL = re.compile(r"\b(?:shared_examples(?:_for)?|shared_context|RSpec\s*\.\s*configure|RSpec::Matchers\s*\.\s*define|(?:class|module|instance)_eval|class_exec|refine|remove_const|singleton_class)\b"
                      r"|\.\s*(?:define_method|const_set)\b|\b(?:[A-Z]\w*\s*\.\s*(?:send|include|extend|prepend)|(?:Object|Kernel|Module|Class)\s*\.\s*(?!new\b)\w+)\b")
_LOOSE = re.compile(r"(?m)^[ \t]*(?:using|include|extend|prepend)\s+[A-Z]")
_READS_ALL = re.compile(r"\bDir\s*(?:\[|\.\s*(?:glob|entries|children|each_child)\b)|\b(?:Find|Pathname)\b[^\n]*\b(?:find|glob)\b")
_STARTS = re.compile(r"(?<![\w.:@$])(?:system|spawn|exec)\s*[( ]\s*[\"'\w]|\bOpen3\s*\.|\bIO\s*\.\s*popen|(?<![\w`])`[^`\n]+`|%x[{(\[]")


def _reopens(source, name_known) -> bool:
    """Whether a class or module the rest of the project (or Ruby) has gets something new here, instead of only holding the tests."""
    groups = [(m, m.start("kind"), end) for m in _CLASS.finditer(source.code) if (end := source.end(m.start("kind")))]
    for made, start, end in groups:
        if made["base"] or not name_known(made["name"].rpartition("::")[2]):
            continue
        body = list(source.code[made.end():end])
        for _, a, b in groups:
            if start < a < end:
                body[a - made.end():b - made.end()] = " " * (b - a)
        if re.search(r"\b(?:def|attr_\w+|include|extend|alias|alias_method|define_method|undef\w*|remove_method|class\s*<<)\b", "".join(body)):
            return True
    return False


def _constants(source) -> set[str]:
    return {m["name"].rpartition("::")[2] for m in _CLASS.finditer(source.code)} | {m["name"] for m in _ASSIGNED.finditer(source.code)}


def _for_all(source, name_known) -> bool:
    """Whether the file changes the run of tests that never mention it."""
    blocks = [(m.start("kind"), source.end(m.start("kind")) or 0) for m in _CLASS.finditer(source.code)]
    blocks += [(m.start(), end) for m in re.finditer(r"\bdo\b", source.code) if (end := source.end(m.start()))]
    loose = any(not any(a < m.start() < b for a, b in blocks) for found in (_DEF, _LOOSE) for m in found.finditer(source.code))
    return bool(loose or _FOR_ALL.search(source.code) or _reopens(source, name_known))


class RubyImpactAdapter:
    adapter_id = "ruby-impact"

    def names(self, path: str, text: str) -> set[str] | None:
        """What other test files can use of this one."""
        if not path.endswith(".rb"):
            return None
        source = read(text)
        return _constants(source) | ({"what it adds for every test"} if _for_all(source, lambda name: True) else set())

    def impact(self, root: Path, revision: str, files: list[str]) -> ImpactContribution:
        root, out = Path(root), ImpactContribution()
        code = [f for f in files if f.endswith(".rb") and not _SKIP & set(PurePosixPath(f).parts)]
        tests = {f for f in code if is_test_file(f) and _NAMED.search(f) and not _HELPER.search(f)}
        if not tests:
            return out
        out.nodes, out.tests = set(tests), tests
        out.limitations.append(ONLY_TESTS)
        sources = {f: read((root / f).read_text(encoding="utf-8", errors="replace")) for f in code}
        outside = {name for f in code if f not in tests for m in _CLASS.finditer(sources[f].code) for name in m["name"].split("::")}
        defines: dict[str, set[str]] = {}
        named: dict[str, set[str]] = {}
        for rel in tests:
            named.setdefault(PurePosixPath(rel).stem, set()).add(rel)
            for name in _constants(sources[rel]) - outside:
                defines.setdefault(name, set()).add(rel)

        elsewhere = {w for f in code if f not in tests for w in _NAME.findall(sources[f].raw)}  # a helper that uses a class of a test file

        def edge(source, target, relation, provenance):
            out.edges.append(ImpactEdge(source, target, relation, revision, "E3", provenance))

        for rel in sorted(tests):
            source = sources[rel]
            words = set(_NAME.findall(source.code)) | {w for text in _TEXT.findall(source.raw) for w in _NAME.findall(text)}
            for target in sorted({t for word in words & defines.keys() for t in defines[word]} - {rel}):
                edge(rel, target, Relation.IMPORTS, "mentions a constant the file defines")
            for target in sorted({t for m in _LOADS.finditer(source.raw) for t in named.get(m["name"], ())} - {rel}):
                edge(rel, target, Relation.IMPORTS, "loads the file")
            if any(rel in defines[word] for word in elsewhere & defines.keys()) or _for_all(source, lambda name: name in outside or name in _CORE):
                for test in sorted(tests - {rel}):
                    edge(test, rel, Relation.USES_HELPER, "adds something every test of the run can see")
            if _STARTS.search(source.code):
                out.unknowns.append(UnknownRelation(rel, "the test starts another program: the code behind it is not named", revision, "Ruby source"))
            if _READS_ALL.search(source.code):
                out.unknowns.append(UnknownRelation(rel, "the test looks for files in folders when it runs", revision, "Ruby source"))
        return out


_CORE = frozenset("""Object BasicObject Kernel Module Class String Symbol Array Hash Integer Float Numeric Rational Complex Range Proc Method NilClass TrueClass FalseClass
    Comparable Enumerable Enumerator IO File Dir Time Date DateTime Struct Exception StandardError Regexp MatchData Set Thread Mutex Process Signal Marshal Math
    Minitest RSpec Test Assertions TestCase ActiveSupport""".split())
