"""Variables set in front of a script call are part of the call, not another command (limit stated in PR #48).

`NODE_ENV=test npm run check` matched no runner, so LOCAL_CHECK_NOT_OBSERVED_IN_CI (high) listed a script the pipeline
runs; `cross-env CI=1 jest`, the portable spelling in package.json, was an unknown command."""

import json

import pytest

from assertiva.adapters.commands import classify_command
from assertiva.adapters.package_scripts import script_calls
from assertiva.verification import VerificationKind, discover_surface, surface_findings

from conftest import write

SCRIPTS = {"check": "node check.mjs", "lint": "eslint ."}


@pytest.mark.parametrize("command", [
    "CI=1 npm run check", "A=1 B='x y' pnpm check", "env CI=1 yarn check", "cross-env NODE_ENV=test npm run check",
    "env npm run check", "env -i PATH=/bin npm run check", "env - npm run check", "env -u CI npm run check", "env --unset=CI A=1 npm run check",
    "env -- npm run check", "env -S 'npm run check'", "env -i -S 'A=1 npm run check'", "cross-env npm run check",
    "CI=1 corepack pnpm@10.1.0 check", "npm ci && CI=1 npm run check"])
def test_a_script_called_with_variables_is_called(command):
    assert script_calls(command, SCRIPTS) == ["check"]


@pytest.mark.parametrize("command", ["CI=1", "env", "env -i", "env -C web npm run check", "env --later-option npm run check", "cross-env", "echo CI=1 npm run check", "CI=1 npm install"])
def test_what_is_not_a_plain_prefix_calls_nothing(command):
    assert script_calls(command, SCRIPTS) == []


def test_a_tool_keeps_its_kind_behind_the_portable_prefix():
    for command in ("CI=1 jest --ci", "env CI=1 jest --ci", "cross-env CI=1 jest --ci"):
        found = classify_command(command)
        assert (found.kind, found.tool, found.runner_args) == (VerificationKind.TEST, "jest", ("--ci",)), command
    assert classify_command("cross-env CI=1 node tools/x.mjs").kind is VerificationKind.UNKNOWN  # a prefix proves nothing


def test_ci_steps_with_variables_cover_their_script_and_an_unrun_one_is_still_missing(tmp_path):
    write(tmp_path / "package.json", json.dumps({"name": "x", "scripts": SCRIPTS}))
    write(tmp_path / ".github" / "workflows" / "ci.yml",
          "on: push\njobs:\n  t:\n    runs-on: ubuntu-latest\n    steps:\n      - run: NODE_ENV=test npm run check\n")
    [gap] = [f for f in surface_findings(discover_surface(tmp_path)) if f.code == "LOCAL_CHECK_NOT_OBSERVED_IN_CI"]
    assert gap.evidence["checks"] == ["package-script:lint"]
