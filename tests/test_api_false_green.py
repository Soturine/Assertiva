"""Q-API-01 / AS-API-05 through the engine: under each planted semantic fault (persistence, amount, authorization,
idempotency, state after rejection) the status-only tests stay green and the test that reads the effect back fails;
the static signals name the status-only tests, in Python, Hurl, Bruno, Postman and Insomnia, before anything runs.

Real HTTP on a loopback port (examples/api-false-green), the project's own unittest runner in Assertiva's disposable
copy. Each fault changes a few lines of `bank/app.py`; the clean run is the control.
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


FAULTS = {  # name: (original, planted, the test that must catch it)
    "persistence": (PERSIST, "        pass  # planted fault: the transfer is accepted, never applied\n", "test_transfer_moves_the_amount"),
    "amount": ("    store[target] += amount\n", "    store[target] += amount * 2  # planted fault: the wrong amount is credited\n",
               "test_transfer_moves_the_amount"),
    "authorization": ('        if self.headers.get("X-Owner") != data["from"]:\n            return self._send(403, {"error": "not_owner"})\n',
                      "        # planted fault: the owner is not checked\n", "test_another_owner_is_refused"),
    "idempotency": ("        if key in self.keys:\n            return self._send(200, {\"id\": self.keys[key]})\n",
                    "        # planted fault: a repeated key applies again\n", "test_a_repeated_key_applies_once"),
    "rejection_state": ('        if amount > self.store[data["from"]]:\n            return self._send(422, {"error": "insufficient_funds"})\n',
                        '        self.store[data["from"]] -= amount  # planted fault: debited before the funds check, never restored\n'
                        '        if self.store[data["from"]] < 0:\n            return self._send(422, {"error": "insufficient_funds"})\n'
                        '        self.store[data["from"]] += amount\n', "test_an_overdraft_leaves_the_balance"),
}
STATUS_ONLY = {"test_transfer_is_accepted", "test_an_overdraft_is_refused"}


def _copy(tmp_path, name, fault=None):
    root = tmp_path / name
    shutil.copytree(EXAMPLE, root, ignore=shutil.ignore_patterns("__pycache__"))
    if fault:
        original, planted, _ = FAULTS[fault]
        app = root / "bank" / "app.py"
        text = app.read_text(encoding="utf-8")
        assert text.count(original) == 1, fault
        app.write_text(text.replace(original, planted), encoding="utf-8")
    return root


def test_the_status_only_test_is_named_before_anything_runs(tmp_path):
    report = run_audit(_copy(tmp_path, "static"))
    weak = [f for f in report["findings"] if f["code"] == "WEAK_ORACLE_SIGNAL"]
    named = {t for f in weak for t in f["evidence"].get("tests", [])}
    assert any("test_transfer_is_accepted" in t for t in named)
    assert not any("test_transfer_moves_the_amount" in t for t in named)  # control: the read-back test is not weak
    by_language = {f["evidence"].get("language"): set(f["evidence"]["tests"]) for f in weak}
    assert by_language["hurl"] == {"api/transfer_accepted.hurl"}  # the same pair as a Hurl collection, read the same way
    assert by_language["bruno"] == {"api/bruno/transfer_accepted.bru"}
    assert by_language["postman"] == {"api/postman/transfers.postman_collection.json::transfer accepted (status only)"}
    assert by_language["insomnia"] == {"api/insomnia/transfers.insomnia.yaml::transfer accepted (status only)"}
    [surface] = [f for f in report["findings"] if f["code"] == "API_OPERATION_NOT_EXERCISED"]
    assert surface["evidence"]["operations_not_exercised"] == ["GET /transfers/{id}"] and surface["evidence"]["exercised"] == 2


@pytest.mark.integration
def test_the_clean_service_passes_every_test(tmp_path):
    clean = _outcomes(run_audit(_copy(tmp_path, "clean"), execute=True, python=sys.executable))
    assert len(clean) == 6 and set(clean.values()) == {"PASSED"}, clean  # the control


@pytest.mark.integration
@pytest.mark.parametrize("fault", sorted(FAULTS))
def test_each_planted_fault_leaves_the_status_only_tests_green(tmp_path, fault):
    outcomes = _outcomes(run_audit(_copy(tmp_path, fault, fault=fault), execute=True, python=sys.executable))
    assert {name: outcomes[name] for name in STATUS_ONLY} == dict.fromkeys(STATUS_ONLY, "PASSED"), outcomes  # the false green
    assert outcomes[FAULTS[fault][2]] == "FAILED", outcomes  # the effect read back observes the fault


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


def _hurl():
    import os

    return os.environ.get("ASSERTIVA_HURL") or shutil.which("hurl")


@pytest.mark.integration
@pytest.mark.skipif(not _hurl(), reason="Hurl is not installed (set ASSERTIVA_HURL to a hurl binary to run this)")
def test_hurl_itself_shows_the_same_false_green_and_the_audit_reads_it(tmp_path):
    """Q-API-02: the same obligation through Hurl, run natively against a fresh loopback service per file; its JUnit
    report, read with --test-results, names the project file that failed."""
    import subprocess

    def run(name, fault):
        root = _copy(tmp_path, name, fault=fault)
        reports = tmp_path / f"{name}-junit"
        reports.mkdir()
        sys.path.insert(0, str(root))
        try:
            from bank import app as bank_app

            for hurl_file in sorted((root / "api").glob("*.hurl")):
                server, base = bank_app.serve()
                try:
                    subprocess.run([_hurl(), "--test", "--variable", f"base={base}", "--report-junit",
                                    str(reports / f"{hurl_file.stem}.xml"), str(hurl_file)], capture_output=True, timeout=60)
                finally:
                    server.shutdown()
                    server.server_close()
        finally:
            sys.path.remove(str(root))
            sys.modules.pop("bank.app", None)
            sys.modules.pop("bank", None)
        report = run_audit(root, junit_reports=[reports])
        outcomes = {}
        for r in report["states"]["current"]["runs"]:
            if r["mode"] == "report":
                outcomes.update(r["outcomes_by_invocation"])
        return outcomes

    assert run("hurl-clean", None) == {"api/transfer_accepted.hurl": "PASSED", "api/transfer_moves_amount.hurl": "PASSED"}
    assert run("hurl-faulty", "persistence") == {"api/transfer_accepted.hurl": "PASSED", "api/transfer_moves_amount.hurl": "FAILED"}


def _tool(variable, name):
    import os

    return os.environ.get(variable) or shutil.which(name)


def _serve_and_run(tmp_path, name, fault, commands):
    """Copy the example (with the fault), run each command against a fresh service, audit the JUnit reports."""
    import subprocess

    root = _copy(tmp_path, name, fault=fault)
    reports = tmp_path / f"{name}-junit"
    reports.mkdir()
    sys.path.insert(0, str(root))
    try:
        from bank import app as bank_app

        for index, (cwd, make) in enumerate(commands(root)):
            server, base = bank_app.serve()
            try:
                subprocess.run(make(base, reports / f"r{index}.xml"), cwd=cwd, capture_output=True, timeout=120)
            finally:
                server.shutdown()
                server.server_close()
    finally:
        sys.path.remove(str(root))
        sys.modules.pop("bank.app", None)
        sys.modules.pop("bank", None)
    report = run_audit(root, junit_reports=[reports])
    by_file = {}
    for r in report["states"]["current"]["runs"]:
        if r["mode"] == "report":
            by_file.update(r["outcomes_by_invocation"])
    failing = next((f["evidence"]["files"] for f in report["findings"] if f["code"] == "IMPORTED_TEST_RESULTS_FAILING"), [])
    return by_file, failing


@pytest.mark.integration
@pytest.mark.skipif(not _tool("ASSERTIVA_BRU", "bru"), reason="Bruno CLI is not installed (set ASSERTIVA_BRU to a bru binary to run this)")
def test_bruno_cli_shows_the_same_false_green_and_the_audit_ties_it_to_the_file(tmp_path):
    def commands(root):
        folder = root / "api" / "bruno"
        return [(folder, lambda base, out, f=f: [_tool("ASSERTIVA_BRU", "bru"), "run", f.name, "--env-var", f"base={base}",
                                                  "--reporter-junit", str(out)]) for f in sorted(folder.glob("*.bru"))]

    clean, failing = _serve_and_run(tmp_path, "bru-clean", None, commands)
    assert clean and set(clean.values()) == {"PASSED"} and failing == []
    faulty, failing = _serve_and_run(tmp_path, "bru-faulty", "persistence", commands)
    accepted = {k: v for k, v in faulty.items() if k.startswith("transfer accepted")}
    assert accepted and set(accepted.values()) == {"PASSED"}  # the false green
    assert failing == ["api/bruno/transfer_moves_amount.bru"]


@pytest.mark.integration
@pytest.mark.skipif(not _tool("ASSERTIVA_NEWMAN", "newman"), reason="Newman is not installed (set ASSERTIVA_NEWMAN to a newman binary to run this)")
def test_newman_shows_the_same_false_green_and_the_audit_ties_it_to_the_collection(tmp_path):
    def commands(root):
        collection = root / "api" / "postman" / "transfers.postman_collection.json"
        return [(root, lambda base, out: [_tool("ASSERTIVA_NEWMAN", "newman"), "run", str(collection), "--env-var", f"base={base}",
                                          "-r", "junit", "--reporter-junit-export", str(out)])]

    clean, failing = _serve_and_run(tmp_path, "newman-clean", None, commands)
    assert len(clean) == 2 and set(clean.values()) == {"PASSED"} and failing == []
    faulty, failing = _serve_and_run(tmp_path, "newman-faulty", "persistence", commands)
    assert sorted(faulty.values()) == ["FAILED", "PASSED"]
    assert next(v for k, v in faulty.items() if "transfer accepted" in k) == "PASSED"  # the false green
    assert failing == ["api/postman/transfers.postman_collection.json"]


@pytest.mark.integration
@pytest.mark.skipif(not _tool("ASSERTIVA_SCHEMATHESIS", "st"),
                    reason="Schemathesis is not installed (set ASSERTIVA_SCHEMATHESIS to an st binary to run this)")
def test_schemathesis_passes_the_schema_with_or_without_the_semantic_fault(tmp_path):
    """AS-API-04: schema conformance is not business semantics. The service answers every generated request as its
    document declares, so Schemathesis passes with the persistence fault planted too (the read-back test fails)."""

    def commands(root):  # positive_data_acceptance is excluded: the service rejects schema-valid requests on purpose
        return [(root, lambda base, out: [_tool("ASSERTIVA_SCHEMATHESIS", "st"), "run", "openapi.json", "--url", base,
                                          "--report", "junit", "--report-junit-path", str(out), "--max-examples", "20",
                                          "--seed", "1", "--exclude-checks", "positive_data_acceptance", "--no-color"])]

    for name, fault in (("st-clean", None), ("st-faulty", "persistence")):
        outcomes, failing = _serve_and_run(tmp_path, name, fault, commands)
        assert len(outcomes) == 3 and set(outcomes.values()) == {"PASSED"} and failing == [], name


@pytest.mark.integration
@pytest.mark.skipif(not _tool("ASSERTIVA_OASDIFF", "oasdiff"), reason="oasdiff is not installed (set ASSERTIVA_OASDIFF to an oasdiff binary to run this)")
def test_oasdiff_reports_the_removed_operation_as_a_breaking_contract_change(tmp_path):
    import json
    import subprocess

    from assertiva.adapters.contracts import findings, load_contract_evidence

    revision = json.loads((EXAMPLE / "openapi.json").read_text(encoding="utf-8"))
    del revision["paths"]["/transfers/{id}"]
    (tmp_path / "revision.json").write_text(json.dumps(revision), encoding="utf-8")
    out = subprocess.run([_tool("ASSERTIVA_OASDIFF", "oasdiff"), "breaking", str(EXAMPLE / "openapi.json"),
                          str(tmp_path / "revision.json"), "-f", "json"], capture_output=True, text=True, timeout=60)
    (tmp_path / "diff.json").write_text(out.stdout, encoding="utf-8")
    [finding] = findings(load_contract_evidence(tmp_path / "diff.json"))
    assert finding.code == "API_CONTRACT_BREAKING_CHANGE"
    assert any(c.startswith("GET /transfers/{id} [api-path-removed") for c in finding.evidence["breaking_changes"])
    assert str(tmp_path) not in json.dumps(finding.evidence)


@pytest.mark.integration
@pytest.mark.skipif(not _tool("ASSERTIVA_OASDIFF", "oasdiff"), reason="oasdiff is not installed (set ASSERTIVA_OASDIFF to an oasdiff binary to run this)")
def test_oasdiff_removing_the_balance_read_names_every_test_that_still_calls_it(tmp_path):
    """Q-API-03: the read-back tests are what catch the false green; a revision that drops GET /accounts/{id} would
    break all of them, in each form (Python, Hurl, Bruno, Postman, Insomnia). GET /transfers/{id}, removed too, has no caller."""
    import json
    import subprocess

    root = _copy(tmp_path, "removed")
    revision = json.loads((root / "openapi.json").read_text(encoding="utf-8"))
    del revision["paths"]["/accounts/{id}"], revision["paths"]["/transfers/{id}"]
    (tmp_path / "revision.json").write_text(json.dumps(revision), encoding="utf-8")
    out = subprocess.run([_tool("ASSERTIVA_OASDIFF", "oasdiff"), "breaking", str(root / "openapi.json"),
                          str(tmp_path / "revision.json"), "-f", "json"], capture_output=True, text=True, timeout=60)
    (tmp_path / "diff.json").write_text(out.stdout, encoding="utf-8")
    report = run_audit(root, contract_reports=[tmp_path / "diff.json"])
    [finding] = [f for f in report["findings"] if f["code"] == "API_REMOVED_OPERATION_STILL_CALLED"]
    [row] = finding["evidence"]["operations"]
    assert row["operation"] == "GET /accounts/{id}"
    assert {"tests/test_transfers.py", "api/transfer_moves_amount.hurl", "api/bruno/transfer_moves_amount.bru",
            "api/postman/transfers.postman_collection.json", "api/insomnia/transfers.insomnia.yaml"} <= set(row["tests"])


@pytest.mark.integration
@pytest.mark.skipif(not _tool("ASSERTIVA_INSO", "inso"), reason="Inso is not installed (set ASSERTIVA_INSO to an inso binary to run this)")
def test_inso_shows_the_same_false_green_and_the_audit_ties_it_to_the_insomnia_file(tmp_path):
    def commands(root):
        collection = root / "api" / "insomnia" / "transfers.insomnia.yaml"
        return [(root, lambda base, out: [_tool("ASSERTIVA_INSO", "inso"), "run", "collection", "--ci", "-w", str(collection),
                                          "--env-var", f"base={base}", "--output", str(out).replace(".xml", ".json")])]

    clean, failing = _serve_and_run(tmp_path, "inso-clean", None, commands)
    assert len(clean) == 2 and set(clean.values()) == {"PASSED"} and failing == []
    faulty, failing = _serve_and_run(tmp_path, "inso-faulty", "persistence", commands)
    assert faulty["transfers/transfer accepted (status only)::accepted"] == "PASSED"  # the false green
    assert faulty["transfers/account b is credited (read back)::credited"] == "FAILED"
    assert failing == ["api/insomnia/transfers.insomnia.yaml"]
