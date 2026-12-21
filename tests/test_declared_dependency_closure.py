"""The wheel's own modules import only the standard library, Assertiva and its declared dependencies at module level.

The tag self-qualification checks this on the built wheel (DECLARED_DEPENDENCY_CLOSURE); it failed for v1.2.0 and
v1.3.0 because the Cosmic Ray session helper, a file run by the project's interpreter and never imported by
Assertiva, imported `cosmic_ray` at module level. This keeps the same rule in the fast suite, so a new top-level import
of an undeclared package fails a pull request instead of a release tag.
"""

import ast
import sys
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PROVIDES = {"pyyaml": "yaml"}  # distribution -> import name where they differ


def _declared() -> set[str]:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    names = set()
    for requirement in project.get("dependencies", []):
        name = requirement.split(";")[0].split("[")[0]
        for mark in "<>=!~ ":
            name = name.split(mark)[0]
        names.add(PROVIDES.get(name.lower(), name.lower().replace("-", "_")))
    return names


def _module_level_imports(tree: ast.Module):
    """Imports executed whenever the module is imported: its body, not inside a function, class, `if` or `try`."""
    for node in tree.body:
        if isinstance(node, ast.Import):
            yield from ((node.lineno, alias.name.split(".")[0]) for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and not node.level and node.module:
            yield node.lineno, node.module.split(".")[0]


@pytest.mark.parametrize("path", sorted((ROOT / "assertiva").rglob("*.py")), ids=lambda p: p.relative_to(ROOT).as_posix())
def test_module_level_imports_are_declared(path):
    allowed = set(sys.stdlib_module_names) | {"assertiva", "__future__"} | _declared()
    found = [(line, name) for line, name in _module_level_imports(ast.parse(path.read_text(encoding="utf-8"))) if name not in allowed]
    assert not found, f"{path.name} imports undeclared packages at module level: {found}"
