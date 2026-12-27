"""Portable test results in and out: CTRF JSON, Allure result directories and Inso run reports in; CTRF JSON out.

Like JUnit XML, they say "these results exist", not "this framework is understood". What each format carries is kept:
CTRF's per-attempt retries and flaky flag, Allure's declaration (``testCaseId``) apart from each parameterized
invocation (``historyId``) and its retries (repeated results of one invocation, first outcome kept). Host names,
threads, absolute paths and environment variables in the results are never copied into Assertiva's evidence.

An Inso run report (``inso run collection --output FILE``) holds one execution per request and iteration, each with its
script tests (``testCase``, ``status``, ``errorMessage``); only names, outcomes and messages are read: the request,
response, environment and proxy it may also carry (``--includeFullData``) are never copied.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from assertiva.candidate import StageStatus
from assertiva.models import Outcome, RunEvidence, TestInvocation

MESSAGE_LIMIT = 1000
_LIMITS = [
    "results were produced outside Assertiva; the revision and environment they ran against are not verified",
    "no coverage, fixture graph or declaration provenance is available from portable results",
]
_CTRF = {"passed": Outcome.PASSED, "failed": Outcome.FAILED, "skipped": Outcome.SKIPPED, "pending": Outcome.SKIPPED}
_ALLURE = {"passed": Outcome.PASSED, "failed": Outcome.FAILED, "broken": Outcome.ERROR, "skipped": Outcome.SKIPPED}
_ABSOLUTE = re.compile(r"(?:[A-Za-z]:[\\/]|/(?:home|Users|root|tmp|var|private)/)[^\s'\"]*")


def _scrub(text) -> str | None:
    """A message without absolute paths (they name users and machines), bounded."""
    if not text:
        return None
    return _ABSOLUTE.sub("<path>", str(text))[:MESSAGE_LIMIT]


def _status(run: RunEvidence) -> RunEvidence:
    """FAIL when a test failed; PASS only when every result is known and some test ran; otherwise UNKNOWN (an empty
    report, only skipped or not-run tests, or a result whose status is unknown, which could hide a failure)."""
    outcomes = [inv.outcome for inv in run.invocations]
    unknown = sum(o is None for o in outcomes)
    if any(o in (Outcome.FAILED, Outcome.ERROR) for o in outcomes):
        run.status = StageStatus.FAIL
    elif not outcomes or (not unknown and all(o in (Outcome.SKIPPED, Outcome.NOT_RUN) for o in outcomes)):
        run.status = StageStatus.UNKNOWN
        run.limitations.append("no test was executed; this is not evidence of a passing suite")
    elif unknown:
        run.status = StageStatus.UNKNOWN
        run.limitations.append(f"{unknown} result(s) have an unknown status; the run is not a pass while they are unknown")
    else:
        run.status = StageStatus.PASS
    return run


def load_ctrf(path: str | Path) -> RunEvidence:
    path = Path(path)
    run = RunEvidence(adapter_id="ctrf", mode="report", status=StageStatus.UNKNOWN, command=[f"read {path}"], limitations=list(_LIMITS))
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        results = data["results"]
        tool = results.get("tool") or {}
        run.metadata = {"format": f"CTRF {data.get('specVersion') or ''}".strip(), "tool": tool.get("name"), "tool_version": tool.get("version")}
        for test in results.get("tests") or []:
            raw = str(test.get("status"))
            outcome = _CTRF.get(raw)
            name = str(test["name"])
            source = str(test.get("filePath") or "").replace("\\", "/") or None
            attempts = 1 + int(test.get("retries") or 0)
            first = (test.get("retryAttempts") or [None])[0]
            message = test.get("message") or (first or {}).get("message") if outcome is not Outcome.PASSED else None
            run.invocations.append(TestInvocation(
                invocation_id=name, declaration_id=re.sub(r"\[.*\]$", "", name), materialization_id=name,
                parameters_id=(re.search(r"\[(.*)\]$", name) or [None, None])[1], outcome=outcome,
                duration_s=(test.get("duration") or 0) / 1000.0, message=_scrub(message), source_paths=(source,) if source else (),
                attempts=attempts if attempts > 1 else None,
                markers=("flaky",) if test.get("flaky") else (),
            ))
            if outcome is None:
                run.limitations.append(f"{name}: CTRF status {raw!r} has no outcome here; it stays unknown")
        if any(inv.attempts for inv in run.invocations):
            run.limitations.append("retried tests keep their final status; earlier attempts are counted, and a pass after "
                                   "failed attempts is flaky, not a clean pass")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        run.status, run.limitations = StageStatus.BLOCKED, [f"CTRF report could not be read: {type(exc).__name__}: {exc}"[:300]]
        return run
    return _status(run)


def load_allure(directory: str | Path) -> RunEvidence:
    directory = Path(directory)
    run = RunEvidence(adapter_id="allure", mode="report", status=StageStatus.UNKNOWN, command=[f"read {directory}"],
                      limitations=[*_LIMITS, "an Allure result directory keeps only the results written to it; a partial "
                                              "directory cannot show which tests did not run"])
    try:
        results = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(directory.glob("*-result.json"))]
    except (OSError, ValueError) as exc:
        run.status, run.limitations = StageStatus.BLOCKED, [f"Allure results could not be read: {exc}"[:300]]
        return run
    by_invocation: dict[str, list[dict]] = {}
    for result in results:
        key = str(result.get("historyId") or result.get("fullName") or result.get("uuid"))
        by_invocation.setdefault(key, []).append(result)
    for key, attempts in by_invocation.items():
        attempts.sort(key=lambda r: r.get("start") or 0)
        final, first = attempts[-1], attempts[0]
        labels = {label.get("name"): label.get("value") for label in final.get("labels") or []}
        params = [f"{p.get('name')}={p.get('value')}" for p in final.get("parameters") or []]
        declaration = str(final.get("fullName") or final.get("name"))
        outcome = _ALLURE.get(str(final.get("status")))
        failing = next((a for a in attempts if a.get("status") in ("failed", "broken")), None)
        message = (failing or {}).get("statusDetails", {}).get("message") if failing else None
        start, stop = final.get("start"), final.get("stop")
        run.invocations.append(TestInvocation(
            invocation_id=declaration + (f"[{','.join(params)}]" if params else ""), declaration_id=declaration,
            materialization_id=str(final.get("testCaseId") or declaration), parameters_id=",".join(params) or None,
            outcome=outcome, duration_s=(stop - start) / 1000.0 if start and stop else None, message=_scrub(message),
            markers=tuple(f"{k}:{v}" for k, v in sorted(labels.items()) if k in ("suite", "parentSuite", "package", "framework", "tag")),
            attempts=len(attempts) if len(attempts) > 1 else None,
        ))
        if outcome is None:
            run.limitations.append(f"{declaration}: Allure status {final.get('status')!r} has no outcome here; it stays unknown")
        if first is not final and first.get("status") in ("failed", "broken") and outcome is Outcome.PASSED:
            run.metadata.setdefault("flaky", []).append(declaration)
    run.metadata.update({"format": "Allure results", "framework": next((labels.get("framework") for labels in
                         ({l.get("name"): l.get("value") for l in r.get("labels") or []} for r in results) if labels.get("framework")), None)})
    return _status(run)


_INSO = {"passed": Outcome.PASSED, "failed": Outcome.FAILED, "skipped": Outcome.SKIPPED}


def _is_inso(data) -> bool:
    return isinstance(data, dict) and isinstance(data.get("executions"), list) and isinstance(data.get("stats"), dict)


def load_inso(path: str | Path, data: dict | None = None) -> RunEvidence:
    """An Inso run report: one invocation per script test, `collection/request::testCase` (`[iteration=N]` when the run
    repeated), as Newman's suites are named, so the Insomnia file declaring the request can be found."""
    path = Path(path)
    run = RunEvidence(adapter_id="inso", mode="report", status=StageStatus.UNKNOWN, command=[f"read {path}"], limitations=list(_LIMITS))
    try:
        data = data if data is not None else json.loads(path.read_text(encoding="utf-8"))
        collection = str((data.get("collection") or {}).get("name") or "")
        repeated = int(data.get("iterationCount") or (data.get("stats", {}).get("iterations") or {}).get("total") or 1) > 1
        untested = 0
        for execution in data["executions"]:
            request = str((execution.get("request") or {}).get("name") or "")
            tests = execution.get("tests") or []
            untested += not tests
            iteration = execution.get("iteration")
            for test in tests:
                declaration = f"{collection}/{request}::{test.get('testCase')}" if collection else f"{request}::{test.get('testCase')}"
                params = f"iteration={iteration}" if repeated and iteration is not None else None
                raw = str(test.get("status"))
                outcome = _INSO.get(raw)
                run.invocations.append(TestInvocation(
                    invocation_id=declaration + (f"[{params}]" if params else ""), declaration_id=declaration,
                    materialization_id=declaration, parameters_id=params, outcome=outcome,
                    duration_s=(test.get("executionTime") or 0) / 1000.0,
                    message=_scrub(test.get("errorMessage")) if outcome is not Outcome.PASSED else None))
                if outcome is None:
                    run.limitations.append(f"{declaration}: Inso status {raw!r} has no outcome here; it stays unknown")
        if untested:
            run.limitations.append(f"{untested} request execution(s) ran no script test: their responses were checked by nothing")
        if data.get("error"):
            run.collection_errors.append(f"inso run: {_scrub(data['error'])[:200]}")
        run.metadata = {"format": "Inso run report", "collection": collection or None, "stats": data.get("stats")}
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        run.status, run.limitations = StageStatus.BLOCKED, [f"Inso report could not be read: {type(exc).__name__}: {exc}"[:300]]
        return run
    run = _status(run)
    if run.collection_errors:  # the run stopped (Inso exits non-zero): never a pass, whatever the tests before it said
        run.status = StageStatus.FAIL
        run.limitations.append("the Inso run stopped with an error: the requests after it did not run")
    return run


def load_results(path: str | Path) -> RunEvidence:
    """Portable results by their shape: an Allure result directory, an Inso run report, a CTRF JSON file, a TRX file (.NET), or JUnit XML."""
    from assertiva.adapters.dotnet_test import load_trx
    from assertiva.adapters.junit import load_junit

    path = Path(path)
    if path.is_dir():  # one run per path: a directory that is not Allure results is read with load_result_paths
        return load_allure(path)
    try:
        head = path.read_text(encoding="utf-8", errors="replace")[:4096].lstrip()
    except OSError:
        head = ""
    if head.startswith("{") and '"executions"' in path.read_text(encoding="utf-8", errors="replace"):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            data = None
        if _is_inso(data):
            return load_inso(path, data)
    if head.startswith("{") and '"results"' in head:
        return load_ctrf(path)
    if "<TestRun" in head:
        return load_trx(path)
    return load_junit(path)


_RESULT_SUFFIXES = (".xml", ".json", ".trx")


def load_result_paths(path: str | Path) -> list[RunEvidence]:
    """Every result a path holds, one run per result file (DG12-05). A file is read by its shape; an Allure result
    directory (``*-result.json``) is one run; any other directory is walked, and each file it holds is parsed, rejected
    with its reason or listed as unrecognized. An empty directory is an UNKNOWN run that says so, never a silent pass."""
    path = Path(path)
    if not path.is_dir():
        return [load_results(path)]
    if any(path.glob("*-result.json")):
        return [load_allure(path)]
    files = sorted(p for p in path.rglob("*") if p.is_file())
    candidates = [p for p in files if p.suffix.lower() in _RESULT_SUFFIXES]
    unrecognized = [p.relative_to(path).as_posix() for p in files if p not in candidates]
    runs: list[RunEvidence] = []
    for file in candidates:
        run = load_results(file)
        run.metadata["ingested_from"] = {"directory": path.name, "file": file.relative_to(path).as_posix()}
        runs.append(run)
    summary = {"discovered": len(files), "parsed": sum(r.status is not StageStatus.BLOCKED for r in runs),
               "rejected": [r.metadata["ingested_from"]["file"] for r in runs if r.status is StageStatus.BLOCKED],
               "unrecognized": unrecognized}
    if not runs:
        empty = RunEvidence(adapter_id="test-results", mode="report", status=StageStatus.UNKNOWN, command=[f"read {path}"],
                            limitations=[*_LIMITS, f"no test result file (JUnit XML, TRX, CTRF JSON, Allure results) in this directory; "
                                                   f"{len(files)} other file(s): this is not evidence of a passing suite"])
        empty.metadata["ingested_from"] = {"directory": path.name, "file": None}
        runs = [empty]
    runs[0].metadata["ingested_from"]["directory_summary"] = summary
    return runs


_TO_CTRF = {Outcome.PASSED: "passed", Outcome.FAILED: "failed", Outcome.ERROR: "failed", Outcome.SKIPPED: "skipped",
            Outcome.XFAILED: "passed", Outcome.XPASSED: "failed", Outcome.NOT_RUN: "other"}


def to_ctrf(runs: list[RunEvidence], tool: str, generated_by: str) -> dict:
    """CTRF 1.0 JSON for Assertiva's executed runs: one test per invocation with its first-attempt outcome and duration.
    Outcomes CTRF lacks keep their native value in ``rawStatus`` (an expected failure is a pass there, an unexpected
    pass a failure, as their runners report them); unknown outcomes are ``other``."""
    tests = []
    for run in runs:
        for inv in run.invocations:
            status = _TO_CTRF.get(inv.outcome, "other")
            entry = {"name": inv.invocation_id, "status": status, "duration": round((inv.duration_s or 0) * 1000)}
            if inv.outcome is not None and inv.outcome.value.lower() != status:
                entry["rawStatus"] = inv.outcome.value
            if inv.message and status in ("failed", "other"):
                entry["message"] = inv.message[:MESSAGE_LIMIT]
            if inv.source_paths:
                entry["filePath"] = inv.source_paths[0]
            if inv.attempts and inv.attempts > 1:
                entry["retries"] = inv.attempts - 1
            if inv.parameters_id:
                entry["parameters"] = {"id": inv.parameters_id}
            entry["extra"] = {"runner": run.adapter_id, "declaration": inv.declaration_id}
            tests.append(entry)
    counts = {k: sum(t["status"] == k for t in tests) for k in ("passed", "failed", "skipped", "pending", "other")}
    return {"reportFormat": "CTRF", "specVersion": "1.0.0", "generatedBy": generated_by,
            "results": {"tool": {"name": tool}, "summary": {"tests": len(tests), **counts, "start": 0, "stop": 0}, "tests": tests}}


def relative_identities(runs: list[RunEvidence], root: str | Path, by_name: dict[str, str] | None = None,
                        by_case: dict[str, str] | None = None, by_adapter: dict[str, dict[str, str]] | None = None) -> list[RunEvidence]:
    """Imported test identities tied to the audited project's files, without the machine's paths.

    - An identity, or its part before `::`, that is an absolute path inside the project becomes relative to it (posix)
      and the invocation's source path. Hurl's JUnit report names each test by the absolute path of its file, which
      carried the local profile into the report and matched no test file read from the source (Q-API-02).
    - A reported source file (JUnit `file`, on the case or its suite) is kept when it names a project file; one relative
      to something else (Bruno writes it relative to the collection) is resolved to the single project file ending
      with that path; an ambiguous or unknown one is dropped, never guessed.
    - ``by_name`` maps an identity prefix to the file that declares it (Newman reports `collection/request` and no
      file; the Postman reader knows which collection declares that request).
    - ``by_adapter`` replaces ``by_name`` for the runs one adapter read: an Inso report names requests as Newman does,
      but only an Insomnia file can declare them (a Postman collection mirroring it must not make the name ambiguous).
    - A TRX report names each test by its class: the identity becomes the one the C# files give it.
    - Busted names each test by its file and line (`spec/cart_spec.lua:3`): the identity becomes `<file>::<name>`, as the
      files are read, when a single project file can be meant.
    - ``by_case`` maps a case name to the file that declares it (Schemathesis names each case `METHOD /path`, the
      operation of the API document it was generated from, and reports no file).
    Anything else (a relative id, a path outside the project, a CI runner's checkout) is kept as reported.
    """
    import os
    from dataclasses import replace
    from functools import lru_cache

    from assertiva.sanitize import _under

    from .busted import identify, reported_file
    from .dotnet_test import tie_to_files

    root = Path(root)
    runs = [tie_to_files(run, root) if run.adapter_id == "trx" else run for run in runs]
    files: list[str] | None = None

    def project_files() -> list[str]:
        nonlocal files
        if files is None:
            files = []
            for current, dirs, names in os.walk(root):
                dirs[:] = [d for d in dirs if not d.startswith(".") and d not in ("node_modules", "__pycache__", "venv", "build", "dist", "target")]
                files += [(Path(current) / n).relative_to(root).as_posix() for n in names]
        return files

    def rel(value: str) -> str:
        head, sep, tail = value.partition("::")
        if not head or not Path(head).is_absolute():
            return value
        inside = _under(Path(head), root)
        return value if not inside else inside + sep + tail

    def source(path: str) -> str | None:
        if Path(path).is_absolute():
            return _under(Path(path), root) or None
        path = path.replace("\\", "/").lstrip("./")
        if (root / path).is_file():
            return path
        matches = [f for f in project_files() if f == path or f.endswith("/" + path)]
        return matches[0] if len(matches) == 1 else None

    spec_file = lru_cache(maxsize=None)(lambda reported: reported_file(reported, project_files()))
    out = []
    for run in runs:
        run = replace(run)
        identify(run, spec_file)
        names = (by_adapter or {}).get(run.adapter_id, by_name)
        invocations = []
        for inv in run.invocations:
            ids = {name: rel(getattr(inv, name)) for name in ("invocation_id", "declaration_id", "materialization_id")}
            paths = tuple(dict.fromkeys(p for p in (source(p) for p in inv.source_paths) if p))
            if not paths:
                head = ids["declaration_id"].partition("::")[0]
                if ids["declaration_id"] != inv.declaration_id and (root / head).is_file():
                    paths = (head,)
                elif names:
                    paths = tuple(f for prefix, f in names.items() if inv.declaration_id.startswith(prefix + "::"))[:1]
                if not paths and by_case and inv.declaration_id.rpartition("::")[2] in by_case:
                    paths = (by_case[inv.declaration_id.rpartition("::")[2]],)
            if ids == {name: getattr(inv, name) for name in ids} and paths == inv.source_paths:
                invocations.append(inv)
            else:
                invocations.append(replace(inv, **ids, source_paths=paths))
        out.append(replace(run, invocations=invocations))
    return out
