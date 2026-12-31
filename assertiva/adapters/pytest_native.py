"""Native pytest adapter: collection and execution evidence from pytest itself.

Runs the project's own pytest in a subprocess with a small recording plugin. Native
collection is authoritative for the runnable set; static AST inventory stays useful
for provenance but is a different, weaker kind of evidence.

Running native collection imports project code. Callers decide whether execution is
permitted and must run it inside a disposable copy, never in the original project.
"""

from __future__ import annotations

import json
import os
import re
import sys
import tempfile
from pathlib import Path

from assertiva.candidate import StageStatus
from assertiva.models import Outcome, RunEvidence, TestInvocation
from assertiva.process import execution_refusal, module_available, run_command
from assertiva.verification import SupportLevel

from .base import AdapterCapability
from .python_discovery import python_runners
from .python_static import PythonStatic, copy_identity_module, measured_coverage, session_facts

_PLUGIN_MODULE = "assertiva_pytest_evidence"
_PLUGIN_SOURCE = Path(__file__).with_name("_pytest_evidence_plugin.py")
_CONFIG_MARKERS = ("pytest.ini", "conftest.py")
_COSMETIC = {"-q", "-qq", "-v", "-vv", "-vvv", "-s", "-ra", "-rA", "-rN", "--quiet", "--verbose", "--disable-warnings", "--no-header"}
_COSMETIC_PREFIXES = ("--tb=", "--color=", "--junitxml=", "--junit-xml=", "--durations=", "--basetemp=")
_REPORT_OPTIONS = {"--junitxml", "--junit-xml", "--html", "--cov-report", "--result-log", "--report-log"}
_SECTION_MARKERS = {"pyproject.toml": "[tool.pytest", "setup.cfg": "[tool:pytest]", "tox.ini": "[pytest]"}


def _configured(folder: Path) -> str | None:
    """The file of ``folder`` pytest would read its configuration from."""
    if (folder / "pytest.ini").is_file():
        return "pytest.ini"
    return next((name for name, marker in _SECTION_MARKERS.items() if (folder / name).is_file()
                 and marker in (folder / name).read_text(encoding="utf-8", errors="replace")), None)


def nested_configurations(root: Path) -> list[str]:
    """Configurations of pytest in subfolders that hold tests: pytest reads only one, and from the root it is not theirs."""
    from assertiva.kinds_of_test import is_aside

    from .native_run import folders_with

    names, found = {"pytest.ini", *_SECTION_MARKERS}, []
    for folder in folders_with(root, names.__contains__):
        if folder and not is_aside(f"{folder}/x") and (name := _configured(root / folder)) and folders_with(root / folder, re.compile(r"^test_.*\.py$|_test\.py$").search):
            found.append(f"{folder}/{name}")
    return found


def _declaration(item: dict) -> tuple[str, bool]:
    nodeid, qualname, declared_file = item["nodeid"], item.get("qualname"), item.get("declared_file")
    if not qualname or not declared_file:
        return nodeid, False
    declaration = f"{declared_file}::{qualname.replace('.', '::')}"
    owner = qualname.rsplit(".", 1)[0] if "." in qualname else None
    inherited = item.get("cls") is not None and owner != item["cls"]
    inherited = inherited or declared_file != nodeid.split("::", 1)[0]
    return declaration, inherited


# pytest prefixes the explanation lines of a report with "E" and spaces; only that marker is removed (a bare
# removeprefix("E") turned "Exception: x" into "xception: x").
_PYTEST_E_MARKER = re.compile(r"^E(?:\s+|$)")
# an exception line: a dotted type name ending like an exception class, then ":" or the end of the line
_EXCEPTION_LINE = re.compile(r"^((?:[A-Za-z_]\w*\.)*(?:[A-Za-z_]\w*)?(?:Error|Exception|Exit|Interrupt|Warning|Failure))(?::\s?(.*))?$")
_IMPORT_TYPES = {"ModuleNotFoundError", "ImportError"}
_SYNTAX_TYPES = {"SyntaxError", "IndentationError", "TabError"}


_MISSING_FILE = re.compile(r"No such file or directory: (['\"])(?P<path>.+?)\1")


def missing_file_under(message: str | None, root: Path) -> str | None:
    """The file whose absence ended in this error, relative to ``root``; None when it is elsewhere or not such an error."""
    found = [m.group("path").replace("\\\\", "\\") for m in _MISSING_FILE.finditer(message or "")]
    base = next((b for b in (root, root.resolve()) if found and Path(found[-1]).is_relative_to(b)), None)
    return Path(found[-1]).relative_to(base).as_posix() if base else None


def collection_cause(message: str | None) -> dict:
    """What pytest said about a collection error, sanitized and bounded.

    ``cause`` is the last exception line pytest reported (the one that ended collection); ``chain`` keeps the distinct
    exception lines in order (a chained ``raise ... from`` names its origin first), at most three: the first and
    the last two. ``kind`` is decided
    from the exception type only: IMPORT_FAILURE (a missing or unimportable module: environment, path or product,
    not decided here), SYNTAX_ERROR, COLLECTION_EXCEPTION (another exception while importing), UNKNOWN (no message
    or no exception line). It never claims a product defect: no test ran."""
    from assertiva.sanitize import SANITIZER_VERSION, sanitize_message

    lines = [_PYTEST_E_MARKER.sub("", line.strip()).strip() for line in (message or "").splitlines()]
    lines = [line for line in lines if line]
    chain: list[tuple[str, str]] = []
    for line in lines:
        match = _EXCEPTION_LINE.match(line)
        if match and (match.group(2) is not None or line == match.group(1)) and (match.group(1), line) not in chain:
            chain.append((match.group(1), line))
    if chain:
        exc_type, cause = chain[-1]
        short = exc_type.rsplit(".", 1)[-1]
        kind = ("IMPORT_FAILURE" if short in _IMPORT_TYPES else "SYNTAX_ERROR" if short in _SYNTAX_TYPES
                else "COLLECTION_EXCEPTION")
    else:
        exc_type, kind = None, "UNKNOWN"
        cause = lines[-1] if lines else "unknown cause (pytest sent no message)"
    return {"cause": sanitize_message(cause, 300), "type": exc_type, "kind": kind,
            "chain": [sanitize_message(line, 300) for _, line in (chain if len(chain) <= 3 else [chain[0], *chain[-2:]])], "sanitizer": SANITIZER_VERSION}


def _outcome(reports: dict[str, dict]) -> Outcome:
    setup, call, teardown = reports.get("setup"), reports.get("call"), reports.get("teardown")
    if setup and setup["outcome"] == "failed":
        return Outcome.ERROR
    if setup and setup["outcome"] == "skipped":
        return Outcome.XFAILED if setup["wasxfail"] else Outcome.SKIPPED
    if not call:
        return Outcome.NOT_RUN
    if call["outcome"] == "failed":
        return Outcome.FAILED
    if call["outcome"] == "skipped":
        return Outcome.XFAILED if call["wasxfail"] else Outcome.SKIPPED
    if teardown and teardown["outcome"] == "failed":
        return Outcome.ERROR
    return Outcome.XPASSED if call["wasxfail"] else Outcome.PASSED


def declared_test_extras(root: Path) -> list[str]:
    """Optional-dependency groups of pyproject.toml (PEP 621) or dependency groups (PEP 735) that declare pytest."""
    import re
    import tomllib

    try:
        data = tomllib.loads((Path(root) / "pyproject.toml").read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return []
    groups = {**((data.get("project") or {}).get("optional-dependencies") or {}), **(data.get("dependency-groups") or {})}
    return sorted(name for name, reqs in groups.items() if isinstance(reqs, list)
                  and any(isinstance(r, str) and re.match(r"\s*pytest(?![\w-])", r) for r in reqs))


class PytestNativeAdapter(PythonStatic):
    adapter_id = "pytest-native"
    test_languages = ("Python",)

    def __init__(self, python: str | None = None, timeout_s: float = 900.0, expect_installed: bool = False,
                 identity_env: dict[str, str] | None = None):
        self.python = python or sys.executable
        self.timeout_s = timeout_s
        # artifact qualification runs the tests against the installed wheel on purpose; otherwise the copy is the subject
        self.expect_installed = expect_installed
        self.identity_env = dict(identity_env or {})  # what the in-process observer needs to know (installed runs)

    def supports(self, root: Path) -> SupportLevel:
        from assertiva.pytest_audit import has_pytest_surface

        root = Path(root)
        if "pytest" not in python_runners(root):
            return SupportLevel.UNSUPPORTED  # the project declares another Python runner
        if any((root / name).is_file() for name in _CONFIG_MARKERS) or has_pytest_surface(root):
            return SupportLevel.SUPPORTED
        for name, marker in _SECTION_MARKERS.items():
            path = root / name
            if path.is_file() and marker in path.read_text(encoding="utf-8", errors="replace"):
                return SupportLevel.SUPPORTED
        return SupportLevel.UNSUPPORTED

    def capabilities(self) -> tuple[AdapterCapability, ...]:
        supported = SupportLevel.SUPPORTED
        return (
            AdapterCapability("native_collection", supported),
            AdapterCapability("stable_invocation_ids", supported),
            AdapterCapability("parameterized_invocations", supported),
            AdapterCapability("inherited_materialization", supported),
            AdapterCapability("skip_xfail_xpass", supported),
            AdapterCapability("marker_keyword_path_filters", supported),
            AdapterCapability("coverage", SupportLevel.UNKNOWN, "requires pytest-cov/coverage.py in the target environment"),
        )

    def reproduction_args(self, check) -> list[str] | None:
        """pytest arguments that reproduce a delivery check, or None if this adapter cannot."""
        if check.tool != "pytest" or not check.command or "${{" in check.command:
            return None
        if check.metadata.get("working_directory"):
            return None
        args, skip = [], False
        for token in check.metadata.get("runner_args", ()):
            if skip:
                skip = False
                continue
            if token in _REPORT_OPTIONS:
                skip = True
                continue
            if token.split("=", 1)[0] in _REPORT_OPTIONS:
                continue
            args.append(token)
        return args

    def collect(self, root: str | Path, args: list[str] | None = None) -> RunEvidence:
        return self._invoke(Path(root), ["--collect-only", *(args or [])], mode="collect")

    def run(self, root: str | Path, args: list[str] | None = None, coverage: bool = False) -> RunEvidence:
        return self._invoke(Path(root), list(args or []), mode="execute", coverage=coverage)

    def selection_args(self, tests: list[str]) -> list[str]:
        """pytest arguments running exactly the selected test files, configured like a full run.

        Without an ini file, explicit paths move pytest's rootdir to their common ancestor and
        conftest.py files above it stop loading; the rootdir is pinned to the project root.
        """
        files = sorted(t for t in tests if t.endswith(".py"))
        return ["--rootdir=.", *files] if files else []

    def equivalent_to_default(self, args: list[str]) -> bool:
        """Whether a run with ``args`` selects and runs exactly what a default run does."""
        return all(arg in _COSMETIC or arg.startswith(_COSMETIC_PREFIXES) for arg in args)

    def _invoke(self, root: Path, args: list[str], mode: str, coverage: bool = False) -> RunEvidence:
        refusal = execution_refusal()
        if refusal:
            return RunEvidence(adapter_id=self.adapter_id, mode=mode, status=StageStatus.BLOCKED, limitations=[refusal])
        if not module_available(self.python, "pytest"):  # AX-E06: the environment, not the project, lacks the runner
            groups = declared_test_extras(root)
            hint = (f"; the project declares it in the optional dependencies {', '.join(f'[{g}]' for g in groups)}: install "
                    "them into that environment (or pass --python an interpreter that has them); Assertiva installs nothing"
                    if groups else "; Assertiva installs nothing")
            return RunEvidence(adapter_id=self.adapter_id, mode=mode, status=StageStatus.BLOCKED, command=[self.python, "-m", "pytest"],
                               limitations=[f"pytest is not installed in {self.python}{hint}"],
                               metadata={"missing_test_dependency": "pytest", "declared_extras": groups})
        with tempfile.TemporaryDirectory(prefix="assertiva-pytest-") as tmp:
            plugin_dir = Path(tmp)
            (plugin_dir / f"{_PLUGIN_MODULE}.py").write_text(_PLUGIN_SOURCE.read_text(encoding="utf-8"), encoding="utf-8")
            copy_identity_module(plugin_dir)
            evidence_file = plugin_dir / "evidence.jsonl"
            env = dict(os.environ)
            env.pop("PYTEST_CURRENT_TEST", None)
            env["ASSERTIVA_EVIDENCE_FILE"] = str(evidence_file)
            env.update(self.identity_env)
            # Bytecode is read from and written to a prefix outside the tree: nothing lands in
            # the project, and a copied __pycache__ (which carries the original's file paths)
            # is never loaded. The prefix is stable so interpreter/site-packages bytecode is reused.
            env.pop("PYTHONDONTWRITEBYTECODE", None)
            env["PYTHONPYCACHEPREFIX"] = str(Path(tempfile.gettempdir()) / "assertiva-pycache")
            env["PYTHONPATH"] = os.pathsep.join(filter(None, [str(plugin_dir), env.get("PYTHONPATH")]))
            env["COVERAGE_FILE"] = str(plugin_dir / ".coverage")
            # tmp_path and friends live in this run's temporary folder, removed with it: never the machine's shared
            # pytest-of-<user> directory, whose permissions another process may have left unusable (Windows: WinError 5
            # on every test that asks for a temporary path). A --basetemp the caller passes wins.
            own_basetemp = [] if any(a == "--basetemp" or a.startswith("--basetemp=") for a in args) else [f"--basetemp={plugin_dir / 'basetemp'}"]
            pytest_args = ["-p", _PLUGIN_MODULE, "-p", "no:cacheprovider", "-q", *own_basetemp, *args]
            measure_coverage = coverage and module_available(self.python, "coverage")
            if measure_coverage:
                command = [self.python, "-m", "coverage", "run", "--branch", "-m", "pytest", *pytest_args]
            else:
                command = [self.python, "-m", "pytest", *pytest_args]
            evidence = RunEvidence(adapter_id=self.adapter_id, mode=mode, status=StageStatus.UNKNOWN, command=command)
            if nested := nested_configurations(root):
                files = ", ".join(nested[:5]) + (", ..." if len(nested) > 5 else "")
                evidence.limitations.append(f"pytest ran at the root and used no configuration of the folders that have their own ({files}): "
                                            "audit such a folder to run its tests as it does")
            if coverage and not measure_coverage:
                evidence.limitations.append("coverage.py is not available in the target interpreter; coverage was not measured")
            completed = run_command(command, root, env=env, timeout_s=self.timeout_s)
            if completed.error or completed.timed_out:
                evidence.status = StageStatus.BLOCKED
                evidence.wall_clock_s = completed.duration_s
                evidence.limitations.append(f"pytest could not be executed: {completed.summary()}")
                return evidence
            evidence.wall_clock_s = completed.duration_s
            evidence.exit_code = completed.returncode
            records = [json.loads(line) for line in evidence_file.read_text(encoding="utf-8").splitlines()] if evidence_file.exists() else []
            if measure_coverage and records:
                evidence.coverage = measured_coverage(self.python, root, env, plugin_dir, self.timeout_s)
                if evidence.coverage is None:
                    evidence.limitations.append("coverage.py ran but produced no reportable data")

        self._normalize(evidence, records)
        missing = {r["nodeid"]: missing_file_under(r.get("message"), root) for r in records if r["type"] == "collect_error"}
        if any(missing.values()):  # relative to the root: the sanitized cause no longer has the path
            evidence.metadata["collection_missing_files"] = {node: path for node, path in missing.items() if path}
        if not records and completed.returncode != 5:
            evidence.status = StageStatus.BLOCKED
            tail = (completed.stderr or completed.stdout).strip().splitlines()[-3:]
            evidence.limitations.append("pytest produced no native evidence: " + " | ".join(tail))
        return evidence

    def _session_facts(self, evidence: RunEvidence, record: dict) -> None:
        session_facts(evidence, record, self.expect_installed)

    def _normalize(self, evidence: RunEvidence, records: list[dict]) -> None:
        reports: dict[str, dict[str, dict]] = {}
        for record in records:
            if record["type"] == "collect_error":
                node = record["nodeid"] or "<session>"
                evidence.collection_errors.append(node)
                evidence.metadata.setdefault("error_sources", {})[node] = (record["nodeid"] or "").split("::", 1)[0]
                detail = collection_cause(record.get("message"))
                evidence.metadata.setdefault("collection_error_causes", {})[node] = detail["cause"]
                evidence.metadata.setdefault("collection_error_details", {})[node] = detail
            elif record["type"] == "deselected":
                evidence.deselected.append(record["nodeid"])
            elif record["type"] == "report":
                reports.setdefault(record["nodeid"], {})[record["when"]] = record
            elif record["type"] == "session":
                self._session_facts(evidence, record)

        for record in (r for r in records if r["type"] == "item"):
            declaration, inherited = _declaration(record)
            nodeid, params = record["nodeid"], record.get("params_id")
            materialization = nodeid[: -len(params) - 2] if params and nodeid.endswith(f"[{params}]") else nodeid
            item_reports = reports.get(nodeid, {})
            outcome = _outcome(item_reports) if evidence.mode == "execute" else None
            message = next((r["message"] for r in item_reports.values() if r.get("message")), None)
            evidence.invocations.append(
                TestInvocation(
                    invocation_id=nodeid,
                    declaration_id=declaration,
                    materialization_id=materialization,
                    parameters_id=params,
                    markers=tuple(record.get("markers") or ()),
                    outcome=outcome,
                    duration_s=round(sum(r["duration"] for r in item_reports.values()), 6) if item_reports else None,
                    inherited=inherited,
                    custom=record.get("qualname") is None,
                    message=message,
                    source_paths=tuple(dict.fromkeys(filter(None, [nodeid.split("::", 1)[0], record.get("declared_file")]))),
                )
            )

        if any(inv.custom for inv in evidence.invocations):
            evidence.limitations.append(
                "custom collected items: declaration provenance and oracle analysis are unavailable for them"
            )
        if any("<locals>" in inv.declaration_id for inv in evidence.invocations):
            evidence.limitations.append("dynamically generated tests: declaration is a runtime factory, not a source definition")

        if evidence.collection_errors:
            causes = evidence.metadata["collection_error_causes"]
            listed = "; ".join(f"{node}: {cause}" for node, cause in list(causes.items())[:3])
            if len(causes) > 3:
                listed += f"; and {len(causes) - 3} more (all in collection_error_details)"
            evidence.limitations.append(f"tests under these paths were not collected, so they did not run: {listed}")
        bad = {Outcome.FAILED, Outcome.ERROR}
        if evidence.collection_errors or any(inv.outcome in bad for inv in evidence.invocations):
            evidence.status = StageStatus.FAIL
        elif evidence.exit_code == 5 or not evidence.invocations:
            evidence.status = StageStatus.UNKNOWN
            evidence.limitations.append("no tests were collected; this is not evidence of a passing suite")
        elif evidence.exit_code == 0:
            evidence.status = StageStatus.PASS
        elif evidence.exit_code == 1:
            evidence.status = StageStatus.FAIL
        else:
            evidence.status = StageStatus.BLOCKED
            evidence.limitations.append(f"pytest exited with code {evidence.exit_code}")
