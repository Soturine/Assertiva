"""Caches JavaScript tooling writes inside node_modules.

Vite and Vitest default to node_modules/.vite (dependency pre-bundling, results), Vitest may use
node_modules/.vitest, Vitest 5 keeps its file-system module cache in node_modules/.vitest-cache at the
workspace root, and many tools use node_modules/.cache. When node_modules is linked into a
disposable copy, these writes would land in the audited project; Node adapters declare them so the
copy keeps them local (see ``workspace.link_installed``).
"""

from __future__ import annotations

from pathlib import Path

NODE_TOOL_CACHE_ENTRIES: tuple[str, ...] = (".vite", ".vitest", ".vitest-cache", ".cache", ".vite-temp")


class NodeProject:
    """What every Node runner needs installed, and which packages are the project's own."""

    def installed_dependencies(self) -> tuple[str, ...]:
        return ("node_modules",)  # ignored by projects, so linked into copies rather than copied

    def tool_cache_entries(self) -> tuple[str, ...]:
        return NODE_TOOL_CACHE_ENTRIES  # written inside node_modules; kept in the copy, not linked

    def dependency_folders(self, root) -> list[str]:
        from .javascript_imports import workspace_packages

        return sorted({p.relative_to(root).as_posix() for p in workspace_packages(Path(root)).values()})

    def built_packages(self, root) -> list[tuple[str, list[str]]]:
        """Packages of the project whose entry points are files on disk, by the first folder that holds each."""
        from .javascript_imports import entry_points, workspace_packages

        root, out = Path(root), []
        for folder in workspace_packages(root).values():
            tops = {p.relative_to(folder).parts[0] for p in entry_points(folder)}
            if tops:
                out.append((folder.relative_to(root).as_posix(), sorted(tops)))
        return sorted(out)
