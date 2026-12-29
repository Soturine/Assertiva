"""Rust impact edges: a crate is compiled whole, so a test depends on every file of its package and of the packages of the
project it depends on, through as many as there are (E3), and on their `Cargo.toml` (E1).

A file directly in `tests/` is a program of its own: it also depends on the shared files there, not on the other programs.
Read from the files, without Cargo. A test that starts a program of another package is an unknown; files read when the test
runs have no edge, so a change there widens the selection.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path, PurePosixPath

from assertiva.impact import ImpactContribution, ImpactEdge, Relation, UnknownRelation

from .rust_tests import _MARK, packages

_INCLUDE = re.compile(r"\binclude(?:_str|_bytes)?!\s*[(\[{]\s*(?:concat!\s*\(\s*env!\s*\(\s*\"CARGO_MANIFEST_DIR\"\s*\)\s*,\s*(?P<root>\"[^\"]+\")|(?P<near>\"[^\"]+\"))")
_MODULE = re.compile(r"(?:#\s*\[\s*path\s*=\s*\"(?P<path>[^\"]+)\"\s*\]\s*)?(?:pub(?:\([^)]*\))?\s+)?\bmod\s+(?P<name>\w+)\s*;")
_MACRO = re.compile(r"\bmacro_rules!\s*(\w+)")
_STARTS = re.compile(r"\bCommand\s*::\s*new\s*\(")
_OWN_PROGRAM = re.compile(r"CARGO_BIN_EXE_|\bcargo_bin(?:_cmd)?\b")
_APART = ("tests/", "examples/", "benches/")
_CONFIG = (".cargo/config.toml", ".cargo/config", "rust-toolchain", "rust-toolchain.toml", "clippy.toml")


def _toml(path: Path) -> dict:
    try:
        return tomllib.loads(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError):
        return {}


def _join(folder: str, written: str) -> str | None:
    parts = [p for p in folder.split("/") if p]
    for part in written.replace("\\", "/").split("/"):
        if part == "..":
            if not parts:
                return None
            parts.pop()
        elif part not in ("", "."):
            parts.append(part)
    return "/".join(parts)


def _dependencies(manifest: dict) -> dict:
    tables = [manifest, *(t for t in (manifest.get("target") or {}).values() if isinstance(t, dict))]
    return {f"{kind}:{name}": (name, spec) for table in tables for kind in ("dependencies", "dev-dependencies", "build-dependencies", "dev_dependencies", "build_dependencies")
            for name, spec in (table.get(kind) or {}).items()}


def _local(folder: str, manifest: dict, above: list[tuple[str, dict]]) -> tuple[set[str], list[str]]:
    """The folders of the packages a package depends on by a path, and the dependencies whose path is not known."""
    out, lost = set(), []
    for name, spec in _dependencies(manifest).values():
        here = folder
        if isinstance(spec, dict) and spec.get("workspace"):
            here, spec = next(((at, (m["workspace"].get("dependencies") or {}).get(name)) for at, m in above if "workspace" in m), (folder, None))
        if isinstance(spec, dict) and isinstance(spec.get("path"), str):
            target = _join(here, spec["path"])
            out.add(target) if target is not None else lost.append(name)
    for at, m in above:  # a patch replaces a package for the whole workspace
        for table in (m.get("patch") or {}).values():
            out |= {target for spec in table.values() if isinstance(spec, dict) and isinstance(spec.get("path"), str) and (target := _join(at, spec["path"])) is not None}
    return out, lost


class CargoImpactAdapter:
    adapter_id = "cargo-impact"

    def impact(self, root: Path, revision: str, files: list[str]) -> ImpactContribution:
        root, out = Path(root), ImpactContribution()
        folders = packages(root)
        if not folders:
            return out
        known = set(files)

        def edge(source, target, relation, tier, provenance):
            out.edges.append(ImpactEdge(source, target, relation, revision, tier, provenance))

        def inside(rel: str) -> str | None:
            return max((f for f in folders if not f or rel.startswith(f + "/")), key=len, default=None)

        manifests = {f: _toml(root / f / "Cargo.toml") for f in folders}
        roots = {f: m for f in {"", *(p.as_posix() for folder in folders for p in PurePosixPath(folder).parents if p.as_posix() != ".")}
                 if f not in manifests and (m := _toml(root / f / "Cargo.toml"))}
        own: dict[str, list[str]] = {f: [] for f in folders}
        for rel in files:
            if rel.endswith(".rs") and (folder := inside(rel)) is not None:
                own[folder].append(rel)
        for folder in folders:
            crate, shared, prefix = f"rs:{folder or '.'}", f"rs-tests:{folder or '.'}", f"{folder}/" if folder else ""
            manifest = f"{prefix}Cargo.toml"
            out.nodes |= {*own[folder], manifest}
            edge(crate, manifest, Relation.DECLARES, "E1", "the package's Cargo.toml")
            above = [(f, {**manifests, **roots}[f]) for f in sorted({**manifests, **roots}, key=len, reverse=True) if not f or folder == f or folder.startswith(f + "/")]
            for at, m in above:
                if at != folder and "workspace" in m:
                    out.nodes.add(f"{at}/Cargo.toml".lstrip("/"))
                    edge(crate, f"{at}/Cargo.toml".lstrip("/"), Relation.USES_CONFIG, "E1", "the Cargo.toml of the workspace")
            for name in _CONFIG:
                for at in {"", *(a for a, _ in above), folder}:
                    if (config := f"{at}/{name}".lstrip("/")) in known:
                        out.nodes.add(config)
                        edge(crate, config, Relation.USES_CONFIG, "E1", "Cargo reads it for the packages below its folder")
            needs, lost = _local(folder, manifests[folder], above)
            for target in sorted(needs - {folder}):
                if target in manifests:
                    edge(crate, f"rs:{target or '.'}", Relation.IMPORTS, "E3", "a path dependency")
            for name in lost:
                out.unknowns.append(UnknownRelation(crate, f"depends on {name} by a path outside the project", revision, manifest))
            text = {rel: (root / rel).read_text(encoding="utf-8", errors="replace") for rel in own[folder]}
            makers = {m for code in text.values() for m in _MACRO.findall(code) if any(_MARK.search(c) for c in text.values() if f"macro_rules! {m}" in c)}
            making = re.compile(rf"\b(?:{'|'.join(sorted(makers))})!") if makers else None
            programs = {r for r in own[folder] if (part := PurePosixPath(r[len(prefix):]).parts)[0] == "tests" and (len(part) == 2 or len(part) == 3 and part[2] == "main.rs")}
            for rel in list(programs):  # a program another one takes as a module is shared
                here = PurePosixPath(rel).parent.as_posix()
                for m in _MODULE.finditer(text[rel]):
                    programs -= {p for p in (_join(here, m["path"]) if m["path"] else None, f"{here}/{m['name']}.rs") if p and p != rel}
            for rel in own[folder]:
                apart = rel[len(prefix):].startswith(_APART)
                if not apart:
                    edge(crate, rel, Relation.IMPORTS, "E3", "the files of a crate are compiled together")
                elif rel[len(prefix):].startswith("tests/") and rel not in programs:
                    edge(shared, rel, Relation.USES_HELPER, "E3", "shared by the programs of the tests folder")
                node = rel if apart else crate
                for m in _INCLUDE.finditer(text[rel]):
                    written = (m["root"] or m["near"]).strip('"')
                    target = _join(folder if m["root"] else PurePosixPath(rel).parent.as_posix().removeprefix("."), written)
                    if target in known:
                        out.nodes.add(target)
                        edge(node, target, Relation.IMPORTS, "E1", "included in the program when it is compiled")
                documented = rel[len(prefix):] == "src/lib.rs" and any("```" in c for r, c in text.items() if r.startswith(f"{prefix}src/"))
                if not (_MARK.search(text[rel]) or making and making.search(text[rel]) or documented or rel in programs):
                    continue
                out.tests.add(rel)
                edge(rel, crate, Relation.TESTS, "E3", "the package the test is compiled with")
                if apart:
                    edge(rel, shared, Relation.USES_HELPER, "E3", "shared by the programs of the tests folder")
                if _STARTS.search(text[rel]) and not _OWN_PROGRAM.search(text[rel]):
                    out.unknowns.append(UnknownRelation(rel, "the test starts another program: the code behind it is not named by an import", revision, "Rust source"))
        return out
