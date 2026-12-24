"""LOCAL_CHECK_NOT_OBSERVED_IN_CI says which of its entries nothing classified (issue #50).

A `generate` or `seed` script is not known to be a check, yet it was listed like one. The gap, its entries and its
severity stay as they were: a script nobody classified may still be a real check (`test:security`).
"""

import json

from assertiva.verification import discover_surface, surface_findings

from conftest import write


def _gap(root, scripts):
    write(root / "package.json", json.dumps({"name": "app", "scripts": scripts}))
    write(root / ".github" / "workflows" / "ci.yml",
          "on: push\njobs:\n  v:\n    runs-on: ubuntu-latest\n    steps:\n      - run: npm run check\n")
    return next(f for f in surface_findings(discover_surface(root)) if f.code == "LOCAL_CHECK_NOT_OBSERVED_IN_CI")


def test_unclassified_scripts_are_named_inside_the_gap(tmp_path):
    found = _gap(tmp_path, {"check": "vitest run", "generate": "node scripts/generate.mjs", "lint": "eslint ."})
    assert set(found.evidence["checks"]) == {"package-script:generate", "package-script:lint"}  # nothing leaves the gap
    assert found.evidence["unclassified"] == ["package-script:generate"]
    assert "may not be checks" in found.evidence["unclassified_note"]


def test_a_gap_of_known_checks_says_nothing_new(tmp_path):
    found = _gap(tmp_path, {"check": "vitest run", "lint": "eslint ."})
    assert found.evidence["checks"] == ["package-script:lint"]
    assert "unclassified" not in found.evidence and "unclassified_note" not in found.evidence


def test_the_severity_does_not_depend_on_it(tmp_path):
    known = _gap(tmp_path / "known", {"check": "vitest run", "lint": "eslint ."})
    unknown = _gap(tmp_path / "unknown", {"check": "vitest run", "generate": "node scripts/generate.mjs"})
    assert known.severity == unknown.severity
