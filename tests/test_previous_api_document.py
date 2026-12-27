"""An API document from before, compared with the project's own: what a diff tool leaves out (a removal announced and
past its sunset) is still a removal for whoever calls it. Synthetic documents; nothing is executed or downloaded."""

import datetime
import json

import pytest

from assertiva.adapters.contracts import load_contract_evidence
from assertiva.audit import run_audit
from assertiva.report_html import render_html

OK = {"responses": {"200": {"description": "ok"}}}


def document(paths, title="Orders API 2", **more):
    return {"openapi": "3.1.0", "info": {"title": title, "version": "2"}, "paths": paths, **more}


def project(tmp_path, current, test="client.get('/orders/7')", name="openapi.json"):
    root = tmp_path / "shop"
    (root / "tests").mkdir(parents=True)
    if current is not None:
        (root / name).write_text(json.dumps(current), encoding="utf-8")
    (root / "tests" / "test_orders.py").write_text(f"def test_it(client):\n    assert {test}.json() == {{}}\n", encoding="utf-8")
    return root


def previous(tmp_path, data, name="before.json"):
    path = tmp_path / name
    path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
    return path


def audited(root, path):
    report = run_audit(root, contract_reports=[path])
    return report["contracts"][0], {f["code"]: f for f in report["findings"]}, report


BEFORE = {"/orders": {"get": OK, "post": OK}, "/orders/{id}": {"get": OK, "parameters": []}}


def test_an_operation_the_document_no_longer_has_is_a_breaking_change_and_its_caller_is_named(tmp_path):
    root = project(tmp_path, document({"/orders": {"get": OK, "post": OK}}))
    item, findings, _ = audited(root, previous(tmp_path, document(BEFORE, title="Orders API 1")))
    assert (item["status"], item["tool"], item["removed_operations"]) == ("BREAKING_CHANGES", "assertiva", ["GET /orders/{id}"])
    assert item["compared_with"] == ["openapi.json"]
    assert "oasdiff" not in findings["API_CONTRACT_BREAKING_CHANGE"]["summary"]
    assert findings["API_REMOVED_OPERATION_STILL_CALLED"]["evidence"]["operations"][0]["tests"] == ["tests/test_orders.py"]


@pytest.mark.parametrize("sunset, status", [(None, "NO_BREAKING_CHANGE"), (-1, "NO_BREAKING_CHANGE"), (30, "BREAKING_CHANGES"), ("someday", "BREAKING_CHANGES")])
def test_an_announced_removal_is_not_breaking_but_its_callers_still_break(tmp_path, sunset, status):
    """oasdiff reports nothing for a removal after its sunset date."""
    if isinstance(sunset, int):
        sunset = (datetime.date.today() + datetime.timedelta(days=sunset)).isoformat()
    old = {**OK, "deprecated": True, **({"x-sunset": sunset} if sunset else {})}
    root = project(tmp_path, document({"/orders": {"get": OK}}))
    item, findings, _ = audited(root, previous(tmp_path, document({"/orders": {"get": OK}, "/orders/{id}": {"get": old}})))
    assert item["status"] == status and item["removed_operations"] == ["GET /orders/{id}"]
    assert ("API_CONTRACT_BREAKING_CHANGE" in findings) == (status == "BREAKING_CHANGES")
    assert "API_REMOVED_OPERATION_STILL_CALLED" in findings


def test_a_renamed_parameter_or_a_moved_server_is_not_a_removal(tmp_path):
    root = project(tmp_path, document({"/orders": {"get": OK, "post": OK}, "/orders/{orderId}": {"get": OK}}, servers=[{"url": "/v2"}]))
    item, findings, _ = audited(root, previous(tmp_path, document(BEFORE, servers=[{"url": "https://shop.example/v1"}])))
    assert item["status"] == "NO_BREAKING_CHANGE" and item["removed_operations"] == [] and not findings.keys() & {"API_CONTRACT_BREAKING_CHANGE"}


def test_a_yaml_document_is_read_too(tmp_path):
    root = project(tmp_path, document({"/orders": {"get": OK}}))
    text = "swagger: '2.0'\ninfo: {title: Orders API}\npaths:\n  /orders:\n    get: {}\n    delete: {}\n"
    assert audited(root, previous(tmp_path, text, "before.yaml"))[0]["removed_operations"] == ["DELETE /orders"]


@pytest.mark.parametrize("current", [None, document({"/bills": {"get": OK}}, title="Billing")], ids=["no document", "another API"])
def test_nothing_is_claimed_when_the_project_has_no_document_of_that_api(tmp_path, current):
    item, findings, _ = audited(project(tmp_path, current), previous(tmp_path, document(BEFORE)))
    assert item["status"] == "NOT_COMPARED" and item["removed_operations"] == [] and item["reason"]
    assert not findings.keys() & {"API_CONTRACT_BREAKING_CHANGE", "API_REMOVED_OPERATION_STILL_CALLED"}


def test_the_same_api_in_several_documents_is_compared_with_all_of_them(tmp_path):
    root = project(tmp_path, document({"/orders": {"get": OK, "post": OK}}))
    (root / "admin.json").write_text(json.dumps(document({"/orders/{id}": {"get": OK}})), encoding="utf-8")
    assert audited(root, previous(tmp_path, document(BEFORE)))[0]["removed_operations"] == []


def test_a_document_that_is_not_one_is_an_error_not_a_crash(tmp_path):
    for name, text in (("a.yaml", "a: [1"), ("b.json", '{"openapi": "3.1.0", "paths": []}'), ("c.yaml", "just text")):
        assert load_contract_evidence(previous(tmp_path, text, name))["error"]


@pytest.mark.parametrize("data", [
    [{"id": "api-removed-without-deprecation", "text": "api removed without deprecation", "level": 3, "operation": "GET", "path": "/orders/{id}"}],
    [], document(BEFORE)], ids=["oasdiff", "oasdiff without changes", "document"])
def test_the_page_shows_an_api_comparison(tmp_path, data):
    root = project(tmp_path, document({"/orders": {"get": OK, "post": OK}}))
    item, _, report = audited(root, previous(tmp_path, data))
    page = render_html(report, "pt-BR")
    assert 'id="contracts"' in page and item["status"] in page
    assert ("GET /orders/{id}" in page) == bool(data)
