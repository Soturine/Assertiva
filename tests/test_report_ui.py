"""Contract of the HTML Assurance Report as a product surface: two layers (decision, auditability), honesty,
accessibility, i18n, offline. These tests parse the rendered page; they do not test pixels or styling."""

import ast
import base64
import copy
import html as html_lib
import json
import re
from html.parser import HTMLParser
from pathlib import Path

import pytest

import assertiva
from assertiva.audit import run_audit
from assertiva.report import _RECOMMENDATION, render_html
from assertiva.report_html import _rec_pair, _scope, narrate
from assertiva.report_i18n import ACTIONS, FACTS, FINDINGS, METRICS, NOTES, TECHNICAL_EVIDENCE, UI
from assertiva.report_narrative import NARRATIVE

from conftest import write

# The package these tests exercise: the one actually imported (a source checkout or an installed wheel), never a
# path derived from the repository layout. Under wheel qualification the source package does not exist beside the tests.
PACKAGE = Path(assertiva.__file__).resolve().parent
LONG_COMMAND = "pytest " + " ".join(f"--option-{i}=/a/very/long/path/segment/{i}" for i in range(60))
VOID = {"br", "img", "input", "meta", "col", "use", "path", "rect", "circle", "link"}


class Page(HTMLParser):
    """Light element tree: tags with attributes, text per id, heading levels, and text by layer."""

    def __init__(self):
        super().__init__()
        self.elements, self.headings, self.stack = [], [], []
        self.texts: dict[str, list[str]] = {}
        self.decision_text: list[str] = []
        self.decision_english: list[str] = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        self.elements.append((tag, attrs))
        if re.fullmatch(r"h[1-6]", tag):
            self.headings.append(int(tag[1]))
        if tag not in VOID:
            self.stack.append((tag, attrs))

    def handle_endtag(self, tag):
        if tag not in VOID and self.stack:
            self.stack.pop()

    def handle_data(self, data):
        for _, attrs in self.stack:
            if attrs.get("id"):
                self.texts.setdefault(attrs["id"], []).append(data)
        in_decision = any(a.get("data-layer") == "decision" for _, a in self.stack)
        technical = any(t in ("code", "pre") or {"original", "tech", "raw-json", "tier-code"} & set((a.get("class") or "").split()) for t, a in self.stack)
        if in_decision and not technical and data.strip():
            self.decision_text.append(data)
            if any(a.get("lang") == "en" for _, a in self.stack):
                self.decision_english.append(data.strip())

    def text(self, element_id):
        return " ".join("".join(self.texts.get(element_id, [])).split())

    def all(self, tag=None, **attrs):
        return [a for t, a in self.elements if (tag is None or t == tag) and all(a.get(k) == v for k, v in attrs.items())]

    def with_class(self, cls):
        return [a for _, a in self.elements if cls in (a.get("class") or "").split()]


def parse(page_html):
    page = Page()
    page.feed(page_html)
    return page


def dictionary(page_html):
    raw = re.search(r'<script type="application/json" id="i18n">(.*?)</script>', page_html, re.S).group(1)
    return json.loads(raw.replace("<\\/", "</"))["pt-BR"]


def section(page_html, marker, end="</section>"):
    start = page_html.index(marker)
    return page_html[start:page_html.index(end, start)]


@pytest.fixture
def report(calc_project):
    write(calc_project / ".github" / "workflows" / "ci.yml", f"on: push\njobs:\n  test:\n    steps:\n      - run: {LONG_COMMAND}\n      - run: ruff check .\n")
    data = run_audit(calc_project)
    data["findings"].append({
        "code": "CI_TEST_EXECUTION_GAP", "severity": "high",
        "summary": "Some discovered test files are outside the test scopes observed in CI configuration.",
        "evidence": {"unobserved_test_files": [f"tests/deep/module_{i}/test_{i}.py" for i in range(300)]}, "recommendation": None,
    })
    data["recommendations"].append({"finding": "CI_TEST_EXECUTION_GAP", "recommendation": _RECOMMENDATION["CI_TEST_EXECUTION_GAP"], "status": "PROPOSED"})
    return data


def _metric(value, direction="CONTEXTUAL", unit=None, tier="E1"):
    return {"value": value, "direction": direction, "unit": unit, "evidence_tier": tier}


def _state(label, invocations, line):
    return {
        "label": label, "observed_in": f"isolated-{label}-copy",
        "metrics": {"test_invocations": _metric(invocations), "passed": _metric(invocations),
                    "line_coverage": _metric(line, "HIGHER_IS_BETTER", "%"), "weak_oracle_tests": _metric(1, "LOWER_IS_BETTER", tier="E3")},
        "runs": [{"adapter": "fake-runner", "mode": "native", "status": "PASS", "command": ["run"], "exit_code": 0, "invocations": invocations,
                  "collection_errors": [], "limitations": [], "matrix": {}, "attachments": 0}],
        "negative_controls": [], "mutation": [], "artifacts": [], "negative_paths": {}, "coverage": [], "limitations": [],
    }


def improve_model(pipeline="FAIL", regressed=False, unchanged=19):
    checks = [
        {"check": "ORIGINAL_REGRESSION", "status": "PASS", "summary": "all 5 originally passing invocations still pass", "limitations": []},
        {"check": "NEGATIVE_PATHS", "status": "UNKNOWN", "summary": "the candidate does not add or modify negative-path tests", "limitations": []},
        {"check": "PIPELINE_EQUIVALENT", "status": pipeline,
         "summary": "reproduced 4/5 delivery checks locally; a reproduced gating check failed" if pipeline == "FAIL" else "reproduced 5/5 delivery checks locally; all gating checks passed",
         "limitations": ["an adapter-specific note with no template"]},
    ]
    delta = {
        "improved": [{"name": "line_covered", "baseline": 55, "candidate": 60, "state": "IMPROVED", "unit": None, "note": None}],
        "unchanged": [{"name": f"metric_{i}", "baseline": 1, "candidate": 1, "state": "UNCHANGED", "unit": None, "note": None} for i in range(unchanged)],
        "regressed": [{"name": "line_coverage", "baseline": 90.0, "candidate": 80.0, "state": "REGRESSED", "unit": "%", "note": None}] if regressed else [],
        "changed": [{"name": "test_invocations", "baseline": 5, "candidate": 7, "state": "CHANGED", "unit": None, "note": None}],
        "unknown": [],
    }
    ready = pipeline not in ("FAIL", "BLOCKED")
    return {
        "report_version": "1", "workflow": "improve", "status": "READY_FOR_REVIEW" if ready else "NEEDS_ATTENTION",
        "project": {"name": "shop", "root": "/tmp/shop", "revision": "e5cc0b9abbecb9593de02c44e5121c11901fcea6", "dirty": False, "baseline_digest": "abc"},
        "generated_at": "2026-10-07T12:00:00+00:00",
        "states": {"current": None, "baseline": _state("baseline", 5, 88.7), "candidate": _state("candidate", 7, 89.5), "applied": None},
        "findings": [], "recommendations": [], "verification_surface": [], "evidence_delta": delta, "applied_delta": None,
        "change_set": {"changes": [{"change_id": "tests/test_new.py", "path": "tests/test_new.py", "kind": "ADD", "reason": "added in candidate",
                                    "original_fingerprint": None, "candidate_fingerprint": "f" * 64, "diff": "+def test_x():\n+    assert 1\n"}],
                       "approval_required": True, "applied": []},
        "candidate_qualification": {"ready_for_review": ready, "stages": [
            {"stage": "BEHAVIORAL_ASSURANCE", "status": "UNKNOWN", "checks": checks[:2]},
            {"stage": "DELIVERY_FIDELITY", "status": pipeline, "checks": checks[2:]},
        ], "baseline_negative_controls": [], "stability": {"records": []}, "timings": []},
        "claim_boundary": {"observed": [f"{c['check']}: {c['summary']}" for c in checks if c["status"] == "PASS"],
                           "not_evidenced": [f"{c['check']} ({c['status']}): {c['summary']}" for c in checks if c["status"] != "PASS"]
                           + ["preview/deployment behavior: no authorized non-production preview adapter; production is never used to qualify tests"],
                           "limitations": ["Candidate evidence was observed in an isolated copy; the candidate is not applied to the project."]},
        "remaining_unknowns": [], "provenance": {"assertiva_version": "0.5.5", "interpreter": "python", "read_only_until_approval": True},
    }


# --- structure and accessibility ---------------------------------------------------------

@pytest.mark.parametrize("lang", ["en", "pt-BR"])
def test_landmarks_one_h1_no_skipped_heading_levels(report, lang):
    page = parse(render_html(report, lang=lang))
    tags = [t for t, _ in page.elements]
    for landmark in ("header", "nav", "main", "footer"):
        assert landmark in tags
    assert page.all("a", **{"class": "skip", "href": "#main"})
    assert page.headings.count(1) == 1 and page.headings[0] == 1
    assert all(b - a <= 1 for a, b in zip(page.headings, page.headings[1:])), page.headings


@pytest.mark.parametrize("make", ["audit", "improve"])
def test_two_layers_decision_first_then_audit_detail(report, make):
    data = report if make == "audit" else improve_model()
    page = parse(render_html(data))
    areas = [a["id"] for a in page.with_class("area")]
    expected = ["findings", "improvements"] if make == "audit" else ["candidate", "delta"]
    assert areas == ["overview", *expected, "evidence", "details"]
    nav = [a["data-area"] for a in page.all("li") if a.get("data-area")]
    assert nav == areas  # five top-level entries, one per area
    [overview] = [a for a in page.with_class("area") if a["id"] == "overview"]
    assert overview.get("data-layer") == "decision"
    assert page.with_class("decision") and page.all("aside", **{"class": "rail"})
    assert [c["class"].split()[1] for c in page.with_class("fact")] == ["d-conf", "d-att", "d-unk"]
    assert page.all(id="green") and page.with_class("ledger")
    assert not [a for a in page.with_class("area") if a["id"] == "details" and a.get("data-layer")]  # technical layer is not decision


def test_overall_status_is_explained_never_shown_as_raw_enum_or_success(report):
    page_html = render_html(report)
    verdict = section(page_html, 'class="d-main"', "</div>")
    assert report["status"] not in re.sub(r"<[^>]+>", "", verdict)  # the enum is a technical detail
    assert "tone-pass" not in verdict
    assert '<span class="chip sev-high"><b>1</b>' in verdict  # the reason: how many findings of which priority
    compact = section(page_html, '<dl class="prov">', "</dl>")
    assert report["status"] not in re.sub(r"<[^>]+>", "", compact)  # compact pairs stay human
    assert f"<code>{report['status']}</code>" in page_html  # the raw status is kept in the full provenance


def test_improve_answers_readiness_and_blockers_first():
    not_ready = render_html(improve_model(pipeline="FAIL"), lang="pt-BR")
    verdict = html_lib.unescape(section(not_ready, 'class="d-main"', '<div class="life">'))
    assert "Candidato ainda não está pronto" in verdict and "verificações equivalentes ao pipeline (falhou)" in verdict
    nxt = section(not_ready, '<aside class="rail"', "</aside>")
    assert 'href="#check-PIPELINE_EQUIVALENT"' in nxt and 'data-i18n="next.unblock"' in nxt
    assert 'data-i18n="story.not_applied"' in not_ready  # candidate is never presented as applied
    ready = render_html(improve_model(pipeline="PASS"))
    assert "Candidate ready for review" in section(ready, 'class="d-main"', '<div class="life">')
    assert "--approve" in section(ready, '<aside class="rail"', "</aside>")  # review, never automatic apply


def test_audit_scope_separates_executed_measured_inspected_declared_not_proven(report):
    page = parse(render_html(report))
    rows = {a["id"]: a["class"] for a in page.with_class("lrow") if a.get("id")}  # the column header row has none
    level = lambda area: re.search(r"lvl-(\w+)", rows[f"scope-{area}"]).group(1)
    assert level("tests") == "inspected"  # static audit: inventory only, nothing executed
    assert level("ci") == "declared"  # configuration is never run evidence
    assert level("deploy") == "not_evidenced" and level("fault") == "not_evidenced"
    assert all(level(a) != "executed" for a in ("tests", "ci", "coverage"))


@pytest.mark.integration
def test_audit_scope_shows_execution_only_when_tests_ran(calc_project):
    import sys

    page = parse(render_html(run_audit(calc_project, execute=True, python=sys.executable)))
    rows = {a["id"]: a["class"] for a in page.with_class("lrow") if a.get("id")}  # the column header row has none
    assert "lvl-executed" in rows["scope-tests"] and "lvl-measured" in rows["scope-coverage"]


def test_heuristic_signals_are_never_counted_as_confirmed(calc_project):
    data = run_audit(calc_project)
    data["states"]["current"]["metrics"]["negative_paths_with_state_after_rejection"] = _metric(12, "HIGHER_IS_BETTER", tier="E3")
    data["states"]["current"]["metrics"]["negative_path_tests"] = _metric(20, "CONTEXTUAL", tier="E2")
    page_html = render_html(data)
    confirmed = section(page_html, 'class="fact d-conf"', "</section>")
    assert 'data-i18n="conf.none.why"' in confirmed  # nothing executed: nothing confirmed
    assert "after a rejection" not in confirmed and "E3" not in confirmed  # a heuristic is never a confirmed fact
    negative = re.search(r'<li class="lrow (lvl-\w+)[^"]*" id="scope-negative">(.*?)</li>', page_html, re.S)
    assert negative.group(1) == "lvl-inspected" and "12 seem to check state after a rejection (heuristic)" in negative.group(2)


def test_absence_of_findings_is_not_presented_as_success(calc_project):
    data = run_audit(calc_project)
    data["findings"], data["recommendations"], data["status"] = [], [], "NO_FINDINGS_IN_SCOPE"
    page_html = render_html(data)
    assert "That is not proof of absence" in html_lib.unescape(section(page_html, 'class="d-main"', "</div>"))
    assert 'data-i18n="findings.none"' in page_html and 'data-i18n="next.none"' in page_html


# --- the opening: what a test panel shows, beside what it does not ----------------------------

def _ran(report, passed, failed=0):
    data = copy.deepcopy(report)
    data["states"]["current"]["metrics"].update(
        {"test_invocations": _metric(passed + failed, "CONTEXTUAL", tier="E0"), "passed": _metric(passed, "CONTEXTUAL", tier="E0"),
         "failed": _metric(failed, "LOWER_IS_BETTER", tier="E0")})
    return data


def test_the_opening_is_green_only_when_every_test_that_ran_passed(report):
    tone = lambda data: re.search(r'class="shown tone-(\w+)"', render_html(data)).group(1)
    assert tone(report) == "unknown"  # nothing executed: the panel would be empty, and empty is not green
    assert tone(_ran(report, 3)) == "pass"
    assert tone(_ran(report, 3, failed=1)) == "fail"
    shown = section(render_html(_ran(report, 3, failed=1), lang="pt-BR"), 'class="shown', "</section>")
    assert "1 com falha ou erro" in shown and re.sub(r"<[^>]+>", "", section(shown, 'class="sh-value"', "</p>")).endswith("3/4")


def test_every_examined_area_asks_a_plain_question_in_both_languages(report):
    for index, lang in enumerate(("en", "pt-BR")):
        page_html = html_lib.unescape(render_html(report, lang=lang))
        for row in _scope(report):
            assert UI["ask." + row["area"]][index] in section(page_html, f'id="scope-{row["area"]}"', "</li>")


def test_the_same_words_are_said_once_with_a_count(report):
    data = copy.deepcopy(report)
    data["findings"] = [{"code": "WEAK_ORACLE_SIGNAL", "severity": "medium", "summary": FINDINGS["WEAK_ORACLE_SIGNAL"]["summary"][0],
                         "id": f"weak-{i}", "evidence": {"count": 1, "tests": [f"tests/test_{i}.py::test_x"]}} for i in range(6)]
    data["recommendations"] = [{"finding": "WEAK_ORACLE_SIGNAL", "finding_id": f"weak-{i}", "status": "PROPOSED",
                                "recommendation": _RECOMMENDATION["WEAK_ORACLE_SIGNAL"]} for i in range(6)]
    page_html = render_html(data)
    title, action = FINDINGS["WEAK_ORACLE_SIGNAL"]["title"][0], ACTIONS["WEAK_ORACLE_SIGNAL"][0]
    attention, rail = section(page_html, 'class="fact d-att"', "</section>"), section(page_html, '<aside class="rail"', "</aside>")
    assert attention.count(title) == 1 and "×6" in attention and "more" not in re.sub(r"<[^>]+>", "", attention)
    assert rail.count(f">{action}<") == 1 and "×6" in rail and "6 actions share medium priority" in rail
    for i in range(6):  # nothing is merged below: each finding and each action keeps its row and says where it is
        assert f'<code class="f-where">tests/test_{i}.py::test_x</code>' in section(page_html, f'id="finding-{i}"', "</summary>")
        assert f"tests/test_{i}.py::test_x" in section(page_html, f'id="rec-weak-{i}"', "</summary>")


def test_the_embedded_typeface_is_inline_and_small(report):
    page_html = render_html(report)
    [font] = re.findall(r"@font-face\{[^}]*url\(data:font/woff2;base64,([A-Za-z0-9+/=]+)\)", page_html)
    assert base64.b64decode(font)[:4] == b"wOF2" and len(font) < 16_000


# --- next step and recommendations ---------------------------------------------------------

def test_next_step_is_ranked_by_evidence_or_reported_as_a_tie(report):
    one = section(render_html(report), '<aside class="rail"', "</aside>")
    assert ACTIONS["CI_TEST_EXECUTION_GAP"][0] in one and 'href="#finding-' in one

    tied = copy.deepcopy(report)
    tied["findings"].append({"code": "LOCAL_CHECK_NOT_OBSERVED_IN_CI", "severity": "high", "evidence": {},
                             "summary": "Local/hook checks were not observed in CI; a green pipeline does not cover them."})
    tied["recommendations"].append({"finding": "LOCAL_CHECK_NOT_OBSERVED_IN_CI", "recommendation": _RECOMMENDATION["LOCAL_CHECK_NOT_OBSERVED_IN_CI"], "status": "PROPOSED"})
    tie = section(render_html(tied), '<aside class="rail"', "</aside>")
    assert "2 actions share high priority" in tie  # a tie is explained, never broken by guessing
    assert ACTIONS["CI_TEST_EXECUTION_GAP"][0] in tie and ACTIONS["LOCAL_CHECK_NOT_OBSERVED_IN_CI"][0] in tie

    first = copy.deepcopy(tied)
    first["findings"].append({"code": "NATIVE_TESTS_FAILING", "severity": "high", "summary": "Some tests fail or error in the current state.",
                              "evidence": {"count": 1, "tests": ["t"]}})
    first["recommendations"].append({"finding": "NATIVE_TESTS_FAILING", "recommendation": _RECOMMENDATION["NATIVE_TESTS_FAILING"], "status": "PROPOSED"})
    assert ACTIONS["NATIVE_TESTS_FAILING"][0] in section(render_html(first), '<aside class="rail"', "</aside>")


def test_recommendations_are_grouped_by_priority_and_always_marked_proposed(report):
    page_html = render_html(report)
    improvements = section(page_html, 'id="improvements"', '<section id="evidence"')
    groups = re.findall(r'class="rec-group g-(\w+)"', improvements)
    assert groups[0] == "first"  # the ranked next step is "do first"
    assert groups == [g for g in ("first", "high", "medium", "info") if g in groups]
    recs = re.findall(r'<li class="rec" id="rec-([A-Z_]+)"', improvements)
    assert sorted(recs) == sorted(r["finding"] for r in report["recommendations"])
    assert improvements.count('data-i18n="proposed.short"') == len(recs)


# --- findings --------------------------------------------------------------------------------

def test_findings_lead_with_title_and_consequence_and_keep_raw_evidence(report):
    page_html = render_html(report)
    for index, finding in enumerate(report["findings"]):
        start = page_html.index(f'id="finding-{index}"')
        nxt = page_html.find('<details class="finding', start)
        card = page_html[start:nxt if nxt > 0 else page_html.index('</section>', start)]
        row = card[:card.index("</summary>")]
        assert f'data-i18n="severity.{finding["severity"]}"' in row  # priority in words, not only colour
        assert finding["code"] not in re.sub(r"<[^>]+>", "", row)  # the identifier is a technical detail
        assert FINDINGS[finding["code"]]["title"][0] in html_lib.unescape(row)
        assert f'id="finding-{index}-evidence"' in card  # evidence and fix are deep-linkable inside the card
        if finding["code"] in {rec["finding"] for rec in report["recommendations"]}:
            assert f'id="finding-{index}-fix"' in card
        raw = re.search(r'<details class="tech">.*?<pre class="code">(.*?)</pre>', card, re.S).group(1)
        assert json.loads(html_lib.unescape(raw)) == finding["evidence"]
        assert f"<code>{finding['code']}</code>" in card
    big = page_html[page_html.index("tests/deep/module_299/test_299.py") - 4000:]
    assert '<details class="more">' in big  # long lists are disclosed progressively, never dropped


def _evidence_block(finding: dict, report: dict, lang: str = "pt-BR") -> str:
    """The affected-evidence block a reader sees when one finding is opened (never its technical details)."""
    data = copy.deepcopy(report)
    data["findings"] = [{"severity": "medium", "summary": "s", "id": "f-1", "recommendation": None, **finding}]
    page_html = render_html(data, lang=lang)
    start = page_html.index('id="finding-0-evidence"')
    return html_lib.unescape(page_html[start:page_html.index('<details class="tech">', start)])


def test_affected_evidence_names_facts_in_plain_words(report):
    finding = {"code": "CI_PYTEST_NOT_OBSERVED",
               "evidence": {"direct_test_count": 1234, "static_materialization_count": 0, "test_style": "pytest"}}
    portuguese, english = _evidence_block(finding, report), _evidence_block(finding, report, "en")
    for key in finding["evidence"]:
        assert key not in portuguese and key not in english  # the engine's name stays in the technical details
    assert "Testes escritos no código" in portuguese and ">1.234<" in portuguese
    assert "Tests written in the code" in english and ">1,234<" in english
    assert "<code>pytest</code>" in portuguese  # a tool's name is kept as it is


def test_affected_evidence_formats_percentages_and_answers_yes_only_when_true(report):
    finding = {"code": "LINE_BRANCH_COVERAGE_DIVERGENCE", "evidence": {"line_percent": 95.5, "branch_percent": 60, "truncated": False}}
    block = _evidence_block(finding, report)
    assert ">95,5%<" in block and ">60%<" in block
    assert "Lista incompleta" not in block  # nothing was cut: nothing to say
    finding["evidence"]["truncated"] = True
    assert re.search(r"Lista incompleta</span></dt><dd><span[^>]*>sim<", _evidence_block(finding, report))


@pytest.mark.parametrize("evidence, item, context", [
    ({"documents": ["openapi.json"], "count": 1, "operations_not_exercised": ["DELETE /orders/{id}"]}, "DELETE /orders/{id}", "openapi.json"),
    ({"ci_commands": ["python -m unittest"], "not_collected_by_unittest": ["tests/test_a.py::test_x"], "count": 1},
     "tests/test_a.py::test_x", "python -m unittest"),
    ({"rule": "label", "wcag": ["wcag2a"], "targets": ["#email"]}, "#email", "wcag2a"),
])
def test_the_affected_items_are_what_the_finding_is_about_not_its_context(report, evidence, item, context):
    block = _evidence_block({"code": "API_OPERATION_NOT_EXERCISED", "evidence": evidence}, report)
    assert f"<code>{item}</code>" in block and context not in block


def test_engine_notes_are_translated_in_the_evidence_and_untranslated_ones_stay_technical(report):
    why = ("the runs executed other test files of the same language; these may belong to another runner, a workspace package "
           "with its own configuration, or a pattern the run excludes")
    finding = {"code": "TEST_FILES_NOT_EXECUTED", "evidence": {"count": 1, "files": ["tests/test_a.py"], "basis": "INFERRED", "why": why}}
    block = _evidence_block(finding, report)
    assert "as execuções rodaram outros arquivos de teste da mesma linguagem" in block
    assert "tests/test_a.py" in block and "INFERRED" not in block
    finding["evidence"].update(why="a sentence nobody translated", key_from_the_future=3)
    block = _evidence_block(finding, report)
    assert "a sentence nobody translated" not in block and "key_from_the_future" not in block


# Evidence whose value is always a list or a table: shown as items, or in the technical details.
_LISTED = {"checks", "ci", "ci_commands", "declared", "differs", "documents", "gates", "links", "limitations", "missing", "modules",
           "operations", "options", "os", "paths", "targets", "unobserved_test_files", "wcag", "changes", "estimate", "repeated", "signals", "sources", "tests", "unclassified"}


def _evidence_items():
    """(key, value node) of every evidence entry the engine writes in a Finding, nested ``**`` parts included."""
    def entries(node):
        if isinstance(node, ast.IfExp):
            yield from entries(node.body)
            yield from entries(node.orelse)
        elif isinstance(node, ast.Dict):
            for key, value in zip(node.keys, node.values):
                if key is None:
                    yield from entries(value)
                elif isinstance(key, ast.Constant):
                    yield key.value, value

    for path in sorted(PACKAGE.rglob("*.py")):
        if path.name == "assessment.py":
            continue  # written by the auditing agent and shown as references
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "Finding" and len(node.args) > 2:
                yield from entries(node.args[2])


def test_every_single_value_the_engine_reports_as_evidence_has_a_plain_name():
    def many(value):
        return (isinstance(value, (ast.List, ast.ListComp, ast.Dict, ast.DictComp))
                or isinstance(value, ast.Subscript) and isinstance(value.slice, ast.Slice)
                or isinstance(value, ast.Call) and getattr(value.func, "id", "") in ("sorted", "list"))

    found = list(_evidence_items())
    assert len(found) > 80  # the scan sees the engine
    unnamed = {key for key, value in found if not many(value)} - _LISTED - set(FACTS) - NOTES - TECHNICAL_EVIDENCE - {"count", "smoke_like", "total"}
    assert not unnamed, unnamed


def test_every_fixed_note_of_the_engine_is_translated():
    notes = {(key, _shape(value)) for key, value in _evidence_items() if key in NOTES}
    assert len({key for key, text in notes if text}) >= 5
    assert not [(key, text) for key, text in notes if text and not narrate(text)]


def _every_effectiveness_note():
    from assertiva.adapters.api_collections import LIMITS as COLLECTIONS
    from assertiva.adapters.busted import FORMAT_LIMITS as BUSTED
    from assertiva.adapters.coverage_reports import GO_LIMIT
    from assertiva.adapters.go_test import FORMAT_LIMITS as GO_RUN, FUZZ_SEEDS_ONLY
    from assertiva.adapters.go_tests import LIMITS as GO
    from assertiva.adapters.gremlins import _LIMITS as GREMLINS, BAIL
    from assertiva.adapters.hurl import LIMITS as HURL
    from assertiva.adapters.lua import LIMITS as LUA
    from assertiva.adapters.test_facts import LIMITS
    from assertiva.effectiveness import FALSE_GREEN_SMELLS, SMELL_NOTES, TestFacts as Facts, candidates

    facts = [Facts("t::smells", "t.py", "python", smells=(*FALSE_GREEN_SMELLS, *SMELL_NOTES)),
             Facts("t::weak", "t.py", "python", oracles=("TRUTHY", "STATUS_ONLY")),
             Facts("t::a", "t.py", "python", oracles=("VALUE",), body_signature="same"),
             Facts("t::b", "t.py", "python", oracles=("VALUE",), body_signature="same"),
             Facts("t::rows", "t.py", "python", oracles=("VALUE",), parameters=("1, 2", "1, 2")),
             Facts("t::computed", "t.py", "python", oracles=("VALUE",), parameters=("new()", "new()"), parameter_expressions=("new()",)),
             *(Facts(f"t::{level}", "t.py", "python", oracles=("VALUE",), declared_level=level, boundaries=("HTTP",), simulated=("HTTP",))
               for level in ("INTEGRATION", "E2E"))]
    found = candidates(facts)
    assert {c.kind for c in found} == {"FALSE_GREEN", "WEAK_ORACLE", "FIDELITY_MISMATCH", "REDUNDANCY", "DUPLICATE_CASES", "SMELL"}
    return found, [*(t for texts in LIMITS.values() for t in texts), *COLLECTIONS, *HURL, *LUA, *BUSTED,
                   *GO, *GO_RUN, FUZZ_SEEDS_ONLY, GO_LIMIT, *GREMLINS, BAIL, "Go was not found (PATH or ASSERTIVA_GO)",
                   "example.com/x: the package did not build: undefined: y", "example.com/x: the project needs Go 1.99 and this machine has 1.27.5",
                   "example.com/x: the module's dependencies are not on this machine: missing go.sum entry",
                   "example.com/x: the package passed without running 2 of its tests: x_test.go::TestA",
                   "Busted was not found (PATH or ASSERTIVA_BUSTED)", "busted produced no results: x", "busted could not run: x"]


def test_every_note_about_what_the_tests_prove_is_translated():
    found, limits = _every_effectiveness_note()
    texts = {t for c in found for t in (c.shows, c.why, c.resolve_with, c.recommendation)} | set(limits)
    assert len(texts) > 40
    pairs = {t: narrate(t) for t in texts}
    assert not sorted(t for t, pair in pairs.items() if pair is None)
    assert all(pair[0] == t and pair[1] != t for t, pair in pairs.items())  # the English page says what the engine wrote


def test_every_note_about_a_maven_build_is_translated(tmp_path):
    from assertiva.adapters.maven import MavenBuildSurfaceAdapter

    plugin = "<plugin><artifactId>{}</artifactId><executions><execution><goals><goal>report</goal></goals></execution></executions></plugin>"
    plugins = "".join(map(plugin.format, ("maven-failsafe-plugin", "jacoco-maven-plugin")))
    (tmp_path / "pom.xml").write_text(f"<project><build><plugins>{plugins}</plugins></build></project>", encoding="utf-8")
    notes = {note for check in MavenBuildSurfaceAdapter().discover(tmp_path) for note in check.limitations}
    assert len(notes) == 4 and not [note for note in notes if narrate(note) is None]


def test_the_effectiveness_panel_shows_its_notes_in_portuguese():
    from dataclasses import asdict

    from assertiva.report_html import _R, _effectiveness

    found, limits = _every_effectiveness_note()
    page = _effectiveness(_R({"test_effectiveness": {"languages": {"python": {"tests": 8, "limitations": limits}}, "dimensions": {},
                                                     "candidates": [asdict(c) for c in found]}}, "pt-BR"))
    assert "raw-text" not in page
    for c in found:
        assert html_lib.escape(narrate(c.why)[1]) in page, c.why


# --- evidence, delta and metrics ---------------------------------------------------------------

def test_delta_leads_with_movement_and_collapses_unchanged_metrics():
    page_html = render_html(improve_model(regressed=True))
    delta = section(page_html, '<section id="delta"', '<section id="evidence"')
    order = re.findall(r'class="dgroup dg-(\w+)"', delta)
    assert order == ["regressed", "improved", "changed", "unchanged"]  # regressions first, unchanged last
    assert re.search(r'<details class="dgroup dg-unchanged" id="delta-unchanged">', delta)  # collapsed by default
    assert "role=\"img\"" not in page_html  # no chart of identical bars
    counts = dict(re.findall(r'<li class="dc dc-(\w+)[^"]*"><a href="#delta-\w+"><span class="dc-n">(\d+)</span>', delta))
    assert counts == {"improved": "1", "regressed": "1", "changed": "1", "unchanged": "19", "unknown": "0"}


def test_metrics_summary_comes_before_the_complete_table(report):
    page_html = render_html(report)
    evidence = section(page_html, '<section id="evidence"', '<section id="details"')
    assert evidence.index('id="domains"') < evidence.index('id="metrics"')
    assert '<details class="panel-d" id="metrics">' in evidence  # the full table is disclosure, not the main view
    for name in report["states"]["current"]["metrics"]:
        assert f'<code class="m-id">{name}</code>' in evidence  # every metric id stays traceable
    assert 'data-i18n="metrics.delta"' not in evidence  # one state: no empty delta column


def test_verification_surface_keeps_full_commands_behind_disclosure(report):
    page_html = render_html(report)
    page = parse(page_html)
    assert len(page.with_class("origin")) == len({c["origin"] for c in report["verification_surface"]})
    assert LONG_COMMAND in html_lib.unescape(page_html)  # never truncated
    assert all(b.get("aria-label") for b in page.with_class("copy"))


def test_provenance_is_compact_and_raw_json_is_complete(report):
    page_html = render_html(report)
    prov = section(page_html, 'id="provenance"')
    assert prov.index('<dl class="prov">') < prov.index('<details class="more">')  # compact pairs first, full fields disclosed
    raw = re.search(r'<pre class="code raw-json">(.*?)</pre>', page_html, re.S).group(1)
    assert json.loads(html_lib.unescape(raw)) == json.loads(json.dumps(report, default=str))
    text = html_lib.unescape(page_html)
    for item in report["claim_boundary"]["observed"] + report["claim_boundary"]["not_evidenced"]:
        assert item in text or narrate(item)  # every claim-boundary entry is shown, as written or localized


def test_themes_offline_and_accessible_graphics(report):
    page_html = render_html(report)
    page = parse(page_html)
    assert "@media (prefers-color-scheme: dark)" in page_html and ':root[data-theme="dark"]' in page_html
    assert "prefers-reduced-motion" in page_html
    [toggle] = page.all("button", id="theme")
    assert toggle["aria-pressed"] in {"true", "false"} and toggle["aria-label"]
    assert not re.search(r'(src|href)="(https?:)?//|url\(\s*["\']?https?:|@import', page_html)
    assert not page.all("link") and not [a for a in page.all("script") if a.get("src")]
    for tag, attrs in page.elements:
        if tag == "svg":
            assert attrs.get("aria-hidden") == "true" or (attrs.get("role") == "img" and attrs.get("aria-labelledby"))
        if tag in {"input", "select", "button"}:
            assert attrs.get("aria-label") or attrs.get("id")


# --- i18n ----------------------------------------------------------------------------------------

_KNOWN_ENGLISH = sorted({
    *(en for en, pt in UI.values() if en != pt and len(en.split()) >= 3 and "{" not in en),
    *(meta[f][0] for meta in FINDINGS.values() for f in ("title", "why", "close", "rec") if f in meta),
    *(en for en, pt in NARRATIVE if "{" not in en and len(en.split()) >= 3),
    *(en for en, pt in ACTIONS.values()),
}, key=len, reverse=True)


@pytest.mark.parametrize("make", ["audit", "improve"])
def test_portuguese_decision_layer_has_no_known_english_presentation_text(report, make):
    data = report if make == "audit" else improve_model()
    page_html = render_html(data, lang="pt-BR")
    assert re.search(r'<html lang="pt-BR"', page_html)
    page = parse(page_html)
    assert not page.decision_english, page.decision_english  # raw engine text never sits in the decision layer
    text = " ".join(" ".join(page.decision_text).split())
    leaked = [phrase for phrase in _KNOWN_ENGLISH if phrase in text]
    assert not leaked, leaked
    for tag, attrs in page.elements:  # accessible names are localized too
        for name in ("aria-label", "placeholder", "data-label"):
            if attrs.get(f"data-i18n-{name}"):
                assert attrs[name] == UI.get(attrs[f"data-i18n-{name}"], (None, attrs[name]))[1] or attrs[name] != attrs.get(f"data-en{name.replace('-', '')}")


@pytest.mark.parametrize("make", ["audit", "improve"])
def test_language_switch_dictionary_reproduces_the_portuguese_page(report, make):
    """Applying the embedded dictionary to the English page (what the page script does) gives the pt-BR render."""
    data = report if make == "audit" else improve_model()
    english, portuguese = render_html(data), render_html(data, lang="pt-BR")
    table = dictionary(english)
    swapped = re.sub(r'(<(\w+)[^>]*\sdata-i18n="([^"]+)"[^>]*>)([^<]*)(</\2>)',
                     lambda m: m.group(1) + html_lib.escape(table.get(m.group(3), html_lib.unescape(m.group(4))), quote=False) + m.group(5), english)
    strip = lambda h: " ".join(re.sub(r"<[^>]+>", " ", h[h.index("<main"):h.index("</main>")]).split())
    assert html_lib.unescape(strip(swapped)) == html_lib.unescape(strip(portuguese))
    keys = set(re.findall(r'data-i18n(?:-[\w-]+)?="([^"]+)"', english))
    assert keys <= set(table)  # every translatable node and attribute has its pt-BR text embedded
    assert set(table) <= keys  # and nothing else is embedded


def test_engine_text_without_a_template_stays_original_and_only_in_technical_detail(report):
    data = copy.deepcopy(report)
    data["findings"][0]["summary"] = "An adapter-specific sentence with a dynamic value 42."
    page_html = render_html(data, lang="pt-BR")
    assert '<p class="original" lang="en">An adapter-specific sentence with a dynamic value 42.</p>' in page_html
    assert not parse(page_html).decision_english


def test_template_values_are_kept_and_kinds_localized():
    pair = narrate("native pytest-native run in an isolated copy: PASS (5 invocations)")
    assert pair == ("native pytest-native run in an isolated copy: passed (5 invocations)",
                    "execução nativa pytest-native em cópia isolada: aprovado (5 invocações)")
    assert narrate("PIPELINE_EQUIVALENT (FAIL): reproduced 4/5 delivery checks locally; a reproduced gating check failed")[1].startswith(
        "Verificações equivalentes ao pipeline (falhou): 4 de 5")
    assert narrate("pytest-native: static inventory is bounded source analysis, not native collection")[1].startswith("pytest-native: o inventário")
    assert narrate("an adapter-specific note with no template") is None
    assert narrate("reproduced many/5 delivery checks locally") is None  # placeholder shapes are enforced


# --- catalog completeness --------------------------------------------------------------------------

def _engine_findings():
    assert any(PACKAGE.rglob("*.py")), PACKAGE  # the scan must see the imported package, never an empty or missing tree
    found = {}
    for path in PACKAGE.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "Finding" and node.args:
                first = node.args[0]
                codes = [first.value] if isinstance(first, ast.Constant) else [first.body.value, first.orelse.value]
                summary = node.args[1] if len(node.args) > 1 else None
                try:
                    text = ast.literal_eval(summary)
                except (ValueError, TypeError):
                    text = None
                for code in codes:
                    found[code] = text
    return found


def test_catalog_covers_every_engine_finding_and_its_templates_match_the_engine_text():
    engine = _engine_findings()
    assert engine and set(engine) <= set(FINDINGS), set(engine) - set(FINDINGS)
    for code, text in engine.items():
        meta = FINDINGS[code]
        assert meta.get("title") and meta.get("why"), code
        if meta.get("summary"):
            assert text == meta["summary"][0], code  # otherwise the translation would silently never apply
        if meta.get("rec") and code in _RECOMMENDATION:
            assert meta["rec"][0] == _RECOMMENDATION[code], code
    assert set(ACTIONS) <= {code for code, meta in FINDINGS.items() if meta.get("rec")}


def _shape(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(v.value if isinstance(v, ast.Constant) else "{}" for v in node.values)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = _shape(node.left), _shape(node.right)
        return (left if left is not None else "{}") + (right if right is not None else "{}")
    return None


def _listed_texts(node):
    """The sentences written in a list or tuple, also one chosen by a condition; a name or a comprehension has none here."""
    if isinstance(node, ast.IfExp):
        return [*_listed_texts(node.body), *_listed_texts(node.orelse)]
    if not isinstance(node, (ast.List, ast.Tuple)):
        return []
    parts = [p for e in node.elts for p in ((e.body, e.orelse) if isinstance(e, ast.IfExp) else (e,))]
    return [t for t in map(_shape, parts) if t and re.sub(r"[{}\s:;,.()|]", "", t)]


def _engine_sentences():
    """Every literal sentence the engine writes into a limitation, a claim-boundary entry or a qualification summary."""
    assert any(PACKAGE.rglob("*.py")), PACKAGE
    for path in sorted(PACKAGE.rglob("*.py")):
        if path.name.startswith("report"):
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Dict):  # {"limitations": ["..."]}
                yield from (t for k, v in zip(node.keys, node.values) if isinstance(k, ast.Constant) and k.value == "limitations" for t in _listed_texts(v))
            if isinstance(node, (ast.Assign, ast.AugAssign, ast.AnnAssign)):  # limitations = ["..."], state.limitations += ["..."]
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                if any(getattr(t, "attr", getattr(t, "id", "")) == "limitations" for t in targets) and node.value is not None:
                    yield from _listed_texts(node.value)
            if not isinstance(node, ast.Call):
                continue
            yield from (t for k in node.keywords if k.arg == "limitations" for t in _listed_texts(k.value))
            args, f = [], node.func
            if isinstance(f, ast.Attribute) and f.attr == "append":
                target = f.value.attr if isinstance(f.value, ast.Attribute) else getattr(f.value, "id", "")
                args = node.args[:1] if target in ("limitations", "observed", "not_evidenced") else []
            elif isinstance(f, ast.Name) and f.id == "_stage":
                args = node.args[2:]
            elif isinstance(f, ast.Name) and f.id in ("opaque_check", "unreadable_check"):  # a CI step nothing here can read
                args = node.args[-1:]
            elif isinstance(f, ast.Name) and f.id == "BudgetDecision":
                args = node.args[2:3]
            elif isinstance(f, ast.Name) and f.id == "SelectionReason":
                args = node.args[:1]
            elif isinstance(f, ast.Name) and f.id == "ReproductionPlan" and ast.unparse(node.args[0]) == "None":  # why nothing ran
                args = node.args[2:3]
            args = [a for arg in args for a in ((arg.body, arg.orelse) if isinstance(arg, ast.IfExp) else (arg,))]
            for arg in args:
                text = _shape(arg)
                if text and re.sub(r"[{}\s:;,.()|]", "", text):
                    yield text


def _returned_reasons():
    """The reason of each `return verdict, "reason"` of the functions that judge a failure's origin and a test's history."""
    for name, function in (("failures.py", "origin"), ("history.py", "classify")):
        tree = ast.parse((PACKAGE / name).read_text(encoding="utf-8"))
        [body] = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == function]
        yield from (_shape(n.value.elts[1]) for n in ast.walk(body) if isinstance(n, ast.Return) and isinstance(n.value, ast.Tuple))


# Composed in two steps by the engine; each complete form has its own template.
_COMPOSED = {
    "{}: static inventory is bounded source analysis, not native collection",
    "pytest is not installed in {}{}",
    "{}: {} tests were deselected by the run's own filters; they are not evidenced",
    "all {} originally passing invocations still pass{}",
    "original tests no longer pass against the candidate: {}{}",
    "{}; all gating checks passed", "{}; a reproduced gating check failed", "{}; a reproduced check could not run",
    "no instability observed in {} executions of {} invocations; {}", "no relevant invocation was rerun; {}",
}
# Lists of test ids and failure-contract dimensions: technical text, shown as written; the check status is localized.
_RAW_BY_DESIGN = {"{} | not passing at runtime: {}", "{} | only type/status observed: {}"}


def test_every_engine_sentence_has_a_localized_template():
    norm = lambda t: re.sub(r"\{[^}]*\}", "{}", t)
    known = {norm(en) for en, _ in NARRATIVE}
    reasons = list(_returned_reasons())
    assert len(reasons) >= 15 and all(reasons)
    sentences = {norm(s) for s in [*_engine_sentences(), *reasons]}
    assert _COMPOSED | _RAW_BY_DESIGN <= sentences  # the exceptions still exist in the engine
    missing = sorted(s for s in sentences - _COMPOSED - _RAW_BY_DESIGN if s not in known)
    assert not missing, missing


def test_a_portuguese_page_leaves_no_engine_note_in_english(calc_project):
    write(calc_project / ".github" / "workflows" / "ci.yml",
          "on: push\njobs:\n  test:\n    steps:\n      - uses: some/action@v1\n      - run: pytest\n  shared:\n    uses: org/repo/.github/workflows/w.yml@v1\n")
    page = render_html(run_audit(calc_project), lang="pt-BR")
    assert "a semântica da action é desconhecida" in page
    assert not re.findall(r'class="[^"]*raw-text"[^>]*>([^<]*)<', page)


@pytest.mark.parametrize("hint", [
    "; Assertiva installs nothing",
    "; the project declares it in the optional dependencies [test], [dev]: install them into that environment (or pass --python "
    "an interpreter that has them); Assertiva installs nothing"])
def test_the_missing_pytest_note_is_translated_with_and_without_the_hint(hint):
    pair = narrate(f"pytest is not installed in C:/env/python.exe{hint}")
    assert pair and pair[1].startswith("o pytest não está instalado em C:/env/python.exe;") and "Assertiva não instala nada" in pair[1]


def test_every_fixed_recommendation_of_the_engine_is_translated():
    """A recommendation written in the engine as one literal must reach the Portuguese page in Portuguese."""
    missing = []
    for path in PACKAGE.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not (isinstance(node, ast.Call) and getattr(node.func, "id", "") == "Finding" and node.args and isinstance(node.args[0], ast.Constant)):
                continue
            for keyword in node.keywords:
                if keyword.arg == "recommendation" and isinstance(keyword.value, ast.Constant) and not _rec_pair(node.args[0].value, keyword.value.value):
                    missing.append((node.args[0].value, keyword.value.value))
    assert not missing


def test_every_catalog_entry_has_both_languages():
    for table in (UI, METRICS, ACTIONS, FACTS):
        for key, (en, pt) in table.items():
            assert en and pt, key
    for en, pt in NARRATIVE:
        assert re.findall(r"\{(\w+)", en) and sorted(re.findall(r"\{(\w+)", en)) == sorted(re.findall(r"\{(\w+)", pt)) or "{" not in en, en
    for code, meta in FINDINGS.items():
        for field in ("title", "summary", "why", "close", "rec"):
            if field in meta:
                assert all(meta[field]), (code, field)


# --- v3 contracts --------------------------------------------------------------------------------

def test_one_canonical_html_per_audit_run(calc_project, tmp_path, capsys):
    from assertiva import cli

    out = tmp_path / "reports"
    cli.main(["audit", str(calc_project), "--output", "json", "--report-dir", str(out)])
    report = json.loads(capsys.readouterr().out)
    canonical = ["audit.dogfood.json", "audit.dogfood.md", "audit.html", "audit.json", "dogfood"]  # dogfood: v1.1 data files
    assert sorted(p.name for p in out.iterdir()) == canonical
    assert Path(report["report_path"]) == out / "audit.html"
    cli.main(["audit", str(calc_project), "--output", "json", "--report-dir", str(out)])
    capsys.readouterr()
    assert sorted(p.name for p in out.iterdir()) == canonical  # a new run replaces, never adds pages
    assert len(list((out / "dogfood").iterdir())) == 2  # each run's feedback is archived, never overwritten by another run


def _installed_package() -> bool:
    """Whether the imported package sits in a site-packages directory (an installed wheel), whatever the checkout layout."""
    return any(part in ("site-packages", "dist-packages") for part in PACKAGE.parts)


def test_provenance_names_the_runtime_that_produced_the_evidence(calc_project):
    """The invariants hold for an editable checkout and for an installed wheel alike; each is checked against a source
    independent of the code under test."""
    import importlib.metadata
    import subprocess
    import tomllib

    report = run_audit(calc_project)
    prov, runtime = report["provenance"], report["provenance"]["runtime"]
    if _installed_package():
        expected_kind, expected_version = "installed-package", importlib.metadata.version("assertiva")
    else:
        expected_kind = "source-checkout"
        expected_version = tomllib.loads((PACKAGE.parent / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    assert prov["assertiva_version"] == assertiva.__version__ == runtime["version"] == expected_version  # the code that ran
    assert runtime["install"] == expected_kind  # an installed package is never labelled a source checkout, or the reverse
    if expected_kind == "installed-package" or not (PACKAGE.parent / ".git").exists():
        assert runtime["revision"] is None and runtime["dirty"] is None  # no checkout identity exists to be claimed
    else:
        head = subprocess.run(["git", "-C", str(PACKAGE.parent), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
        assert runtime["revision"] == head and isinstance(runtime["dirty"], bool)
    page_html = render_html(report)
    assert f'<meta name="generator" content="Assertiva {expected_version}">' in page_html
    assert 'class="prov-warn"' not in page_html


def test_evidence_from_another_version_is_announced_never_masked(report):
    from assertiva import __version__

    old = copy.deepcopy(report)
    old["provenance"]["assertiva_version"] = "0.0.1"
    page_html = render_html(old)
    warning = html_lib.unescape(section(page_html, 'class="prov-warn"', "</p>"))
    assert "0.0.1" in warning and __version__ in warning


def test_lifecycle_never_shows_a_candidate_as_applied():
    page_html = render_html(improve_model(pipeline="FAIL"))
    life = section(page_html, '<div class="life">', "</ol>")
    steps = dict(re.findall(r'<li class="step st-(\w+)[^"]*">.*?data-i18n="life\.(\w+)"', life))
    states = re.findall(r'<li class="step st-(\w+)', life)
    assert len(states) == 6
    assert states[0] == "done" and states[2] == "fail"  # baseline observed, review blocked
    assert states[3:] == ["todo", "todo", "todo"]  # approval not requested, nothing applied, nothing re-measured
    ready = section(render_html(improve_model(pipeline="PASS")), '<div class="life">', "</ol>")
    assert re.findall(r'<li class="step st-(\w+)', ready)[3:] == ["pending", "todo", "todo"]
    del steps


def test_evidence_strength_uses_distinct_glyphs_not_a_scale(report):
    page_html = render_html(report)
    assert 'class="meter"' not in page_html
    ledger = section(page_html, '<ol class="ledger"', "</ol>")
    glyphs = dict(re.findall(r'class="lrow lvl-(\w+)[^"]*".*?class="l-level"><svg[^>]*><use href="#i-(\w+)"', ledger))
    assert glyphs["declared"] != glyphs["not_evidenced"] != glyphs["inspected"]
    assert all('data-i18n="lvl.' in row for row in re.findall(r'<li class="lrow lvl-.*?</li>', ledger))  # always a label, never colour alone


def test_portuguese_numbers_and_dates_are_localized_but_canonical_values_kept():
    data = improve_model()
    page_html = render_html(data, lang="pt-BR")
    snapshot = re.sub(r"<[^>]+>", " ", section(page_html, 'id="domains"'))
    assert "89,5%" in snapshot and "89.5%" not in snapshot
    assert re.search(r'<time [^>]*datetime="2026-10-07T12:00:00\+00:00" data-local[^>]*>7 out 2026', page_html)  # browser shows local time
    raw = re.search(r'<pre class="code raw-json">(.*?)</pre>', page_html, re.S).group(1)
    assert json.loads(html_lib.unescape(raw))["states"]["candidate"]["metrics"]["line_coverage"]["value"] == 89.5


def test_terminology_is_progressive_tier_codes_only_as_metadata(report):
    page = parse(render_html(report, lang="pt-BR"))
    text = " ".join(page.decision_text)
    assert not re.search(r"\bE[0-4]\b", text)  # codes live in abbr/titles and technical detail
    assert "invocaç" not in text.lower()  # decision layer speaks of test cases


def test_technical_claim_boundary_is_grouped_and_counted(report):
    page_html = render_html(report)
    claim = section(page_html, 'id="claim"', '<section id="unknowns"')
    groups = ("observed", "not_evidenced", "limitations")
    assert any(report["claim_boundary"][name] for name in groups)  # the fixture exercises the grouping
    for name in groups:
        values = report["claim_boundary"][name]
        assert (f'<details class="claim-g cg-{name} ' in claim) == bool(values)  # an empty group is not drawn
        listed = re.findall(rf'<div class="cd" id="claim-{name}-\w+">.*?<span class="count">(\d+)</span>', claim)
        assert sum(map(int, listed)) == len(values)  # grouped, nothing dropped


def test_print_and_filters_and_raw_blocks_are_supported(report):
    data = copy.deepcopy(report)
    data["findings"] += [{**data["findings"][-1], "code": "NESTED_REPOSITORY", "severity": "info", "evidence": {}}] * 3
    page_html = render_html(data)
    assert "@media print" in page_html and "beforeprint" in page_html
    assert re.search(r'<button type="button" id="clear-filters"[^>]*hidden', page_html)
    assert "URLSearchParams" in page_html and "show_full" in page_html
