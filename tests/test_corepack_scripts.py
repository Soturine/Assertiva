"""`corepack pnpm <script>` is `pnpm <script>`: Corepack only picks the version of the package manager.

Found auditing a pnpm workspace whose CI has no global pnpm: every script the pipeline ran was reported as
LOCAL_CHECK_NOT_OBSERVED_IN_CI (high). Reproduced here on a synthetic project.
"""

import json

import pytest

from assertiva.adapters.commands import classify_command
from assertiva.adapters.package_scripts import script_calls
from assertiva.verification import VerificationKind, discover_surface, surface_findings

from conftest import write

SCRIPTS = {"build": "node build.mjs", "check": "node check.mjs", "enable": "node enable.mjs"}


@pytest.mark.parametrize("command", ["corepack pnpm check", "corepack pnpm run check", "corepack pnpm@10.1.0 check",
                                     "corepack yarn check", "corepack npm run check"])
def test_a_script_run_through_corepack_is_called(command):
    assert script_calls(command, SCRIPTS) == ["check"]


@pytest.mark.parametrize("command", ["corepack enable", "corepack enable pnpm", "corepack prepare pnpm@10.1.0 --activate",
                                     "corepack pnpm install", "corepack check", "corepack"])
def test_corepack_own_commands_call_no_script(command):
    assert script_calls(command, SCRIPTS) == []


def test_a_tool_run_through_corepack_keeps_its_kind():
    assert classify_command("corepack pnpm exec vitest run").kind is VerificationKind.TEST
    assert classify_command("corepack enable").kind is not VerificationKind.TEST


def _not_observed(tmp_path, run):
    write(tmp_path / "package.json", json.dumps({"name": "x", "scripts": {k: SCRIPTS[k] for k in ("build", "check")}}))
    write(tmp_path / ".github" / "workflows" / "ci.yml",
          "name: ci\non: push\njobs:\n  t:\n    runs-on: ubuntu-latest\n    steps:\n      - run: " + run)
    found = next((f for f in surface_findings(discover_surface(tmp_path)) if f.code == "LOCAL_CHECK_NOT_OBSERVED_IN_CI"), None)
    return set(found.evidence["checks"]) if found else set()


def test_ci_steps_through_corepack_cover_the_scripts_and_an_unrun_one_is_still_missing(tmp_path):
    assert _not_observed(tmp_path, "|\n          corepack pnpm check\n          corepack pnpm build\n") == set()
    assert _not_observed(tmp_path, "corepack pnpm check\n") == {"package-script:build"}
