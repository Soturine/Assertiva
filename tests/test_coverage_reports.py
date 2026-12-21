"""Portable coverage: numerators and denominators survive; percentages over different populations
are never compared as if they measured the same thing."""

import json
import sys

import pytest

from assertiva.adapters.coverage_reports import load_coverage_report
from assertiva.candidate import DeltaState, QualificationCheck, StageStatus

from conftest import write

LCOV = """TN:
SF:src/price.js
FNF:2
FNH:1
DA:1,1
DA:2,0
LF:10
LH:8
BRF:4
BRH:3
end_of_record
SF:src/cart.js
LF:10
LH:6
BRF:6
BRH:2
end_of_record
"""
COBERTURA = """<?xml version="1.0" ?>
<coverage line-rate="0.75" branch-rate="0.5" lines-covered="15" lines-valid="20" branches-covered="5" branches-valid="10" version="7.0" timestamp="1">
  <sources><source>/project/src</source></sources>
  <packages/>
</coverage>
"""
COBERTURA_RATES_ONLY = '<?xml version="1.0" ?><coverage line-rate="0.8" branch-rate="0.6" version="1.9"><packages/></coverage>'
JACOCO = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<report name="shop">
  <package name="com/example"><counter type="LINE" missed="1" covered="1"/></package>
  <counter type="INSTRUCTION" missed="30" covered="70"/>
  <counter type="BRANCH" missed="4" covered="12"/>
  <counter type="LINE" missed="5" covered="45"/>
  <counter type="METHOD" missed="2" covered="8"/>
</report>
"""


def counts(summary, kind):
    return summary.counts[kind]["covered"], summary.counts[kind]["total"]


def test_lcov_totals_keep_numerators_and_denominators(tmp_path):
    summary = load_coverage_report(write(tmp_path / "lcov.info", LCOV))
    assert counts(summary, "line") == (14, 20) and counts(summary, "branch") == (5, 10)
    assert counts(summary, "function") == (1, 2)
    assert summary.line_percent == 70.0 and summary.branch_percent == 50.0
    assert summary.tool == "lcov"


def test_cobertura_counts_and_rates_only(tmp_path):
    full = load_coverage_report(write(tmp_path / "coverage.xml", COBERTURA))
    assert counts(full, "line") == (15, 20) and counts(full, "branch") == (5, 10) and full.tool == "cobertura"
    rates = load_coverage_report(write(tmp_path / "rates.xml", COBERTURA_RATES_ONLY))
    assert rates.line_percent == 80.0 and rates.counts == {}
    assert any("denominator" in item for item in rates.limitations)


def test_jacoco_report_level_counters(tmp_path):
    summary = load_coverage_report(write(tmp_path / "jacoco.xml", JACOCO))
    assert counts(summary, "line") == (45, 50) and counts(summary, "branch") == (12, 16)
    assert counts(summary, "instruction") == (70, 100) and counts(summary, "method") == (8, 10)
    assert summary.tool == "jacoco"


def test_coverage_py_json_and_istanbul_summary(tmp_path):
    py = load_coverage_report(write(tmp_path / "coverage.json", json.dumps(
        {"meta": {"version": "7.16.2"}, "totals": {"covered_lines": 90, "num_statements": 100, "covered_branches": 30,
                                                    "num_branches": 40, "percent_covered": 85.7}})))
    assert counts(py, "line") == (90, 100) and counts(py, "branch") == (30, 40) and py.tool == "coverage.py"
    istanbul = load_coverage_report(write(tmp_path / "coverage-summary.json", json.dumps(
        {"total": {"lines": {"total": 8, "covered": 6, "pct": 75}, "branches": {"total": 6, "covered": 3, "pct": 50},
                   "functions": {"total": 2, "covered": 2, "pct": 100}, "statements": {"total": 9, "covered": 7, "pct": 77.7}}})))
    assert counts(istanbul, "line") == (6, 8) and counts(istanbul, "branch") == (3, 6) and istanbul.tool == "istanbul"


@pytest.mark.parametrize("content", ["{", "<html/>", "SF:x\nLH:notanumber\n"])
def test_unreadable_or_unknown_reports_are_errors(tmp_path, content):
    summary = load_coverage_report(write(tmp_path / "report.txt", content))
    assert summary.error and summary.counts == {} and summary.line_percent is None


def _state(covered, total):
    from assertiva.evidence import StateEvidence
    from assertiva.models import CoverageSummary

    state = StateEvidence("s", "test")
    state.coverage.append(CoverageSummary(counts={"branch": {"covered": covered, "total": total}}, tool="fixture"))
    return state


def test_more_covered_over_a_larger_population_is_not_a_blind_percentage_judgment():
    from assertiva.evidence import compare_states

    deltas = {d.name: d for d in compare_states(_state(80, 100), _state(90, 120))}
    assert deltas["branch_covered"].state is DeltaState.IMPROVED  # 80 -> 90
    assert deltas["branch_total"].state is DeltaState.CHANGED  # 100 -> 120
    percent = deltas["branch_coverage"]
    assert (percent.baseline, percent.candidate) == (80.0, 75.0)
    assert percent.state is DeltaState.CHANGED  # not REGRESSED: different populations
    assert "80/100" in percent.note and "90/120" in percent.note and "denominator" in percent.note


def test_same_population_keeps_percentage_direction():
    from assertiva.evidence import compare_states

    deltas = {d.name: d for d in compare_states(_state(80, 100), _state(90, 100))}
    assert deltas["branch_coverage"].state is DeltaState.IMPROVED and deltas["branch_total"].state is DeltaState.UNCHANGED


@pytest.mark.parametrize(("candidate", "population_unknown", "fails"), [
    ((90, 120), True, False),  # covered up, missed up (20 -> 30): no single judgment
    ((90, 105), False, False),  # covered up, missed down (20 -> 15): better under every reading
    ((70, 120), False, True),  # fewer covered over a population that did not shrink
])
def test_coverage_stage_judges_population_changes_by_counts(candidate, population_unknown, fails):
    from assertiva.evidence import compare_states
    from assertiva.improve import _coverage_stage

    stage = _coverage_stage(compare_states(_state(80, 100), _state(*candidate)))
    assert ("population changed" in stage.summary) is population_unknown
    assert (stage.status is StageStatus.FAIL) is fails
    if population_unknown:
        assert stage.status is StageStatus.UNKNOWN and any("80/100 -> 90/120" in lim for lim in stage.limitations)


@pytest.mark.integration
@pytest.mark.parametrize(("candidate", "expected"), [((90, 120), StageStatus.UNKNOWN), ((70, 120), StageStatus.FAIL)])
def test_coverage_stage_does_not_pass_when_the_population_changed(calc_project, candidate, expected):
    from assertiva.improve import discard_session, qualify_candidate, start_improve

    session = start_improve(calc_project, python=sys.executable)
    try:
        session.baseline_evidence.coverage = _state(80, 100).coverage
        write(session.workspace / "lcov.info", f"SF:a\nLF:10\nLH:10\nBRF:{candidate[1]}\nBRH:{candidate[0]}\nend_of_record\n")
        q = qualify_candidate(session, stability_reruns=0, coverage_reports={"candidate": session.workspace / "lcov.info"}).qualification
    finally:
        discard_session(session)
    stage = next(s for s in q.checks if s.check is QualificationCheck.COVERAGE_AND_ORACLES)
    assert stage.status is expected


def test_audit_ingests_any_coverage_format_for_any_stack(tmp_path):
    from assertiva.audit import run_audit
    from assertiva.report import render_html

    root = tmp_path / "js-ish"
    write(root / "README.md", "no adapter here\n")
    report = run_audit(root, coverage_reports=[write(tmp_path / "lcov.info", LCOV)])
    metrics = report["states"]["current"]["metrics"]
    assert metrics["branch_covered"]["value"] == 5 and metrics["branch_total"]["value"] == 10
    assert "lcov" in render_html(report)


# --- #18: per-file evidence, raw digest, retention and named roots ---------------------------------------------------

COVERAGE_PY = {"meta": {"version": "7.16.2"},
               "files": {"pkg/voice.py": {"summary": {"covered_lines": 0, "num_statements": 12, "covered_branches": 0, "num_branches": 4}},
                         "pkg/core.py": {"summary": {"covered_lines": 30, "num_statements": 30, "covered_branches": 6, "num_branches": 6}},
                         "tests/test_core.py": {"summary": {"covered_lines": 9, "num_statements": 9}}},
               "totals": {"covered_lines": 39, "num_statements": 51, "covered_branches": 6, "num_branches": 10, "percent_covered": 75.0}}


def test_per_file_numbers_survive_the_aggregation(tmp_path):
    import hashlib

    raw = json.dumps(COVERAGE_PY)
    summary = load_coverage_report(write(tmp_path / "coverage.json", raw))
    assert summary.per_file["pkg/voice.py"]["line"] == {"covered": 0, "total": 12}  # a 0% module stays answerable
    assert summary.per_file["pkg/core.py"]["branch"] == {"covered": 6, "total": 6}
    assert summary.product_counts["line"] == {"covered": 30, "total": 42} and summary.test_files == 1
    assert summary.source_sha256 == hashlib.sha256(raw.encode("utf-8")).hexdigest()


def test_per_file_keys_are_relative_to_the_run_root(tmp_path):
    root = tmp_path / "copy"
    data = {"total": {"lines": {"total": 4, "covered": 1}},
            str(root / "src" / "a.js"): {"lines": {"total": 4, "covered": 1}}}
    summary = load_coverage_report(write(root / "coverage" / "coverage-summary.json", json.dumps(data)), root=root)
    assert list(summary.per_file) == ["src/a.js"]


@pytest.mark.parametrize("name,content,expected", [
    ("lcov.info", LCOV, {"src/price.js": (8, 10), "src/cart.js": (6, 10)}),
    ("jacoco.xml", JACOCO.replace('<package name="com/example"><counter type="LINE" missed="1" covered="1"/></package>',
                                  '<package name="com/example"><sourcefile name="Shop.java"><counter type="LINE" missed="1" covered="3"/></sourcefile></package>'),
     {"com/example/Shop.java": (3, 4)}),
    ("coverage.xml", """<?xml version="1.0" ?><coverage lines-covered="1" lines-valid="3" version="7"><packages><package name="p"><classes>
<class name="a" filename="p/a.py"><lines><line number="1" hits="1"/><line number="2" hits="0"/></lines></class>
<class name="b" filename="p/b.py"><lines><line number="1" hits="0"/></lines></class></classes></package></packages></coverage>""",
     {"p/a.py": (1, 2), "p/b.py": (0, 1)}),
])
def test_every_format_with_per_file_data_keeps_it(tmp_path, name, content, expected):
    summary = load_coverage_report(write(tmp_path / name, content))
    assert {f: (c["line"]["covered"], c["line"]["total"]) for f, c in summary.per_file.items()} == expected


def test_a_report_whose_raw_file_is_gone_says_so_and_keeps_the_detail(tmp_path):
    import tempfile
    from pathlib import Path

    from assertiva.evidence import StateEvidence
    from assertiva.report import state_summary

    scratch = Path(tempfile.mkdtemp(prefix="assertiva-unittest-"))
    raw = write(scratch / "coverage.json", json.dumps(COVERAGE_PY))
    summary = load_coverage_report(raw)
    raw.unlink()
    scratch.rmdir()  # the run's temporary folder is removed before the report is written
    state = StateEvidence("current", "test")
    state.coverage.append(summary)
    entry = state_summary(state)["coverage"][0]
    assert entry["source_retained"] is False
    assert entry["source"].startswith("<TEMP>/") and str(scratch) not in json.dumps(entry)
    assert entry["source_sha256"] == summary.source_sha256
    assert any("not retained" in item for item in entry["limitations"])
    assert entry["per_file"]["pkg/voice.py"]["line"]["covered"] == 0
    assert entry["paths"] == "named-roots"


def test_a_retained_report_is_marked_retained(tmp_path):
    from assertiva.evidence import StateEvidence
    from assertiva.report import state_summary

    state = StateEvidence("current", "test")
    state.coverage.append(load_coverage_report(write(tmp_path / "coverage.json", json.dumps(COVERAGE_PY))))
    entry = state_summary(state)["coverage"][0]
    assert entry["source_retained"] is True and not any("not retained" in item for item in entry["limitations"])


def test_named_path_maps_temp_and_home_and_keeps_other_paths():
    import tempfile
    from pathlib import Path

    from assertiva.sanitize import named_path

    assert named_path(Path(tempfile.gettempdir()) / "x" / "c.json") == "<TEMP>/x/c.json"
    assert named_path(Path.home() / "proj" / "a.py") == "<HOME>/proj/a.py"
    assert named_path("pkg/a.py") == "pkg/a.py"
    assert named_path(None) is None
    elsewhere = Path(Path.cwd().anchor) / "opt" / "w"
    assert named_path(elsewhere / "Src" / "a.py", {"<WORKSPACE>": elsewhere}) == "<WORKSPACE>/Src/a.py"  # case kept
    assert named_path(elsewhere / "a.py") == str(elsewhere / "a.py")  # under no root: unchanged


def test_reports_written_before_per_file_evidence_still_read_back():
    from assertiva.evidence import _coverage_from

    old = {"line_percent": 75.0, "branch_percent": None, "source": "/tmp/x/coverage.json", "counts": {"line": {"covered": 3, "total": 4}},
           "tool": "coverage.py", "scope": None, "limitations": [], "error": None, "origin": "MEASURED", "product_counts": {},
           "files": None, "test_files": None}
    summary = _coverage_from(old)
    assert summary.per_file == {} and summary.source_sha256 is None and summary.source_retained is None
    assert _coverage_from({**old, "paths": "named-roots", "future_field": 1}).counts == old["counts"]  # serialized-only keys


@pytest.mark.integration
def test_a_measured_run_keeps_a_zero_coverage_module_answerable_after_its_temp_folder_is_gone(tmp_path):
    """The #18 scenario end to end: unittest under coverage.py in Assertiva's own temporary folder, removed after the run."""
    from pathlib import Path

    from assertiva.adapters.unittest_native import UnittestAdapter
    from assertiva.evidence import StateEvidence
    from assertiva.report import state_summary

    root = tmp_path / "proj"
    write(root / "pkg" / "__init__.py", "")
    write(root / "pkg" / "core.py", "def add(a, b):\n    return a + b\n")
    write(root / "pkg" / "voice.py", "def speak(x):\n    if x:\n        return 'a'\n    return 'b'\n")
    write(root / "tests" / "__init__.py", "")
    write(root / "tests" / "test_core.py", "import unittest\nfrom pkg.core import add\n\n\nclass T(unittest.TestCase):\n"
          "    def test_add(self):\n        import pkg.voice  # imported, never called: 0 of its body lines run\n"
          "        self.assertEqual(add(2, 3), 5)\n")
    run = UnittestAdapter(python=sys.executable).run(root, coverage=True)
    assert run.coverage is not None, run.limitations
    assert not Path(run.coverage.source).exists()  # the temporary folder is gone, as in the dogfood
    state = StateEvidence("current", "test")
    state.runs.append(run)
    entry = state_summary(state)["coverage"][0]
    assert entry["source_retained"] is False and entry["source"].startswith("<TEMP>/")
    assert entry["source_sha256"] and len(entry["source_sha256"]) == 64
    voice = entry["per_file"]["pkg/voice.py"]["line"]
    assert voice["total"] >= 3 and voice["covered"] < voice["total"]
    assert entry["per_file"]["pkg/core.py"]["line"]["covered"] == entry["per_file"]["pkg/core.py"]["line"]["total"]
    assert str(tmp_path) not in json.dumps(entry["per_file"])


def test_the_page_lists_per_file_coverage_bounded_and_says_how_many_more(tmp_path):
    from assertiva.audit import run_audit
    from assertiva.report import render_html
    from assertiva.report_html import PER_FILE_SHOWN

    data = {"meta": {}, "totals": {"covered_lines": 0, "num_statements": 70},
            "files": {f"pkg/m{i:02}.py": {"summary": {"covered_lines": i % 2, "num_statements": 1}} for i in range(70)}}
    write(tmp_path / "p" / "app.py", "X = 1\n")
    report = run_audit(tmp_path / "p", coverage_reports=[write(tmp_path / "coverage.json", json.dumps(data))])
    page = render_html(report)
    assert "pkg/m00.py" in page and f"Showing {PER_FILE_SHOWN} of 70" in page
    assert len(report["states"]["current"]["coverage"][0]["per_file"]) == 70  # the JSON keeps all of them
