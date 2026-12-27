"""An audit asked to run the tests, on a machine without the runner: the terminal summary said nothing about it. The
page and the JSON did."""

import json

import pytest

from assertiva import cli
from assertiva.report_html import render_html

from conftest import write

RUNNERS = {
    "busted": ({"spec/cart_spec.lua": 'it("adds", function() assert.equal(1, add()) end)\n'}, "ASSERTIVA_BUSTED"),
    "node-test": ({"package.json": '{"name": "a", "scripts": {"test": "node --test"}}', "test/a.test.js": "test('a', () => {})\n"}, "ASSERTIVA_NODE"),
}


def audit(tmp_path, monkeypatch, capsys, runner, *options):
    files, variable = RUNNERS[runner]
    for rel, text in files.items():
        write(tmp_path / "p" / rel, text)
    monkeypatch.setenv(variable, str(tmp_path / "missing"))
    assert cli.main(["audit", str(tmp_path / "p"), "--report-dir", str(tmp_path / "r"), *options]) == 0
    return capsys.readouterr().out


@pytest.mark.parametrize("runner", RUNNERS)
def test_the_terminal_says_that_the_tests_did_not_run_and_why(tmp_path, monkeypatch, capsys, runner):
    out = audit(tmp_path, monkeypatch, capsys, runner, "--execute")
    lines = out.splitlines()
    at = lines.index("Tests without a result:")
    assert at == 1 and lines[at + 1].startswith(f"  - {runner} (BLOCKED): ") and RUNNERS[runner][1] in lines[at + 1]
    assert f"  - test outcomes of {runner}: no result to rely on (BLOCKED), so they are UNKNOWN" in lines[lines.index("Not evidenced:"):]


def test_the_page_counts_it_among_what_is_not_proven_in_both_languages(tmp_path, monkeypatch, capsys):
    report = json.loads(audit(tmp_path, monkeypatch, capsys, "busted", "--execute", "--output", "json"))
    [item] = [x for x in report["remaining_unknowns"] if "busted" in x]
    assert item in report["claim_boundary"]["not_evidenced"]
    page = render_html(report)
    assert "resultados dos testes de busted: nenhum resultado confiável (bloqueado), então são DESCONHECIDOS" in page
    assert "Test outcomes of busted (no result)" in page and "Resultado dos testes de busted (sem resultado)" in page


def test_an_audit_that_runs_nothing_reads_as_before(tmp_path, monkeypatch, capsys):
    out = audit(tmp_path, monkeypatch, capsys, "busted")
    assert "Tests without a result:" not in out and "no tests were executed; test outcomes are UNKNOWN" in out and "blocked" not in out


def test_a_report_that_cannot_be_read_is_said_too(tmp_path, monkeypatch, capsys):
    write(tmp_path / "junit.xml", "<testsuites><oops")
    out = audit(tmp_path, monkeypatch, capsys, "busted", "--test-results", str(tmp_path / "junit.xml"))
    assert "(BLOCKED): JUnit XML could not be read" in out.splitlines()[2]


def test_a_run_with_results_adds_nothing(tmp_path, monkeypatch, capsys):
    write(tmp_path / "junit.xml", '<testsuite name="s"><testcase classname="a" name="b"/></testsuite>')
    out = audit(tmp_path, monkeypatch, capsys, "busted", "--test-results", str(tmp_path / "junit.xml"))
    assert "without a result" not in out and "no result to rely on" not in out
