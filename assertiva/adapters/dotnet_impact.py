""".NET impact edges: a project is compiled whole, so a test depends on every file of its project and of the projects that
reference reaches, through as many as there are (E3), and on the project files themselves (E1).

Read from the project files, without MSBuild. A file counts for every project whose folder contains it: that is what the default
globs take, unless a project removes it. What only MSBuild can work out, a test that starts a program and an assembly loaded by
its path are unknowns. Files read when the test runs have no edge, so a change there widens the selection.
"""

from __future__ import annotations

import re
from pathlib import Path, PurePosixPath

from assertiva.impact import ImpactContribution, ImpactEdge, Relation, UnknownRelation

from .dotnet_test import PROJECT, test_projects

FOREIGN = "F# and Visual Basic test projects cannot be run by file here: a change in .NET code selects the full suite"
_COMPILED = (".cs", ".fs", ".vb", ".razor", ".cshtml", ".xaml", ".resx", ".proto", ".tt")
_SHARED = ("directory.build.props", "directory.build.targets", "directory.packages.props", "directory.solution.props", "directory.solution.targets", "global.json",
           "nuget.config", "directory.build.rsp")
_ITEM = re.compile(r"<(?:Compile|Content|None|EmbeddedResource|AdditionalFiles|Page|Resource|Protobuf|AvaloniaResource|Analyzer)\s[^>]*?\b(?:Include|Update)\s*=\s*\"([^\"]+)\"", re.I)
_REFERENCE = re.compile(r"<ProjectReference\s[^>]*?\bInclude\s*=\s*\"([^\"]+)\"", re.I)
_IMPORT = re.compile(r"<Import\s[^>]*?\bProject\s*=\s*\"([^\"]+)\"", re.I)
_HINT = re.compile(r"<HintPath>\s*([^<]+?)\s*</HintPath>", re.I)
_COMMENT = re.compile(r"<!--.*?-->", re.S)
_HERE = re.compile(r"\$\((?:MSBuildThisFileDirectory|MSBuildProjectDirectory|ProjectDir)\)[\\/]?", re.I)
_MARK = re.compile(r"\[\s*(?:\w+\s*\.\s*)*(?:\w*Fact|\w*Theory|Test\w*|DataTestMethod|Property|Benchmark)\b")
_STARTS = re.compile(r"\bProcess\s*\.\s*Start\s*\(|\bnew\s+ProcessStartInfo\b")
_LOADS = re.compile(r"\bAssembly\s*\.\s*(?:LoadFrom|LoadFile|UnsafeLoadFrom)\s*\(|\bLoadFromAssemblyPath\s*\(")


def _pattern(glob: str) -> re.Pattern:
    out = re.escape(glob).replace(r"\*\*/", "(?:.*/)?").replace(r"\*\*", ".*").replace(r"\*", "[^/]*").replace(r"\?", "[^/]")
    return re.compile(out + r"\Z", re.I)


def _at(folder: str, written: str) -> str | None:
    """A path written in a project file, from the root; None when only MSBuild knows it or it leaves the project."""
    path = _HERE.sub("", written.strip()).replace("\\", "/")
    if "$(" in path or "@(" in path or re.match(r"[A-Za-z]:|/", path):
        return None
    parts = [p for p in folder.split("/") if p]
    for part in path.split("/"):
        if part == "..":
            if not parts:
                return None
            parts.pop()
        elif part not in ("", "."):
            parts.append(part)
    return "/".join(parts)


def _above(folder: str, other: str) -> bool:
    return not other or folder == other or folder.startswith(other + "/")


class DotnetImpactAdapter:
    adapter_id = "dotnet-impact"

    def impact(self, root: Path, revision: str, files: list[str]) -> ImpactContribution:
        root, out = Path(root), ImpactContribution()
        tests = test_projects(root)
        if not tests:
            return out
        if any(not t.endswith(".csproj") for t in tests):
            out.limitations.append(FOREIGN)
            return out
        known = {f.lower(): f for f in files}
        built = [f for f in files if not {"bin", "obj", "node_modules"} & set(PurePosixPath(f).parts[:-1])]
        compiled = [f for f in built if f.lower().endswith(_COMPILED)]
        shared = [f for f in built if PurePosixPath(f).name.lower() in _SHARED]
        projects = {f: (PurePosixPath(f).parent.as_posix() if "/" in f else "") for f in built if PROJECT.search(f)}
        texts: dict[str, str] = {}

        def text(rel: str) -> str:
            if rel not in texts:
                texts[rel] = _COMMENT.sub("", (root / rel).read_text(encoding="utf-8-sig", errors="replace"))
            return texts[rel]

        def edge(source, target, relation, tier, provenance):
            out.edges.append(ImpactEdge(source, target, relation, revision, tier, provenance))

        def unknown(node, reason):
            out.unknowns.append(UnknownRelation(node, reason, revision, ".NET project file"))

        out.nodes = {*compiled, *projects, *shared}
        contents: dict[str, list[str]] = {}
        for project, folder in projects.items():
            node = f"net:{project}"
            contents[project] = [f for f in compiled if _above(PurePosixPath(f).parent.as_posix() if "/" in f else "", folder)]
            for file in contents[project]:
                edge(node, file, Relation.IMPORTS, "E3", "the files of a .NET project are compiled together")
            edge(node, project, Relation.DECLARES, "E1", "the project file")
            pending, seen = [project, *(f for f in shared if _above(folder, PurePosixPath(f).parent.as_posix() if "/" in f else ""))], set()
            for config in pending[1:]:
                edge(node, config, Relation.USES_CONFIG, "E1", "MSBuild reads it for every project below its folder")
            while pending:
                source = pending.pop()
                if source in seen:
                    continue
                seen.add(source)
                here = PurePosixPath(source).parent.as_posix() if "/" in source else ""
                for written in _IMPORT.findall(text(source)):
                    if (target := known.get((_at(here, written) or "").lower())):
                        edge(node, target, Relation.IMPORTS, "E1", "Import of the project file")
                        pending.append(target)
                    elif "$(" in _HERE.sub("", written) and any(f.lower().endswith("/" + PurePosixPath(written.replace("\\", "/")).name.lower()) for f in built):
                        unknown(node, f"imports a file only MSBuild can find: {written[:80]}")
                for written in _REFERENCE.findall(text(source)):
                    for one in filter(None, map(str.strip, written.split(";"))):
                        at = _at(here, one)
                        found = [p for p in projects if at is not None and _pattern(at).match(p)]
                        for target in found:
                            if target != project:
                                edge(node, f"net:{target}", Relation.IMPORTS, "E3", "ProjectReference")
                        if not found and at is None:
                            unknown(node, f"references a project only MSBuild can find: {one[:80]}")
                for written in _ITEM.findall(text(source)):
                    for one in filter(None, map(str.strip, written.split(";"))):
                        at = _at(here, one)
                        if at is None:
                            if PurePosixPath(one.replace("\\", "/")).suffix.lower() in _COMPILED:
                                unknown(node, f"compiles files only MSBuild can find: {one[:80]}")
                            continue
                        for target in (built if any(c in at for c in "*?") else [known[at.lower()]] if at.lower() in known else []):
                            if _pattern(at).match(target):
                                edge(node, target, Relation.IMPORTS, "E1", "an item of the project file")
                for written in _HINT.findall(text(source)):
                    if target := known.get((_at(here, written) or "").lower()):
                        edge(node, target, Relation.USES_ARTIFACT, "E1", "HintPath of the project file")
                    elif re.search(r"[\\/]bin[\\/]", written):
                        unknown(node, f"uses an assembly that another build leaves: {written[:80]}")
        for project in tests:
            if project not in projects:
                continue
            node, marked = f"net:{project}", []
            for file in contents[project]:
                if not file.endswith(".cs"):
                    continue
                code = text(file)
                if _MARK.search(code):
                    marked.append(file)
                if _STARTS.search(code):
                    unknown(node, "a test starts another program: the code behind it is not named by a reference")
            for file in marked or [f for f in contents[project] if f.endswith(".cs")]:  # tests may come from a base class of another project
                out.tests.add(file)
                edge(file, node, Relation.TESTS, "E3", "the project the test is compiled in")
        for project in projects:
            if any(file.endswith(".cs") and _LOADS.search(text(file)) for file in contents[project]):
                unknown(f"net:{project}", "an assembly is loaded by its path: no reference names it")
        return out
