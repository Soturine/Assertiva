"""Bruno and Postman collections (AS-API-01/02) and declared-vs-called API operations (AS-API-04, static part)."""

import json

from assertiva.adapters.api_collections import bru_request, bruno_facts, postman_facts, script_checks, target_policy
from assertiva.api_surface import findings, path_of, surface

from conftest import write

BRU = """meta {{
  name: n
  type: http
}}

{method} {{
  url: {url}
}}

{rest}
"""


def _bru(rest, method="post", url="{{base}}/orders"):
    return BRU.format(method=method, url=url, rest=rest)


def test_bruno_assert_lines_keep_their_strength():
    request = bru_request(_bru("assert {\n  res.status: eq 201\n  res.body.id: isDefined\n  res.body.total: 30\n"
                               "  ~res.body.skipped: eq 1\n  res.headers.location: isString\n  res.responseTime: lt 500\n}"))
    assert request.method == "POST" and request.url == "{{base}}/orders"
    assert request.checks == [("STATUS_ONLY", "RESPONSE_STATUS"), ("EXISTENCE", "RESPONSE_BODY"),  # eq is the default operator
                              ("VALUE", "RESPONSE_BODY"), ("EXISTENCE", "RESPONSE_HEADER")]  # `~` disabled, timing not an oracle


def test_bruno_tests_block_and_files_without_a_request(tmp_path):
    write(tmp_path / "c" / "status.bru", _bru("tests {\n  test('ok', function () {\n    expect(res.getStatus()).to.equal(201);\n  });\n}"))
    write(tmp_path / "c" / "value.bru", _bru("tests {\n  expect(res.getBody().total).to.equal(30);\n}", method="get"))
    write(tmp_path / "c" / "none.bru", _bru(""))
    write(tmp_path / "c" / "folder.bru", "meta {\n  name: folder\n}\n")  # folder settings: no request
    write(tmp_path / "c" / "collection.bru", "headers {\n  X: y\n}\n")
    write(tmp_path / "c" / "environments" / "local.bru", "vars {\n  base: http://localhost:3000\n}\n")
    facts = {f.path: f for f in bruno_facts(tmp_path)}
    assert set(facts) == {"c/status.bru", "c/value.bru", "c/none.bru"}
    assert facts["c/status.bru"].oracles == ("STATUS_ONLY",) and facts["c/value.bru"].oracles == ("VALUE",)
    assert facts["c/none.bru"].smells == ("NO_ASSERTION",) and facts["c/none.bru"].assertions == 0


def test_script_checks_tell_status_existence_and_value_apart():
    script = """pm.test("s", function () { pm.response.to.have.status(201); });
pm.response.to.be.ok;
pm.expect(pm.response.code).to.eql(200);
pm.expect(json).to.have.property('id');
pm.expect(json).to.have.property('id', 5);
pm.response.to.have.header('Location');
pm.response.to.have.header('Content-Type', 'application/json');
pm.expect(json.items).to.be.an('array');
// pm.expect(json.total).to.eql(1);
pm.expect(pm.response.responseTime).to.be.below(200);
pm.expect(json.total).to.eql(30);"""
    assert [c[:2] for c in script_checks(script)] == [
        ("STATUS_ONLY", "RESPONSE_STATUS"), ("STATUS_ONLY", "RESPONSE_STATUS"), ("STATUS_ONLY", "RESPONSE_STATUS"),
        ("EXISTENCE", "RESPONSE_BODY"), ("VALUE", "RESPONSE_BODY"), ("EXISTENCE", "RESPONSE_HEADER"), ("VALUE", "RESPONSE_HEADER"),
        ("EXISTENCE", "RESPONSE_BODY"), ("VALUE", "RESPONSE_BODY")]  # the comment and the timing are not checks


def _test(*lines, disabled=False):
    return [{"listen": "test", "disabled": disabled, "script": {"exec": list(lines)}}]


def test_postman_requests_inherit_folder_and_collection_tests(tmp_path):
    collection = {
        "info": {"name": "c", "schema": "https://schema.getpostman.com/json/collection/v2.1.0/collection.json"},
        "event": _test("pm.response.to.have.status(200);"),
        "item": [{"name": "orders", "event": _test("pm.expect(pm.response.json().total).to.eql(30);"),
                  "item": [{"name": "read", "request": {"method": "GET", "url": {"raw": "{{base}}/orders/1"}}}]},
                 {"name": "ping", "request": "http://localhost:3000/ping",  # string request: GET
                  "event": _test("pm.expect(pm.response.json().total).to.eql(1);", disabled=True)}]}
    write(tmp_path / "c.postman_collection.json", json.dumps(collection))
    write(tmp_path / "package.json", json.dumps({"name": "x", "description": "getpostman.com/json/collection"}))  # not a collection
    facts = {f.test_id: f for f in postman_facts(tmp_path)}
    assert set(facts) == {"c.postman_collection.json::orders/read", "c.postman_collection.json::ping"}
    assert facts["c.postman_collection.json::orders/read"].oracles == ("STATUS_ONLY", "VALUE")
    assert facts["c.postman_collection.json::ping"].oracles == ("STATUS_ONLY",)  # its own test is disabled


def test_collection_target_policy_follows_the_hurl_rule():
    assert target_policy(["http://127.0.0.1:8000/x", "http://localhost/y"])["decision"] == "ALLOWED"
    assert target_policy(["{{base}}/x"])["decision"] == "UNKNOWN"
    refused = target_policy(["https://api.example.com/x", "{{base}}/y"])
    assert refused["decision"] == "REFUSED" and refused["hosts"] == ["api.example.com"]


def test_path_of_strips_base_variables_hosts_and_queries():
    assert path_of("{{base}}/a/{{id}}?x=1") == "/a/{{id}}"
    assert path_of("${base}/a") == "/a" and path_of("{base}/a") == "/a"
    assert path_of("https://h:8080/v1/a#f") == "/v1/a"
    assert path_of("{{url}}") is None and path_of("relative") is None


SPEC = """swagger: "2.0"
basePath: /v1
paths:
  /orders:
    get: {}
    post: {}
  /orders/{id}:
    get: {}
    delete: {}
  /health:
    get: {}
"""


def test_declared_operations_are_matched_against_literal_test_requests(tmp_path):
    write(tmp_path / "api.yaml", SPEC)
    write(tmp_path / "tests" / "test_orders.py",
          "def test_a(client):\n    client.post('/v1/orders', json={})\n    client.get(f'/orders/{order_id}')\n"
          "    client.get(url_for('health'))\n")  # built at runtime: not seen, not claimed
    write(tmp_path / "web" / "orders.test.js", "await request(app).delete(`/v1/orders/${id}`)\nconst d = data.get('/orders')\n")
    view = surface(tmp_path, ["tests/test_orders.py", "web/orders.test.js"])
    missing = {f"{o['method']} {o['path']}" for o in view["not_exercised"]}
    # `data.get('/orders')` is a call shape the patterns accept: a lead may be wrong in this direction, never invented
    assert missing == {"GET /health"}
    [finding] = findings(view)
    assert finding.code == "API_OPERATION_NOT_EXERCISED" and finding.evidence["basis"] == "INFERRED"
    assert finding.evidence["operations_not_exercised"] == ["GET /health"]


def test_a_path_built_with_a_quoted_key_is_still_a_literal_request(tmp_path):
    """`{order['id']}` holds a quote of the other kind (or, since Python 3.12, of the same): the path does not end there."""
    paths = {f"/orders/{{id}}/{action}": {"post": {}} for action in ("pay", "cancel", "refund", "ship", "archive")}
    write(tmp_path / "openapi.json", json.dumps({"openapi": "3.0.0", "info": {"title": "Orders"}, "paths": paths}))
    write(tmp_path / "test_orders.py", "def test_x(client, order):\n"
          "    client.post(f\"/orders/{order['id']}/pay\")\n"
          "    client.post(\n        f\"/orders/{order.json()['id']}/cancel\",\n        json={},\n    )\n"
          "    client.post(f\"/orders/{order[\"id\"]}/refund\")\n")
    write(tmp_path / "orders.test.ts", 'it("x", async () => { await request(app).post(`/orders/${order["id"]}/ship`); });\n')
    view = surface(tmp_path, ["test_orders.py", "orders.test.ts"])
    assert [op["path"] for op in view["not_exercised"]] == ["/orders/{id}/archive"]  # the control: nobody calls it


def test_an_unclosed_field_does_not_swallow_the_next_request(tmp_path):
    write(tmp_path / "openapi.json", json.dumps({"openapi": "3.0.0", "info": {"title": "A"}, "paths": {"/a": {"get": {}}, "/b": {"get": {}}}}))
    write(tmp_path / "test_a.py", "client.get('/x{'); client.get('/a')\nclient.get('/y}')\nclient.get('/b')\n" + "client.get('/" + "{" * 5000 + "\n")
    assert not surface(tmp_path, ["test_a.py"])["not_exercised"]


def test_an_operation_two_documents_declare_is_counted_once(tmp_path):
    """Dogfood: a project keeps the previous contract beside the current one to check compatibility, and the count was
    the sum of both documents."""
    write(tmp_path / "api.yaml", SPEC)
    write(tmp_path / "previous.yaml", SPEC.replace("  /health:\n    get: {}\n", "  /legacy:\n    get: {}\n"))
    write(tmp_path / "tests" / "test_orders.py", "def test_a(client):\n    client.post('/v1/orders', json={})\n")
    view = surface(tmp_path, ["tests/test_orders.py"])
    assert view["documents"] == ["api.yaml", "previous.yaml"]
    assert view["operations"] == 6 and [o["path"] for o in view["exercised"]] == ["/orders"]
    [finding] = findings(view)
    assert sorted(finding.evidence["operations_not_exercised"]) == [
        "DELETE /orders/{id}", "GET /health", "GET /legacy", "GET /orders", "GET /orders/{id}"]
    # control: the same path under another base path is another operation
    write(tmp_path / "previous.yaml", SPEC.replace("/v1", "/v2"))
    assert surface(tmp_path, ["tests/test_orders.py"])["operations"] == 10



def test_no_literal_request_means_no_claim(tmp_path):
    write(tmp_path / "openapi.json", json.dumps({"openapi": "3.1.0", "paths": {"/x": {"get": {}}}}))
    write(tmp_path / "tests" / "test_x.py", "def test_x(client):\n    client.get(build())\n")
    view = surface(tmp_path, ["tests/test_x.py"])
    assert view["calls"] == 0 and findings(view) == []  # nothing was seen, so nothing is claimed
    write(tmp_path / "notes.yaml", "openapi: maybe\n")  # not a document: no paths
    assert surface(tmp_path, [])["operations"] == 1


def test_a_request_a_script_sends_is_a_call_the_collection_makes():
    """A read-back made with `bru.sendRequest` / `pm.sendRequest` inside a script was not seen, so the operation it
    calls looked unexercised and a diff removing it named no caller. A URL in a variable stays unseen, never guessed
    from the next call."""
    from assertiva.adapters.api_collections import script_requests

    script = ('const a = await bru.sendRequest({method: "GET", url: bru.interpolate("{{base}}/accounts/b")});\n'
              'pm.sendRequest("{{base}}/transfers/1", cb);\n'
              'pm.sendRequest({url: pm.variables.replaceIn(target), method: "POST"});\n'
              'bru.sendRequest({method: "delete", url: "http://127.0.0.1/accounts/b"});')
    assert script_requests(script) == [("GET", "{{base}}/accounts/b"), ("GET", "{{base}}/transfers/1"),
                                       ("DELETE", "http://127.0.0.1/accounts/b")]


# Insomnia, in the shapes Insomnia writes (Kong/insomnia: a v5 request collection file, a v4 export with a legacy
# unit test); ids and names invented
INSOMNIA_V5 = """type: collection.insomnia.rest/5.0
schema_version: '5.1'
name: shop
meta: {id: wrk_1}
scripts:
  afterResponse: |-
    insomnia.test('json', () => { insomnia.expect(insomnia.response.headers.get('Content-Type')).to.exist; });
collection:
  - name: orders
    meta: {id: fld_1}
    scripts:
      afterResponse: insomnia.expect(insomnia.response.code).to.eql(200);
    children:
      - url: "{{ _.base }}/orders/1"
        name: read order
        meta: {id: req_1}
        method: GET
        scripts:
          afterResponse: |-
            insomnia.test('total', () => {
              insomnia.expect(insomnia.response.json().total).to.eql(30);
            });
  - url: "{{ _.base }}/orders"
    name: place order
    meta: {id: req_2}
    method: POST
    scripts:
      afterResponse: |-
        insomnia.response.to.have.status(201);
        const r = await insomnia.sendRequest({url: '{{ _.base }}/stock/7', method: 'GET'});
"""
INSOMNIA_V4 = {"_type": "export", "__export_format": 4, "__export_source": "insomnia.desktop.app:v2023.5.8", "resources": [
    {"_id": "wrk_1", "parentId": None, "_type": "workspace", "name": "shop"},
    {"_id": "fld_1", "parentId": "wrk_1", "_type": "request_group", "name": "orders"},
    {"_id": "req_1", "parentId": "fld_1", "_type": "request", "name": "read order", "method": "GET", "url": "{{ _.base }}/orders/1",
     "afterResponseScript": ""},
    {"_id": "uts_1", "parentId": "wrk_1", "_type": "unit_test_suite", "name": "orders"},
    {"_id": "ut_1", "parentId": "uts_1", "_type": "unit_test", "name": "returns 200", "requestId": "req_1",
     "code": "const response1 = await insomnia.send();\nexpect(response1.status).to.equal(200);"},
]}


def test_an_insomnia_v5_collection_inherits_folder_and_collection_scripts(tmp_path):
    from assertiva.adapters.api_collections import collection_requests, insomnia_facts

    write(tmp_path / "api" / "shop.insomnia.yaml", INSOMNIA_V5)
    facts = {f.test_id: f for f in insomnia_facts(tmp_path)}
    read, place = facts["api/shop.insomnia.yaml::orders/read order"], facts["api/shop.insomnia.yaml::place order"]
    assert read.language == "insomnia" and set(read.oracles) == {"EXISTENCE", "STATUS_ONLY", "VALUE"} and read.assertions == 3
    assert set(place.oracles) == {"EXISTENCE", "STATUS_ONLY"}  # its own status check and the collection's header check
    calls = {(m, u) for f, m, u in collection_requests(tmp_path)}
    assert {("GET", "{{ _.base }}/orders/1"), ("POST", "{{ _.base }}/orders"), ("GET", "{{ _.base }}/stock/7")} <= calls


def test_an_insomnia_v4_export_reads_a_unit_test_as_the_check_of_its_request(tmp_path):
    from assertiva.adapters.api_collections import insomnia_facts

    write(tmp_path / "insomnia.json", json.dumps(INSOMNIA_V4))
    write(tmp_path / "other.yaml", "type: something-else\n__export_format: 4\n")  # a marker alone is not an export
    [fact] = insomnia_facts(tmp_path)
    assert fact.test_id == "insomnia.json::orders/read order" and fact.oracles == ("STATUS_ONLY",)
