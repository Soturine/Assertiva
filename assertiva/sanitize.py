"""Sanitizing text copied from a project's own output into an exportable report (a collection or load error).

Versioned rules; truncation is not sanitization, so these run first and the bound applies last.
"""

from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path

from .process import redact

SANITIZER_VERSION = 1
_TOKEN_SHAPES = re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|sk-[A-Za-z0-9_-]{20,}|"
                           r"xox[abprs]-[A-Za-z0-9-]{10,}|AKIA[0-9A-Z]{16}|eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{5,})")
_BEARER = re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]{8,}")
_EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}\b")
_ABSOLUTE_PATH = re.compile(r"(?:\\\\[^\\/\s'\"]+[\\/]|[A-Za-z]:[\\/]|/(?:home|Users|root|tmp|var|private|mnt|opt|srv)/)[^\s'\"]*")


def sanitize_message(text: str | None, limit: int = 300) -> str | None:
    """A project message safe to export: credentials, known token shapes, e-mail addresses and absolute paths (they
    name users and machines) replaced, then bounded."""
    if text is None:
        return None
    out = redact(str(text))
    out = _BEARER.sub(r"\1 ***", _TOKEN_SHAPES.sub("***", out))
    out = _ABSOLUTE_PATH.sub("<path>", _EMAIL.sub("<email>", out))
    return out[:limit]


def _under(path: Path, root: Path) -> str | None:
    try:
        rel = Path(os.path.normcase(os.path.abspath(path))).relative_to(Path(os.path.normcase(os.path.abspath(root))))
    except ValueError:
        return None
    # the relative part in the original case: normcase lowers it on Windows
    return Path(os.path.abspath(path)).as_posix()[-len(rel.as_posix()):] if rel.parts else ""


def named_path(path, roots: dict | None = None) -> str | None:
    """A path written relative to a named root (`<WORKSPACE>`, `<TEMP>`, `<HOME>`) when it lies under one, so a report
    does not carry the local user profile (#18). Most specific first: the caller's roots, then the temporary directory
    (inside the profile on Windows), then the home directory. A relative path, or one under no root, is kept."""
    if path is None:
        return None
    path = Path(str(path))
    if not path.is_absolute():
        return path.as_posix()
    candidates = [*(roots or {}).items(), ("<TEMP>", Path(tempfile.gettempdir())), ("<HOME>", Path.home())]
    for name, root in candidates:
        rel = _under(path, Path(root))
        if rel is not None:
            return f"{name}/{rel}" if rel else name
    return str(path)
