from __future__ import annotations

import ast
import os
import re
from collections import ChainMap
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from types import MappingProxyType

from .ci import CiPytestInvocation, discover_ci_pytest, discover_ci_unittest, indirect_invocations, path_selected_by_ci, scripts_running
from .adapters.coverage_reports import load_coverage_report
from .adapters.python_discovery import test_files
from .adapters.python_test_classes import TESTCASE_METHOD_PREFIX, ClassKind, classify_classes, nodes, project_resolver
from .models import CoverageSummary, Finding, TestCompositionRelation, TestDefinition


@dataclass
class PytestAssuranceReport:
    root: Path
    tests: list[TestDefinition]
    ci_invocations: list[CiPytestInvocation]
    findings: list[Finding]
    coverage: CoverageSummary | None = None
    materializations: list[TestCompositionRelation] = field(default_factory=list)

    @property
    def smoke_like_count(self) -> int:
        return sum(test.smoke_like for test in self.tests)

    @property
    def smoke_ratio(self) -> float:
        return self.smoke_like_count / len(self.tests) if self.tests else 0.0

    def has_finding(self, code: str) -> bool:
        return any(f.code == code for f in self.findings)


_WEAK = {
    "NO_ASSERTION",
    "EXISTENCE_ONLY",
    "HTTP_STATUS_ONLY",
    "ERROR_STATUS_ONLY",
    "BROAD_ERROR_EXPECTATION",
    "TYPED_ERROR_BOUNDARY",
}


def _expr_name(node: ast.AST) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        prefix = _expr_name(node.value)
        return f"{prefix}.{node.attr}" if prefix else node.attr
    return None


def _is_broad_exception(node: ast.AST) -> bool:
    if isinstance(node, ast.Name):
        return node.id in {"Exception", "BaseException"}
    if isinstance(node, ast.Attribute):
        # only the builtin is broad: ``pytest.fail.Exception`` (pytest's Failed) or ``module.Exception`` is a named
        # class that merely shares the leaf name
        return node.attr in {"Exception", "BaseException"} and _expr_name(node.value) == "builtins"
    if isinstance(node, ast.Tuple):
        return any(_is_broad_exception(item) for item in node.elts)
    return False


def _expected_failure_kind(call: ast.Call) -> str | None:
    name = (_expr_name(call.func) or "").split(".")[-1]
    if name in {"raises", "assertRaises", "assertRaisesRegex"}:
        if not call.args or _is_broad_exception(call.args[0]):
            return "BROAD_ERROR_EXPECTATION"
        return "EXPECTED_ERROR_CONTRACT"
    if name in {"assertWarns", "assertWarnsRegex"}:
        return "EXPECTED_WARNING"
    return None


_STATUS_NAMES = frozenset({"status_code", "status"})


def _is_status(node: ast.AST) -> bool:
    """`r.status_code`, or a local `status_code` / `status` (`status, body = client.post(...)`): compared with an HTTP
    code literal, a response status. `r.status` alone is not taken (often a domain state)."""
    return (isinstance(node, ast.Attribute) and node.attr == "status_code") or (isinstance(node, ast.Name) and node.id in _STATUS_NAMES)


def _http_codes(nodes) -> list[int]:
    return [n.value for n in nodes if isinstance(n, ast.Constant) and isinstance(n.value, int) and not isinstance(n.value, bool)
            and 100 <= n.value <= 599]


def _assertion_kind(node: ast.Assert) -> str:
    test = node.test
    if isinstance(test, ast.Compare):
        if _is_status(test.left) and _http_codes(test.comparators):
            statuses = _http_codes(test.comparators)
            if any(200 <= status <= 299 for status in statuses):
                return "HTTP_STATUS_ONLY"
            if any(status >= 400 for status in statuses):
                return "ERROR_STATUS_ONLY"
        if any(isinstance(op, ast.IsNot) for op in test.ops) and any(
            isinstance(comparator, ast.Constant) and comparator.value is None
            for comparator in test.comparators
        ):
            return "EXISTENCE_ONLY"
    return "BEHAVIORAL_ASSERTION"


# --- negative-path dimensions (E3: deterministic AST signals, not runtime proof) ---------

NEGATIVE_DIMENSIONS = (
    "ERROR_TYPE", "MESSAGE", "MACHINE_CODE", "FIELD_OR_PATH", "STRUCTURED_CONTEXT",
    "PROTOCOL_STATUS", "STATE_AFTER_REJECTION", "ASYNC_OBSERVED",
)
_CODE = {"code", "error_code", "err_code", "errcode", "errno", "error_type", "reason_code"}
_FIELD = {"field", "fields", "path", "loc", "location", "pointer", "param", "parameter", "field_name", "attribute"}
_CONTEXT = {"errors", "details", "detail", "context", "extra", "violations"}
_MESSAGE = {"message", "msg", "args"}
_RAISES = {"raises", "assertRaises", "assertRaisesRegex"}


def _names(node: ast.AST) -> set[str]:
    names: set[str] = set()
    for item in ast.walk(node):
        if isinstance(item, ast.Attribute):
            names.add(item.attr)
        elif isinstance(item, ast.Subscript) and isinstance(item.slice, ast.Constant) and isinstance(item.slice.value, str):
            names.add(item.slice.value)
    return names


def _refers_to(node: ast.AST, var: str | None) -> bool:
    return var is not None and any(isinstance(n, ast.Name) and n.id == var for n in ast.walk(node))


def _aliases(node: ast.AST, var: str | None) -> dict[str, ast.AST]:
    """Local names bound to the caught error or a part of it (``error = raised.value``,
    ``details = raised.value.details``): an assertion on the alias is an assertion on the error."""
    aliases: dict[str, ast.AST] = {}
    if var is None:
        return aliases
    for item in ast.walk(node):
        if isinstance(item, ast.Assign) and len(item.targets) == 1 and isinstance(item.targets[0], ast.Name):
            if _refers_to(item.value, var) or any(_refers_to(item.value, a) for a in aliases):
                aliases[item.targets[0].id] = item.value
    return aliases


def _detail_dims(assert_node: ast.Assert, var: str | None = None, bound: ast.AST | None = None) -> set[str]:
    names, found = _names(assert_node) | (_names(bound) if bound is not None else set()), set()
    if names & _CODE:
        found.add("MACHINE_CODE")
    if names & _FIELD:
        found.add("FIELD_OR_PATH")
    if names & _CONTEXT:
        found.add("STRUCTURED_CONTEXT")
    stringified = any(
        isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "str" and any(_refers_to(a, var) for a in n.args)
        for n in ast.walk(assert_node)
    )
    if names & _MESSAGE or stringified:
        found.add("MESSAGE")
    return found


def _raises_call(expr: ast.AST) -> ast.Call | None:
    if isinstance(expr, ast.Call) and (_expr_name(expr.func) or "").split(".")[-1] in _RAISES:
        return expr
    return None


def negative_path_evidence(node: ast.FunctionDef | ast.AsyncFunctionDef) -> tuple[tuple[str, ...], tuple[str, ...], bool]:
    """(dimensions, specific expected error types, async failure created but never observed)."""
    dims: set[str] = set()
    error_types: list[str] = []
    is_async = isinstance(node, ast.AsyncFunctionDef)
    blocks = []  # (with node, excinfo var)
    for item in nodes(node):
        if isinstance(item, (ast.With, ast.AsyncWith)):
            for with_item in item.items:
                call = _raises_call(with_item.context_expr)
                if call is None:
                    continue
                var = with_item.optional_vars.id if isinstance(with_item.optional_vars, ast.Name) else None
                blocks.append((item, var))
                if is_async and any(isinstance(n, ast.Await) for stmt in item.body for n in ast.walk(stmt)):
                    dims.add("ASYNC_OBSERVED")
        if isinstance(item, ast.Call) and _raises_call(item):
            if item.args and not _is_broad_exception(item.args[0]):
                dims.add("ERROR_TYPE")
                error_types.append((_expr_name(item.args[0]) or "?").split(".")[-1])
            if any(k.arg == "match" for k in item.keywords) or (_expr_name(item.func) or "").endswith("Regex"):
                dims.add("MESSAGE")

    asserts = [n for n in nodes(node) if isinstance(n, ast.Assert)]
    status_negative = any(_assertion_kind(a) == "ERROR_STATUS_ONLY" for a in asserts)
    if status_negative:
        dims.add("PROTOCOL_STATUS")
        for a in asserts:
            dims |= _detail_dims(a)
    for with_node, var in blocks:
        end = getattr(with_node, "end_lineno", with_node.lineno)
        aliases = _aliases(node, var)
        for a in asserts:
            through = [value for alias, value in aliases.items() if _refers_to(a, alias)]
            if _refers_to(a, var):
                dims |= _detail_dims(a, var)
            elif through:
                for value in through:
                    dims |= _detail_dims(a, var, value)
            elif a.lineno > end:
                dims.add("STATE_AFTER_REJECTION")

    unobserved = False
    if is_async:
        awaited = {n.id for aw in nodes(node) if isinstance(aw, ast.Await) for n in ast.walk(aw) if isinstance(n, ast.Name)}
        for item in nodes(node):
            value = item.value if isinstance(item, (ast.Assign, ast.Expr)) else None
            if isinstance(value, ast.Call) and (_expr_name(value.func) or "").split(".")[-1] in {"create_task", "ensure_future"}:
                targets = [t.id for t in getattr(item, "targets", []) if isinstance(t, ast.Name)]
                if not targets or not set(targets) & awaited:
                    unobserved = True
    if not blocks and not status_negative and not any(_raises_call(n) for n in nodes(node)):
        dims = set()  # not a negative-path test: detail names alone prove nothing about failures
    ordered = tuple(d for d in NEGATIVE_DIMENSIONS if d in dims)
    return ordered, tuple(dict.fromkeys(error_types)), unobserved


def _unittest_assertion_kind(call: ast.Call) -> str | None:
    """`self.assert*(...)` read like the equivalent plain `assert` (unittest.TestCase oracles)."""
    func = call.func
    if not (isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) and func.value.id == "self"
            and func.attr.startswith("assert")) or func.attr in _RAISES | {"assertWarns", "assertWarnsRegex"}:
        return None
    if func.attr == "assertIsNotNone":  # assertIsNone pins an exact value
        return "EXISTENCE_ONLY"
    if func.attr == "assertEqual" and len(call.args) == 2:
        left, right = call.args
        if _is_status(left) and _http_codes([right]):
            return "HTTP_STATUS_ONLY" if 200 <= right.value <= 299 else "ERROR_STATUS_ONLY" if right.value >= 400 else "BEHAVIORAL_ASSERTION"
    return "BEHAVIORAL_ASSERTION"


_MOCK_ASSERTIONS = ("assert_called", "assert_not_called", "assert_any_call", "assert_has_calls", "assert_awaited", "assert_not_awaited")


def _guard_value(value: ast.AST) -> bool:
    """`AssertionError(...)` / `AssertionError` as a double's side effect: any call to it fails the test."""
    target = value.func if isinstance(value, ast.Call) else value
    return (_expr_name(target) or "").split(".")[-1] == "AssertionError"


def _call_oracle(call: ast.Call, helpers: frozenset[str]) -> str | None:
    """Oracles that are calls: assertion helpers, test-double interaction checks, explicit failures, call guards."""
    name = _expr_name(call.func) or ""
    leaf = name.split(".")[-1]
    if any(k.arg == "side_effect" and _guard_value(k.value) for k in call.keywords):
        return "FORBIDDEN_CALL_GUARD"
    if leaf.startswith(_MOCK_ASSERTIONS):
        return "INTERACTION_ASSERTION"
    if leaf == "fail" and name in {"self.fail", "pytest.fail", "fail"}:
        return "EXPLICIT_FAIL"
    if name.startswith("self.") and leaf.startswith("assert"):
        return None  # unittest assertions are read by _unittest_assertion_kind
    if leaf.startswith("assert") or (name in helpers or (name.startswith("self.") and leaf in helpers)) or _through_object(call) in helpers:
        return "HELPER_ASSERTION"
    return None


def _through_object(call: ast.Call) -> str | None:
    """`CartPage().open().check(3)` as `CartPage().check`, `page.open().check(3)` as `page.check`: a page object's methods
    return the object. None when nothing is chained."""
    value = call.func.value if isinstance(call.func, ast.Attribute) else None
    if isinstance(value, ast.Await):
        value = value.value
    if not isinstance(value, ast.Call):
        return None
    while isinstance(value, ast.Call) and isinstance(value.func, ast.Attribute) and not value.func.attr[:1].isupper():
        value = value.func.value
    name = _expr_name(value.func) if isinstance(value, ast.Call) else _expr_name(value)
    return f"{name}{'()' if isinstance(value, ast.Call) else ''}.{call.func.attr}" if name else None


_WAITS = {"wait_for_url", "wait_for_selector", "wait_for_event", "wait_for_function", "wait_for"}
_EXPECTED_EVENTS = {"expect_popup", "expect_request", "expect_request_finished", "expect_response", "expect_download", "expect_event",
                    "expect_navigation", "expect_page", "expect_websocket", "expect_worker", "expect_file_chooser", "expect_console_message"}


def waits_for_something(node: ast.AST) -> list[ast.Call]:
    """The calls that fail when something does not happen in time: Playwright's and Selenium's waits, `asyncio.wait_for` on an
    event. In a test with no other check they say that it happened, and only that."""
    out = []
    for item in nodes(node):
        if isinstance(item, (ast.With, ast.AsyncWith)):
            out += [w.context_expr for w in item.items if isinstance(w.context_expr, ast.Call) and isinstance(w.context_expr.func, ast.Attribute)
                    and w.context_expr.func.attr in _EXPECTED_EVENTS]
        if not isinstance(item, ast.Call) or not isinstance(item.func, ast.Attribute):
            continue
        leaf, on = item.func.attr, item.func.value
        if leaf == "wait_for" and isinstance(on, ast.Name) and on.id == "asyncio":
            first = item.args[0] if item.args else None
            if isinstance(first, ast.Call) and (_expr_name(first.func) or "").split(".")[-1] == "wait":
                out.append(item)
        elif leaf in _WAITS and not (leaf == "wait_for" and item.args):  # `locator.wait_for()`; another `wait_for(x)` is not known
            out.append(item)
        elif leaf == "until" and "wait" in ast.unparse(on).lower():
            out.append(item)
    return out


def _typed_error_boundary(item: ast.AST) -> bool:
    """`try: decode(data)` / `except (DecodeError, TypeError): pass` with no assertion in the try: the test fails when any
    other exception escapes the call (AXF-06). A limited oracle: it says nothing about return values or effects."""
    if not isinstance(item, ast.Try) or not item.handlers or item.orelse:
        return False
    from .adapters.test_facts import typed_handler

    body = ast.Module(body=item.body, type_ignores=[])
    ignores = all(all(isinstance(s, (ast.Pass, ast.Continue)) or (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant))
                      for s in h.body) for h in item.handlers)
    return (ignores and all(typed_handler(h) for h in item.handlers) and any(isinstance(n, ast.Call) for n in ast.walk(body))
            and not any(isinstance(n, ast.Assert) for n in ast.walk(body)))


def never_entered(node: ast.AST) -> set[int]:
    """The ids of the calls that create an expected exception and check nothing: `pytest.raises(X)` or
    `self.assertRaises(X)` as a statement of its own, or kept in a name nothing reads. An expectation handed to
    something else is not judged."""
    kept, read = {}, set()
    out = set()
    for item in nodes(node):
        value = item.value if isinstance(item, (ast.Expr, ast.Assign)) else None
        if isinstance(value, ast.Call) and (len(value.args) == 1 or not value.args and value.keywords) and _expected_failure_kind(value):
            if isinstance(item, ast.Expr):
                out.add(id(value))
            elif all(isinstance(t, ast.Name) for t in item.targets):
                kept[id(value)] = {t.id for t in item.targets}
        elif isinstance(item, ast.Name) and isinstance(item.ctx, ast.Load):
            read.add(item.id)
    return out | {call for call, names in kept.items() if not names & read}


def _function_assertions(node: ast.FunctionDef | ast.AsyncFunctionDef, helpers: frozenset[str] = frozenset()) -> tuple[str, ...]:
    kinds = [_assertion_kind(item) for item in nodes(node) if isinstance(item, ast.Assert)]
    idle = never_entered(node)
    for item in nodes(node):
        if _typed_error_boundary(item):
            kinds.append("TYPED_ERROR_BOUNDARY")
        if isinstance(item, ast.Call) and id(item) not in idle:
            kind = _expected_failure_kind(item) or _unittest_assertion_kind(item) or _call_oracle(item, helpers)
            if kind:
                kinds.append(kind)
        elif isinstance(item, ast.Assign) and _guard_value(item.value) and any(
                isinstance(t, ast.Attribute) and t.attr == "side_effect" for t in item.targets):
            kinds.append("FORBIDDEN_CALL_GUARD")
    normalized = tuple(dict.fromkeys(kinds))
    return normalized or ("NO_ASSERTION",)


@dataclass(frozen=True)
class _ModuleChecks:
    """What a module offers a test that checks something: functions, methods by class, and objects by name (a module-level
    instance, a fixture) with the class they come from. A name that ends in `()` is what a call of it returns."""

    functions: frozenset[str] = frozenset()
    classes: "_Classes" = field(default_factory=lambda: _Classes())
    objects: dict[str, str] = field(default_factory=dict)
    fixtures: dict[str, str] = field(default_factory=dict)


class _Classes(dict):
    """Class -> its methods that check; ``leads``: class -> method -> the class of what the method returns; ``each``: the
    classes an object of an entry may be of."""

    def __init__(self):
        super().__init__()
        self.leads: dict[str, dict[str, str]] = {}
        self.each: dict[str, tuple[str, ...]] = {}

    def settle(self) -> None:
        for key, names in self.each.items():
            self[key] = frozenset.intersection(*(frozenset(self.get(n, ())) for n in names))


_NOTHING = _ModuleChecks()
_DEFINITIONS = (ast.FunctionDef, ast.AsyncFunctionDef)


def _either(names, known: _Classes) -> str | None:
    """The class several expressions share. For objects of different classes, one kept under a name no code can write, with
    the checks they all make: which one runs is not known."""
    names = sorted({part for n in names if n for part in known.each.get(n, (n,))})
    if len(names) < 2 or len(names) > 8:  # an object that may be of more classes says nothing useful
        return names[0] if len(names) == 1 else None
    key = " | ".join(names)
    if key not in known.each:
        known.each[key] = tuple(names)
        known[key] = frozenset()
    return key


def _class_of(value: ast.AST | None, known: _Classes, held=MappingProxyType({})) -> str | None:
    """The class of the object an expression gives: `CartPage()`, `CartPage().open()` (a page object returns itself),
    `pages.CartPage()`, `make_cart()`, `cart.checkout()`, or a name in ``held``."""
    if isinstance(value, ast.Await):
        return _class_of(value.value, known, held)
    if isinstance(value, ast.IfExp):
        return _either([_class_of(v, known, held) for v in (value.body, value.orelse)], known)
    if isinstance(value, (ast.Name, ast.Attribute)):
        return held.get(_expr_name(value)) if isinstance(value, ast.Name) or _dotted(value) else None
    if not isinstance(value, ast.Call):
        return None
    name = _expr_name(value.func) if _dotted(value.func) else None
    if name in known:
        return name
    if name and f"{name}()" in held:
        return held[f"{name}()"]
    if not isinstance(value.func, ast.Attribute):
        return None
    on = value.func.value
    of = _expr_name(on) if _dotted(on) and _expr_name(on) in known else _class_of(on, known, held)
    return known.leads.get(of, {}).get(value.func.attr, of if isinstance(on, (ast.Call, ast.Await)) else None) if of else None


def _dotted(node: ast.AST) -> bool:
    while isinstance(node, ast.Attribute):
        node = node.value
    return isinstance(node, ast.Name)


def _annotated(annotation: ast.AST | None, known) -> str | None:
    if isinstance(annotation, ast.Constant) and isinstance(annotation.value, str):
        name = annotation.value
    else:
        name = _expr_name(annotation) if isinstance(annotation, (ast.Name, ast.Attribute)) else None
    return name if name in known else None


def _made_in(node: ast.AST, known, prefix: str = "", held=MappingProxyType({})) -> dict[str, str | None]:
    """Name -> class of the objects a function or a module makes; None for a name it gives to something else. ``held``:
    the names it can use from around it."""
    out: dict[str, str | None] = {}
    seen = ChainMap(out, held)
    for item in nodes(node) if isinstance(node, _DEFINITIONS) else node.body:
        pairs = []
        if isinstance(item, ast.Assign):
            pairs = [(t, _class_of(item.value, known, seen)) for t in item.targets]
        elif isinstance(item, ast.AnnAssign):
            pairs = [(item.target, _annotated(item.annotation, known) or _class_of(item.value, known, seen))]
        elif isinstance(item, (ast.With, ast.AsyncWith)):
            pairs = [(w.optional_vars, _class_of(w.context_expr, known, seen)) for w in item.items if w.optional_vars is not None]
        for target, made in pairs:
            name = _expr_name(target)
            if name:
                name = re.sub(r"^cls\.", "self.", name) if "." in name else prefix + name
                out[name] = made if out.get(name, made) == made else None
    return out


def _decorated(fn, name: str) -> ast.AST | None:
    return next((d for d in fn.decorator_list if (_expr_name(d.func if isinstance(d, ast.Call) else d) or "").split(".")[-1] == name), None)


@lru_cache(maxsize=4096)
def _handed_back(fn) -> tuple[ast.AST, ...]:
    """What a function returns, or hands over as a fixture or a context manager does; not what the functions in it return."""
    out, pending = [], list(fn.body)
    gives = (ast.Return, ast.Yield) if _decorated(fn, "fixture") or _decorated(fn, "contextmanager") or _decorated(fn, "asynccontextmanager") else ast.Return
    while pending:
        item = pending.pop()
        if isinstance(item, (*_DEFINITIONS, ast.Lambda, ast.ClassDef)):
            continue
        if isinstance(item, gives) and isinstance(item.value, (ast.Name, ast.Attribute, ast.Call, ast.Await, ast.IfExp)):
            out.append(item.value)
        pending += ast.iter_child_nodes(item)
    return tuple(out)


def _gives(fn, known: _Classes, held, owner: str | None = None) -> tuple[str | None, str | None]:
    """The class of the object a function returns, and that of the object made by a function it returns."""
    returned = _handed_back(fn)
    if not returned:
        return _annotated(fn.returns, known), None
    around = {a.arg: _annotated(a.annotation, known) or held.get(f"{a.arg} fixture") for a in [*fn.args.posonlyargs, *fn.args.args, *fn.args.kwonlyargs]}
    if owner:
        around |= {"self": owner, "cls()": owner}
    here = ChainMap(around, held)
    here = ChainMap(_made_in(fn, known, held=here), around, held)
    found = {_class_of(value, known, here) for value in returned} - {None}
    inner = {n.name: n for n in fn.body if isinstance(n, _DEFINITIONS)}
    makers = {_gives(inner[v.id], known, here)[0] for v in returned if isinstance(v, ast.Name) and v.id in inner} - {None}
    return _either(found, known) or _annotated(fn.returns, known), makers.pop() if len(makers) == 1 else None


def _fixtures(functions, known, held=MappingProxyType({})) -> dict[str, str]:
    """Fixture name -> the class of the object it returns or yields; `name()` for one that hands over a function."""
    out: dict[str, str] = {}
    for fn in functions:
        deco = _decorated(fn, "fixture") if isinstance(fn, _DEFINITIONS) else None
        if deco is None:
            continue
        made, maker = _gives(fn, known, ChainMap({f"{name} fixture": c for name, c in out.items()}, held))
        named = next((k.value.value for k in (deco.keywords if isinstance(deco, ast.Call) else ()) if k.arg == "name" and isinstance(k.value, ast.Constant)), fn.name)
        out.update({key: c for key, c in ((named, made), (f"{named}()", maker)) if c})
    return out


_CHECKS_BY_NAME = re.compile(r"(?i)check|assert|expect|verif|should|must|ensure|valid|confirm|compare|match")
_STANDS_IN = re.compile(r"(?:^|_|(?<=[a-z0-9]))(?:Fake|Stub|Mock|Dummy|Spy|InMemory)(?![a-z])|^_*(?:fake|stub|mock|dummy|spy)(?![a-z])")


def _settings(node: ast.ClassDef | None) -> tuple[frozenset[str], frozenset[str]]:
    """What a class says of how it stands: the attributes it sets to true, false or none, and those it sets to a number."""
    flags, numbers = set(), set()
    for item in ast.walk(node) if node else ():
        targets = item.targets if isinstance(item, ast.Assign) else [item.target] if isinstance(item, ast.AnnAssign) else []
        value = item.value if targets else None
        if isinstance(value, ast.Constant):
            names = {(_expr_name(t) or "").removeprefix("self.") for t in targets}
            if value.value is None or isinstance(value.value, bool):
                flags |= names
            elif isinstance(value.value, (int, float)):
                numbers |= names
    return frozenset(flags), frozenset(numbers)


def _own_state(test: ast.AST, settings: tuple[frozenset[str], frozenset[str]]) -> set[int]:
    """The parts of a condition that only say how a stand-in stands: `self.open`, `self.token is None`, `n <= self.limit`."""
    flags, numbers = settings
    bounded = {id(n) for c in ast.walk(test) if isinstance(c, ast.Compare) and all(isinstance(op, (ast.Lt, ast.LtE, ast.Gt, ast.GtE)) for op in c.ops)
               for n in (c.left, *c.comparators)}
    out = set()
    for n in ast.walk(test):
        if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == "self" and (n.attr in flags or n.attr in numbers and id(n) in bounded):
            out |= {id(n), id(n.value)}
    return out


def _states_what_it_needs(fn, owner: str | None, node: ast.ClassDef | None = None) -> bool:
    """Whether a method that asserts only states what it needs of its caller: one of a stand-in (`FakeClock`) that looks at
    nothing but its arguments, or at how it stands itself before it goes on (`assert self.open`), or one that checks the range or the type of an argument and then changes its own object
    (`assert t >= 0; self.now += t`)."""
    checks = [s for s in fn.body if isinstance(s, ast.Assert)]
    if owner is None or not checks or _CHECKS_BY_NAME.search(fn.name):
        return False
    others = [s for s in fn.body if not isinstance(s, ast.Assert)]
    if _function_assertions(ast.Module(body=others, type_ignores=[])) != ("NO_ASSERTION",):
        return False
    arguments = {a.arg for a in [*fn.args.posonlyargs, *fn.args.args, *fn.args.kwonlyargs]} - {"self", "cls"}
    stands_in, own = bool(_STANDS_IN.search(owner)), False
    settings = _settings(node) if stands_in else (frozenset(), frozenset())
    for check in checks:
        typed = [c for c in ast.walk(check.test) if isinstance(c, ast.Call) and _expr_name(c.func) in ("isinstance", "issubclass")]
        types = {id(n) for call in typed for a in call.args[1:] for n in ast.walk(a)}
        state = _own_state(check.test, settings)
        own = own or bool(state)
        read = [n for n in ast.walk(check.test) if id(n) not in types | state]
        names = {n.id for n in read if isinstance(n, ast.Name)} - {"isinstance", "issubclass", "callable", "len", "type"}
        if not names and not state or not names <= arguments:
            return False
        ordered = all(isinstance(op, (ast.Lt, ast.LtE, ast.Gt, ast.GtE, ast.Is, ast.IsNot)) for n in read if isinstance(n, ast.Compare) for op in n.ops)
        if not stands_in and (not ordered or any(isinstance(n, (ast.Attribute, ast.Subscript)) or isinstance(n, ast.Call) and n not in typed for n in read)):
            return False
    changes = [i for i, s in enumerate(fn.body)
               if any(isinstance(n, ast.Attribute) and (_expr_name(n) or "").startswith("self.") and isinstance(n.ctx, ast.Store) for n in ast.walk(s))]
    return stands_in and not own or bool(changes) and fn.body.index(checks[-1]) < changes[0]


class AssertionHelpers:
    """What each test of a module can call that asserts, directly or through another: functions, `self` methods, and the
    methods of the objects the test holds (a page object made in the test, in its class's setup, by a fixture or by a function).

    With ``path`` and ``root``, the project's own test-support modules are followed (AX-E05); an unresolved import is not
    guessed (an `assert*`-named call still counts by its name)."""

    def __init__(self, tree: ast.Module, path: Path | None = None, root: Path | None = None):
        module = {n.name: n for n in tree.body if isinstance(n, _DEFINITIONS) and not n.name.startswith("test")}
        self._nodes = {n.name: n for n in tree.body if isinstance(n, ast.ClassDef)}
        self._read: dict[int, tuple[bool, frozenset[str], tuple[ast.Call, ...]]] = {}
        self._attributes_of: dict[str, list[dict[str, str | None]]] = {}
        imported: set[str] = set()
        self.classes = _Classes()
        objects: dict[str, str] = {}
        for local, source, name in _imports(tree, path, root) if path is not None and root is not None else ():
            if name is None:  # a whole module
                imported |= {f"{local}.{fn}" for fn in source.functions}
                for c in source.classes:
                    _hidden(self.classes, source, c, f"{local}.{c}")
                objects.update({f"{local}.{o}": _hidden(self.classes, source, c) for o, c in source.objects.items()})
                continue
            if name in source.functions:
                imported.add(local)
            elif name in source.classes:
                _hidden(self.classes, source, name, local)
            elif name in source.objects:
                objects[local] = _hidden(self.classes, source, source.objects[name])
            if f"{name}()" in source.objects:
                objects[f"{local}()"] = _hidden(self.classes, source, source.objects[f"{name}()"])
        for node in self._nodes:
            self.classes.setdefault(node, frozenset())
        self.fixtures: dict[str, str] = {}
        if path is not None and root is not None:
            for folder in reversed([p for p in path.parents if p == root or root in p.parents]):
                if (folder / "conftest.py") != path:
                    source = _module_checks(folder / "conftest.py", root)
                    self.fixtures.update({name: _hidden(self.classes, source, c) for name, c in source.fixtures.items()})
            for source in _plugins(tree, path, root):  # `pytest_plugins = [...]`, and a fixture that is imported
                self.fixtures.update({name: _hidden(self.classes, source, c) for name, c in source.items()})
        self.objects = objects
        self._read_returned(module)
        self.objects = {**self.objects, **_made_in(tree, self.classes, held=self.objects)}
        self.fixtures.update(_fixtures(tree.body, self.classes, ChainMap(self.objects, {f"{name} fixture": c for name, c in self.fixtures.items()})))
        self.functions = frozenset(imported)
        for _ in range(2):  # a method may use an object of a class read after its own
            self.functions |= self._asserting(module, None, self.functions)
            for name in self._nodes:
                self.classes[name] = self._asserting(self._methods(name), name, self.functions) | self._inherited(name) | self._parts(name)
            self.classes.settle()

    def _read_returned(self, module: dict) -> None:
        """What the functions of the module and the methods of its classes return, until nothing more is learned."""
        functions = [(None, name, fn) for name, fn in module.items() if _handed_back(fn) or fn.returns]
        methods = [(owner, name, fn) for owner in self._nodes for name, fn in self._methods(owner).items() if _handed_back(fn) or fn.returns]
        leads = self.classes.leads
        for owner, node in self._nodes.items():
            for base in _base_names(node):
                leads.setdefault(owner, {}).update({m: owner if c == base else c for m, c in leads.get(base, {}).items()} if base not in self._nodes else {})
        for _ in range(4):
            changed = False
            for owner, name, fn in (*functions, *methods):
                found, key = _gives(fn, self.classes, self.objects, owner)[0], name if owner else f"{name}()"
                into = leads.setdefault(owner, {}) if owner else self.objects
                if found and into.get(key) != found:
                    into[key], changed = found, True
            if not changed:
                break

    def _methods(self, name: str, seen: frozenset[str] = frozenset()) -> dict:
        node = self._nodes.get(name)
        if node is None or name in seen:
            return {}
        inherited = {}
        for base in _base_names(node):
            inherited.update(self._methods(base, seen | {name}))
        return {**inherited, **{n.name: n for n in node.body if isinstance(n, _DEFINITIONS) and not n.name.startswith("test")}}

    def _inherited(self, name: str) -> frozenset[str]:
        """The checks a class takes from a base of another file, unless it has its own method of that name."""
        out, own, pending, seen = set(), set(self._methods(name)), [name], set()
        while pending:
            here = pending.pop()
            seen.add(here)
            for base in _base_names(self._nodes[here]):
                if base not in self._nodes:
                    out |= self.classes.get(base, frozenset()) - own
                elif base not in seen:
                    pending.append(base)
        return frozenset(out)

    def _parts(self, name: str) -> frozenset[str]:
        """The checks of the objects a class holds, one level down: `header.check_title` of a page with a header."""
        held = {attribute: made for found in self._attributes(name) for attribute, made in found.items()}
        return frozenset(f"{attribute.removeprefix('self.')}.{method}" for attribute, made in held.items()
                         for method in self.classes.get(made, ()) if "." not in method)

    def _calls(self, node, owner: str | None = None) -> tuple[bool, frozenset[str], tuple[ast.Call, ...]]:
        """Whether a function asserts by itself, the names its calls would have as a helper, and the calls chained to
        another; read once per function."""
        if id(node) not in self._read:
            idle, names, chained = never_entered(node), set(), []
            for call in nodes(node):
                if isinstance(call, ast.Call) and id(call) not in idle:
                    name = _expr_name(call.func) or ""
                    through = _through_object(call)
                    names |= {name, through, name.split(".")[-1] if name.startswith("self.") else None}
                    chained += [call] if through else []
            asserts = _function_assertions(node) != ("NO_ASSERTION",) and not _states_what_it_needs(node, owner, self._nodes.get(owner))
            self._read[id(node)] = (asserts, frozenset(names - {None, ""}), tuple(chained))
        return self._read[id(node)]

    def _asserting(self, functions: dict, owner: str | None, known: frozenset[str]) -> frozenset[str]:
        found = {name for name, fn in functions.items() if self._calls(fn, owner)[0]}
        left = {name: self._calls(fn)[1] for name, fn in functions.items() if name not in found}
        found |= {name for name, called in left.items() if called & known or self._held(functions[name], owner)}
        while new := {name for name, called in left.items() if name not in found and called & found}:
            found |= new
        return frozenset(found)

    def _held(self, node, owner: str | None) -> frozenset[str]:
        """The checks one function reaches through an object, by the name it calls them."""
        methods = set().union(*self.classes.values())
        wanted = []  # (the call, what it is made on, the method)
        for name in self._calls(node)[1]:
            parts = name.split(".")
            wanted += [(name, ".".join(parts[:i]), ".".join(parts[i:])) for i in range(1, len(parts)) if ".".join(parts[i:]) in methods]
        chained = [call for call in self._calls(node)[2] if call.func.attr in methods]
        if not wanted and not chained:
            return frozenset()
        held: dict[str, str | None] = {name: name for name in self.classes}
        held.update(self.objects)
        for attribute in self._attributes(owner) if owner else ():
            held.update(attribute)
        arguments = [*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs]
        fixtures = {**self.fixtures, **(_fixtures(self._nodes[owner].body, self.classes, self.objects) if owner in self._nodes else {})}
        for a in arguments:
            held.update({a.arg: _annotated(a.annotation, self.classes) or fixtures.get(a.arg), f"{a.arg}()": fixtures.get(f"{a.arg}()")})
        if owner:
            held["self"] = owner
        held.update(_made_in(node, self.classes, held=held))
        direct = {name for name, on, method in wanted
                  if method in self.classes.get(on.removesuffix("()") if on.removesuffix("()") in self.classes and on.endswith("()") else held.get(on), ())}
        return frozenset(direct | {_through_object(call) for call in chained
                                   if call.func.attr in self.classes.get(_class_of(call.func.value, self.classes, held), ())})

    def _attributes(self, owner: str) -> list[dict[str, str | None]]:
        """What `self` holds: the objects a class and its bases in the file make in any method, or as class attributes."""
        if owner not in self._attributes_of:
            out = self._attributes_of[owner] = []
            node = self._nodes.get(owner)
            for base in _base_names(node) if node else ():
                out += self._attributes(base) if base != owner else []
            if node:
                out.append(_made_in(node, self.classes, "self.", self.objects))
                out += [{name: made for name, made in _made_in(method, self.classes, held=self.objects).items() if name.startswith("self.") and made}
                        for method in node.body if isinstance(method, _DEFINITIONS)]
        return self._attributes_of[owner]

    def of(self, node, owner: str | None = None) -> frozenset[str]:
        """The names, as this test calls them, of everything it can use that asserts."""
        own = {name for name in self.classes.get(owner, ()) if "." not in name} if owner else frozenset()
        return self.functions | own | self._held(node, owner)


def _hidden(classes: _Classes, source: _ModuleChecks, name: str, local: str | None = None) -> str:
    """Takes a class of another module, with the classes its methods lead to. One known only through an object of it is
    kept under a name no code can write."""
    key = local or f"{name} of {id(source)}"
    if local or key not in classes:
        classes[key] = source.classes.get(name, frozenset())
        leads = source.classes.leads.get(name, {})
        classes.leads[key] = {}
        classes.leads[key] = {method: key if c == name else _hidden(classes, source, c) for method, c in leads.items()}
    return key


class _Offered(dict):
    """Fixtures one module takes from another, with the classes they lead to."""

    def __init__(self, source: _ModuleChecks, names: dict[str, str]):
        super().__init__(names)
        self.classes = source.classes


def _plugins(tree: ast.Module, path: Path, root: Path):
    """The fixtures a file has from modules of the project: those of the plugins it names, and those it imports."""
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "pytest_plugins" for t in node.targets):
            for name in ast.walk(node.value):
                file = _module_file(name.value, 0, path, root) if isinstance(name, ast.Constant) and isinstance(name.value, str) else None
                if file:
                    source = _module_checks(file, root)
                    yield _Offered(source, source.fixtures)
        elif isinstance(node, ast.ImportFrom):
            file = _module_file(node.module or "", node.level, path, root)
            source = _module_checks(file, root) if file else _NOTHING
            taken = {(a.asname or a.name): source.fixtures[a.name] for a in node.names if a.name in source.fixtures}
            taken |= source.fixtures if any(a.name == "*" for a in node.names) else {}
            if taken:
                yield _Offered(source, taken)


_SUPPORT_DIRS = frozenset({"tests", "test", "testing", "spec", "specs"})


def _test_support(candidate: Path, root: Path) -> bool:
    """Whether a module is test support (a helper module under a tests folder, conftest, a test file). Product modules
    are not followed: a product function that asserts an invariant is not an oracle of the test that calls it."""
    try:
        parts = candidate.resolve().relative_to(root.resolve()).parts
    except ValueError:
        return False
    return bool(_SUPPORT_DIRS & {p.lower() for p in parts[:-1]}) or parts[-1].startswith(("test", "conftest"))


def _module_file(module: str, level: int, path: Path, root: Path) -> Path | None:
    """The project's test-support file of an imported module (relative imports from the test's folder), or None."""
    return _module_file_in(module, level, str(path.parent), str(root))


@lru_cache(maxsize=4096)
def _module_file_in(module: str, level: int, folder: str, root_text: str) -> Path | None:
    root, parent = Path(root_text), Path(folder)
    parts = module.split(".") if module else []
    bases = [parent.joinpath(*[".."] * (level - 1))] if level else [root, root / "src", parent]
    for base in bases:
        target = base.joinpath(*parts)
        for candidate in (target.with_suffix(".py"), target / "__init__.py"):
            # cheap lexical checks first; resolving (slow on Windows) only for a file that may be test support
            if not _test_support_lexical(candidate, root) or not candidate.is_file():
                continue
            try:
                inside = candidate.resolve().is_relative_to(_resolved(root_text))
            except OSError:
                continue
            if inside and _test_support(candidate, root):
                return candidate
    return None


@lru_cache(maxsize=64)
def _resolved(root_text: str) -> Path:
    return Path(root_text).resolve()


def _test_support_lexical(candidate: Path, root: Path) -> bool:
    try:
        parts = Path(os.path.normpath(candidate)).relative_to(os.path.normpath(root)).parts
    except ValueError:
        return False
    return bool(_SUPPORT_DIRS & {p.lower() for p in parts[:-1]}) or parts[-1].startswith(("test", "conftest"))


_MODULES: dict[tuple, _ModuleChecks] = {}


def _module_checks(file: Path, root: Path) -> _ModuleChecks:
    """What a test-support module offers; memoized per file content identity (path, size, mtime)."""
    try:
        stat = file.stat()
    except OSError:
        return _NOTHING
    key = (str(file.resolve()), str(root), stat.st_size, stat.st_mtime_ns)
    if key not in _MODULES:
        _MODULES[key] = _NOTHING  # a module that imports itself through another
        try:
            helpers = AssertionHelpers(ast.parse(file.read_text(encoding="utf-8"), filename=str(file)), file, root)
            _MODULES[key] = _ModuleChecks(helpers.functions, helpers.classes, {k: v for k, v in helpers.objects.items() if v}, helpers.fixtures)
        except (SyntaxError, UnicodeDecodeError, OSError):
            pass
    return _MODULES[key]


def _imports(tree: ast.Module, path: Path, root: Path):
    """(local name, the project's test-support module, the name taken from it or None for the module itself)."""
    for node in tree.body:
        if isinstance(node, ast.ImportFrom):
            source = _module_file(node.module or "", node.level, path, root)
            for alias in node.names:
                offered = _module_checks(source, root) if source else _NOTHING
                if alias.name in offered.functions or alias.name in offered.classes or alias.name in offered.objects or f"{alias.name}()" in offered.objects:
                    yield alias.asname or alias.name, offered, alias.name
                    continue
                sub_file = _module_file(".".join(filter(None, [node.module, alias.name])), node.level, path, root)
                if sub_file:  # `from tests import helpers`: a submodule
                    yield alias.asname or alias.name, _module_checks(sub_file, root), None
        elif isinstance(node, ast.Import):
            for alias in node.names:
                source = _module_file(alias.name, 0, path, root)
                if source:
                    yield alias.asname or alias.name, _module_checks(source, root), None


_NO_RAISE_CONTEXTS = frozenset({"does_not_raise", "not_raises", "doesnt_raise"})


def no_raise_contracts(tree: ast.Module) -> set:
    """Test functions of this module that assert nothing yet state a no-exception contract (TCC-A05, AX-E05): an
    explicit `with does_not_raise():` block, or a call to a function that a sibling test of the module expects to
    raise (`pytest.raises` / `assertRaises`): the pair is accept-valid / reject-invalid. A test that only runs code
    with no such pairing stays without an oracle."""
    tests = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name.startswith("test")]
    rejected: set[str] = set()
    for test in tests:
        for item in nodes(test):
            blocks = []
            if isinstance(item, (ast.With, ast.AsyncWith)) and any(_raises_call(w.context_expr) for w in item.items):
                blocks = item.body
            elif isinstance(item, ast.Call) and _raises_call(item):
                blocks = [ast.Expr(a) for a in item.args[1:]]  # assertRaises(Error, func, *args): the callable
            for statement in blocks:
                for call in ast.walk(statement):
                    if isinstance(call, ast.Call):
                        rejected.add((_expr_name(call.func) or "").split(".")[-1])
                    elif isinstance(call, (ast.Name, ast.Attribute)) and isinstance(statement, ast.Expr) and statement.value is call:
                        rejected.add((_expr_name(call) or "").split(".")[-1])
    rejected.discard("")
    out = set()
    for test in tests:
        explicit = any(isinstance(i, (ast.With, ast.AsyncWith)) and any(
            isinstance(w.context_expr, ast.Call) and (_expr_name(w.context_expr.func) or "").split(".")[-1] in _NO_RAISE_CONTEXTS
            for w in i.items) for i in nodes(test))
        called = {(_expr_name(c.func) or "").split(".")[-1] for c in nodes(test) if isinstance(c, ast.Call)}
        if (explicit or called & rejected) and _function_assertions(test) == ("NO_ASSERTION",):
            out.add(test)
    return out


def _test_files(root: Path) -> list[Path]:
    return test_files(root)


def has_pytest_surface(root: str | Path) -> bool:
    return bool(_test_files(Path(root)))


def _method_prefix(kind: ClassKind) -> str | None:
    """Method prefix the collecting runner uses for this class kind; None when the class is not collected."""
    return {ClassKind.TESTCASE: TESTCASE_METHOD_PREFIX, ClassKind.PYTEST_CLASS: "test_"}.get(kind)


def _direct_test_methods(node: ast.ClassDef, prefix: str = "test_") -> dict[str, ast.FunctionDef | ast.AsyncFunctionDef]:
    return {
        item.name: item
        for item in node.body
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
        and item.name.startswith(prefix)
    }


def _base_names(node: ast.ClassDef) -> list[str]:
    names: list[str] = []
    for base in node.bases:
        name = _expr_name(base)
        if name:
            names.append(name.split(".")[-1])
    return names


def _ancestor_test_methods(
    class_name: str,
    class_map: dict[str, ast.ClassDef],
    seen: tuple[str, ...] = (),
    prefix: str = "test_",
) -> dict[str, tuple[str, ast.FunctionDef | ast.AsyncFunctionDef]]:
    if class_name in seen:
        return {}
    current = class_map.get(class_name)
    if current is None:
        return {}

    methods: dict[str, tuple[str, ast.FunctionDef | ast.AsyncFunctionDef]] = {}
    for base_name in _base_names(current):
        base = class_map.get(base_name)
        if base is None:
            continue
        for method_name, method in _direct_test_methods(base, prefix).items():
            methods.setdefault(method_name, (base_name, method))
        inherited = _ancestor_test_methods(base_name, class_map, seen + (class_name,), prefix)
        for method_name, declaration in inherited.items():
            methods.setdefault(method_name, declaration)
    return methods


def discover_pytest_composition(root: str | Path) -> list[TestCompositionRelation]:
    """Discover bounded same-file inheritance/materialization candidates.

    Native runner collection remains authoritative. Cross-module bases, dynamic class
    construction, metaclasses, plugins and complex runtime MRO behavior are outside
    this static slice.
    """
    root = Path(root)
    relations: list[TestCompositionRelation] = []
    for path in _test_files(root):
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        except (SyntaxError, UnicodeDecodeError):
            continue

        rel = str(path.relative_to(root)).replace("\\", "/")
        class_map = {node.name: node for node in tree.body if isinstance(node, ast.ClassDef)}
        kinds = classify_classes(tree)
        helpers = AssertionHelpers(tree, path, root)
        for class_name, class_node in class_map.items():
            prefix = _method_prefix(kinds[class_name])
            if prefix is None:
                continue
            overridden = set(_direct_test_methods(class_node, prefix))
            inherited = _ancestor_test_methods(class_name, class_map, prefix=prefix)
            for method_name, (declaration_class, declaration_node) in inherited.items():
                if method_name in overridden:
                    continue
                relations.append(
                    TestCompositionRelation(
                        declaration_id=f"{rel}::{declaration_class}::{method_name}",
                        materialization_id=f"{rel}::{class_name}::{method_name}",
                        relation="MATERIALIZES_IN",
                        source_path=rel,
                        declaration_class=declaration_class,
                        materialization_class=class_name,
                        assertion_kinds=_function_assertions(declaration_node, helpers.of(declaration_node, declaration_class)),
                        limitations=(
                            "bounded same-file static inheritance analysis",
                            "native runner collection is authoritative",
                        ),
                    )
                )
    return relations


def _definition(node_id: str, rel: str, node: ast.FunctionDef | ast.AsyncFunctionDef,
                helpers: frozenset[str] = frozenset(), no_raise: bool = False) -> TestDefinition:
    kinds = _function_assertions(node, helpers)
    if kinds == ("NO_ASSERTION",) and no_raise:
        kinds = ("NO_RAISE_CONTRACT",)
    elif kinds == ("NO_ASSERTION",) and waits_for_something(node):
        kinds = ("EXISTENCE_ONLY",)
    dims, error_types, unobserved = negative_path_evidence(node)
    return TestDefinition(node_id, rel, node.name, kinds, all(kind in _WEAK for kind in kinds), dims, error_types, unobserved,
                          error_fields(node), rejects_construction(node))


def rejects_construction(node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """`with pytest.raises(Invalid): Price(-1)` and nothing built before it: the rejection happens while the value is
    constructed, so there is no object or state left to check afterwards (DG-0101-04). A call to a capitalized name is
    read as a construction; a test that builds anything before its rejection is not this."""
    blocks = [w for w in nodes(node) if isinstance(w, (ast.With, ast.AsyncWith)) and any(_raises_call(i.context_expr) for i in w.items)]

    def constructs(statement) -> bool:
        value = statement.value if isinstance(statement, (ast.Expr, ast.Assign)) else None
        name = (_expr_name(value.func) or "") if isinstance(value, ast.Call) else ""
        return name.split(".")[-1][:1].isupper()

    if not blocks or not all(b.body and all(constructs(s) for s in b.body) for b in blocks):
        return False
    first = min(b.lineno for b in blocks)
    return not any(isinstance(s, (ast.Assign, ast.AnnAssign)) and s.lineno < first for s in nodes(node))


def error_fields(node: ast.FunctionDef | ast.AsyncFunctionDef) -> tuple[str, ...]:
    """The attributes and keys a test's assertions read from the error it expects (`raised.value.exit_code` ->
    exit_code), so a finding can say what is asserted instead of "only the type"."""
    names: set[str] = set()
    variables = {item.optional_vars.id for w in nodes(node) if isinstance(w, (ast.With, ast.AsyncWith)) for item in w.items
                 if _raises_call(item.context_expr) is not None and isinstance(item.optional_vars, ast.Name)}
    for statement in nodes(node):
        if isinstance(statement, ast.Assert) and any(_refers_to(statement, v) for v in variables):
            names |= _names(statement)
    return tuple(sorted(names - {"value", "type", "typename"}))


def discover_pytest_definitions(root: str | Path) -> list[TestDefinition]:
    root = Path(root)
    out: list[TestDefinition] = []
    for path in _test_files(root):
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        except (SyntaxError, UnicodeDecodeError):
            continue
        rel = str(path.relative_to(root)).replace("\\", "/")
        kinds = classify_classes(tree)
        helpers = AssertionHelpers(tree, path, root)
        contracts = no_raise_contracts(tree)
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_"):
                out.append(_definition(f"{rel}::{node.name}", rel, node, helpers.of(node), node in contracts))
            elif isinstance(node, ast.ClassDef) and (prefix := _method_prefix(kinds[node.name])):
                for name, child in _direct_test_methods(node, prefix).items():
                    out.append(_definition(f"{rel}::{node.name}::{name}", rel, child, helpers.of(child, node.name), child in contracts))
    return out


def unittest_uncollected(root: str | Path) -> list[str]:
    """Test definitions unittest would never run: module-level functions and methods of classes that are not TestCases."""
    root = Path(root)
    out: list[str] = []
    for path in _test_files(root):
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        except (SyntaxError, UnicodeDecodeError):
            continue
        rel = path.relative_to(root).as_posix()
        kinds = classify_classes(tree)
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_"):
                out.append(f"{rel}::{node.name}")
            elif isinstance(node, ast.ClassDef) and kinds[node.name] is ClassKind.PYTEST_CLASS:
                out += [f"{rel}::{node.name}::{name}" for name in _direct_test_methods(node)]
    return out


def unresolved_test_classes(root: str | Path) -> list[str]:
    """Classes with test-like methods whose collection cannot be decided statically (bases not resolvable)."""
    root = Path(root)
    out: list[str] = []
    for path in _test_files(root):
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        except (SyntaxError, UnicodeDecodeError):
            continue
        rel = str(path.relative_to(root)).replace("\\", "/")
        kinds = classify_classes(tree, project_resolver(root, path))  # AXF-FTD-03: bases from project modules
        out += [
            f"{rel}::{node.name}" for node in tree.body
            if isinstance(node, ast.ClassDef) and kinds[node.name] is ClassKind.UNRESOLVED
            and _direct_test_methods(node, TESTCASE_METHOD_PREFIX)
        ]
    return out


WEAK_NEGATIVE = frozenset({"ERROR_TYPE", "PROTOCOL_STATUS"})
DETAIL = frozenset({"MACHINE_CODE", "FIELD_OR_PATH", "STRUCTURED_CONTEXT"})


def is_negative_path(test: TestDefinition) -> bool:
    return bool(test.negative_dims) or "BROAD_ERROR_EXPECTATION" in test.assertion_kinds


def lacks_contract_detail(test: TestDefinition) -> bool:
    """Negative-path test that only shows *that* something failed (type/status) or accepts any error."""
    return is_negative_path(test) and set(test.negative_dims) <= WEAK_NEGATIVE


def _negative_path_findings(tests: list[TestDefinition]) -> list[Finding]:
    findings = []
    detailed_types = {t for test in tests if DETAIL & set(test.negative_dims) for t in test.error_types}
    type_only = [
        test for test in tests
        if test.error_types and not DETAIL & set(test.negative_dims) and set(test.error_types) & detailed_types
    ]
    if type_only:
        findings.append(Finding(
            "ERROR_CONTRACT_FIELD_NOT_OBSERVED",
            "Other tests assert a machine code, field or context of these errors; these tests do not (what each one asserts about the error is listed).",
            {"count": len(type_only), "tests": [t.node_id for t in type_only][:20], "error_types": sorted({e for t in type_only for e in t.error_types} & detailed_types),
             # what the listed tests do assert about the error, and the detail other tests of the same errors pin
             "asserted": {t.node_id: list(t.error_fields) for t in type_only[:20] if t.error_fields},
             "detail_asserted_elsewhere": sorted({d for test in tests if set(test.error_types) & detailed_types for d in DETAIL & set(test.negative_dims)})},
        ))
    raising = [t for t in tests if "ERROR_TYPE" in t.negative_dims]
    if any("STATE_AFTER_REJECTION" in t.negative_dims for t in raising):
        missing = [t.node_id for t in raising if "STATE_AFTER_REJECTION" not in t.negative_dims and not t.rejects_construction]
        if missing:
            findings.append(Finding(
                "STATE_AFTER_REJECTION_NOT_EVIDENCED",
                "Some tests check state after a rejection; these do not, so partial writes would go unnoticed (static E3 signal).",
                {"count": len(missing), "tests": missing[:20]},
            ))
    unobserved = [t.node_id for t in tests if t.async_unobserved]
    if unobserved:
        findings.append(Finding(
            "ASYNC_FAILURE_NOT_OBSERVED",
            "An async task is created but never awaited, so its failure cannot fail the test.",
            {"count": len(unobserved), "tests": unobserved[:20]},
        ))
    return findings


def _declared_test_gates(root: Path) -> list[dict]:
    """Local gates the project declares (`[[checks]]`) whose declared runs invoke pytest or unittest."""
    from .adapters.declared_checks import DeclaredChecksAdapter
    from .verification import SupportLevel

    adapter = DeclaredChecksAdapter()
    if adapter.supports(root) is not SupportLevel.SUPPORTED:
        return []
    return [{"check": check.check_id, "command": check.command, "runs": check.metadata["runs"],
             "enforced": check.metadata["enforced"]}
            for check in adapter.discover(root)
            if check.metadata.get("declared_gate") and any(inv.get("tool") in ("pytest", "unittest") for inv in check.metadata["declared_invocations"])]


def audit_pytest_project(root: str | Path, coverage_json: str | Path | None = None) -> PytestAssuranceReport:
    root = Path(root)
    tests = discover_pytest_definitions(root)
    materializations = discover_pytest_composition(root)
    ci = discover_ci_pytest(root)
    unittest_ci = discover_ci_unittest(root)
    coverage = load_coverage_report(coverage_json) if coverage_json else None
    if coverage is not None and coverage.error:
        coverage = None
    findings: list[Finding] = []

    if not tests and not materializations:
        findings.append(
            Finding("NO_TESTS_DISCOVERED", "No pytest-style definitions were found by bounded static inventory.")
        )
    unresolved = unresolved_test_classes(root)
    if unresolved:
        findings.append(
            Finding(
                "TEST_CLASS_COLLECTION_UNKNOWN",
                "These classes have test methods but bases the static inventory cannot resolve (imported from another "
                "module, computed or metaclass-based); whether a runner collects them is UNKNOWN until native collection.",
                {"classes": unresolved[:30], "count": len(unresolved)},
                severity="info",
            )
        )
    uncollected = unittest_uncollected(root) if unittest_ci and not ci else []
    if uncollected:
        findings.append(
            Finding(
                "CI_RUNS_PYTHON_UNITTEST",
                "CI runs the Python tests with unittest, which never runs plain test functions or non-TestCase classes; "
                "these tests exist but the declared CI run does not execute them.",
                {"ci_commands": [inv.command for inv in unittest_ci], "ci_runner": "DECLARED",
                 "not_collected_by_unittest": uncollected[:30], "count": len(uncollected)},
                severity="medium",
                recommendation="Turn them into TestCase methods or run them with a runner that collects them in CI.",
            )
        )
    through_scripts = [s for tool in ("pytest", "unittest") for s in scripts_running(root, tool)] if not (ci or unittest_ci) else []
    if (tests or materializations) and not ci and not unittest_ci and through_scripts:
        findings.append(
            Finding(
                "CI_TESTS_RUN_THROUGH_SCRIPT",
                "CI runs a repository script whose source invokes the test runner; which tests the script selects is not read.",
                {"count": len(through_scripts), "scripts": through_scripts[:20],
                 # the weakest link decides: a runner seen only in a command table launched elsewhere is INFERRED
                 "basis": "INFERRED" if any(s.get("basis") == "INFERRED" for s in through_scripts) else "STATIC",
                 "limitations": "read statically, one hop through package.json scripts and one into each repository script: "
                                "the script's arguments, conditions and failures are not interpreted"},
                severity="info",
            )
        )
    elif (tests or materializations) and not ci and not unittest_ci and (gates := _declared_test_gates(root)):
        findings.append(
            Finding(
                "TESTS_ENFORCED_BY_LOCAL_GATE_ONLY",
                "No CI runs the Python tests; the project declares a local gate that runs them (.assertiva.toml [[checks]]).",
                {"gates": gates, "direct_test_count": len(tests), "static_materialization_count": len(materializations),
                 "basis": "DECLARED: the project's own statement; whether the gate runs before delivery is not observable"},
                severity="info",
                recommendation="audit --execute reproduces the runner commands the gate declares; keep its `runs` in step "
                               "with what the script really runs.",
            )
        )
    elif (tests or materializations) and not ci and not unittest_ci:
        findings.append(
            Finding(
                "CI_PYTEST_NOT_OBSERVED",
                "Python test evidence exists, but no test runner invocation (pytest or unittest) was observed in CI configuration.",
                # the style the definitions are written in: TestCase methods run under unittest as well as pytest (AQ-03)
                {"direct_test_count": len(tests), "static_materialization_count": len(materializations),
                 "test_style": "pytest" if unittest_uncollected(root) else "unittest"},
                severity="medium",
                recommendation="Add the test suite to the delivery pipeline or record where it is enforced.",
            )
        )
    if tests and (ci or unittest_ci):
        indirect = indirect_invocations(root, "pytest") + indirect_invocations(root, "unittest")  # scope unknown: no gap claimed
        missing = sorted({test.path for test in tests if not path_selected_by_ci(test.path, ci + unittest_ci + indirect)})
        if missing:
            findings.append(
                Finding(
                    "CI_TEST_EXECUTION_GAP",
                    "Some discovered test files are outside the test scopes observed in CI configuration.",
                    {"unobserved_test_files": missing},
                )
            )

    weak = [test.node_id for test in tests if test.smoke_like]
    if len(tests) >= 4 and len(weak) / len(tests) >= 0.75:
        findings.append(
            Finding(
                "SUITE_SMOKE_DOMINANT",
                "The observed direct pytest definitions are dominated by weak static oracle signals.",
                {"smoke_like": len(weak), "total": len(tests), "examples": weak[:10]},
            )
        )
    if weak:
        signals = {test.node_id: list(test.assertion_kinds) for test in tests if test.smoke_like}
        findings.append(
            Finding(
                "WEAK_ORACLE_SIGNAL",
                "Some direct test definitions expose weak deterministic oracle signals.",
                {"count": len(weak), "tests": weak[:20], "signals": dict(list(signals.items())[:50])},
            )
        )

    broad = [test.node_id for test in tests if "BROAD_ERROR_EXPECTATION" in test.assertion_kinds]
    if broad:
        findings.append(
            Finding(
                "BROAD_ERROR_EXPECTATION_SIGNAL",
                "Some tests require only a very broad exception category.",
                {"count": len(broad), "tests": broad[:20]},
            )
        )

    error_status_only = [test.node_id for test in tests if test.negative_dims == ("PROTOCOL_STATUS",)]
    if error_status_only:
        findings.append(
            Finding(
                "ERROR_STATUS_ONLY_SIGNAL",
                "Some negative-path tests assert only an error status; structured error details and state effects may remain unverified.",
                {"count": len(error_status_only), "tests": error_status_only[:20]},
            )
        )

    findings.extend(_negative_path_findings(tests))

    if coverage and coverage.percent('line') is not None and coverage.percent('branch') is not None:
        if coverage.percent('line') >= 90 and coverage.percent('line') - coverage.percent('branch') >= 20:
            findings.append(
                Finding(
                    "LINE_BRANCH_COVERAGE_DIVERGENCE",
                    "High line coverage materially exceeds branch coverage.",
                    {"line_percent": coverage.percent('line'), "branch_percent": coverage.percent('branch')},
                )
            )
    if coverage and coverage.percent('line') is not None and coverage.percent('line') >= 90 and weak:
        findings.append(
            Finding(
                "HIGH_COVERAGE_WEAK_ORACLE",
                "High line coverage coexists with weak oracle signals; coverage alone is insufficient evidence.",
                {"line_percent": coverage.percent('line'), "weak_oracle_tests": len(weak)},
            )
        )

    return PytestAssuranceReport(
        root=root,
        tests=tests,
        ci_invocations=ci,
        findings=findings,
        coverage=coverage,
        materializations=materializations,
    )


_DOUBLE_CALLS = {"patch", "setattr", "setitem", "object"}
_SNAPSHOT_ASSERTIONS = {"assert_match_snapshot", "assert_snapshot", "match_snapshot", "tomatchsnapshot"}


def _test_functions(tree: ast.Module):
    kinds = classify_classes(tree)
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test"):
            yield node.name, node, []
        elif isinstance(node, ast.ClassDef) and _method_prefix(kinds[node.name]):
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name.startswith("test"):
                    yield f"{node.name}::{item.name}", item, node.decorator_list


def _double_target(call: ast.Call) -> str | None:
    name = _expr_name(call.func) or ""
    leaf = name.split(".")[-1]
    if leaf not in _DOUBLE_CALLS or not call.args:
        return None
    first = call.args[0]
    if isinstance(first, ast.Constant) and isinstance(first.value, str):
        return first.value
    if leaf in ("object", "setattr") and len(call.args) > 1 and isinstance(call.args[1], ast.Constant) and isinstance(call.args[1].value, str):
        return f"{_expr_name(first) or '?'}.{call.args[1].value}"
    return None


def review_candidates(root: str | Path) -> list[dict]:
    """Concentrations worth a human review (static, E3). Never findings, never duplicates, never removals.

    Shared assertion helpers, central test doubles, integration tests that replace a dependency,
    snapshot concentration and declarations materialized in several classes, ranked by the number
    of tests involved; anything used by a single test is not a concentration.
    """
    root = Path(root)
    files = _test_files(root)
    support = [p for p in root.rglob("*.py") if p.name == "conftest.py" or (p.parent.name in ("tests", "test", "testing") and p not in files)]
    helpers: set[str] = set()
    for path in support + files:
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError, OSError):
            continue
        helpers |= {n.name for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                    and not n.name.startswith("test") and any(isinstance(x, ast.Assert) for x in ast.walk(n))}
    oracles: dict[str, set[str]] = {}
    doubles: dict[str, set[str]] = {}
    snapshots: dict[str, set[str]] = {}
    integration_doubles: dict[str, set[str]] = {}
    for path in files:
        rel = path.relative_to(root).as_posix()
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError, OSError):
            continue
        module_marks = {
            _expr_name(n) for stmt in tree.body
            if isinstance(stmt, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "pytestmark" for t in stmt.targets)
            for n in ast.walk(stmt.value) if isinstance(n, ast.Attribute)
        }
        for name, node, class_decorators in _test_functions(tree):
            test_id = f"{rel}::{name}"
            marks = {_expr_name(d.func if isinstance(d, ast.Call) else d) for d in [*node.decorator_list, *class_decorators]}
            integration = "integration" in rel or any(m and m.endswith(".integration") for m in marks | module_marks)
            calls = [c for c in nodes(node) if isinstance(c, ast.Call)]
            for call in calls:
                leaf = (_expr_name(call.func) or "").split(".")[-1]
                if leaf in helpers:
                    oracles.setdefault(leaf, set()).add(test_id)
                called = _expr_name(call.func) or ""
                if leaf.lower() in _SNAPSHOT_ASSERTIONS or (leaf == "assert_match" and called.lower().startswith("snapshot.")):
                    snapshots.setdefault(rel, set()).add(test_id)  # snapshot assertions, not any function named snapshot
                target = _double_target(call)
                if target:
                    doubles.setdefault(target, set()).add(test_id)
                    if integration:
                        integration_doubles.setdefault(target, set()).add(test_id)
            for decorator in node.decorator_list:
                if isinstance(decorator, ast.Call) and _double_target(decorator):
                    doubles.setdefault(_double_target(decorator), set()).add(test_id)
            if any(a.arg == "snapshot" for a in node.args.args):
                snapshots.setdefault(rel, set()).add(test_id)
    materialized: dict[str, set[str]] = {}
    for relation in discover_pytest_composition(root):
        materialized.setdefault(relation.declaration_id, set()).add(relation.materialization_id)

    def ranked(kind: str, groups: dict[str, set[str]], minimum: int = 2) -> list[dict]:
        return [{"kind": kind, "subject": subject, "tests": len(tests), "examples": sorted(tests)[:5],
                 "note": "review candidate: shared is not duplicate; nothing is removed"}
                for subject, tests in sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0])) if len(tests) >= minimum]

    return [
        *ranked("SHARED_ORACLE_HELPER", oracles),
        *ranked("CENTRAL_TEST_DOUBLE", doubles),
        *ranked("INTEGRATION_TEST_REPLACES_DEPENDENCY", integration_doubles, minimum=1),
        *ranked("SNAPSHOT_CONCENTRATION", snapshots),
        *ranked("MULTIPLE_MATERIALIZATIONS", materialized),
    ][:30]
