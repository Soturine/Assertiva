"""Hurl collections (AS-API-01/02): discovery, what each entry's checks can prove, and where it would send requests.

Read from the files, never executed here: the grammar is Hurl's (an entry is a request line, an optional response
section `HTTP <status>`, implicit header/body checks and an `[Asserts]` section).
"""

from assertiva.adapters.hurl import entries, hurl_facts, target_policy
from assertiva.adapters.test_facts import collect
from assertiva.effectiveness import WEAK_ORACLES

from conftest import write

STATUS_ONLY = """# create a transfer, then trust the status
POST http://127.0.0.1:{{port}}/transfers
{"from": "a", "to": "b", "amount": 30}
HTTP 201
"""

EFFECT = """POST http://127.0.0.1:{{port}}/transfers
{"from": "a", "to": "b", "amount": 30}
HTTP 201

GET http://127.0.0.1:{{port}}/accounts/a
HTTP 200
[Asserts]
jsonpath "$.balance" == 70
"""

SAME_COUNT_WEAK = """GET http://localhost:8080/accounts/a
HTTP 200
[Asserts]
jsonpath "$.balance" exists
"""

SAME_COUNT_STRONG = """GET http://localhost:8080/accounts/a
HTTP 200
[Asserts]
jsonpath "$.balance" == 70
"""


def test_entries_keep_operation_status_and_checks(tmp_path):
    [create, read] = entries(EFFECT)
    assert (create.method, create.url, create.status) == ("POST", "http://127.0.0.1:{{port}}/transfers", "201")
    assert (read.method, read.status, read.asserts) == ("GET", "200", ['jsonpath "$.balance" == 70'])
    assert create.line == 1 and read.line == 5


def test_status_only_collection_is_a_weak_oracle_and_a_read_back_is_not(tmp_path):
    write(tmp_path / "api" / "transfer_status.hurl", STATUS_ONLY)
    write(tmp_path / "api" / "transfer_effect.hurl", EFFECT)
    facts = {f.test_id: f for f in hurl_facts(tmp_path)}
    weak, strong = facts["api/transfer_status.hurl"], facts["api/transfer_effect.hurl"]
    assert weak.oracles == ("STATUS_ONLY",) and set(weak.oracles) <= WEAK_ORACLES
    assert "VALUE" in strong.oracles and not set(strong.oracles) <= WEAK_ORACLES
    assert strong.surfaces == ("RESPONSE_BODY", "RESPONSE_STATUS") and strong.boundaries == ("HTTP",)
    assert weak.language == "hurl" and weak.rungs == ("HTTP:REAL",)


def test_same_assertion_count_different_strength(tmp_path):
    write(tmp_path / "weak.hurl", SAME_COUNT_WEAK)
    write(tmp_path / "strong.hurl", SAME_COUNT_STRONG)
    facts = {f.test_id: f for f in hurl_facts(tmp_path)}
    assert facts["weak.hurl"].assertions == facts["strong.hurl"].assertions == 2  # status + one jsonpath each
    assert set(facts["weak.hurl"].oracles) == {"STATUS_ONLY", "EXISTENCE"}
    assert "VALUE" in facts["strong.hurl"].oracles


def test_implicit_body_and_header_checks_are_values(tmp_path):
    write(tmp_path / "body.hurl", 'GET http://localhost/a\nHTTP 200\nContent-Type: application/json\n{"balance": 70}\n')
    [fact] = hurl_facts(tmp_path)
    assert fact.oracles == ("STATUS_ONLY", "VALUE") and "RESPONSE_HEADER" in fact.surfaces and "RESPONSE_BODY" in fact.surfaces


def test_any_status_and_no_response_section_check_nothing(tmp_path):
    write(tmp_path / "any.hurl", "GET http://localhost/a\nHTTP *\n")
    write(tmp_path / "bare.hurl", "GET http://localhost/a\n")
    for fact in hurl_facts(tmp_path):
        assert fact.oracles == () and fact.assertions == 0 and "NO_ASSERTION" in fact.smells


def test_expected_value_captured_from_the_same_response_is_a_tautology(tmp_path):
    write(tmp_path / "self.hurl", 'GET http://localhost/a\nHTTP 200\n[Captures]\nbal: jsonpath "$.balance"\n[Asserts]\njsonpath "$.balance" == {{bal}}\n')
    [fact] = hurl_facts(tmp_path)
    assert "TAUTOLOGY" in fact.smells


def test_a_value_captured_earlier_and_checked_later_is_not_a_tautology(tmp_path):
    write(tmp_path / "flow.hurl", 'POST http://localhost/t\nHTTP 201\n[Captures]\nid: jsonpath "$.id"\n\n'
                                  'GET http://localhost/t/{{id}}\nHTTP 200\n[Asserts]\njsonpath "$.id" == {{id}}\njsonpath "$.amount" == 30\n')
    [fact] = hurl_facts(tmp_path)
    assert "TAUTOLOGY" not in fact.smells


def test_target_policy_allows_loopback_refuses_others_and_does_not_guess_variables(tmp_path):
    local = write(tmp_path / "local.hurl", "GET http://127.0.0.1:8000/a\nHTTP 200\n\nGET http://localhost/b\nHTTP 200\n")
    remote = write(tmp_path / "remote.hurl", "GET https://api.example.com/a\nHTTP 200\n")
    templated = write(tmp_path / "tpl.hurl", "GET {{base}}/a\nHTTP 200\n")
    ipv6 = write(tmp_path / "v6.hurl", "GET http://[::1]:9000/a\nHTTP 200\n")
    assert target_policy(local)["decision"] == "ALLOWED" and target_policy(ipv6)["decision"] == "ALLOWED"
    refused = target_policy(remote)
    assert refused["decision"] == "REFUSED" and refused["hosts"] == ["api.example.com"]
    assert target_policy(templated)["decision"] == "UNKNOWN"  # a variable could point anywhere: not run without consent


def test_collect_reports_hurl_with_its_limits(tmp_path):
    write(tmp_path / "api" / "a.hurl", STATUS_ONLY)
    facts, limits = collect(tmp_path)
    assert [f.language for f in facts] == ["hurl"] and "hurl" in limits
    assert any("not executed" in line or "read from the files" in line for line in limits["hurl"])


def test_comments_and_multiline_bodies_do_not_create_entries(tmp_path):
    text = "# GET http://evil.example/\nPOST http://localhost/x\n```\nGET http://not-a-request/\n```\nHTTP 200\n"
    [entry] = entries(text)
    assert entry.method == "POST"


def test_api_collection_runners_are_test_checks_that_need_consent_to_reproduce():
    import sys
    from types import SimpleNamespace

    from assertiva.adapters.commands import classify_command, reproduction_plan
    from assertiva.verification import VerificationKind

    for command, tool in (("hurl --test --report-junit out api", "hurl"), ("bru run collections --env local", "bru run"),
                          ("newman run api.postman_collection.json", "newman run"), ("postman collection run 123", "postman collection"),
                          ("inso run collection wrk_1", "inso run")):
        found = classify_command(command)
        assert (found.kind, found.tool) == (VerificationKind.TEST, tool), command
        plan = reproduction_plan(SimpleNamespace(kind=found.kind, tool=found.tool, command=command, metadata={}), sys.executable)
        assert plan.needs_authorization and "requests" in plan.reason  # a test runner, but its targets are outside the copy
    pytest_plan = reproduction_plan(SimpleNamespace(kind=VerificationKind.TEST, tool="pytest", command="pytest -q", metadata={}), sys.executable)
    assert not pytest_plan.needs_authorization  # positive control: ordinary test runners still run when named
