"""Cosmic Ray (Python mutation testing), run by Assertiva on a disposable copy of the state being measured.

Assertiva does not mutate code itself and does not install the tool: Cosmic Ray must be importable by the project's
interpreter (``pip install cosmic-ray`` in the environment the tests run in); otherwise the run is BLOCKED with that
reason. The tool mutates files in place, so it only ever runs inside a copy, with a configuration and session database
Assertiva writes outside that copy, and a test command Assertiva builds (the project's pytest, never a command read
from the project). The suite must pass on the copy before any mutant runs; otherwise nothing is concluded.

What the run proves: for each mutant of the named files, whether the whole test command failed (KILLED, or TIMEOUT)
or passed (SURVIVED) on this state. Cosmic Ray records no killing test, so per-test contribution is unknown; the
sources and tests it ran are recorded from the copy, which ties the run to the measured state.
"""

from __future__ import annotations

import json
import re
import shlex
import tempfile
from pathlib import Path

from assertiva.models import MutationRun
from assertiva.mutation_policy import Policy
from assertiva.process import execution_refusal, module_available, run_command

TOOL = "Cosmic Ray"
KEY = "cosmic-ray"
# 1.2: no fixed ceiling (MAX_MUTANTS = 300 until 1.1.0). Planned work is estimated and authorized, or shaped by a
# declared scope, sample and budgets (assertiva.mutation_policy); what is not run is reported as not run.
_LIMITS = [
    "Cosmic Ray runs the whole test command for each mutant and records no killing test: per-test contribution is unknown",
    "mutants were executed by Assertiva on a disposable copy of this state (the tool mutates files in place)",
]


def _posix(path: Path | str) -> str:
    return str(path).replace("\\", "/")


def _cli(python: str, *args: str) -> list[str]:
    return [python, "-m", "cosmic_ray.cli", *args]


def _version(python: str, cwd: Path) -> str | None:
    probe = run_command([python, "-c", "import importlib.metadata as m; print(m.version('cosmic-ray'))"], cwd, timeout_s=60)
    return probe.stdout.strip() or None if probe.ok else None


def unsafe_target(root: Path, target: str) -> str | None:
    """Why Cosmic Ray must not rewrite ``target`` (a Python file) under ``root``; see ``mutation.unsafe_target``."""
    from assertiva.adapters.mutation import unsafe_target as check

    return check(root, target, (".py",))


_COMMANDS = {  # the runner the project declares, as the engine runs it with --execute; never swapped for another
    "pytest-native": ["-m", "pytest", "-x", "-q", "-p", "no:cacheprovider"],
    "unittest": ["-m", "unittest", "discover", "--failfast"],
    "django": ["manage.py", "test", "--noinput", "--failfast"],
}


def describe(root: Path, python: str, origin: Path) -> dict:
    """Applies to Python tests under one runner the project declares; never chooses a runner for it."""
    from assertiva.adapters import runner_adapters
    from assertiva.adapters.python_discovery import test_files

    runners = [a.adapter_id for a in runner_adapters(root, python) if a.adapter_id in _COMMANDS] if test_files(root) else []
    blocked = None
    if len(runners) > 1:
        blocked = (f"the project declares several Python runners ({', '.join(runners)}); keep the one to mutate with in "
                   ".assertiva.toml [tests] runners")
    elif runners and not module_available(python, "cosmic_ray"):
        blocked = f"{TOOL} is not installed in {python}; Assertiva does not install it"
    return {"applies": bool(runners), "blocked": blocked, "runner": runners[0] if len(runners) == 1 else None,
            "why": f"Python tests run by {', '.join(runners)}" if runners else "no Python tests under a supported runner"}


SUPPORTS_POLICY = True  # scope, sample, budgets, workers, sessions, plan only, authorization (mutation_policy)
SELECTS_TESTS = True  # the baseline and every mutant can run only the tests the auditor names (--mutate-tests)


def test_command_for(python: str, runner: str, test_paths: list[str], root: Path | None = None) -> list[str]:
    """The runner's command limited to ``test_paths``.

    ``unittest discover`` reads its first positional argument as the *start
    directory*, so ``discover tests/test_calc.py`` failed with "Start directory
    is not importable" and planned no mutant (VozNativa dogfood AXF-VN-01).
    For unittest, test files become dotted module names (run without
    ``discover``) and one directory becomes ``discover -s DIR -t .``; a mix of
    files and directories is refused instead of guessed."""
    base = [_posix(python), *_COMMANDS[runner]]
    if runner != "unittest" or not test_paths:
        return [*base, *[_posix(t) for t in test_paths]]
    root = Path(root) if root else None
    dirs = [t for t in test_paths if (root / t).is_dir()] if root else [t for t in test_paths if not t.endswith(".py")]
    files = [t for t in test_paths if t not in dirs]
    if (dirs and files) or len(dirs) > 1:
        raise ValueError("unittest selection: name test files, or one test directory, not a mix")
    if dirs:
        # "-t ." needs the directory to be an importable package; a plain folder is its own top level
        # (python -m keeps the project root on sys.path, so the code under test still imports).
        package = bool(root) and (root / dirs[0] / "__init__.py").is_file()
        return [*base, "-s", _posix(dirs[0]), *(["-t", "."] if package else [])]
    modules = []
    for t in files:
        path = Path(_posix(t))
        if path.suffix != ".py" or path.is_absolute() or ".." in path.parts or path.drive or path.anchor:
            raise ValueError(f"unittest selection: {t} is not a test file inside the project")
        parts = path.with_suffix("").parts
        if not all(part.isidentifier() for part in parts):
            # a dotted name cannot spell it; a discover pattern could match other files of that name: refuse, not guess
            raise ValueError(f"unittest selection: {t} cannot be named as a module (each path part must be a Python "
                             "identifier); select its directory instead")
        modules.append(".".join(parts))
    return [_posix(python), "-m", "unittest", "--failfast", *modules]


_DISCOVER_VALUE = {"-s": "start", "--start-directory": "start", "-p": "pattern", "--pattern": "pattern",
                   "-t": "top", "--top-level-directory": "top", "-k": None, "--durations": None}


def _discover(args: list[str]) -> dict | None:
    """``unittest discover`` arguments -> start, pattern and top-level directory (None when not a discover run)."""
    if not args or args[0] != "discover":
        return None
    found: dict = {"start": None, "pattern": None, "top": None, "options": []}
    positional, i = [], 1
    while i < len(args):
        arg = args[i]
        key, _, inline = arg.partition("=") if arg.startswith("--") else (arg, "", "")
        if key in _DISCOVER_VALUE:
            value = inline or (args[i + 1] if i + 1 < len(args) else "")
            i += 1 if inline else 2
            if _DISCOVER_VALUE[key]:
                found[_DISCOVER_VALUE[key]] = value
            else:
                found["options"] += [key, value]
            continue
        (found["options"] if arg.startswith("-") else positional).append(arg)
        i += 1
    for name, value in zip(("start", "pattern", "top"), positional):
        found[name] = found[name] or value
    found["start"] = _norm(found["start"] or ".")
    found["top"] = _norm(found["top"]) if found["top"] else None
    return found


def _norm(path: str) -> str:
    parts = [p for p in _posix(path).split("/") if p not in ("", ".")]
    return "/".join(parts) or "."


def _inside(path: str, directory: str) -> bool:
    path, directory = _norm(path), _norm(directory)
    return directory == "." or path == directory or path.startswith(directory + "/")


def runner_context(root: Path, python: str, runner: str) -> dict:
    """How the audit's execution run invokes ``runner`` on this project: the same declared invocations (several
    suites, each with its start and top-level directory) or the same inferred one. The mutation baseline and every
    mutant use this context, so they import and collect tests as the execution run does (AXF-FTD-01, AXF-DV-02).
    Declared invocations in another working directory are not reproduced by the execution run, nor here."""
    if runner == "unittest":
        from .unittest_native import UnittestAdapter

        adapter = UnittestAdapter(python)
        plan = adapter._declared_plan(root)
        if len(plan) > 1:
            parts = [{"args": p["args"], "from": f"declared in {p['source']}: {p['command']}"} for p in plan if not p["directory"]]
            skipped = [f"{p['command']} (runs in {p['directory']})" for p in plan if p["directory"]]
            return {"parts": parts, "not_reproduced": skipped, "basis": "DECLARED"}
        args, origin = adapter._declared_args(root)
        basis = "DEFAULT" if origin is None else "INFERRED" if origin.startswith("INFERRED") else "DECLARED"
        return {"parts": [{"args": list(args), "from": origin or "the runner's default"}], "not_reproduced": [], "basis": basis}
    if runner == "django":
        from .python_discovery import declared_runners
        from .unittest_native import DjangoAdapter

        adapter = DjangoAdapter(python)
        commands = sorted(set(declared_runners(root).get("django", [])))
        args, origin = adapter._declared_args(root)
        manage = adapter._manage(root, commands[0] if len(commands) == 1 else None)
        return {"parts": [{"args": list(args), "manage": manage, "from": origin or "manage.py test"}], "not_reproduced": [],
                "basis": "DECLARED" if origin else "DEFAULT"}
    return {"parts": [{"args": [], "from": "the runner's default"}], "not_reproduced": [], "basis": "DEFAULT"}


def _module(path: str, top: str) -> str:
    rel = _norm(path)
    if top != ".":
        rel = rel[len(_norm(top)) + 1:]
    parts = Path(rel).with_suffix("").parts
    if not all(part.isidentifier() for part in parts):
        raise ValueError(f"unittest selection: {path} cannot be named as a module (each path part must be a Python "
                         "identifier); select its directory instead")
    return ".".join(parts)


def django_label(selection: str, root: Path, manage: str) -> str:
    """A selection as a label `manage.py test` accepts (AQ-01 / DG12-06). Django refuses a path to a file, so a file
    (or a pytest-style node id ``file.py::Class::method``) becomes a dotted name relative to manage.py's directory,
    where the runner imports from; a directory stays a directory (Django discovers it); a dotted label is kept. A
    selection outside the project, or a path that does not exist, is refused here, before any baseline runs."""
    text = str(selection).strip()
    path_part, _, rest = text.replace("\\", "/").partition("::")
    looks_like_path = "/" in path_part or path_part.endswith(".py") or bool(rest)
    if not looks_like_path:
        return text  # a dotted label, or Django's own syntax: passed as written
    root = Path(root).resolve()
    target = (root / path_part).resolve()
    if target != root and root not in target.parents:
        raise ValueError(f"Django selection {selection}: outside the project; select tests inside it")
    if target.is_dir() and not rest:
        return target.relative_to(root).as_posix()
    if not target.is_file() or target.suffix != ".py":
        raise ValueError(f"Django selection {selection}: test file not found in the project")
    base = (root / manage).resolve().parent
    if base != target.parent and base not in target.parents:
        raise ValueError(f"Django selection {selection}: not under manage.py's directory ({_posix(str(Path(manage).parent))}), "
                         "so it cannot be named as a module the runner imports")
    parts = list(target.relative_to(base).with_suffix("").parts) + [p for p in rest.split("::") if p]
    if not all(p.isidentifier() for p in parts):
        raise ValueError(f"Django selection {selection}: cannot be named as a module (each part must be a Python identifier); "
                         "select its directory instead")
    return ".".join(parts)


def test_plan(python: str, runner: str, test_paths: list[str], root: Path, context: dict | None = None) -> list[dict]:
    """The parts the baseline and each mutant run: ``argv``, import path entries (``pythonpath``) and where the part
    comes from. One part with no import path entry is run directly; anything else through ``_mutation_test_plan.py``.

    unittest: with no selection, every reproduced declared invocation (or the inferred one). A selected directory that
    is a declared start directory runs with that invocation's arguments; a selected file runs as a module named from
    the top-level directory of the declared suite that contains it, with that directory on the import path (what
    ``discover -s DIR`` does). A file or directory no declared suite contains keeps the project-root command
    (``test_command_for``). Selections inside another selected directory are already run by it and are dropped."""
    root = Path(root)
    context = context or runner_context(root, python, runner)
    py = _posix(python)
    if runner == "django":
        part = context["parts"][0]
        labels = [django_label(t, root, part["manage"]) for t in test_paths]
        argv = [py, _posix(part["manage"]), "test", "--noinput", "--failfast", *[_posix(a) for a in part["args"]], *labels]
        return [{"argv": argv, "pythonpath": [], "label": part["from"], "counts_tests": True}]
    if runner != "unittest":
        return [{"argv": test_command_for(python, runner, test_paths, root), "pythonpath": [],
                 "label": context["parts"][0]["from"], "counts_tests": False}]
    suites, explicit = [], []  # the context's discover invocations: (start, top, part); other invocations
    for part in context["parts"]:
        found = _discover(part["args"])
        if found is None:
            explicit.append(part)
        else:
            suites.append((found["start"], found["top"] or found["start"], part))

    def discover_argv(part: dict) -> list[str]:
        return [py, "-m", "unittest", "discover", "--failfast", *[_posix(a) for a in part["args"][1:]]]

    if not test_paths:
        out = [{"argv": discover_argv(part), "pythonpath": [], "label": part["from"], "counts_tests": True} for _, _, part in suites]
        out += [{"argv": [py, "-m", "unittest", "--failfast", *[_posix(a) for a in part["args"]]], "pythonpath": [],
                 "label": part["from"], "counts_tests": True} for part in explicit]
        return out
    for t in test_paths:
        path = Path(_posix(t))
        if path.is_absolute() or ".." in path.parts or path.drive or path.anchor:
            raise ValueError(f"unittest selection: {t} is not a test file inside the project")
    dirs = list(dict.fromkeys(_norm(t) for t in test_paths if (root / t).is_dir()))
    dirs = [d for d in dirs if not any(o != d and _inside(d, o) for o in dirs)]
    files = list(dict.fromkeys(_norm(t) for t in test_paths if not (root / t).is_dir() and not any(_inside(t, d) for d in dirs)))
    for f in files:
        if not f.endswith(".py"):
            raise ValueError(f"unittest selection: {f} is not a test file inside the project")

    def suite_of(path: str):
        holding = [s for s in suites if _inside(path, s[0])]
        return max(holding, key=lambda s: 0 if s[0] == "." else len(s[0])) if holding else None

    out: list[dict] = []
    for d in dirs:
        suite = suite_of(d)
        if suite and suite[0] == d:
            out.append({"argv": discover_argv(suite[2]), "pythonpath": [], "label": f"{d}: as {suite[2]['from']}", "counts_tests": True})
        elif suite and suite[1] != "." and _inside(d, suite[1]):
            out.append({"argv": [py, "-m", "unittest", "discover", "--failfast", "-s", d], "pythonpath": [suite[1]],
                        "label": f"{d}: with {suite[1]} on the import path, as {suite[2]['from']}", "counts_tests": True})
        else:
            out.append({"argv": test_command_for(python, runner, [d], root), "pythonpath": [],
                        "label": f"{d}: from the project root", "counts_tests": True})
    by_top: dict[str, list[str]] = {}
    for f in files:
        suite = suite_of(f)
        by_top.setdefault(suite[1] if suite and suite[1] != "." and _inside(f, suite[1]) else ".", []).append(f)
    for top, group in by_top.items():
        if top == ".":
            out.append({"argv": test_command_for(python, runner, group, root), "pythonpath": [], "label": "from the project root",
                        "counts_tests": True})
        else:
            out.append({"argv": [py, "-m", "unittest", "--failfast", *[_module(f, top) for f in group]], "pythonpath": [top],
                        "label": f"named from {top}, the suite's top-level directory, as its discovery imports them",
                        "counts_tests": True})
    return out


_PLAN_RUNNER = Path(__file__).with_name("_mutation_test_plan.py")


def plan_command(python: str, parts: list[dict], directory: Path) -> list[str]:
    """One command for the parts: the part itself when it needs nothing more, otherwise the plan runner (written to
    ``directory``, outside the copy) over a plan file next to it."""
    if len(parts) == 1 and not parts[0]["pythonpath"]:
        return list(parts[0]["argv"])
    runner, plan = Path(directory) / "assertiva_mutation_test_plan.py", Path(directory) / "mutation-test-plan.json"
    runner.write_text(_PLAN_RUNNER.read_text(encoding="utf-8"), encoding="utf-8")
    plan.write_text(json.dumps({"parts": parts}, indent=1), encoding="utf-8")
    return [_posix(python), _posix(runner), _posix(plan)]


_PART = re.compile(r"^assertiva-plan: part (\d+) ran (\d+|\?) tests\r?$", re.MULTILINE)


def part_counts(result) -> list[int | None]:
    """Tests each part of a plan ran, from the plan runner's own lines (empty for a single direct command)."""
    return [None if n == "?" else int(n) for _, n in _PART.findall((result.stderr or "") + "\n" + (result.stdout or ""))]


# how each runner says it could not load a selected test module (as opposed to a test that failed)
_LOAD_FAILURES = ("unittest.loader._FailedTest", "Failed to import test module", "Start directory is not importable",
                  "ERROR collecting", "ImportError while importing test module", "file or directory not found")
_RAN = re.compile(r"^Ran (\d+) tests? in ", re.MULTILINE)


def tests_ran(runner: str, result) -> int | None:
    """How many tests a runner says it ran (None when its output does not say). unittest on Python 3.11 exits 0 after
    "Ran 0 tests", so the exit code alone cannot tell an empty selection from a passing one."""
    if runner == "pytest-native":
        return 0 if result.returncode == 5 else None
    found = _RAN.findall((result.stderr or "") + "\n" + (result.stdout or ""))
    return sum(int(n) for n in found) if found else None


def execute(state_root: Path, python: str, targets: list[str], origin: Path, option: dict) -> MutationRun:
    extra = {"policy": option["policy"]} if option.get("policy") is not None else {}
    return run(state_root, python, targets, test_paths=list(option.get("tests") or []), runner=option["runner"], **extra)


def run(state_root: str | Path, python: str, targets: list[str], test_paths: list[str], runner: str = "pytest-native",
        timeout_s: float = 60.0, budget_s: float = 3600.0, policy: Policy | None = None) -> MutationRun:
    """Mutate ``targets`` (files relative to ``state_root``) and run the project's declared ``runner`` for each mutant."""
    # budget_s bounds the baseline run only; how many mutants run is decided by the policy, never by a fixed number
    from assertiva.workspace import remove_tree, snapshot

    state_root = Path(state_root)
    result = MutationRun(source=f"{TOOL} run by Assertiva on {', '.join(targets)}", tool=TOOL, orchestrated=True,
                         targets=tuple(targets), limitations=list(_LIMITS))
    refusal = execution_refusal()
    if refusal:
        result.error = refusal
        return result
    bad = {t: reason for t in targets if (reason := unsafe_target(state_root, t))}
    if not targets or bad:
        result.error = ("mutation targets must be Python files inside the project, reached without links: "
                        + ("; ".join(f"{t}: {why}" for t, why in bad.items()) or "none given"))
        return result
    if not module_available(python, "cosmic_ray"):
        result.error = (f"{TOOL} is not installed in {python}; Assertiva does not install it "
                        "(install cosmic-ray in the environment the tests run in, then rerun)")
        return result
    with tempfile.TemporaryDirectory(prefix="assertiva-mutation-") as tmp:
        tmp = Path(tmp)
        copy = snapshot(state_root, tmp / "state")
        try:
            in_copy = {t: reason for t in targets if (reason := unsafe_target(copy, t))}
            if in_copy:  # the copy must hold the targets as plain files too, or nothing is mutated
                result.error = "mutation targets are not plain files in the copy: " + "; ".join(f"{t}: {why}" for t, why in in_copy.items())
                return result
            if runner not in _COMMANDS:
                result.error, result.stage = f"{TOOL} cannot run the {runner} runner", "runner"
                return result
            try:
                context = runner_context(copy, python, runner)
                parts = test_plan(python, runner, test_paths, copy, context)
            except ValueError as error:
                result.error, result.stage = str(error), "selection"
                return result
            if not parts:
                result.error, result.stage = "no declared invocation of the runner can be reproduced here; no mutant was run", "selection"
                return result
            test_command = plan_command(python, parts, tmp)
            # the runner context the baseline and every mutant share with the audit's execution run
            result.config["runner_context"] = {
                "basis": context["basis"], "parts": [{"label": p["label"], "argv": [_posix(a) for a in p["argv"][1:]],
                                                     "pythonpath": list(p["pythonpath"])} for p in parts],
                "not_reproduced": list(context["not_reproduced"])}
            if context["not_reproduced"]:
                result.limitations.append("declared invocations in another working directory were not run for the mutants: "
                                          + "; ".join(context["not_reproduced"][:5]))
            baseline = run_command(test_command, copy, timeout_s=budget_s)
            scope = "the selected tests" if test_paths else "the tests"
            per_part = part_counts(baseline)
            ran = tests_ran(runner, baseline) if baseline.ok or baseline.returncode == 5 else None
            if 0 in per_part:
                empty = [parts[i]["label"] for i, n in enumerate(per_part) if n == 0]
                result.error = (f"{scope}: a part of the plan ran no test on this state ({'; '.join(empty) or 'see the runner output'}); "
                                "no mutant was run")
                result.stage = "selection"
                return result
            if ran == 0:  # an empty selection would let every mutant "survive": never a baseline
                result.error = (f"{scope} ran no test on this state ({' '.join(_posix(p) for p in test_command[1:])}); "
                                "no mutant was run")
                result.stage = "selection"
                return result
            if not baseline.ok:
                output = (baseline.stderr or "") + "\n" + (baseline.stdout or "")
                loading = any(marker in output for marker in _LOAD_FAILURES)  # the runner could not load the selection
                result.error = f"{scope} do not pass on this state before mutation ({baseline.summary()}); no mutant was run"
                if (state_root / ".git").exists() and re.search(r"\bgit\b", output, re.IGNORECASE):
                    # DG-12-06 (Derivanta dogfood): the copy never carries .git, so a test of the repository's Git state
                    # fails there although it passes in the project; say so instead of leaving a bare failure
                    result.error += ("; the disposable copy has no .git (by design), so a test that reads the repository's Git "
                                     "state cannot pass there: select tests that do not (--mutate-tests)")
                result.stage = "selection" if (test_paths and loading) else "baseline"
                return result
            result.config["baseline"] = {"tests_ran": ran, "duration_s": baseline.duration_s, "tests_ran_by_part": per_part,
                                         "basis": "the runner's own count" if ran is not None else "exit code only (the runner did not print a count)"}
            if test_paths:  # AG-11: the auditor's selection, kept with the run; never presented as the whole suite
                result.config["test_selection"] = {"tests": list(test_paths), "baseline": "the selected tests passed",
                                                   "baseline_tests_ran": ran,
                                                   "baseline_duration_s": baseline.duration_s, "whole_suite": "NOT_RUN"}
                result.limitations.append(
                    "only the selected tests ran for each mutant (" + ", ".join(test_paths[:5]) + "): a survivor may be "
                    "killed by a test outside the selection, and the rest of the suite was not run for this analysis")
            from assertiva.adapters.python_discovery import test_files

            # what the run sees: the mutated files and the tests, read from the copy (it ties the run to this state)
            result.sources = {t: (copy / t).read_text(encoding="utf-8") for t in targets}
            result.test_sources = {p.relative_to(copy).as_posix(): p.read_text(encoding="utf-8", errors="replace")
                                   for p in test_files(copy)}
            result.tool_version = _version(python, copy)
            per_mutant_timeout = max(float(timeout_s), round(3 * baseline.duration_s + 5, 1))
            single = len(parts) == 1 and not parts[0]["pythonpath"]
            result.config = {**result.config, "timeout_s": per_mutant_timeout,
                             "timeout_basis": f"max({float(timeout_s)}s, 3 x baseline {baseline.duration_s}s + 5s); a mutant past it is TIMEOUT",
                             "test_command": ([_posix(part) for part in test_command[1:]] if single
                                              else [f"assertiva mutation test plan: {len(parts)} part(s), see runner_context"]),
                             "distributor": "local", "operators": "Cosmic Ray defaults", "runner": runner}
            _planned_run(result, python, targets, copy, state_root, tmp, test_command, per_mutant_timeout, baseline.duration_s,
                         policy or Policy())
        finally:
            remove_tree(copy)
    from collections import Counter

    result.counts = dict(Counter(m.status.value for m in result.mutants))
    return result


# --- execution policy (PR #14): plan, scope, sample, session, estimate, authorization, budgets, shards -----------------

_SESSION_HELPER = Path(__file__).with_name("_cosmic_ray_session.py")
CAPABILITIES = {  # what Cosmic Ray offers natively (8.x documentation and --help) and what this adapter uses
    "plan": "native: cosmic-ray init + dump list the full planned population before anything runs",
    "scope.lines": "native mechanism (a SKIPPED work result, as cr-filter-lines writes it) applied by Assertiva's marker: "
                   "cr-filter-lines accepts a single module-path and cannot name the declared rule",
    "scope.function": "shared fallback: the function's span from Python's syntax tree, then lines",
    "scope.diff": "shared fallback: git diff -U0 of the targets, then lines (cr-filter-git compares a branch inside the "
                  "copy, which a copy without history cannot do)",
    "sample": "shared: uniform seeded draw over stable mutant ids; the rest is marked unsampled",
    "resume": "native: exec runs only work items without a result, in an Assertiva-owned session",
    "parallel": "shared: deterministic shards, one disposable copy and session file per worker (the local distributor "
                "is sequential; the http distributor needs worker processes Assertiva does not start)",
    "per_test_coverage": "unsupported: every mutant runs the whole test selection",
    "killers_complete": "unsupported: no killing test is recorded",
    "memory_limit": "not enforced: no per-worker memory limit is applied",
}


def _cr_items(dump_text: str) -> list[dict]:
    """Work items of a ``cosmic-ray dump``: job id, stable mutant id, location and whether a result exists."""
    items = []
    for line in dump_text.splitlines():
        if not line.strip():
            continue
        item, result = json.loads(line)
        for mutation in item.get("mutations") or []:
            path = str(mutation.get("module_path", "")).replace("\\", "/")
            state = None if result is None else (str(result.get("output") or "skipped") if result.get("worker_outcome") == "skipped" else "done")
            items.append({"job_id": item["job_id"], "id": f"{path}:{mutation.get('operator_name')}:{mutation.get('occurrence')}",
                          "file": path, "line": (mutation.get("start_pos") or [None])[0],
                          "end_line": (mutation.get("end_pos") or [None])[0], "result": state})
    return items


def _helper(python: str, tmp: Path, cwd: Path, *args: str):
    helper = tmp / "assertiva_cosmic_ray_session.py"
    if not helper.is_file():
        helper.write_text(_SESSION_HELPER.read_text(encoding="utf-8"), encoding="utf-8")
    return run_command([python, str(helper), *args], cwd, timeout_s=600)


def _mark(python: str, tmp: Path, cwd: Path, db: Path, marks: dict[str, str], name: str) -> str | None:
    if not marks:
        return None
    path = tmp / f"marks-{name}.json"
    path.write_text(json.dumps(marks), encoding="utf-8")
    done = _helper(python, tmp, cwd, "mark", str(db), str(path))
    return None if done.ok else f"could not record {name} in the session: {done.summary()}"


def _session_dir(name: str) -> Path:
    from assertiva.workspace import assertiva_home

    return assertiva_home() / "mutation-sessions" / name


def _utf8_env() -> dict:
    """The tool's environment with Python test processes writing UTF-8: Cosmic Ray decodes test output as UTF-8 and
    records a mutant the tests killed as incompetent when the output is in another encoding (Windows consoles)."""
    import os

    return {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}


def _python_version(python: str, cwd: Path) -> str | None:
    probe = run_command([python, "-c", "import sys; print('%d.%d.%d' % sys.version_info[:3])"], cwd, timeout_s=60)
    return probe.stdout.strip() or None if probe.ok else None


def _dump(python: str, db: Path, copy: Path):
    return run_command(_cli(python, "dump", str(db)), copy, timeout_s=600, output_limit=1 << 26)


def _run_shards(python: str, config: Path, db: Path, copy: Path, tmp: Path, pending: list[dict], workers: int,
                time_limit: float | None, result: MutationRun) -> list:
    """Run ``pending`` in ``workers`` deterministic shards, each in its own copy and session file, then adopt each
    shard's results for the jobs it owned into the main session. Returns the exec results."""
    import shutil
    import threading

    from assertiva import mutation_policy as mp
    from assertiva.workspace import remove_tree, snapshot

    groups = [g for g in mp.shards([i["job_id"] for i in pending], workers) if g]
    outcomes: list = [None] * len(groups)
    threads, copies, shard_dbs = [], [], []
    try:
        for k, group in enumerate(groups):
            shard_db = db.with_name(f"shard-{k}-of-{len(groups)}.sqlite")
            shutil.copyfile(db, shard_db)
            shard_dbs.append(shard_db)
            others = {job: "assertiva:not_run:other shard" for g in groups if g is not group for job in g}
            problem = _mark(python, tmp, copy, shard_db, others, f"shard{k}")
            if problem:
                raise OSError(problem)
            shard_copy = snapshot(copy, tmp / f"state-shard-{k}")
            copies.append(shard_copy)

            def work(k=k, shard_db=shard_db, shard_copy=shard_copy):
                outcomes[k] = run_command(_cli(python, "exec", str(config), str(shard_db)), shard_copy, env=_utf8_env(),
                                          timeout_s=time_limit)

            threads.append(threading.Thread(target=work, daemon=True))
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        for k, (group, shard_db) in enumerate(zip(groups, shard_dbs)):
            owned = tmp / f"owned-{k}.json"
            owned.write_text(json.dumps(group), encoding="utf-8")
            adopted = _helper(python, tmp, copy, "adopt", str(db), str(shard_db), str(owned))
            if not adopted.ok:
                result.limitations.append(f"shard {k}: its results could not be merged ({adopted.summary()}); they stay not run")
    finally:
        for shard_copy in copies:
            remove_tree(shard_copy)
        for shard_db in shard_dbs:
            shard_db.unlink(missing_ok=True)
    result.plan["shards"] = {"count": len(groups), "sizes": [len(g) for g in groups],
                             "method": "round robin over sorted job ids; each shard's results adopted only for the jobs it owned"}
    return outcomes


def _planned_run(result: MutationRun, python: str, targets: list[str], copy: Path, origin: Path, tmp: Path,
                 test_command: list[str], per_mutant_timeout: float, baseline_s: float, policy: Policy) -> None:
    """Plan with the tool, apply the declared policy, run what is authorized, and keep every population."""
    from dataclasses import replace

    from assertiva import mutation_policy as mp
    from assertiva.adapters.mutation import cosmic_ray_dump
    from assertiva.mutation_accounting import NOT_RUN_PREFIX

    config = tmp / "mutation.toml"
    config.write_text(
        "[cosmic-ray]\n"
        f"module-path = {json.dumps([_posix(t) for t in targets])}\n"
        f"timeout = {per_mutant_timeout}\n"
        "excluded-modules = []\n"
        f"test-command = {json.dumps(' '.join(shlex.quote(part) for part in test_command))}\n\n"
        "[cosmic-ray.distributor]\nname = \"local\"\n", encoding="utf-8")
    state = mp.digest([sorted(result.sources.items()), sorted(result.test_sources.items())])
    environment = {"python": _python_version(python, copy), "tool_version": result.tool_version}
    session = _session_dir(policy.session) if policy.session else None
    db = (session / "session.sqlite") if session else tmp / "session.sqlite"
    meta_path = session / "session.json" if session else None
    resumed = bool(meta_path and meta_path.is_file() and db.is_file())
    if session and not resumed:
        session.mkdir(parents=True, exist_ok=True)
        db.unlink(missing_ok=True)
    if not resumed:
        init = run_command(_cli(python, "init", str(config), str(db)), copy, timeout_s=600)
        if not init.ok:
            result.error, result.stage = f"{TOOL} could not plan the mutants: {init.summary()}", "planning"
            return
    planned = _dump(python, db, copy)
    if not planned.ok:
        result.error, result.stage = f"{TOOL} could not list the planned mutants: {planned.summary()}", "planning"
        return
    items = _cr_items(planned.stdout)
    try:
        ranges = mp.resolve_scopes(origin, policy.scopes, targets)
    except mp.PolicyError as error:
        result.error, result.stage = str(error), "scope"
        return
    rule = "; ".join(s.rule for s in policy.scopes)
    chosen, sample = [i["id"] for i in items if mp.in_scope(i, ranges)], None
    if policy.sample is not None:
        chosen, sample = mp.draw_sample(chosen, policy.sample, policy.seed)
    chosen_set = set(chosen)
    plan_id = mp.plan_digest(tool=TOOL, tool_version=result.tool_version, targets=targets, operators="Cosmic Ray defaults",
                             runner=[result.config["runner_context"]["parts"], environment], scope=[s.rule for s in policy.scopes],
                             sample=sample, timeout_s=per_mutant_timeout, planned_ids=[i["id"] for i in items])
    meta = {"plan_digest": plan_id, "state_digest": state, "environment": environment, "targets": list(targets)}
    if resumed:
        before = json.loads(meta_path.read_text(encoding="utf-8"))
        stale = [k for k in ("plan_digest", "state_digest", "environment") if before.get(k) != meta[k]]
        if stale:
            result.error = (f"mutation session {policy.session!r} was planned for another {', '.join(stale)}: it is stale and "
                            "was not resumed (use a new session name)")
            result.stage = "session"
            return
        cleared = _helper(python, tmp, copy, "unmark", str(db), "assertiva:not_run:")
        if not cleared.ok:
            result.error, result.stage = f"the session could not be resumed: {cleared.summary()}", "session"
            return
        items = _cr_items(_dump(python, db, copy).stdout)
    elif meta_path:
        meta_path.write_text(json.dumps(meta, indent=1), encoding="utf-8")
    marks = {}
    for item in items:
        if item["result"] is None and not mp.in_scope(item, ranges):
            marks[item["job_id"]] = f"assertiva:excluded:{rule}"
        elif item["result"] is None and item["id"] not in chosen_set:
            marks[item["job_id"]] = "assertiva:unsampled"
    problem = _mark(python, tmp, copy, db, marks, "scope")
    if problem:
        result.error, result.stage = problem, "planning"
        return
    pending = sorted((i for i in items if i["result"] is None and i["job_id"] not in marks), key=lambda i: i["id"])
    workers = max(1, min(policy.budget.workers or 1, len(pending) or 1))
    estimate = mp.estimate(len(pending), baseline_s, workers)
    decision = mp.authorization(policy, estimate["seconds"])
    result.plan = {"universe": len(items), "scope_rules": [s.rule for s in policy.scopes], "sample": sample,
                   "policy": policy.describe(), "estimate": estimate, "authorization": decision, "plan_digest": plan_id,
                   "state_digest": state, "session": {"name": policy.session, "resumed": resumed} if policy.session else None,
                   "capabilities": CAPABILITIES, "per_mutant_timeout_s": per_mutant_timeout}
    if policy.budget.memory_mb:
        result.limitations.append(f"a memory budget of {policy.budget.memory_mb} MiB was requested; this adapter does not enforce it")
    stopped: dict[str, str] = {}
    stopped_reason = "no result recorded by the tool"
    if decision["decision"] != "AUTHORIZED":
        why = "plan only" if decision["decision"] == "PLAN_ONLY" else "awaiting authorization"
        stopped = {i["job_id"]: why for i in pending}
        if decision["decision"] == "REQUIRES_AUTHORIZATION":
            result.error = (f"{len(pending)} planned mutants, estimated {estimate['seconds']:.0f}s with {workers} worker(s) "
                            f"(over {mp.AUTHORIZATION_THRESHOLD_S:.0f}s): nothing was run; authorize, scope, sample or budget the run")
            result.stage = "authorization"
        else:
            result.error, result.stage = "plan only: nothing was run", "plan"
    elif pending:
        if policy.budget.mutants is not None and len(pending) > policy.budget.mutants:
            over, pending = pending[policy.budget.mutants:], pending[:policy.budget.mutants]
            problem = _mark(python, tmp, copy, db, {i["job_id"]: "assertiva:not_run:mutant budget" for i in over}, "budget")
            if problem:
                result.error, result.stage = problem, "planning"
                return
        time_limit = policy.budget.time_s
        try:
            outcomes = ([run_command(_cli(python, "exec", str(config), str(db)), copy, env=_utf8_env(), timeout_s=time_limit)] if workers <= 1
                        else _run_shards(python, config, db, copy, tmp, pending, workers, time_limit, result))
        except OSError as exc:
            result.error, result.stage = str(exc)[:300], "planning"
            return
        if any(o is not None and o.timed_out for o in outcomes):
            stopped_reason = "time budget reached"
        failed = [o for o in outcomes if o is not None and not o.ok and not o.timed_out]
        if failed:
            stopped_reason = f"{TOOL} stopped ({failed[0].summary()})"
            result.limitations.append(f"{TOOL} stopped before finishing ({failed[0].summary()}); unfinished mutants are not run")
    dumped = _dump(python, db, copy)
    if not dumped.ok:
        result.error, result.stage = f"{TOOL} results could not be read: {dumped.summary()}", "results"
        return
    job_of = {i["id"]: i["job_id"] for i in _cr_items(dumped.stdout)}
    final = []
    for m in cosmic_ray_dump(dumped.stdout):
        if m.status.value == "UNKNOWN" and m.native_status == "pending":
            m = replace(m, status_reason=f"{NOT_RUN_PREFIX} {stopped.get(job_of.get(m.mutant_id), stopped_reason)}")
        final.append(m)
    result.mutants = final
    missing = [m for m in final if m.status.value == "UNKNOWN" and (m.status_reason or "").startswith(NOT_RUN_PREFIX)]
    result.finished = not missing and result.error is None
    if missing and result.error is None:
        result.limitations.append(f"the run is PARTIAL: {len(missing)} planned mutant(s) were not run (see the run's accounting)")
