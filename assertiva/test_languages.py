"""Which languages a project has test files in, and which of them no runner of this audit takes.

A repository often has more than one stack. Every runner speaks for its own, so without this a suite in a language that
nothing here runs left no trace: the audit of the others read as if it covered the repository. Files are recognized by the
names their test tools use; a file that is only near the tests (a helper, a fixture) is not counted.
"""

from __future__ import annotations

import re

from .kinds_of_test import is_aside

# language, or framework where one language has several with their own file names -> the names of its test files
LANGUAGES = {name: re.compile(pattern) for name, pattern in {
    "Python": r"(?:^|/)(?:test_[^/]*|[^/]*_test)\.py$",
    "JavaScript or TypeScript": r"\.(?:test|spec)\.[cm]?[jt]sx?$|(?:^|/)__tests__/(?:.*/)?[^/.]+\.[cm]?[jt]sx?$",
    "Cypress": r"\.cy\.[cm]?[jt]sx?$",
    "Java, Kotlin, Scala or Groovy": r"(?:^|/)src/\w*[tT]est\w*/.*(?:Test|Tests|TestCase|Spec|Suite|IT)\.(?:java|kt|scala|groovy)$",
    "Lua": r"_spec\.lua$",
    "Go": r"_test\.go$",
    ".NET": r"Tests?\.(?:cs|fs|vb)$",
    "Rust": r"(?:^|/)tests/[^/]+\.rs$",
    "C or C++": r"(?:^|/)(?:test_[^/]*|[^/]*_(?:unit)?tests?|[^/]*[a-z]Tests?)\.(?:c|cc|cpp|cxx)$",
    "PHP": r"Test\.php$",
    "RSpec": r"_spec\.rb$",
    "Minitest": r"(?:^|/)test/(?:.*/)?(?:test_[^/]*|[^/]*_test)\.rb$",
    "Elixir": r"_test\.exs$",
    "Erlang": r"_(?:SUITE|tests)\.erl$",
    "Dart": r"_test\.dart$",
    "Swift": r"(?:^|/)\w*Tests/(?:.*/)?[^/]*Tests?\.swift$",
    "Objective-C": r"Tests\.mm?$",
    "Shell": r"\.bats$|(?:^|/)tests?/(?:.*/)?(?:test_[^/]*|[^/]*_test)\.sh$",
    "PowerShell": r"\.Tests\.ps1$",
    "R": r"(?:^|/)tests/testthat/test[^/]*\.[rR]$",
    "Julia": r"(?:^|/)test/runtests\.jl$",
    "Haskell": r"Spec\.hs$",
    "Clojure": r"_test\.clj[cs]?$",
    "Perl": r"(?:^|/)x?t/(?:.*/)?[^/]+\.t$",
    "Robot Framework": r"\.robot$",
}.items()}


def test_files_by_language(files: list[str]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for rel in files:
        if is_aside(rel):
            continue
        for language, pattern in LANGUAGES.items():
            if pattern.search(rel):
                out.setdefault(language, []).append(rel)
                break
    return out


def without_a_runner(files: list[str], adapters: list, runs: list) -> dict[str, list[str]]:
    """The languages whose test files no chosen runner takes and no result names. A runner that was chosen and could not
    start says so itself."""
    taken = {language for adapter in adapters for language in getattr(adapter, "test_languages", ())}
    named = {str(p).replace("\\", "/") for run in runs for inv in run.invocations for p in (inv.source_paths or (inv.declaration_id.split("::")[0],)) if p}
    return {language: found for language, found in sorted(test_files_by_language(files).items()) if language not in taken and not named & set(found)}
