"""Identity of the Assertiva runtime that produced a report (not of the audited project)."""

from __future__ import annotations

import subprocess
from functools import lru_cache
from pathlib import Path

from . import __version__, _checkout_version


def _git(checkout: Path, *args: str) -> str | None:
    try:
        done = subprocess.run(["git", "--no-optional-locks", "-C", str(checkout), *args], capture_output=True, text=True, timeout=10, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


@lru_cache(maxsize=1)
def runtime_identity() -> dict:
    """Version, install kind and, for a source checkout, the git revision of the code that is running."""
    package = Path(__file__).resolve().parent
    checkout = package.parent
    from_checkout = _checkout_version() is not None
    identity: dict = {"version": __version__, "install": "source-checkout" if from_checkout else "installed-package",
                      "revision": None, "dirty": None}
    if from_checkout and (checkout / ".git").exists():
        identity["revision"] = _git(checkout, "rev-parse", "HEAD")
        status = _git(checkout, "status", "--porcelain", "--untracked-files=no", "--", "assertiva", "pyproject.toml")
        identity["dirty"] = None if status is None else bool(status)
    return identity


def _normalized(text: str) -> bytes:
    """Content as an author wrote it: a BOM and CRLF/CR line endings (a checkout with core.autocrlf) are not changes."""
    return text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n").encode("utf-8")


def skill_identity(directory: str | Path) -> dict:
    """The Skill directory an agent was given: its declared version (``metadata.assertiva-version`` in SKILL.md), a
    digest of its instructions (SKILL.md and references/*.md, line endings normalized) and how the declared version
    compares with this engine. A byte comparison of a CRLF checkout with an LF tag reports a drift that is not one
    (FTD v2.6.0 dogfood, AXF-FTD-06); this digest does not, and a changed instruction still changes it. What the host
    agent actually loaded is not observable here: this names the files on disk only."""
    import hashlib

    import yaml

    directory = Path(directory)
    skill = directory / "SKILL.md"
    if not skill.is_file():
        return {"directory_has_skill": False, "status": "NO_SKILL_MD", "engine_version": __version__}
    text = skill.read_text(encoding="utf-8")
    declared = None
    normalized = _normalized(text).decode("utf-8")
    if normalized.startswith("---\n") and "\n---" in normalized[4:]:
        try:
            front = yaml.safe_load(normalized[4:normalized.index("\n---", 4)]) or {}
        except yaml.YAMLError:
            front = {}
        meta = front.get("metadata") if isinstance(front, dict) else None
        declared = str(meta.get("assertiva-version")) if isinstance(meta, dict) and meta.get("assertiva-version") else None
    files = [skill, *sorted((directory / "references").glob("*.md"))]
    digest = hashlib.sha256()
    for path in files:
        digest.update(path.relative_to(directory).as_posix().encode() + b"\0" + _normalized(path.read_text(encoding="utf-8")) + b"\0")
    status = "UNDECLARED" if declared is None else "MATCH" if declared == __version__ else "MISMATCH"
    return {"directory_has_skill": True, "declared_version": declared, "engine_version": __version__, "status": status,
            "instructions_sha256": digest.hexdigest(), "files": [p.relative_to(directory).as_posix() for p in files],
            "basis": "declared versions compared; the digest normalizes line endings and a BOM, so only content changes it",
            "loaded_by_host": "UNKNOWN: the engine cannot observe what the agent loaded"}
