"""The Go modules of a project, read from `go.mod` and `go.work`: where each starts, its path and the Go it asks for."""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path, PurePosixPath

# not part of the project's own packages: the go command ignores `testdata` and names that start with `_` or `.`
IGNORED = frozenset({"vendor", "testdata", "node_modules"})
_TEST_DIRS = frozenset({"tests", "test"})
_FIXTURES = frozenset({"fixtures", "test-fixtures", "test_data"})
_LINE = re.compile(r"^\s*(?P<word>module|go|toolchain|use|replace|require)\s+(?P<rest>[^\n]*?)\s*$", re.M)
_COMMENT = re.compile(r"//[^\n]*")


@dataclass(frozen=True)
class Module:
    folder: str  # relative to the project, "" for its root
    path: str
    go: str | None = None
    toolchain: str | None = None
    requires: tuple[str, ...] = ()
    replaces: tuple[tuple[str, str], ...] = ()  # (module, local folder as written)

    def package(self, folder: str) -> str:
        """The import path of a folder of the module (both relative to the project)."""
        inside = folder[len(self.folder):].strip("/") if self.folder else folder
        return f"{self.path}/{inside}" if inside else self.path

    def folder_of(self, package: str) -> str | None:
        """The project folder of a package of this module; None for another module's."""
        if package != self.path and not package.startswith(self.path + "/"):
            return None
        return "/".join(filter(None, (self.folder, package[len(self.path):].strip("/"))))


def ignored(rel: str) -> bool:
    """Whether a path is one the go command skips, or a fixture project of the tests."""
    parts = PurePosixPath(rel).parts[:-1]
    if any(p in IGNORED or p.startswith(("_", ".")) for p in parts):
        return True
    return any(p in _FIXTURES and _TEST_DIRS & set(parts[:i]) for i, p in enumerate(parts))


def _directives(text: str) -> dict[str, list[str]]:
    """Every value of each directive, with its block form (`require ( … )`) unfolded."""
    text = _COMMENT.sub("", text)
    out: dict[str, list[str]] = {}
    for block in re.finditer(r"^\s*(\w+)\s*\(([^)]*)\)", text, re.M):
        out.setdefault(block[1], []).extend(line.strip() for line in block[2].splitlines() if line.strip())
    for line in _LINE.finditer(re.sub(r"^\s*\w+\s*\([^)]*\)", "", text, flags=re.M)):
        out.setdefault(line["word"], []).append(line["rest"])
    return out


def _read(path: Path) -> dict[str, list[str]]:
    try:
        return _directives(path.read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return {}


def read_module(root: Path, folder: str) -> Module | None:
    said = _read(root / folder / "go.mod")
    name = next(iter(said.get("module", [])), "").strip('"`')
    if not name:
        return None
    replaces = []
    for line in said.get("replace", []):
        old, _, new = line.partition("=>")
        if new.strip().startswith((".", "/")):
            replaces.append((old.split()[0], new.strip()))
    return Module(folder, name, next(iter(said.get("go", [])), None), next(iter(said.get("toolchain", [])), None),
                  tuple(line.split()[0] for line in said.get("require", []) if line.split()), tuple(replaces))


def workspace(root: Path) -> list[str] | None:
    """The folders a root `go.work` uses, as written; None without one."""
    return [u.strip('"`') for u in _read(root / "go.work").get("use", [])] if (root / "go.work").is_file() else None


def modules(root: str | Path, files: list[str] | None = None) -> list[Module]:
    """The modules of the project, the root's first. Fixtures of the tests, `vendor` and `testdata` are not its modules."""
    root = Path(root)
    if files is None:
        from assertiva.workspace import project_files

        files = project_files(root)
    folders = sorted(str(PurePosixPath(f).parent).replace(".", "", 1) if "/" not in f else str(PurePosixPath(f).parent)
                     for f in files if PurePosixPath(f).name == "go.mod" and not ignored(f))
    return [m for folder in folders if (m := read_module(root, folder))]


def owner(found: list[Module], rel: str) -> Module | None:
    """The module a project file belongs to: the deepest one that holds it."""
    holding = [m for m in found if not m.folder or rel.startswith(m.folder + "/")]
    return max(holding, key=lambda m: len(m.folder), default=None)


def folder_of(found: list[Module], package: str) -> str | None:
    """The project folder of an import path, through the most specific module."""
    if ".." in package.split("/"):
        return None  # not an import path, and it would lead out of the project
    places = [(len(m.path), f) for m in found if (f := m.folder_of(package)) is not None]
    return max(places)[1] if places else None


@lru_cache(maxsize=4096)
def is_test_name(name: str, prefix: str = "Test") -> bool:
    """`TestX`, `Test_x`, `Test2` and `Test`, not `Testing`: what the go command takes as a test."""
    rest = name[len(prefix):]
    return name.startswith(prefix) and not rest[:1].islower()
