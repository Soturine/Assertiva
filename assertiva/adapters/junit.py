"""Portable JUnit XML results: a fallback for runners without a native adapter.

It says "these test results exist", not "this framework is understood": JUnit XML has
no parameter identity, xfail/xpass, materialization, fixture graph, coverage or retry
semantics, so those stay unknown.
"""

from __future__ import annotations

import hashlib
import re
import xml.etree.ElementTree as ET
from pathlib import Path

from assertiva.adapters.portable_results import _scrub
from assertiva.candidate import StageStatus
from assertiva.failures import _frames
from assertiva.models import Outcome, RunEvidence, TestInvocation

MESSAGE_LIMIT = 1000
# Said of an imported report only: an adapter that ran the tool itself and read its JUnit output removes it.
PRODUCED_OUTSIDE = "results were produced outside Assertiva; the revision and environment they ran against are not verified"
FORMAT_LIMITS = [
    "JUnit XML has no parameter identity, xfail/xpass, retry or materialization semantics; those are unknown",
    "no coverage, fixture graph or declaration provenance is available from JUnit XML",
    PRODUCED_OUTSIDE,
    "JUnit XML names executed cases, not declarations: how many distinct tests were declared is unknown",
    "case durations are summed as accumulated test time; the real duration of a parallel run is shorter and is not in the report",
]
_PARAMS = re.compile(r"^(?P<base>.+?)(?P<params>\[.*\])$")
_OUTCOME_TAGS = (("failure", Outcome.FAILED), ("error", Outcome.ERROR), ("skipped", Outcome.SKIPPED))


def _float(value: str | None) -> float | None:
    try:
        return float(value) if value not in (None, "") else None
    except ValueError:
        return None


def _failure_text(node: ET.Element) -> str | None:
    """The `message` attribute, or the element's text when there is none. Writers split them differently: Node puts the
    short message in the attribute and the stack, with every file:line frame, in the text; keeping only the attribute
    leaves the failure without a location. So the text is added when it has frames the attribute does not."""
    # bounded before any pattern runs: a failure can carry megabytes of output, and the frame search is per position
    message = (node.get("message") or "").strip()[:MESSAGE_LIMIT]
    text = (node.text or "").strip()[:MESSAGE_LIMIT * 2]
    if not message or not text:
        combined = message or text
    elif _frames(text) and not _frames(message):
        combined = text if message in text else f"{message}\n{text}"
    else:
        combined = message
    if len(combined) > MESSAGE_LIMIT:  # cut at a line boundary: a frame cut in half reads as another file
        cut = combined.rfind("\n", 0, MESSAGE_LIMIT)
        combined = combined[:cut if cut > 0 else MESSAGE_LIMIT]
    return combined or None


def _status(case: ET.Element) -> Outcome | None:
    """What a case without a failure says in `status`. CTest writes a disabled test without `<skipped>`, and one whose
    program does not exist as skipped, although it fails the run; GoogleTest writes a disabled one as `notrun`."""
    status = (case.get("status") or "").lower()
    if case.find("failure") is not None or case.find("error") is not None or status not in ("notrun", "disabled"):
        return None
    skipped = case.find("skipped")
    lost = status == "notrun" and skipped is not None and re.match(r"Unable to find|Required Files Missing|Could not|Failed to start", skipped.get("message") or "", re.I)
    return Outcome.ERROR if lost else Outcome.SKIPPED


def _count(element: ET.Element, *names: str) -> int:
    """What an element says it counts; an absent or unreadable counter says nothing."""
    return sum(int(value) for name in names if (value := (element.get(name) or "").strip()).isdigit())


def _contradictions(root: ET.Element, run: RunEvidence) -> None:
    """A suite that counts a failure no case shows did not pass: the case was lost or never written. The counters are
    optional and include the nested suites, so what an inner suite already explained is not said again. A suite that
    counts more tests than it lists is only a limitation: some tools count assertions there."""

    def visit(element: ET.Element, prefix: str) -> tuple[int, int]:
        """(failures shown, failures only counted) of an element."""
        name = "/".join(filter(None, (prefix, element.get("name"))))
        shown = counted = 0
        for child in element:
            if child.tag in ("testsuite", "testsuites"):
                inner = visit(child, name)
                shown, counted = shown + inner[0], counted + inner[1]
            elif child.tag == "testcase":
                shown += len(child.findall("failure")) + len(child.findall("error"))
            elif child.tag in ("failure", "error"):
                shown += 1
        missing = _count(element, "failures", "errors") - shown - counted
        if missing > 0:
            run.collection_errors.append(_scrub(f"{name or 'the report'}: counts {missing} failure(s) or error(s) that no test case shows"))
            counted += missing
        return shown, counted

    visit(root, "")
    for suite in root.iter("testsuite"):
        cases = sum(1 for _ in suite.iter("testcase"))
        if cases and _count(suite, "tests") > cases:
            run.limitations.append(_scrub(f"{suite.get('name') or 'a suite'} counts {_count(suite, 'tests')} tests and lists {cases}: "
                                          "results may be missing, or the tool counts something else there"))
            break


def load_junit(path: str | Path) -> RunEvidence:
    path = Path(path)
    run = RunEvidence(adapter_id="junit-xml", mode="report", status=StageStatus.UNKNOWN, command=[f"read {path}"])
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError) as exc:
        run.status = StageStatus.BLOCKED
        run.limitations.append(f"JUnit XML could not be read: {exc}")
        return run
    run.limitations += FORMAT_LIMITS
    suites: list[dict] = []
    retried: list[str] = []
    risky: list[str] = []
    system_out = 0

    def visit(element: ET.Element, prefix: str, file: str | None = None) -> None:
        nonlocal system_out
        name = prefix
        file = element.get("file") or file  # a suite's file (Bruno) applies to its cases; a case's own wins
        if element.tag in ("testsuite", "testsuites") and element.get("name"):
            name = f"{prefix}/{element.get('name')}" if prefix else element.get("name")
        if element.tag == "testsuite":
            props = {p.get("name"): p.get("value") for p in element.findall("properties/property")}
            suites.append({"name": name, "package": element.get("package"), "timestamp": element.get("timestamp"), "properties": props,
                           "reported_time_s": _float(element.get("time"))})
        for child in element:
            if child.tag in ("testsuite", "testsuites"):
                visit(child, name, file)
            elif child.tag == "testcase":
                outcome, message = Outcome.PASSED, None
                for tag, state in _OUTCOME_TAGS:
                    node = child.find(tag)
                    if node is not None:
                        outcome = state
                        message = _failure_text(node)
                        if element.get("package") == "com.oasdiff":  # the change is in the text; the message is generic
                            message = (node.text or "").strip()[:MESSAGE_LIMIT] or message
                        break
                if outcome is Outcome.ERROR and (child.find("error").get("type") or "").endswith("\\RiskyTestError"):
                    # PHPUnit 8 and 9: a test it only calls risky, in a run it does not fail for that
                    outcome, message = Outcome.PASSED, None
                    risky.append(str(child.get("name")))
                if (state := _status(child)) is not None:
                    outcome, message = state, message or child.get("status")
                for stream in ("system-out", "system-err"):
                    system_out += sum(len(s.text or "") for s in child.findall(stream))
                case = "::".join(x for x in (child.get("classname"), child.get("name")) if x)
                invocation_id = f"{name}::{case}" if name else case
                # Surefire's rerun elements: a pass after failed attempts, or a failure in every attempt
                flaky = sum(1 for c in child if c.tag in ("flakyFailure", "flakyError"))
                reruns = sum(1 for c in child if c.tag in ("rerunFailure", "rerunError"))
                if flaky and outcome is Outcome.PASSED:
                    retried.append(invocation_id)
                    message = f"passed after {flaky + 1} attempts (earlier attempts failed)"
                elif reruns and outcome in (Outcome.FAILED, Outcome.ERROR):
                    message = f"failed in all {reruns + 1} attempts" + (f": {message}" if message else "")
                # Only a `name[params]` suffix says two cases share a declaration; anything else stays one case
                # whose declaration identity is unknown (the run says so).
                match = _PARAMS.match(invocation_id)
                run.invocations.append(
                    TestInvocation(
                        invocation_id=invocation_id, declaration_id=match.group("base") if match else invocation_id,
                        materialization_id=invocation_id, parameters_id=match.group("params")[1:-1] if match else None,
                        outcome=outcome, duration_s=_float(child.get("time")), message=message, attempts=(1 + flaky + reruns) if flaky or reruns else None,
                        source_paths=((child.get("file") or file),) if (child.get("file") or file) else (),
                    )
                )
            elif child.tag in ("error", "failure"):  # outside any test: a file that did not load, a failed hook (Busted)
                text = (_failure_text(child) or "error without a message").splitlines()[0]
                run.collection_errors.append(_scrub(f"{name}: {text}" if name else text))
            elif child.tag in ("system-out", "system-err"):
                system_out += len(child.text or "")

    visit(root, "")
    _contradictions(root, run)
    if retried:
        run.limitations.append("retried tests passed only after earlier failed attempts: " + ", ".join(retried[:5]))
    if risky:
        run.limitations.append(f"{len(risky)} test(s) are risky for PHPUnit (they made no assertion or broke a strict rule): {', '.join(risky[:5])}")
    run.metadata = {"source": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "suites": suites[:50],
                    "system_out_chars": system_out, "provenance": "EXTERNAL_UNVERIFIED", "declaration_identity": "UNKNOWN",
                    "reported_root_time_s": _float(root.get("time")) if root.tag == "testsuites" else None}
    outcomes = [inv.outcome for inv in run.invocations]
    if run.collection_errors or any(o in (Outcome.FAILED, Outcome.ERROR) for o in outcomes):
        run.status = StageStatus.FAIL
    elif not outcomes or all(o is Outcome.SKIPPED for o in outcomes):
        run.status = StageStatus.UNKNOWN
        run.limitations.append("the report contains no executed test cases")
    else:
        run.status = StageStatus.PASS
    # The real duration of the run is not in the format (suites may have run in parallel): never the sum of cases.
    run.wall_clock_s = None
    times = [inv.duration_s for inv in run.invocations if inv.duration_s is not None]
    run.metadata["cases_duration_sum_s"] = round(sum(times), 6) if times else None
    if suites and all(s["package"] == "com.oasdiff" for s in suites):  # an API document diff (contracts.py reads it)
        run.metadata["producer"] = "oasdiff"
    return run
