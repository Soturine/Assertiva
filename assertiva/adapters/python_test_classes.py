"""Which top-level classes of a Python test module a native runner would collect (bounded, static).

pytest collects `Test*` classes and every unittest.TestCase subclass whatever its name; unittest collects
TestCase subclasses only, with methods prefixed `test`. Bases are resolved only through `import unittest
[as u]`, `from unittest import TestCase [as T]`, builtins and classes defined in the same module. Anything
else (bases imported from other modules, star imports, computed bases, metaclasses) is UNRESOLVED, never
guessed: a class is not a TestCase just because it has `test_*` methods. Native collection is authoritative.

``project_resolver`` (opt-in) follows a base imported from a module of the same project, by its file, a bounded
number of hops: a helper double whose plain base lives in another test module is then proven not a TestCase
(FTD v2.6.0 dogfood, AXF-FTD-03). A module that matches no file or several files stays unresolved.
"""

from __future__ import annotations

import ast
import builtins
from enum import Enum
from functools import lru_cache
from pathlib import Path
from typing import Callable

TESTCASE_METHOD_PREFIX = "test"  # unittest.TestLoader.testMethodPrefix
_UNITTEST_CASES = {"TestCase", "IsolatedAsyncioTestCase"}
# Frameworks whose documented test bases are unittest.TestCase subclasses (imported by name from these modules).
_CASE_MODULES = {
    "unittest": _UNITTEST_CASES,
    "django.test": {"SimpleTestCase", "TestCase", "TransactionTestCase", "LiveServerTestCase"},
    "rest_framework.test": {"APISimpleTestCase", "APITestCase", "APITransactionTestCase", "APILiveServerTestCase"},
}


@lru_cache(maxsize=512)
def nodes(node: ast.AST) -> tuple[ast.AST, ...]:
    """`ast.walk(node)`, kept: about fifteen readers walk the same test one after the other, and nothing edits a tree.
    The bound holds the functions of a large module; older trees are released."""
    return tuple(ast.walk(node))


class ClassKind(str, Enum):
    TESTCASE = "TESTCASE"  # proven unittest.TestCase subclass, any name
    PYTEST_CLASS = "PYTEST_CLASS"  # `Test*` class not proven to be a TestCase (pytest naming rule)
    UNRESOLVED = "UNRESOLVED"  # base classes could not be resolved statically
    NOT_COLLECTED = "NOT_COLLECTED"


# (module, relative level, imported name) -> True: a TestCase; False: proven not; None: unknown
Resolver = Callable[[str, int, str], "bool | None"]


def _case_map(tree: ast.Module, resolve: Resolver | None = None) -> dict[str, bool | None]:
    """Top-level class -> True (proven TestCase), False (proven not), None (unresolved)."""
    modules: set[str] = set()  # local names bound to the unittest module
    cases: set[str] = set()  # local names bound to unittest.TestCase (or a stdlib subclass)
    imported: set[str] = set()
    origins: dict[str, tuple[str, int, str]] = {}  # local name -> where a `from X import Y` took it from
    star = False
    for node in tree.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "unittest":
                    modules.add(alias.asname or "unittest")
                else:
                    imported.add((alias.asname or alias.name).split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                star = star or alias.name == "*"
                if not node.level and alias.name in _CASE_MODULES.get(node.module or "", ()):
                    cases.add(alias.asname or alias.name)
                else:
                    imported.add(alias.asname or alias.name)
                    if alias.name != "*":
                        origins[alias.asname or alias.name] = (node.module or "", node.level, alias.name)
    classes = {node.name: node for node in tree.body if isinstance(node, ast.ClassDef)}
    memo: dict[str, bool | None] = {}

    def base_is_case(base: ast.expr, seen: frozenset[str]) -> bool | None:
        if isinstance(base, ast.Name):
            if base.id in cases:
                return True
            if base.id in classes and base.id not in imported:
                return is_case(base.id, seen)
            if base.id not in imported and not star and hasattr(builtins, base.id):
                return False
            if resolve is not None and base.id in origins and not star:
                return resolve(*origins[base.id])
            return None
        if isinstance(base, ast.Attribute) and isinstance(base.value, ast.Name) and base.value.id in modules:
            return base.attr in _UNITTEST_CASES
        return None

    def is_case(name: str, seen: frozenset[str] = frozenset()) -> bool | None:
        """True: proven TestCase; False: proven not; None: unresolved."""
        if name in memo:
            return memo[name]
        if name in seen:
            return False
        node, result = classes[name], False
        for base in node.bases:
            found = base_is_case(base, seen | {name})
            if found:
                result = True
                break
            if found is None:
                result = None
        if result is False and node.keywords:  # metaclass or class kwargs: collection may differ
            result = None
        memo[name] = result
        return result

    return {name: is_case(name) for name in classes}


def classify_classes(tree: ast.Module, resolve: Resolver | None = None) -> dict[str, ClassKind]:
    kinds = {}
    for name, case in _case_map(tree, resolve).items():
        if case:
            kinds[name] = ClassKind.TESTCASE
        elif name.startswith("Test"):
            kinds[name] = ClassKind.PYTEST_CLASS
        else:
            kinds[name] = ClassKind.UNRESOLVED if case is None else ClassKind.NOT_COLLECTED
    return kinds


def project_resolver(root: str | Path, path: str | Path, depth: int = 3, _cache: dict | None = None) -> Resolver:
    """A resolver for the module at ``path``: an imported module is the one project file it can name (next to the
    importing file, or from the project root; relative imports from the importing package), parsed and classified the
    same way, ``depth`` hops at most. Never imports project code."""
    root, path = Path(root).resolve(), Path(path).resolve()
    cache = {} if _cache is None else _cache

    def resolve(module: str, level: int, name: str) -> bool | None:
        if depth <= 0:
            return None
        parts = [p for p in module.split(".") if p]
        if level:
            base = path.parent
            for _ in range(level - 1):
                base = base.parent
            bases = [base]
        else:
            bases = [path.parent, root]
        found = set()
        for base in bases:
            for candidate in (base.joinpath(*parts).with_suffix(".py") if parts else None, base.joinpath(*parts, "__init__.py")):
                if candidate is not None and candidate.is_file():
                    try:
                        candidate.resolve().relative_to(root)
                    except ValueError:
                        continue
                    found.add(candidate.resolve())
        if len(found) != 1:
            return None
        target = found.pop()
        key = (target, depth)
        if key not in cache:
            cache[key] = None  # a cycle stays unresolved
            try:
                tree = ast.parse(target.read_text(encoding="utf-8"), filename=str(target))
            except (OSError, SyntaxError, UnicodeDecodeError, ValueError):
                return None
            cache[key] = _case_map(tree, project_resolver(root, target, depth - 1, cache))
        mapped = cache[key]
        return mapped.get(name) if mapped else None

    return resolve
