from __future__ import annotations

from dataclasses import dataclass, field, replace
from enum import Enum
from typing import Any


class VerificationKind(str, Enum):
    TEST = "TEST"
    LINT = "LINT"
    FORMAT = "FORMAT"
    STATIC_ANALYSIS = "STATIC_ANALYSIS"
    TYPECHECK = "TYPECHECK"
    COVERAGE = "COVERAGE"
    MUTATION = "MUTATION"
    BUILD = "BUILD"
    PACKAGE = "PACKAGE"
    MIGRATION = "MIGRATION"
    LOCALIZATION = "LOCALIZATION"
    SECURITY = "SECURITY"
    DEPENDENCY = "DEPENDENCY"
    CONTAINER = "CONTAINER"
    DEPLOY = "DEPLOY"
    CUSTOM = "CUSTOM"
    UNKNOWN = "UNKNOWN"


class VerificationOrigin(str, Enum):
    LOCAL = "LOCAL"
    HOOK = "HOOK"
    CI = "CI"
    BUILD = "BUILD"
    PACKAGE = "PACKAGE"
    DEPLOY = "DEPLOY"
    DECLARED = "DECLARED"
    UNKNOWN = "UNKNOWN"


class GateMode(str, Enum):
    BLOCKING = "BLOCKING"
    ADVISORY = "ADVISORY"
    ALLOWED_FAILURE = "ALLOWED_FAILURE"
    UNKNOWN = "UNKNOWN"


class SupportLevel(str, Enum):
    SUPPORTED = "SUPPORTED"
    UNSUPPORTED = "UNSUPPORTED"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True)
class VerificationCheck:
    check_id: str
    kind: VerificationKind
    origin: VerificationOrigin
    gate: GateMode = GateMode.UNKNOWN
    command: str | None = None
    tool: str | None = None
    scope: tuple[str, ...] = ()
    source: str | None = None
    adapter_id: str | None = None
    evidence_tier: str | None = None
    limitations: tuple[str, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class VerificationSurface:
    checks: list[VerificationCheck] = field(default_factory=list)

    def add(self, check: VerificationCheck) -> None:
        if any(existing.check_id == check.check_id for existing in self.checks):
            raise ValueError(f"duplicate verification check id: {check.check_id}")
        self.checks.append(check)

    def by_origin(self, origin: VerificationOrigin) -> list[VerificationCheck]:
        return [check for check in self.checks if check.origin is origin]

    def ids(self) -> set[str]:
        return {check.check_id for check in self.checks}


def discover_surface(root) -> VerificationSurface:
    """Run every surface adapter that supports the project."""
    from pathlib import Path

    from .adapters import surface_adapters

    surface = VerificationSurface()
    supported = [a for a in surface_adapters() if a.supports(Path(root)) is SupportLevel.SUPPORTED]
    for adapter in supported:
        for check in adapter.discover(Path(root)):
            surface.add(check)
    # Equivalence, not literal text: a step that runs a project script (`npm test`) is matched by the tool the
    # script runs. Only for matching: the step's own kind, and what may be executed, never change.
    resolvers = [a for a in supported if hasattr(a, "effective_tool")]
    for check in surface.checks:
        tool = next((t for a in resolvers if (t := a.effective_tool(Path(root), check))), None)
        if tool and tool != check.tool:
            check.metadata["effective_tool"] = tool
    # which declared project scripts a step runs, directly or through nested scripts (AXR-03): matching only
    scripted = [a for a in supported if hasattr(a, "invoked_scripts")]
    for check in surface.by_origin(VerificationOrigin.CI) + surface.by_origin(VerificationOrigin.HOOK):
        invoked = [s for a in scripted for s in a.invoked_scripts(Path(root), check)]
        if invoked:
            check.metadata["invokes_scripts"] = invoked
    _link_possible_runs(Path(root), surface)
    return surface


def _link_tokens(root, check: VerificationCheck) -> list[str]:
    """The project files a local check's command names (``node tests/js/ui.test.mjs`` -> that file): the only evidence
    accepted to tie the check to a script CI runs. Tool names alone are too common to tie anything."""
    import shlex

    try:
        tokens = shlex.split(check.command or "", posix=True)
    except ValueError:
        tokens = (check.command or "").split()
    out = []
    for token in tokens:
        rel = token.replace("\\", "/").removeprefix("./")
        if "/" not in rel and "." not in rel:
            continue
        path = (root / rel)
        try:
            if path.is_file() and root.resolve() in path.resolve().parents and rel not in out:
                out.append(rel)
        except OSError:
            continue
    return out


def _link_possible_runs(root, surface: "VerificationSurface") -> None:
    """CP-A (v1.0): a local check not run by name may still run inside a script CI reaches. It is POSSIBLY_COVERED only
    when that script names one of the project files the check's command names; an unrelated opaque step proves
    nothing and changes nothing. Read statically; nothing runs."""
    from .ci import reached_scripts, script_literals

    delivery = surface.by_origin(VerificationOrigin.CI)
    reached = {ci.check_id: [(r, script_literals(r["script"], r["text"])) for r in reached_scripts(root, ci)] for ci in delivery}
    for local in surface.by_origin(VerificationOrigin.HOOK) + surface.by_origin(VerificationOrigin.LOCAL):
        tokens = _link_tokens(root, local)
        links = []
        for ci in delivery if tokens else ():
            for entry, words in reached[ci.check_id]:
                hit = next((t for t in tokens if t in words), None)
                if hit:
                    links.append({"ci": ci.check_id, "via_package_script": entry["via"], "script": entry["script"],
                                  "command": entry["command"], "matched": hit})
        if links:
            local.metadata["possibly_run_by"] = links[:5]


def _tool(check: VerificationCheck) -> str | None:
    return check.metadata.get("effective_tool") or check.tool


def _covers(delivery: VerificationCheck, local: VerificationCheck) -> bool:
    if _tool(local) and _tool(delivery) == _tool(local):
        return True
    script = local.metadata.get("script")  # a project script the step runs, by name or through another script
    if script and script in (delivery.metadata.get("invokes_scripts") or []):
        return True
    runs = delivery.metadata.get("runs_hooks") or []
    return "*" in runs or local.metadata.get("hook_id") in runs


_STATES_A_CHECK = frozenset("test tests spec specs e2e check checks verify verification validate validation lint audit security qa coverage "
                            "typecheck assert smoke regression conformance".split())


def _stated_as_check(check: VerificationCheck) -> bool:
    """Whether an unclassified local check is one by what the project says: a hook, a declared gate, a check whose command
    could not be read, or a script whose name or command has a word for verifying (`test:security`, `typeCheck`,
    `node tests/js/ui.test.mjs`). A word can only keep the gap high; the absence of one proves nothing (issue #50)."""
    import re

    if check.origin is not VerificationOrigin.LOCAL or check.metadata.get("declared_gate") or not check.command:
        return True
    text = f"{check.metadata.get('script') or ''} {check.command}"
    words = re.findall(r"[a-z0-9]+", text.lower()) + re.findall(r"[a-z0-9]+", re.sub(r"(?<=[a-z])(?=[A-Z])", " ", text).lower())
    return not _STATES_A_CHECK.isdisjoint(words)


def surface_findings(surface: VerificationSurface) -> list:
    """Generic parity findings: local/declared checks versus delivery (CI) checks."""
    from .models import Finding

    findings: list = []
    delivery = surface.by_origin(VerificationOrigin.CI)
    local = [c for c in surface.by_origin(VerificationOrigin.HOOK) + surface.by_origin(VerificationOrigin.LOCAL)
             if not c.metadata.get("declared_by")]  # a declared gate's runs are part of that gate, not more checks
    if not delivery:
        findings.append(
            Finding(
                "NO_DELIVERY_PIPELINE_OBSERVED",
                "No CI/CD configuration was recognized. Delivery-path verification is UNKNOWN, not absent.",
                {"recognized_local_checks": len(local)},
            )
        )
        return findings
    from .adapters.package_scripts import repeated_scripts  # adapter knowledge: how scripts call each other

    repeated = repeated_scripts(surface.checks, delivery)
    if repeated:
        findings.append(Finding(
            "NESTED_SCRIPT_REPETITION",
            "CI invokes package scripts that run the same script more than once through nested scripts; the repeats add cost, not distinct evidence.",
            {"repeated": repeated, "basis": "DECLARED: package.json scripts and CI steps, not execution",
             "scope": "within one workflow file; steps of different workflows may run on different events and are not compared"},
            severity="info"))
    masked = []
    for check in delivery:
        ignored = any(i.get("status_ignored") and i.get("kind") == VerificationKind.TEST.value for i in check.metadata.get("invocations") or [])
        how = ("`|| true` (or an equivalent) after the test command" if ignored
               else "a pipe in a shell without pipefail" if check.metadata.get("status_masked_by_pipe") else None)  # adapter-decided
        if how:
            masked.append({"check": check.check_id, "source": check.source, "command": check.command, "how": how})
    if masked:
        findings.append(Finding(
            "CI_TEST_STATUS_MASKED",
            "A CI step runs tests in a way that discards their exit status; the step can pass while tests fail.",
            {"count": len(masked), "steps": masked[:20], "basis": "DECLARED: the step's shell and command, not a run"},
            severity="medium",
            recommendation="Let the test command's status fail the step: drop `|| true`, set pipefail (an explicit bash shell or "
                           "`set -o pipefail`), or stop piping the runner's output."))
    uncovered = [check for check in local if not any(_covers(ci, check) for ci in delivery)]
    # one state per check (CP-A): COVERED (run by tool identity or by script name), POSSIBLY_COVERED (a script CI
    # reaches names a file the check's command runs: a traceable chain, INFERRED), NOT_OBSERVED (no link). An opaque
    # CI step without such a link is listed for the reader and never changes a check's state or the severity.
    possible = [check for check in uncovered if check.metadata.get("possibly_run_by")]
    missing = [check.check_id for check in uncovered if not check.metadata.get("possibly_run_by")]
    opaque = [ci.check_id for ci in delivery if ci.kind is VerificationKind.UNKNOWN and ci.command]
    # said, not subtracted: a script nobody classified may be a generator or a real check, so the gap keeps it (#50)
    unclassified = [c.check_id for c in uncovered if c.kind is VerificationKind.UNKNOWN and c.check_id in missing]
    # one recognized or stated check is enough for the default (high); only a gap of nothing but opaque scripts is medium
    opaque_only = not any(c.check_id in missing and (c.kind is not VerificationKind.UNKNOWN or _stated_as_check(c)) for c in uncovered)
    if missing:
        findings.append(
            Finding(
                "LOCAL_CHECK_NOT_OBSERVED_IN_CI",
                "Local/hook checks were not observed in CI; a green pipeline does not cover them.",
                {"checks": missing, "state": "NOT_OBSERVED",
                 "matching": "by tool identity, CI hook runner, script name, or a project file a CI-reached script names; "
                             "renamed tools may be missed",
                 **({"unlinked_opaque_ci_steps": opaque[:20],
                     "opaque_note": "CI also runs commands nothing classifies; none of them names a file these checks run, "
                                    "so they are not counted as coverage and do not change the severity"} if opaque else {}),
                 **({"unclassified": unclassified,
                     "unclassified_note": "nothing recognizes what these run (UNCLASSIFIED_VERIFICATION); they may not be "
                                          "checks at all, so confirm before adding them to CI"} if unclassified else {})},
            )
        )
        if opaque_only:  # the same finding in its weaker form (report_i18n.VARIANTS holds its texts)
            gap = findings.pop()
            findings.append(replace(
                gap, severity="medium",
                summary="Local scripts nothing classifies were not observed in CI; they may or may not be checks.",
                recommendation="Say what each script does: run the ones that verify something in CI, by name; a generator or a data "
                               "loader needs nothing.",
                evidence={**gap.evidence, "severity_basis": "medium, not high: every entry is an unclassified script, and neither its "
                                                            "name nor its command says it verifies something"}))
    if possible:
        findings.append(
            Finding(
                "LOCAL_CHECK_POSSIBLY_RUN_BY_CI_SCRIPT",
                "Local checks are not run by name in CI, but a script CI runs names the files they run; coverage is possible, not shown.",
                {"count": len(possible),
                 "checks": [{"check": check.check_id, "state": "POSSIBLY_COVERED", "matched": check.metadata["possibly_run_by"][0]["matched"],
                             "chain": [{k: v for k, v in link.items() if k != "matched"} for link in check.metadata["possibly_run_by"]],
                             "basis": "INFERRED: the script's source names the file; whether, how and with which arguments it "
                                      "runs it is not interpreted"} for check in possible],
                 "basis": "STATIC reading of the CI step, package.json and the reached scripts; nothing was run"},
                severity="medium",
                recommendation="Confirm that the CI script really runs these checks (its log or a run of the step), or run them in CI by name.",
            )
        )
    if local:
        ci_only = [
            check.command or check.tool or check.check_id
            for check in delivery
            if check.kind is not VerificationKind.UNKNOWN or check.command
            if not any(_tool(check) == _tool(item) or _covers(check, item) for item in local) and not check.metadata.get("runs_hooks")
        ]
        if ci_only:
            findings.append(
                Finding(
                    "CI_ONLY_CHECK",
                    "CI runs checks no discovered local hook declares; local green is weaker than pipeline green.",
                    {"checks": ci_only},
                )
            )
    unknown = [check.check_id for check in surface.checks if check.kind is VerificationKind.UNKNOWN]
    if unknown:
        findings.append(
            Finding(
                "UNCLASSIFIED_VERIFICATION",
                "Some checks could not be classified; they are preserved as UNKNOWN rather than guessed.",
                {"checks": unknown},
            )
        )
    return findings


# --- delivery intelligence: matrix visibility and artifact lineage (declared evidence) ----------

_OS_FAMILY = (("windows", "windows"), ("macos", "macos"), ("mac", "macos"), ("ubuntu", "linux"), ("linux", "linux"),
              ("debian", "linux"), ("alpine", "linux"), ("centos", "linux"), ("fedora", "linux"))


def _merge(target: dict[str, list[str]], values: dict | None) -> None:
    for dim, items in (values or {}).items():
        for item in items:
            if item not in target.setdefault(dim, []):
                target[dim].append(item)


def delivery_matrix(surface: VerificationSurface, runner_adapters=()) -> dict[str, list[str]]:
    """Dimension -> values CI configuration states it runs (matrices, images, runner selections)."""
    covered: dict[str, list[str]] = {}
    for check in surface.by_origin(VerificationOrigin.CI):
        _merge(covered, check.metadata.get("matrix_values"))
        for adapter in runner_adapters:
            if hasattr(adapter, "ci_matrix_values"):
                _merge(covered, adapter.ci_matrix_values(check))
    return covered


def _value_covered(value: str, ci_values: list[str]) -> bool:
    value = str(value).lower()
    return any(ci == "*" or ci.lower() == value or ci.lower().startswith(value + ".") for ci in ci_values)


def matrix_findings(surface: VerificationSurface, declared: dict[str, dict], covered: dict[str, list[str]]) -> list:
    """Declared runtimes/targets versus what CI configuration selects. Gaps are findings, never a score."""
    from .models import Finding

    if not surface.by_origin(VerificationOrigin.CI):
        return []
    findings = []
    for dim, info in sorted(declared.items()):
        ci_values = covered.get(dim, [])
        if not ci_values:
            findings.append(Finding("MATRIX_UNVERIFIED", f"The project declares {dim} {', '.join(info['values'])} but no CI job states which {dim} it runs.",
                                    {"dimension": dim, "declared": info["values"], "source": info["source"]}))
            continue
        missing = [v for v in info["values"] if not _value_covered(v, ci_values)]
        if missing:
            findings.append(Finding("MATRIX_GAP", f"Declared {dim} {', '.join(missing)} is not selected by any CI job.",
                                    {"dimension": dim, "missing": missing, "ci": ci_values, "source": info["source"]}))
    families = {next((fam for key, fam in _OS_FAMILY if key in value.lower()), value.lower()) for value in covered.get("os", [])}
    if len(families) == 1 and not any("$" in value for value in covered.get("os", [])):
        findings.append(Finding("CI_SINGLE_OS", f"Every CI job that states an operating system runs on {families.pop()}; others are not evidenced.",
                                {"os": covered["os"]}, severity="info"))
    return findings


def _build_label(artifact) -> str:
    """What the build was, not what was requested: a disposable copy always; build isolation only when the
    environment did not override it (VozNativa dogfood, 2026-11-18). The adapter records the override."""
    env = getattr(artifact, "environment", None) or {}
    if env.get("build_isolation_env"):
        return f"build by Assertiva in a disposable copy; isolation overridden by the environment ({env['build_isolation_env']})"
    return "isolated build by Assertiva" if env.get("build_isolation", True) else "build by Assertiva in a disposable copy, without isolation"


def artifact_lineage(surface: VerificationSurface, artifacts, delivered: dict[str, list[tuple[str, str]]], revision: str | None) -> tuple[list, list]:
    """SOURCE REVISION -> BUILD -> ARTIFACT -> TESTED -> PUBLISHED -> DEPLOYED, only as far as evidence goes."""
    from .models import Finding

    ci = surface.by_origin(VerificationOrigin.CI)
    deliveries = [c for c in ci if c.kind is VerificationKind.DEPLOY or (c.metadata.get("lifecycle") or {}).get("deploys")]
    findings, lineage = [], []
    for artifact in artifacts:
        candidates = delivered.get(artifact.artifact or "", [])
        lineage.append({
            "source_revision": revision, "build": _build_label(artifact), "artifact": artifact.artifact, "sha256": artifact.sha256,
            "tested": artifact.status.value,
            "published": [c.check_id for c in deliveries if c.kind is VerificationKind.DEPLOY] or "NOT_DECLARED",
            "deployed": [c.check_id for c in deliveries if c.metadata.get("environment")] or "NOT_DECLARED",
            "delivered_candidates": [{"path": path, "sha256": sha} for path, sha in candidates],
        })
        differing = [path for path, sha in candidates if artifact.sha256 and sha != artifact.sha256]
        if differing:
            findings.append(Finding("TESTED_ARTIFACT_DIFFERS_FROM_DELIVERED",
                                    "An artifact with the tested artifact's name has different bytes; it is not the one Assertiva qualified.",
                                    {"tested": artifact.artifact, "tested_sha256": artifact.sha256, "differs": differing}))
    jobs: dict[str, list[VerificationCheck]] = {}
    for check in ci:
        jobs.setdefault(check.source or check.check_id, []).append(check)
    for job, checks in sorted(jobs.items()):
        publishes = [c for c in checks if c.kind is VerificationKind.DEPLOY]
        builds = [c for c in checks if c.kind in (VerificationKind.BUILD, VerificationKind.PACKAGE)]
        if publishes and builds and not any(c.kind is VerificationKind.TEST for c in checks):
            findings.append(Finding("PUBLISHED_ARTIFACT_NOT_QUALIFIED",
                                    "A CI job builds and publishes an artifact without running tests in that job.",
                                    {"job": job, "build": [c.command for c in builds], "publish": [c.command for c in publishes]}))
    if deliveries:
        findings.append(Finding("ARTIFACT_LINEAGE_UNKNOWN",
                                "Delivery steps are declared, but no evidence ties the published or deployed bytes to a tested artifact.",
                                {"count": len(deliveries), "deliveries": [c.command or c.tool or c.check_id for c in deliveries][:10]}))
    return lineage, findings
