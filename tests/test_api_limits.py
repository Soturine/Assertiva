"""What the API readers stated as limits: checks a collection script makes through a function, requests whose URL is in a
variable, and two services of one repository that declare the same path. Collections and services invented."""

import json

import pytest

from assertiva.adapters.api_collections import bruno_facts, collection_requests, postman_facts, script_checks, script_requests
from assertiva.api_surface import findings, surface

from conftest import write

VALUE = [("VALUE", "RESPONSE_BODY")]


def _kinds(script):
    return [c[:2] for c in script_checks(script)]


@pytest.mark.parametrize("call, expected", [
    ("pm.test('total', () => checkTotal(pm.response.json()));", VALUE),
    ("pm.test('total', checkTotal);", VALUE),  # handed on, not called here
    ("const all = () => { checkTotal(body); };\nall();", VALUE),
    ("", []), ("// checkTotal(body);", []),
    ("const all = () => { checkTotal(body); };", []),  # nothing calls the caller
])
def test_a_check_inside_a_function_counts_when_the_function_is_used(call, expected):
    for function in ("function checkTotal(body) {\n  pm.expect(body.total).to.eql(30);\n}", "const checkTotal = body => pm.expect(body.total).to.eql(30);"):
        assert _kinds(f"{function}\n{call}") == expected


@pytest.mark.parametrize("script", [
    "pm.test('total', function checkTotal() {\n  pm.expect(body.total).to.eql(30);\n});",
    "(function main() {\n  pm.expect(body.total).to.eql(30);\n})();",
    "(async function main() {\n  pm.expect(body.total).to.eql(30);\n})();",
    "const checks = {\n  total() { pm.expect(body.total).to.eql(30); }\n};\nchecks.total();",
])
def test_a_function_written_where_it_is_used_always_counts(script):
    assert _kinds(script) == VALUE


def test_a_function_of_the_collection_counts_for_the_requests_that_call_it(tmp_path):
    def test_(*lines):
        return [{"listen": "test", "script": {"exec": list(lines)}}]

    write(tmp_path / "c.json", json.dumps({
        "info": {"schema": "https://schema.getpostman.com/json/collection/v2.1.0/collection.json"},
        "event": test_("checkTotal = undefined;", "function checkOrder(o) {", "  pm.expect(o.total).to.eql(30);", "}"),
        "item": [{"name": "checked", "request": "http://localhost/a", "event": test_("checkOrder(pm.response.json());")},
                 {"name": "hollow", "request": "http://localhost/b", "event": test_("console.log(1);")}]}))
    facts = {f.test_id.split("::")[1]: f for f in postman_facts(tmp_path)}
    assert facts["checked"].oracles == ("VALUE",)
    assert facts["hollow"].smells == ("NO_ASSERTION",)


LIBRARY = """function same(a, b) {
  expect(a).to.equal(b);
}
const checkTotal = (res, total) => same(res.getBody().total, total);
exports.checkStatus = (res) => {
  expect(res.status).to.equal(201);
};
function unused(res) {
  expect(res.getBody().id).to.be.a('string');
}
module.exports = { checkTotal, unused };
"""


@pytest.mark.parametrize("script, oracles", [
    ("const { checkTotal } = require('./lib/checks');\n  test('t', () => checkTotal(res, 30));", ("VALUE",)),
    ("const { checkTotal: verify } = require('./lib/checks.js');\n  test('t', () => verify(res, 30));", ("VALUE",)),
    ("const checks = require('./lib/checks');\n  test('t', () => { checks.checkStatus(res); });", ("STATUS_ONLY",)),
    ("const { checkTotal } = require('./lib/checks');\n  console.log(1);", ()),  # imported and not used
    ("const { missing } = require('./lib/checks');\n  missing(res);", ()),
    ("const { checkTotal } = require('../../outside');\n  checkTotal(res);", ()),  # outside the project: never read
])
def test_bruno_follows_a_function_required_from_a_file_of_the_collection(tmp_path, script, oracles):
    root = tmp_path / "project"
    write(tmp_path / "outside.js", LIBRARY)
    write(root / "api" / "bruno.json", "{}")
    write(root / "api" / "lib" / "checks.js", LIBRARY)
    write(root / "api" / "orders" / "read.bru", f"get {{\n  url: {{{{base}}}}/orders/1\n}}\n\ntests {{\n  {script}\n}}\n")
    [fact] = bruno_facts(root)
    assert fact.oracles == oracles


@pytest.mark.parametrize("script, expected", [
    ('const url = "{{base}}/transfers/1";\nbru.sendRequest({ method: "DELETE", url });', [("DELETE", "{{base}}/transfers/1")]),
    ('const url = "{{base}}/transfers/1";\npm.sendRequest(url, cb);', [("GET", "{{base}}/transfers/1")]),
    ('const options = {\n  url: "{{base}}/a",\n  method: "post",\n  body: { url: "/not/this" }\n};\npm.sendRequest(options, cb);', [("POST", "{{base}}/a")]),
    ('pm.sendRequest("{{base}}/transfers/" + id, cb);', [("GET", "{{base}}/transfers/${id}")]),  # never GET /transfers
    ('pm.sendRequest(pm.environment.get("base") + "/transfers/" + id + "/items", cb);', [("GET", "${x}/transfers/${id}/items")]),
    ('const root = "{{base}}/transfers";\npm.sendRequest(`${root}/${id}`, cb);', [("GET", "{{base}}/transfers/${id}")]),
    ('let url = "/a";\nif (x) { url = "/b"; }\npm.sendRequest(url, cb);', []),  # which one is not known
    ('let url = "/a";\nurl += "/b";\npm.sendRequest(url, cb);', []),
    ("pm.sendRequest(url, cb);", []), ("pm.sendRequest(build(), cb);", []),
    ('const url = url + "/a";\npm.sendRequest(url, cb);', [("GET", "${url}/a")]),  # no endless lookup
    ('// pm.sendRequest("/a", cb);\nconsole.log("pm.sendRequest(\'/b\')");', []),
])
def test_the_url_of_a_script_request_is_read_from_a_variable_or_a_sum(script, expected):
    assert script_requests(script) == expected


def test_a_variable_of_one_script_says_nothing_about_another(tmp_path):
    def item(name, *lines):
        return {"name": name, "request": "http://localhost/x", "event": [{"listen": "test", "script": {"exec": list(lines)}}]}

    write(tmp_path / "c.json", json.dumps({
        "info": {"schema": "https://schema.getpostman.com/json/collection/v2.1.0/collection.json"},
        "item": [item("a", 'const url = "/a";', "pm.sendRequest(url, cb);"), item("b", "pm.sendRequest(url, cb);")]}))
    assert [r[1:] for r in collection_requests(tmp_path) if r[2] != "http://localhost/x"] == [("GET", "/a")]


def _spec(title, *paths):
    return f"openapi: 3.0.0\ninfo: {{title: {title}, version: '1'}}\npaths:\n" + "".join(f"  {p}:\n    get: {{}}\n" for p in paths)


def test_the_same_path_in_two_services_is_two_operations(tmp_path):
    write(tmp_path / "services" / "orders" / "openapi.yaml", _spec("Orders", "/health", "/orders"))
    write(tmp_path / "services" / "billing" / "openapi.yaml", _spec("Billing", "/health"))
    write(tmp_path / "services" / "orders" / "tests" / "test_a.py", "def test_a(client):\n    client.get('/health')\n    client.get('/orders')\n")
    view = surface(tmp_path, ["services/orders/tests/test_a.py"])
    assert view["operations"] == 3
    assert [(o["path"], o["file"]) for o in view["not_exercised"]] == [("/health", "services/billing/openapi.yaml")]
    [finding] = findings(view)
    assert finding.evidence["operations_not_exercised"] == ["GET /health (services/billing/openapi.yaml)"]  # says which
    # a test outside both services may call either: nothing is claimed about them
    write(tmp_path / "tests" / "test_b.py", "def test_b(client):\n    client.get('/health')\n")
    assert surface(tmp_path, ["services/orders/tests/test_a.py", "tests/test_b.py"])["not_exercised"] == []


def test_two_versions_of_one_contract_still_count_once(tmp_path):
    write(tmp_path / "openapi.yaml", _spec("Orders API", "/orders"))
    write(tmp_path / "previous" / "openapi.yaml", _spec("orders api v0.9", "/orders"))
    write(tmp_path / "generated" / "openapi.yaml", "openapi: 3.0.0\npaths:\n  /orders:\n    get: {}\n")  # no title: not another service
    write(tmp_path / "tests" / "test_a.py", "def test_a(client):\n    client.get('/other')\n")
    view = surface(tmp_path, ["tests/test_a.py"])
    assert view["operations"] == 1
    assert findings(view)[0].evidence["operations_not_exercised"] == ["GET /orders"]
