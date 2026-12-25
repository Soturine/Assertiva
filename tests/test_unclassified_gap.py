"""LOCAL_CHECK_NOT_OBSERVED_IN_CI: what a missing entry is worth depends on what is known about it (issue #50).

A `generate` or `seed` script was reported exactly like a missing lint: high, and `--fail-on high-findings` stopped a
pipeline for it. Nothing leaves the gap and nothing unknown is called covered. The finding stays high as soon as one
entry is a recognized check, a hook, a declared gate, or a script whose own name or command says it verifies something
(`test:security`). Only when every entry is a script about which nothing says so is it medium, and it says why.
Names can only raise the severity: no name is on a list of harmless ones."""

import json

import pytest

from assertiva import cli
from assertiva.report_html import render_html
from assertiva.verification import discover_surface, surface_findings

from conftest import write

CI = "on: push\njobs:\n  v:\n    runs-on: ubuntu-latest\n    steps:\n      - run: {}\n"
OPAQUE = {"generate": "node scripts/generate.mjs", "seed": "node scripts/seed.mjs"}


def _project(root, scripts, step="npm run check"):
    write(root / "package.json", json.dumps({"name": "app", "scripts": {"check": "vitest run", **scripts}}))
    write(root / ".github" / "workflows" / "ci.yml", CI.format(step))
    return root


def _gap(root, scripts, step="npm run check"):
    found = {f.code: f for f in surface_findings(discover_surface(_project(root, scripts, step)))}
    return found.get("LOCAL_CHECK_NOT_OBSERVED_IN_CI")


def test_unclassified_scripts_are_named_inside_the_gap(tmp_path):
    found = _gap(tmp_path, {"generate": "node scripts/generate.mjs", "lint": "eslint ."})
    assert set(found.evidence["checks"]) == {"package-script:generate", "package-script:lint"}  # nothing leaves the gap
    assert found.evidence["unclassified"] == ["package-script:generate"]
    assert "may not be checks" in found.evidence["unclassified_note"]


def test_a_gap_of_known_checks_says_nothing_new(tmp_path):
    found = _gap(tmp_path, {"lint": "eslint ."})
    assert found.evidence["checks"] == ["package-script:lint"]
    assert "unclassified" not in found.evidence and "unclassified_note" not in found.evidence


def test_a_gap_of_only_opaque_scripts_is_medium_and_still_a_gap(tmp_path):
    found = _gap(tmp_path, OPAQUE)
    assert found.severity == "medium" and "may or may not be checks" in found.summary
    assert found.evidence["checks"] == ["package-script:generate", "package-script:seed"] == found.evidence["unclassified"]
    assert found.evidence["state"] == "NOT_OBSERVED" and "severity_basis" in found.evidence


@pytest.mark.parametrize("scripts", [
    {"lint": "eslint ."}, {"build": "tsc -p ."}, {"types": "tsc --noEmit"}, {"unit": "jest"},  # recognized
    {"test:security": "node tools/security.mjs"}, {"verify": "node tools/v.mjs"}, {"typeCheck": "node tools/t.mjs"},  # says so by name
    {"guard": "node tests/js/security.test.mjs"}, {"rules": "node scripts/validate-rules.mjs"},  # says so by command
])
def test_one_real_or_stated_check_keeps_the_gap_high_whatever_is_beside_it(tmp_path, scripts):
    for name, extra in (("alone", {}), ("mixed", OPAQUE)):
        found = _gap(tmp_path / name, {**scripts, **extra})
        assert found.severity is None, found  # the code's default: high
        assert "severity_basis" not in found.evidence and "a green pipeline does not cover them" in found.summary


def test_a_hook_or_a_declared_gate_is_a_check_by_what_it_is(tmp_path):
    hook = _project(tmp_path / "hook", {})
    write(hook / ".pre-commit-config.yaml", "repos:\n  - repo: local\n    hooks:\n      - id: house-rule\n        name: x\n"
                                            "        entry: ./tools/house\n        language: system\n")
    gate = _project(tmp_path / "gate", {})
    write(gate / ".assertiva.toml", '[[checks]]\nid = "release"\ncommand = "node tools/release.mjs"\nruns = ["npx vitest run"]\n')
    for root in (hook, gate):
        found = next(f for f in surface_findings(discover_surface(root)) if f.code == "LOCAL_CHECK_NOT_OBSERVED_IN_CI")
        assert found.severity is None and found.evidence["unclassified"], root


def test_running_the_scripts_in_ci_closes_the_gap_directly_nested_or_through_corepack(tmp_path):
    scripts = {**OPAQUE, "all": "npm run generate && npm run seed"}
    for name, step in {"nested": "npm run check && npm run all", "corepack": "corepack pnpm check && corepack pnpm run all"}.items():
        assert _gap(tmp_path / name, scripts, step) is None, name


def test_an_opaque_ci_step_does_not_lower_a_stated_check(tmp_path):
    found = _gap(tmp_path, {"test:security": "node tools/security.mjs"}, "npm run check && ./tools/custom")
    assert found.severity is None


def _audit(root, capsys, *extra):
    code = cli.main(["audit", str(root), "--output", "json", *extra])
    return code, json.loads(capsys.readouterr().out)


def test_the_gate_and_the_report_follow(tmp_path, capsys):
    opaque, known = _project(tmp_path / "opaque", OPAQUE), _project(tmp_path / "known", {**OPAQUE, "lint": "eslint ."})
    code, report = _audit(known, capsys, "--fail-on", "high-findings")
    assert code != 0 and "LOCAL_CHECK_NOT_OBSERVED_IN_CI" in report["gate"]["conditions"][0]["because"]
    code, report = _audit(opaque, capsys, "--fail-on", "high-findings")
    assert "LOCAL_CHECK_NOT_OBSERVED_IN_CI" not in report["gate"]["conditions"][0]["because"]
    code, report = _audit(opaque, capsys, "--fail-on", "findings")
    assert code != 0 and "LOCAL_CHECK_NOT_OBSERVED_IN_CI" in report["gate"]["conditions"][0]["because"]  # said, not dropped
    [finding] = [f for f in report["findings"] if f["code"] == "LOCAL_CHECK_NOT_OBSERVED_IN_CI"]
    assert finding["severity"] == finding["priority"] == "medium"
    [rec] = [r for r in report["recommendations"] if r["finding"] == "LOCAL_CHECK_NOT_OBSERVED_IN_CI"]
    assert "Say what each script does" in rec["recommendation"]
    page = render_html(report)
    assert "Scripts locais sem classificação, fora do CI" in page and "Diga o que cada script faz" in page
    assert "Verificações locais ausentes no CI" not in page
