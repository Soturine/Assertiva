"""Q-API-01 through the engine: a status-only API test stays green on a service that no longer persists the transfer,
the read-back test fails, and the static signal names the status-only test before anything runs.

Real HTTP on a loopback port (examples/api-false-green), the project's own unittest runner in Assertiva's disposable
copy. The planted fault removes one line; the clean run is the control.
"""

import shutil
import sys
from pathlib import Path

import pytest

from assertiva.audit import run_audit

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "api-false-green"
PERSIST = '        transfer(self.store, data["from"], data["to"], amount)\n'


def _outcomes(report):
    [run] = [r for r in report["states"]["current"]["runs"] if r["mode"] != "report"]
    return {name.rsplit(".", 1)[-1].rsplit("::", 1)[-1]: outcome for name, outcome in run["outcomes_by_invocation"].items()}


def _copy(tmp_path, name, fault=False):
    root = tmp_path / name
    shutil.copytree(EXAMPLE, root, ignore=shutil.ignore_patterns("__pycache__"))
    if fault:
        app = root / "bank" / "app.py"
        text = app.read_text(encoding="utf-8")
        assert PERSIST in text
        app.write_text(text.replace(PERSIST, "        pass  # planted fault: the transfer is accepted, never applied\n"), encoding="utf-8")
    return root


def test_the_status_only_test_is_named_before_anything_runs(tmp_path):
    report = run_audit(_copy(tmp_path, "static"))
    weak = [f for f in report["findings"] if f["code"] == "WEAK_ORACLE_SIGNAL"]
    named = {t for f in weak for t in f["evidence"].get("tests", [])}
    assert any("test_transfer_is_accepted" in t for t in named)
    assert not any("test_transfer_moves_the_amount" in t for t in named)  # control: the read-back test is not weak
    hurl = {t for f in weak if f["evidence"].get("language") == "hurl" for t in f["evidence"]["tests"]}
    assert hurl == {"api/transfer_accepted.hurl"}  # the same pair as a Hurl collection, read the same way


@pytest.mark.integration
def test_a_planted_persistence_fault_leaves_the_status_only_test_green(tmp_path):
    clean = _outcomes(run_audit(_copy(tmp_path, "clean"), execute=True, python=sys.executable))
    assert clean == {"test_transfer_is_accepted": "PASSED", "test_transfer_moves_the_amount": "PASSED"}  # clean control
    faulty = _outcomes(run_audit(_copy(tmp_path, "faulty", fault=True), execute=True, python=sys.executable))
    assert faulty["test_transfer_is_accepted"] == "PASSED"  # the false green
    assert faulty["test_transfer_moves_the_amount"] == "FAILED"  # the read-back observes the missing effect


def test_a_status_unpacked_into_a_local_name_is_still_status_only(tmp_path):
    from assertiva.adapters.test_facts import collect

    from conftest import write

    write(tmp_path / "tests" / "test_x.py",
          "def test_local(client):\n    status, body = client.post('/t')\n    assert status == 201\n\n"
          "def test_local_error(client):\n    status_code = client.get('/t').status_code\n    assert status_code == 403\n\n"
          "def test_domain_status(order):\n    status = order.state()\n    assert status == 'shipped'\n\n"  # control: not HTTP
          "def test_value(client):\n    status, body = client.post('/t')\n    assert status == 201\n    assert body['amount'] == 30\n")
    oracles = {f.test_id.rsplit("::", 1)[1]: f.oracles for f in collect(tmp_path)[0]}
    assert oracles["test_local"] == ("STATUS_ONLY",) and oracles["test_local_error"] == ("STATUS_ONLY",)
    assert oracles["test_domain_status"] == ("VALUE",)
    assert "VALUE" in oracles["test_value"]


def test_no_ci_finding_does_not_call_unittest_tests_pytest_style(tmp_path):
    report = run_audit(_copy(tmp_path, "style"))
    [finding] = [f for f in report["findings"] if f["code"] == "CI_PYTEST_NOT_OBSERVED"]
    assert "pytest-style" not in finding["summary"].lower() and finding["evidence"]["test_style"] == "unittest"
