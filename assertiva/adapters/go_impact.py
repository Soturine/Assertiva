"""Go impact edges: a package is compiled whole, so a test depends on every file of its package and of the packages of the
project it imports, through as many imports as there are (E3), and on its module's `go.mod` (E1).

Read from the files, without Go. A test that starts another program can depend on code no import names: that is an
unknown, never a guess. Files read when the test runs (`testdata`) have no edge, so a change there widens the selection.
"""

from __future__ import annotations

import re
from pathlib import Path, PurePosixPath

from assertiva.impact import ImpactContribution, ImpactEdge, Relation, UnknownRelation

from .go_project import folder_of, ignored, modules, owner
from .go_tests import _imports

_COMPILED = (".go", ".s", ".c", ".cc", ".cpp", ".h", ".hpp")
_EMBED = re.compile(r"^//go:embed\s+(?P<patterns>[^\n]+)", re.M)
_STARTS = re.compile(r"\bexec\.Command(?:Context)?\s*\(|\bplugin\.Open\s*\(")


def _folder(rel: str) -> str:
    parent = PurePosixPath(rel).parent.as_posix()
    return "" if parent == "." else parent


class GoImpactAdapter:
    adapter_id = "go-impact"

    def impact(self, root: Path, revision: str, files: list[str]) -> ImpactContribution:
        root, out = Path(root), ImpactContribution()
        found = modules(root, files)
        if not found:
            return out
        compiled = [f for f in files if f.endswith(_COMPILED) and not ignored(f) and not PurePosixPath(f).name.startswith(("_", "."))]
        folders = {_folder(f) for f in compiled if f.endswith(".go")}
        out.tests = {f for f in compiled if f.endswith("_test.go")}
        out.nodes = set(compiled)

        def edge(source, target, relation, tier, provenance, *limitations):
            out.edges.append(ImpactEdge(source, target, relation, revision, tier, provenance, tuple(limitations)))

        for rel in compiled:
            folder = _folder(rel)
            if folder not in folders:
                continue
            package, tests = f"go:{folder or '.'}", f"go-tests:{folder or '.'}"
            test = rel in out.tests
            if test:
                edge(rel, package, Relation.TESTS, "E3", "the package the test is compiled with")
                edge(rel, tests, Relation.USES_HELPER, "E3", "the test files of a package are compiled together")
                edge(tests, rel, Relation.USES_HELPER, "E3", "the test files of a package are compiled together")
                if module := owner(found, rel):
                    edge(rel, "/".join(filter(None, (module.folder, "go.mod"))), Relation.USES_CONFIG, "E1", "the module's go.mod")
            else:
                edge(package, rel, Relation.IMPORTS, "E3", "the files of a Go package are compiled together")
            if not rel.endswith(".go"):
                continue
            text = (root / rel).read_text(encoding="utf-8", errors="replace")
            for path in _imports(text).values():
                target = folder_of(found, path)
                if target is not None and target in folders and target != folder:
                    edge(tests if test else package, f"go:{target or '.'}", Relation.IMPORTS, "E3", "import declaration")
            for embedded in _EMBED.finditer(text):
                for pattern in embedded["patterns"].split():
                    at = "/".join(filter(None, (folder, pattern.strip('"`').removeprefix("all:"))))
                    for file in files:
                        if file == at or file.startswith(at.rstrip("/") + "/") or PurePosixPath(file).match(at):
                            edge(tests if test else package, file, Relation.IMPORTS, "E1", "go:embed")
            if test and _STARTS.search(text):
                out.unknowns.append(UnknownRelation(rel, "the test starts another program: the code behind it is not named by an import", revision, "Go source"))
        return out
