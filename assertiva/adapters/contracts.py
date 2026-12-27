"""Consumer-driven contracts (Pact): contract files and provider verification results.

A verification run says "passed" in cases that verified nothing, and the evidence keeps them apart:

- EMPTY: the run checked no interaction (a contract without interactions verifies "successfully");
- PENDING_FAILURES: interactions marked pending failed without failing the run, so they are not verified;
- FAILED: a non-pending interaction did not match what the consumer expects;
- VERIFIED: every interaction the run checked matched, none pending.

A contract file read without verification results is NOT_VERIFIED: it states what a consumer expects, not that the
provider does it. Results are verification JSON as the Pact Rust core writes it (``pact_verifier_cli --json``,
pact-python's ``Verifier.results``); contract files are Pact JSON (V2 to V4).

An API document diff (oasdiff's ``breaking`` or ``changelog`` JSON, or its JUnit report given as test results) is
another kind of contract evidence: a breaking change is a decision about the contract, not a failing test, so it is
reported apart from test results (AS-API-04). Only the compared files' names are kept, never their paths.

A previous OpenAPI or Swagger document (JSON or YAML) is compared with the project's own by the engine
(``assertiva.api_surface.compare_previous``), for operations that are gone: a diff tool may leave out a removal that was
announced, and its callers break all the same.
"""

from __future__ import annotations

import json
from pathlib import Path

VERIFIED, FAILED, PENDING_FAILURES, EMPTY, NOT_VERIFIED = "VERIFIED", "FAILED", "PENDING_FAILURES", "EMPTY", "NOT_VERIFIED"
BREAKING, NO_BREAKING, NOT_COMPARED = "BREAKING_CHANGES", "NO_BREAKING_CHANGE", "NOT_COMPARED"
MAX_DOCUMENT_BYTES = 5_000_000
_REMOVAL = ("api-path-removed-", "api-removed-")  # oasdiff's rules for an operation the revision no longer declares
_LEVELS = {3: "ERR", 2: "WARN", 1: "INFO"}  # oasdiff's severity levels


def _contract(data: dict, source: str) -> dict:
    interactions = data.get("interactions") or data.get("messages") or []
    states = sorted({(s.get("name") if isinstance(s, dict) else str(s)) for i in interactions
                     for s in (i.get("providerStates") or ([{"name": i["providerState"]}] if i.get("providerState") else []))})
    spec = ((data.get("metadata") or {}).get("pactSpecification") or (data.get("metadata") or {}).get("pact-specification") or {}).get("version")
    return {"source": source, "kind": "contract", "consumer": (data.get("consumer") or {}).get("name"),
            "provider": (data.get("provider") or {}).get("name"), "specification": spec,
            "interactions": len(interactions), "pending": sum(bool(i.get("pending")) for i in interactions),
            "provider_states": states, "status": EMPTY if not interactions else NOT_VERIFIED}


def _verification(data: dict, source: str) -> dict:
    results = data.get("interactionResults") or []
    rows = []
    for item in results:
        ok = str(item.get("result")).upper() == "OK"
        mismatches = [m.get("mismatch") for m in ((item.get("mismatch") or {}).get("mismatches") or [])]
        rows.append({"description": item.get("description"), "consumer": item.get("consumer"), "pending": bool(item.get("pending")),
                     "provider_states": item.get("providerStates") or [], "matched": ok, "mismatches": mismatches[:5]})
    failed = [r for r in rows if not r["matched"] and not r["pending"]]
    pending_failed = [r for r in rows if not r["matched"] and r["pending"]]
    status = EMPTY if not rows else FAILED if failed or data.get("errors") else PENDING_FAILURES if pending_failed else VERIFIED
    return {"source": source, "kind": "verification", "provider": next((i.get("provider") for i in results if i.get("provider")), None),
            "consumers": sorted({r["consumer"] for r in rows if r["consumer"]}), "interactions": len(rows),
            "verified": sum(r["matched"] and not r["pending"] for r in rows), "failed": len(failed), "pending_failed": len(pending_failed),
            "tool_result": data.get("result"), "status": status, "results": rows}


def _is_oasdiff(data) -> bool:
    return isinstance(data, list) and all(isinstance(c, dict) and {"id", "level", "text"} <= set(c) for c in data)


def _is_api_document(data) -> bool:
    return isinstance(data, dict) and bool({"openapi", "swagger"} & set(data)) and isinstance(data.get("paths"), dict)


def _document(path: Path) -> object:
    if path.stat().st_size > MAX_DOCUMENT_BYTES:
        raise ValueError(f"over {MAX_DOCUMENT_BYTES // 1_000_000} MB")
    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() not in (".yaml", ".yml"):
        return json.loads(text)
    import yaml

    try:
        return yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ValueError(f"not readable as YAML ({type(exc).__name__})") from exc


def api_diff(changes: list[dict], source: str, tool: str = "oasdiff") -> dict:
    breaking = [c for c in changes if c["level"] in ("ERR", None)]
    removed = sorted({c["operation"] for c in changes if c["operation"] and c["rule"].startswith(_REMOVAL)})
    return {"source": source, "kind": "api-diff", "tool": tool, "changes": len(changes), "breaking": len(breaking),
            "breaking_changes": breaking[:30], "removed_operations": removed, "status": BREAKING if breaking else NO_BREAKING}


def _oasdiff(data: list, source: str) -> dict:
    return api_diff([{"rule": str(c["id"]), "level": _LEVELS.get(c["level"], str(c["level"])),
                       "operation": " ".join(str(c[k]) for k in ("operation", "path") if c.get(k)) or None,
                       "text": str(c["text"])[:300]} for c in data], source)


def oasdiff_junit_evidence(run) -> dict:
    """oasdiff's JUnit report read as test results: each failing case is a breaking change (its rule id and message;
    the report names no operation and no level)."""
    read = next((str(c) for c in run.command if str(c).startswith("read ")), "")
    source = (run.metadata.get("ingested_from") or {}).get("file") or Path(read.removeprefix("read ").strip()).name
    changes = [{"rule": inv.invocation_id.rpartition("::")[2], "level": None, "operation": None, "text": (inv.message or "")[:300]}
               for inv in run.invocations if inv.outcome.value in ("FAILED", "ERROR")]
    item = api_diff(changes, Path(source).name)
    item["format"] = "junit"
    return item


def load_contract_evidence(path: str | Path) -> dict:
    """A Pact contract file, a verification result, an oasdiff JSON report or a previous API document, recognized by shape;
    ``error`` when none."""
    path = Path(path)
    try:
        data = _document(path)
        if isinstance(data, dict) and "interactionResults" in data and "result" in data:
            return _verification(data, path.name)
        if isinstance(data, dict) and "consumer" in data and "provider" in data and ("interactions" in data or "messages" in data):
            return _contract(data, path.name)
        if _is_oasdiff(data):  # `[]` too: oasdiff found no change
            return _oasdiff(data, path.name)
        if _is_api_document(data):
            return {"source": path.name, "kind": "api-document", "document": data, "status": NOT_COMPARED}
        raise ValueError("neither a Pact contract, a verification result, an oasdiff report nor an OpenAPI document")
    except (OSError, ValueError, TypeError, AttributeError) as exc:
        return {"source": path.name, "kind": None, "status": None, "error": f"{type(exc).__name__}: {exc}"[:300]}


_ADVICE = {
    FAILED: ("high", "fix the provider or agree a new contract with the consumer; the mismatches name what differs"),
    EMPTY: ("medium", "a verification that checks no interaction passes without proving anything; make sure the consumer's "
                      "tests record interactions"),
    PENDING_FAILURES: ("medium", "pending interactions failed without failing the run: they are not verified until the "
                                 "provider satisfies them"),
    NOT_VERIFIED: ("low", "verify the provider against this contract and import the verification result"),
}


def findings(evidence: dict) -> list:
    """One finding for a contract or verification that is not VERIFIED (nothing for an unreadable file: it has an error)."""
    from assertiva.models import Finding

    status = evidence.get("status")
    if status == BREAKING:
        listed = [" ".join(x for x in (c["operation"], f"[{c['rule']}]", c["text"]) if x) for c in evidence["breaking_changes"]]
        return [Finding(
            "API_CONTRACT_BREAKING_CHANGE",
            f"{evidence['source']}: oasdiff reports {evidence['breaking']} breaking change(s) between two API documents" if evidence["tool"] == "oasdiff" else
            f"{evidence['source']}: {evidence['breaking']} operation(s) of this API document are gone from the project's own",
            {"source": evidence["source"], "tool": evidence["tool"], "count": evidence["breaking"], "breaking": evidence["breaking"],
             "changes": evidence["changes"],
             "breaking_changes": listed[:20], "provenance": "EXTERNAL_UNVERIFIED",
             "why": "a breaking change is a decision about the contract, not a failing test; which revisions the two documents "
                    "are is not verified"},
            severity="medium",
            recommendation="Confirm each change is intended; then deprecate before removing, bump the major version and tell "
                           "the consumers, or restore what the revision removed.")]
    if status not in _ADVICE:
        return []
    severity, recommendation = _ADVICE[status]
    who = evidence.get("consumer") or ", ".join(evidence.get("consumers") or []) or "a consumer"
    summary = f"{evidence['source']}: contract between {who} and {evidence.get('provider') or 'a provider'} is {status}"
    detail = {k: evidence.get(k) for k in ("source", "kind", "provider", "interactions", "failed", "pending_failed") if k in evidence}
    if evidence.get("results"):
        detail["mismatches"] = [f"{r['description']}: {m}" for r in evidence["results"] if not r["matched"] for m in r["mismatches"]][:5]
    if status == FAILED:
        return [Finding("CONTRACT_VERIFICATION_FAILED", summary, detail, severity=severity, recommendation=recommendation)]
    if status == EMPTY:
        return [Finding("CONTRACT_EMPTY", summary, detail, severity=severity, recommendation=recommendation)]
    if status == PENDING_FAILURES:
        return [Finding("CONTRACT_PENDING_FAILURES", summary, detail, severity=severity, recommendation=recommendation)]
    return [Finding("CONTRACT_NOT_VERIFIED", summary, detail, severity=severity, recommendation=recommendation)]
