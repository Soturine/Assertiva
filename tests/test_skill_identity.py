"""AXF-FTD-06 residual (FTD v2.6.0 dogfood; the original drift claim stays WITHDRAWN): an agent compared the Skill it
was given with a tag byte for byte, saw CRLF differences from core.autocrlf and reported a version drift that was not
one. Now the Skill declares its version and ``assertiva identity --skill DIR`` compares declared versions and a digest
with line endings normalized. Counterfactuals: a CRLF copy is the same; a changed instruction is not; a declared
version other than the engine's is a mismatch; an undeclared one is UNDECLARED, never MATCH."""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

from assertiva import __version__, cli
from assertiva.identity import skill_identity

ROOT = Path(__file__).resolve().parents[1]


def _skill_copy(tmp_path, name="skill"):
    target = tmp_path / name
    target.mkdir()
    shutil.copyfile(ROOT / "SKILL.md", target / "SKILL.md")
    shutil.copytree(ROOT / "references", target / "references")
    return target


def test_the_skill_declares_the_package_version():
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert skill_identity(ROOT)["declared_version"] == re.search(r'^version = "([^"]+)"', pyproject, re.M).group(1) == __version__


def test_line_endings_do_not_change_the_identity_but_content_does(tmp_path):
    # both endings made explicit: the checkout may already be CRLF (core.autocrlf, as on Windows CI) or LF
    lf, crlf = _skill_copy(tmp_path, "lf"), _skill_copy(tmp_path, "crlf")
    for folder, ending in ((lf, b"\n"), (crlf, b"\r\n")):
        for path in [folder / "SKILL.md", *(folder / "references").glob("*.md")]:
            path.write_bytes(path.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", ending))
    assert (crlf / "SKILL.md").read_bytes() != (lf / "SKILL.md").read_bytes()  # the bytes differ, as in the dogfood
    a, b = skill_identity(lf), skill_identity(crlf)
    assert a["instructions_sha256"] == b["instructions_sha256"] and a["status"] == b["status"] == "MATCH"
    reference = next((lf / "references").glob("*.md"))
    reference.write_text(reference.read_text(encoding="utf-8") + "\nOne more rule.\n", encoding="utf-8")
    assert skill_identity(lf)["instructions_sha256"] != b["instructions_sha256"]


def test_a_declared_mismatch_and_an_undeclared_skill_are_named(tmp_path, capsys):
    old = _skill_copy(tmp_path, "old")
    text = (old / "SKILL.md").read_text(encoding="utf-8")
    (old / "SKILL.md").write_text(text.replace(f'assertiva-version: "{__version__}"', 'assertiva-version: "0.9.0"'), encoding="utf-8")
    assert skill_identity(old)["status"] == "MISMATCH"
    assert cli.main(["identity", "--skill", str(old), "--output", "json"]) == 1
    assert json.loads(capsys.readouterr().out)["skill"]["declared_version"] == "0.9.0"
    (old / "SKILL.md").write_text(re.sub(r"metadata:\n  assertiva-version: \"[^\"]+\"\n", "", text), encoding="utf-8")
    assert skill_identity(old)["status"] == "UNDECLARED"
    assert skill_identity(tmp_path)["status"] == "NO_SKILL_MD"
    assert "UNKNOWN" in skill_identity(ROOT)["loaded_by_host"]
