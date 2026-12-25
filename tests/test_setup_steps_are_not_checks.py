"""`cp`, `mv`, `rm` and `playwright install` prepare a CI step; they verify nothing.

Found auditing a Node project: both were listed in CI_ONLY_CHECK (medium). Reproduced here on a synthetic project.
"""

import json

import pytest

from assertiva.adapters.commands import classify_command
from assertiva.verification import VerificationKind, discover_surface, surface_findings

from conftest import write


@pytest.mark.parametrize("command", ["cp LICENSE dist/", "mv a b", "rm -rf dist", "npx playwright install --with-deps chromium",
                                     "playwright install-deps", "mkdir -p out && cp a out/"])
def test_a_preparation_command_is_setup(command):
    assert classify_command(command).setup_only


@pytest.mark.parametrize("command, kind", [
    ("cp a b && npx playwright test", VerificationKind.TEST),
    ("npx playwright install && npx playwright test", VerificationKind.TEST),
    ("rm -rf dist && ruff check .", VerificationKind.LINT),
])
def test_a_check_beside_it_keeps_its_kind(command, kind):
    found = classify_command(command)
    assert not found.setup_only and found.kind is kind


def test_an_unknown_command_is_still_unknown():
    found = classify_command("cp a b && ./verify-release")
    assert not found.setup_only and found.kind is VerificationKind.UNKNOWN and found.unclassified == ("./verify-release",)


def test_ci_only_checks_name_the_check_and_not_the_preparation(tmp_path):
    write(tmp_path / "package.json", json.dumps({"name": "x", "scripts": {"test": "vitest run"}}))
    write(tmp_path / ".github" / "workflows" / "ci.yml",
          "name: ci\non: push\njobs:\n  t:\n    runs-on: ubuntu-latest\n    steps:\n"
          "      - run: npx playwright install chromium\n      - run: cp LICENSE dist/\n"
          "      - run: npm test\n      - run: npm audit\n")
    [finding] = [f for f in surface_findings(discover_surface(tmp_path)) if f.code == "CI_ONLY_CHECK"]
    assert finding.evidence["checks"] == ["npm audit"]
