"""Python packaging adapter: qualify the built wheel, not the source tree.

build wheel (from a disposable copy) -> install it with --no-deps into a fresh venv
-> import its top-level packages from outside the tree and check they come from the
venv -> run the project's tests against the installed artifact with the source
packages removed, so the source tree cannot shadow a broken package.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import tomllib
import zipfile
from pathlib import Path

from assertiva.candidate import StageStatus
from assertiva.models import ArtifactCheck, ArtifactEvidence
from assertiva.process import CommandResult, active_target, execution_refusal, is_active, module_available, run_command, scoped
from assertiva.verification import SupportLevel
from assertiva.workspace import disposable_dir, project_files, snapshot

_IMPORT_PROBE = (
    "import importlib, json, sys\n"
    "out = {}\n"
    "for name in sys.argv[1:]:\n"
    "    try:\n"
    "        out[name] = importlib.import_module(name).__file__\n"
    "    except Exception as exc:\n"
    "        out[name] = 'ERROR: ' + type(exc).__name__ + ': ' + str(exc)\n"
    "print(json.dumps(out))\n"
)
# Every site directory the target interpreter really uses, including ones it inherits
# (system site packages, extra site dirs), so its installed dependencies stay visible.
_SITE_PROBE = (
    "import json, os, sys, sysconfig\n"
    "p = sysconfig.get_paths()\n"
    "dirs = [p['purelib'], p['platlib']] + [d for d in sys.path if os.path.basename(d.rstrip('/\\\\')) in ('site-packages', 'dist-packages')]\n"
    "print(json.dumps([d for d in dict.fromkeys(dirs) if os.path.isdir(d)]))"
)

# Declared-dependency view: copy only the distributions the wheel declares (transitively,
# markers evaluated) from the target environment. Runs in the target interpreter; offline.
def visible_sites_pth(sites: list[str]) -> str:
    """A ``.pth`` that adds each site as a site directory, so the ``.pth`` files inside it run too.

    A plain path line adds the directory but skips its own ``.pth`` files: a dependency that becomes importable only
    through one (pywin32's ``pywintypes`` on Windows, which ``mcp`` imports) was missing in the artifact environment,
    and the project's tests failed to collect there (DG-ENG-M4-05). The sites still come after the venv's own
    site-packages, and the import probe still reports an artifact shadowed by a finder these files install.
    """
    return "".join(f"import site; site.addsitedir({site!r})\n" for site in sites)


_DEPS_VIEW = r"""
import json, os, re, shutil, sys
from importlib import metadata
try:
    from packaging.requirements import Requirement
except ImportError:
    try:
        from pip._vendor.packaging.requirements import Requirement
    except ImportError:
        Requirement = None
requirements, view = json.loads(sys.argv[1]), sys.argv[2]
top_extras = tuple(json.loads(sys.argv[3])) if len(sys.argv) > 3 else ()  # the wheel's own extras, when asked
norm = lambda n: re.sub(r"[-_.]+", "-", n).lower()
seen, missing, unsupported, queue = set(), [], [], [(r, top_extras) for r in requirements]
while queue:
    text, extras = queue.pop()
    if Requirement is None:
        if ";" in text:
            unsupported.append(text)
            continue
        name, wanted = re.split(r"[ <>=!~\[(]", text.strip(), maxsplit=1)[0], ()
    else:
        req = Requirement(text)
        if req.marker and not any(req.marker.evaluate({"extra": e}) for e in (extras or ("",))):
            continue
        name, wanted = req.name, tuple(req.extras)
    if norm(name) in seen:
        continue
    seen.add(norm(name))
    try:
        dist = metadata.distribution(name)
    except metadata.PackageNotFoundError:
        missing.append(name)
        continue
    base = str(dist.locate_file(""))
    for entry in dist.files or []:
        source = str(dist.locate_file(entry))
        rel = os.path.relpath(source, base)
        if rel.startswith("..") or not os.path.isfile(source):
            continue
        target = os.path.join(view, rel)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        shutil.copy2(source, target)
    queue.extend((r, wanted) for r in dist.requires or [])
print(json.dumps({"resolved": sorted(seen), "missing": missing, "unsupported": unsupported}))
"""
# Read (never import) every module of the installed package and resolve what its top level imports. Importing runs
# the module: an unguarded `__main__` would start the program and any module may act on import. Only module and class
# bodies are followed (what an import would run); `try`/`except ImportError` imports are optional, `TYPE_CHECKING`
# blocks never run, and conditions on the interpreter (`sys.version_info`, `sys.platform`, `os.name`) are decided for
# this one; any other condition leaves its imports undecided. Top-level names are located with find_spec, which runs
# no package code. Dynamic imports (importlib, __import__) are not seen.
_CLOSURE_PROBE = r"""
import ast, importlib.util, json, os, sys
tops, missing, undecided, errors, files = sys.argv[1:], set(), set(), [], 0
OPTIONAL = {"ImportError", "ModuleNotFoundError", "Exception", "BaseException"}
FACTS = {"sys.version_info": sys.version_info[:3], "sys.platform": sys.platform, "os.name": os.name}
def name_of(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = name_of(node.value)
        return base + "." + node.attr if base else None
def decide(test):
    if name_of(test) in ("TYPE_CHECKING", "typing.TYPE_CHECKING"):
        return False
    try:
        return bool(value(test))
    except (ValueError, TypeError, IndexError):
        return None
def value(node):
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Tuple):
        return tuple(value(e) for e in node.elts)
    if name_of(node) in FACTS:
        return FACTS[name_of(node)]
    if isinstance(node, ast.Subscript) and name_of(node.value) == "sys.version_info":
        return sys.version_info[value(node.slice)]
    if isinstance(node, ast.Call) and name_of(node.func) == "sys.platform.startswith" and len(node.args) == 1:
        return sys.platform.startswith(value(node.args[0]))
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        return not value(node.operand)
    if isinstance(node, ast.BoolOp):
        values = [value(v) for v in node.values]
        return all(values) if isinstance(node.op, ast.And) else any(values)
    if isinstance(node, ast.Compare) and len(node.ops) == 1:
        left, right, op = value(node.left), value(node.comparators[0]), type(node.ops[0]).__name__
        compare = {"Eq": lambda: left == right, "NotEq": lambda: left != right, "Lt": lambda: left < right,
                   "LtE": lambda: left <= right, "Gt": lambda: left > right, "GtE": lambda: left >= right}
        if op in compare:
            return compare[op]()
    raise ValueError("undecidable")
def imports(body, sure, out):
    for node in body:
        if isinstance(node, ast.Import):
            out.extend((a.name, sure) for a in node.names)
        elif isinstance(node, ast.ImportFrom) and not node.level and node.module:
            out.append((node.module, sure))
        elif isinstance(node, ast.If):
            taken = decide(node.test)
            if taken is not False:
                imports(node.body, sure and taken is True, out)
            if taken is not True:
                imports(node.orelse, sure and taken is False, out)
        elif isinstance(node, ast.Try) or type(node).__name__ == "TryStar":
            caught = {name_of(t) for h in node.handlers for t in ((h.type.elts if isinstance(h.type, ast.Tuple) else [h.type]) if h.type else [ast.Name("BaseException")])}
            if not {str(c).rsplit(".", 1)[-1] for c in caught} & OPTIONAL:
                imports(node.body, sure, out)
                for handler in node.handlers:
                    imports(handler.body, sure, out)
            else:  # a tolerated import; its fallback runs (and must resolve) only when the tolerated one is absent
                tolerated = []
                imports(node.body, sure, tolerated)
                if not all(locate(m) for m, _ in tolerated):
                    for handler in node.handlers:
                        imports(handler.body, sure, out)
            imports(node.orelse, sure, out)
            imports(node.finalbody, sure, out)
        elif isinstance(node, (ast.With, ast.ClassDef)):
            imports(node.body, sure, out)
def locate(module):
    first = module.split(".")[0]
    if first in tops or first == "__future__":
        return True
    try:
        return importlib.util.find_spec(first) is not None
    except (ImportError, ValueError):
        return False
for top in tops:
    spec = importlib.util.find_spec(top)
    roots = list(spec.submodule_search_locations or []) if spec else []
    paths = [spec.origin] if spec and spec.origin and not roots else []
    for base in roots:
        for folder, dirs, names in os.walk(base):
            dirs[:] = sorted(d for d in dirs if d != "__pycache__")
            paths += [os.path.join(folder, n) for n in sorted(names) if n.endswith(".py")]
    for path in paths:
        files += 1
        try:
            with open(path, encoding="utf-8") as handle:
                tree = ast.parse(handle.read(), filename=path)
        except (SyntaxError, UnicodeDecodeError, OSError) as exc:
            errors.append((os.path.relpath(path, os.path.dirname(roots[0]) if roots else os.path.dirname(path)) + ": " + type(exc).__name__)[:200])
            continue
        found = []
        imports(tree.body, True, found)
        for module, sure in found:
            if not locate(module):
                (missing if sure else undecided).add(module.split(".")[0])
print(json.dumps({"missing": sorted(missing), "undecided": sorted(undecided - missing), "errors": errors, "files": files}))
"""


def _pyproject(root: Path) -> dict:
    path = root / "pyproject.toml"
    try:
        return tomllib.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    except tomllib.TOMLDecodeError:
        return {"build-system": {}}  # declared but unreadable: let the build report the failure


def _venv_python(venv: Path) -> Path:
    return venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def _top_level(names: list[str]) -> list[str]:
    tops = set()
    for name in names:
        first = name.split("/", 1)[0]
        if first.endswith((".dist-info", ".data")):
            continue
        if "/" in name and name.endswith("/__init__.py") and name.count("/") == 1:
            tops.add(first)
        elif "/" not in name and name.endswith(".py"):
            tops.add(name[:-3])
    return sorted(tops)


def _fidelity(evidence: ArtifactEvidence) -> dict[str, str]:
    """What the artifact evidence proves, dimension by dimension (never one blanket claim)."""
    checks = {c.name: c.status.value for c in evidence.checks}
    isolation = checks.get("import", "NOT_RUN")
    if isolation == "PASS" and evidence.status is StageStatus.UNKNOWN and "tests" not in checks:
        isolation = "UNKNOWN"  # imports resolved outside the artifact
    return {
        "ARTIFACT_SOURCE_ISOLATION": isolation,
        "ARTIFACT_TARGET_ENV_COMPATIBILITY": checks.get("tests", "NOT_RUN"),
        "DECLARED_DEPENDENCY_CLOSURE": checks.get("dependency_closure", "NOT_RUN"),
        "CLEAN_INSTALL": "NOT_RUN",
        "SDIST": "NOT_RUN",
    }


def _clean_env() -> dict:
    env = {k: v for k, v in os.environ.items() if k not in {"PYTHONPATH", "PYTHONHOME", "PYTEST_CURRENT_TEST"}}
    env["PYTHONPYCACHEPREFIX"] = str(Path(tempfile.gettempdir()) / "assertiva-pycache")
    return env


def venv_root_of(python: Path | str) -> str:
    """The environment directory of a venv interpreter: its directory resolved, never the interpreter itself, which on
    POSIX is a symlink to the base Python (resolving it named /usr/local and made every installed module look foreign)."""
    return str(Path(python).parent.parent.resolve())


_PIP_FALSE = frozenset({"0", "false", "no", "off", "n", "f"})
_PIP_TRUE = frozenset({"1", "true", "yes", "on", "y", "t"})


def pip_reads_isolation_disabled(value: str) -> bool | None:
    """How pip reads ``PIP_NO_BUILD_ISOLATION``: the value becomes ``build_isolation`` itself, so ``0``/``false`` turn
    isolation OFF and ``1``/``true`` leave it on (checked with pip 25.0.1; the inverted name is a long-standing pip
    quirk). None when the value is neither, and pip's reading is not assumed."""
    text = value.strip().lower()
    return True if text in _PIP_FALSE else False if text in _PIP_TRUE else None


_MISSING_MODULE_LINE = re.compile(r"ModuleNotFoundError: No module named '[^']+'")


def checkout_file_read(message: str | None, copy: Path, source: Path) -> str | None:
    """The project file a failing test wanted from the checkout (issue #114): the missing path is inside the copy the
    tests ran in, which lacks the packaged folders on purpose, and the project has that file. A file the installed
    package cannot find is missing from its environment instead, and gives None."""
    from .pytest_native import missing_file_under

    relative = missing_file_under(message, copy)
    return relative if relative and (source / relative).is_file() else None


def _build_failure(result: CommandResult) -> str:
    """The end of the output, with the module the build could not import when the end does not say it.

    pip 26 closes a failure with its own notes ("This is an issue with the package mentioned above"), so the last lines
    alone hid the cause that ``environment_build_cause`` reads."""
    summary = result.summary()
    missing = _MISSING_MODULE_LINE.findall(f"{result.stdout}\n{result.stderr}")
    return summary if not missing or missing[-1] in summary else f"{summary} | {missing[-1]}"


class PythonPackageAdapter:
    adapter_id = "python-package"

    def __init__(self, python: str | None = None, timeout_s: float = 900.0):
        self.python = python or sys.executable
        self.timeout_s = timeout_s

    def supports(self, root: Path) -> SupportLevel:
        root = Path(root)
        data = _pyproject(root)
        if "build-system" in data or "project" in data or (root / "setup.py").is_file():
            return SupportLevel.SUPPORTED
        return SupportLevel.UNSUPPORTED

    def _run(self, command: list, cwd: Path) -> CommandResult:
        return run_command([str(c) for c in command], cwd, env=_clean_env(), timeout_s=self.timeout_s)

    def _check(self, evidence: ArtifactEvidence, name: str, result: CommandResult, detail: str = "") -> bool:
        status = StageStatus.PASS if result.ok else (StageStatus.BLOCKED if result.error or result.timed_out else StageStatus.FAIL)
        evidence.checks.append(ArtifactCheck(name, status, " ".join(result.command), result.duration_s, detail or result.summary()))
        if status is not StageStatus.PASS:
            evidence.status = status
        return status is StageStatus.PASS

    def _backend_is_local(self, root: Path, work: Path) -> bool:
        backend = (_pyproject(root).get("build-system") or {}).get("build-backend", "setuptools.build_meta:__legacy__")
        return module_available(self.python, backend.split(":")[0].split(".")[0])

    def identity(self, root: Path) -> str:
        project = _pyproject(Path(root)).get("project") or {}
        return f"{project.get('name') or Path(root).resolve().name}=={project.get('version') or '?'}"

    @scoped
    def delivered_candidates(self, root: str | Path, evidence: ArtifactEvidence) -> list[tuple[str, str]]:
        """A wheel with the qualified wheel's file name already in the project's ``dist/`` (what an upload would ship)."""
        if not evidence.artifact:
            return []
        path = Path(root) / "dist" / evidence.artifact
        return [(f"dist/{evidence.artifact}", hashlib.sha256(path.read_bytes()).hexdigest())] if path.is_file() else []

    def qualify(self, root: str | Path) -> ArtifactEvidence:
        root = Path(root)
        identity = self.identity(root)
        refusal = execution_refusal() or (
            f"recursive artifact qualification of {identity} refused: an outer run is already qualifying it"
            if is_active("artifact", identity) else None
        )
        if refusal:
            return ArtifactEvidence(adapter_id=self.adapter_id, kind="wheel", status=StageStatus.BLOCKED, limitations=[refusal])
        with active_target("artifact", identity):
            return self._qualify(root)

    def _qualify(self, root: Path) -> ArtifactEvidence:
        evidence = ArtifactEvidence(adapter_id=self.adapter_id, kind="wheel", status=StageStatus.PASS)
        evidence.limitations.append("only the wheel was built and verified; the sdist was not")
        evidence.limitations.append("no clean install from a package index was performed (offline)")
        try:
            self._qualify_into(root, evidence)
        finally:
            evidence.fidelity = _fidelity(evidence)
        return evidence

    def _qualify_into(self, root: Path, evidence: ArtifactEvidence) -> None:
        with disposable_dir("assertiva-artifact-", evidence.limitations, evidence.environment) as tmp:
            tmp = Path(tmp)
            work, dist, outside = snapshot(root, tmp / "src"), tmp / "dist", tmp / "outside"
            outside.mkdir()

            local_backend = self._backend_is_local(root, work)
            has_build = module_available(self.python, "build")
            if has_build:
                command = [self.python, "-m", "build", "--wheel", "--outdir", dist] + (["--no-isolation"] if local_backend else [])
            else:
                command = [self.python, "-m", "pip", "wheel", "--no-deps", "--disable-pip-version-check", "-w", dist] + (
                    ["--no-build-isolation"] if local_backend else []) + [work]
            evidence.environment.update({"build_tool": "build" if has_build else "pip wheel", "build_isolation": not local_backend})
            # VozNativa dogfood (2026-11-18): PIP_NO_BUILD_ISOLATION in the environment is read by pip before this
            # request, so "isolation requested" is not "isolation happened"; record what the environment said.
            override = os.environ.get("PIP_NO_BUILD_ISOLATION") if not has_build and not local_backend else None
            if override is not None and pip_reads_isolation_disabled(override) is not False:
                evidence.environment["build_isolation_env"] = f"PIP_NO_BUILD_ISOLATION={override}"
                evidence.limitations.append("PIP_NO_BUILD_ISOLATION is set in the environment: pip may have built "
                                            "without isolation, in the project interpreter")
            if not local_backend:
                evidence.limitations.append("build backend not importable locally: isolated build may need network access")
            result = self._run(command, work)
            wheels = sorted(dist.glob("*.whl")) if dist.exists() else []
            if result.ok and not wheels:
                result.returncode = -1
            if not self._check(evidence, "build", result, "" if result.ok else _build_failure(result)):
                return
            wheel = wheels[0]
            evidence.artifact = wheel.name
            evidence.sha256 = hashlib.sha256(wheel.read_bytes()).hexdigest()
            with zipfile.ZipFile(wheel) as archive:
                names = archive.namelist()
            tops = _top_level(names)
            evidence.omitted_files = self._omitted(work, tops, set(names))

            with zipfile.ZipFile(wheel) as archive:
                metadata = next((archive.read(n).decode("utf-8", "replace") for n in names if n.endswith(".dist-info/METADATA")), "")
            requirements = [line.split(":", 1)[1].strip() for line in metadata.splitlines() if line.startswith("Requires-Dist:")]
            extras = [line.split(":", 1)[1].strip() for line in metadata.splitlines() if line.startswith("Provides-Extra:")]
            venv = tmp / "venv"
            sites = self._run([self.python, "-c", _SITE_PROBE], outside)
            target_sites = json.loads(sites.stdout) if sites.ok else []
            installed, wheel_site = self._install(venv, wheel, outside, target_sites)
            if not self._check(evidence, "install", installed):
                return
            vpy = _venv_python(venv)

            probe = self._run([vpy, "-c", _IMPORT_PROBE, *tops], outside)
            origins = json.loads(probe.stdout.strip().splitlines()[-1]) if probe.ok and probe.stdout.strip() else {}
            broken = {k: v for k, v in origins.items() if not v or str(v).startswith("ERROR")}
            shadowed = {k: v for k, v in origins.items() if k not in broken and not Path(v).resolve().is_relative_to(venv.resolve())}
            if not tops:
                probe.returncode = -1
                detail = "the wheel contains no importable top-level package or module"
            elif broken:
                probe.returncode = 1
                detail = "; ".join(f"{k}: {v}" for k, v in broken.items())
            else:
                detail = "; ".join(f"{k} -> {v}" for k, v in origins.items())
            if not self._check(evidence, "import", probe, detail):
                return
            if shadowed:
                evidence.status = StageStatus.UNKNOWN
                evidence.limitations.append("imports did not resolve to the installed artifact: " + ", ".join(shadowed))
                return

            self._tests_against_artifact(evidence, work, tops, vpy, tmp)
            self._dependency_closure(evidence, wheel_site, tops, requirements, tmp, outside, extras)

    def _closure_with_extras(self, wheel_site: str, tops: list[str], requirements: list[str], extras: list[str], tmp: Path, cwd: Path) -> tuple[list[str], list[str]] | None:
        """The imports still unprovided when the wheel's optional extras are installed too, and the optional dependencies
        the target environment does not have, so nobody looked into them; None if that cannot be told."""
        view, venv = tmp / "declared-deps-extras", tmp / "closure-venv-extras"
        view.mkdir()
        resolved = self._run([self.python, "-c", _DEPS_VIEW, json.dumps(requirements), view, json.dumps(extras)], cwd)
        created = self._run([self.python, "-m", "venv", "--without-pip", venv], cwd)
        site = self._run([_venv_python(venv), "-c", "import sysconfig; print(sysconfig.get_paths()['purelib'])"], cwd)
        if not (resolved.ok and created.ok and site.ok):
            return None
        deps = json.loads(resolved.stdout.strip().splitlines()[-1])
        Path(site.stdout.strip()).joinpath("assertiva-closure.pth").write_text(f"{wheel_site}\n{view}\n", encoding="utf-8")
        probe = self._run([_venv_python(venv), "-c", _CLOSURE_PROBE, *tops], cwd)
        found = json.loads(probe.stdout.strip().splitlines()[-1]) if probe.ok and probe.stdout.strip() else None
        return None if found is None else (list(found["missing"]), deps["missing"] + deps["unsupported"])

    def _dependency_closure(self, evidence: ArtifactEvidence, wheel_site: str | None, tops: list[str], requirements: list[str], tmp: Path, cwd: Path, extras: list[str] | None = None) -> None:
        """Resolve every module's top-level imports of the installed wheel where only its declared dependencies exist.

        The clean venv sees the wheel's installed files as a plain path entry (so the host
        environment linked from that venv stays invisible) plus a view of the declared
        dependencies copied from the target environment.
        """
        view, venv = tmp / "declared-deps", tmp / "closure-venv"
        view.mkdir()
        resolved = self._run([self.python, "-c", _DEPS_VIEW, json.dumps(requirements), view], cwd)
        created = self._run([self.python, "-m", "venv", "--without-pip", venv], cwd)
        closure_site = self._run([_venv_python(venv), "-c", "import sysconfig; print(sysconfig.get_paths()['purelib'])"], cwd)
        ready = resolved.ok and bool(wheel_site) and created.ok and closure_site.ok
        if ready:
            Path(closure_site.stdout.strip()).joinpath("assertiva-closure.pth").write_text(
                f"{wheel_site}\n{view}\n", encoding="utf-8"
            )
        if not ready:
            failed = next((r.summary() for r in (resolved, created, closure_site) if not r.ok), "installed wheel location unknown")
            status, detail = StageStatus.BLOCKED, "could not prepare the declared-dependency environment: " + failed
        else:
            deps = json.loads(resolved.stdout.strip().splitlines()[-1])
            probe = self._run([_venv_python(venv), "-c", _CLOSURE_PROBE, *tops], cwd)
            found = json.loads(probe.stdout.strip().splitlines()[-1]) if probe.ok and probe.stdout.strip() else None
            if deps["missing"] or deps["unsupported"]:
                status = StageStatus.UNKNOWN
                detail = "declared dependencies not available offline in the target environment: " + ", ".join(deps["missing"] + deps["unsupported"])
            elif found is None:
                status, detail = StageStatus.BLOCKED, "closure probe did not run: " + probe.summary()
            elif found["missing"]:
                # a module only an optional extra provides is declared, not missing (DG-ENG-M4-04): ask again with the
                # wheel's extras installed and keep as failures only what is still unprovided
                asked = self._closure_with_extras(wheel_site, tops, requirements, extras, tmp, cwd) if extras and wheel_site else None
                still, absent = asked or (found["missing"], [])
                if still:
                    status = StageStatus.FAIL
                    detail = "imports modules no declared dependency provides: " + ", ".join(still)
                    if absent:
                        detail += "; optional dependencies not available offline, so not looked into: " + ", ".join(absent)
                else:
                    status = StageStatus.PASS
                    detail = (f"the top-level imports of {found['files']} module(s), read without importing them, resolve with "
                              f"declared dependencies; {', '.join(found['missing'])} only with the optional extra(s) "
                              f"{', '.join(extras)}: the modules importing them need that extra; dynamic imports are not followed")
            elif found["errors"]:
                status, detail = StageStatus.UNKNOWN, "modules could not be read: " + "; ".join(found["errors"][:3])
            elif found["undecided"]:
                status = StageStatus.UNKNOWN
                detail = ("imports under a condition read without importing could not be decided and no declared dependency "
                          "provides them: " + ", ".join(found["undecided"]))
            else:
                status = StageStatus.PASS
                detail = (f"the top-level imports of {found['files']} module(s), read without importing them, resolve with only "
                          f"declared dependencies ({', '.join(deps['resolved']) or 'none'}); dynamic imports are not followed")
        evidence.checks.append(ArtifactCheck("dependency_closure", status, "clean venv + declared dependencies only", None, detail))
        if status is StageStatus.FAIL or (status is not StageStatus.PASS and evidence.status is StageStatus.PASS):
            evidence.status = status

    def _install(self, venv: Path, wheel: Path, cwd: Path, visible_sites: list[str]) -> tuple[CommandResult, str | None]:
        """Install the wheel with --no-deps into a fresh venv that also sees ``visible_sites``.

        Returns the install result and the venv's site-packages (where the wheel's files are).
        """
        # A pip-less venv plus `pip --python` performs the same isolated install without
        # bootstrapping pip into every environment (seconds per venv).
        created = self._run([self.python, "-m", "venv", "--without-pip", venv], cwd)
        if not created.ok:
            return created, None
        venv_site = self._run([_venv_python(venv), "-c", "import sysconfig; print(sysconfig.get_paths()['purelib'])"], cwd)
        if venv_site.ok and visible_sites:  # visible *after* the venv's own site-packages
            Path(venv_site.stdout.strip()).joinpath("assertiva-visible-sites.pth").write_text(
                visible_sites_pth(visible_sites), encoding="utf-8"
            )
        install = ["install", "--no-deps", "--no-index", "--disable-pip-version-check", wheel]
        result = self._run([self.python, "-m", "pip", "--python", _venv_python(venv), *install], cwd)
        if result.returncode and "no such option: --python" in result.stderr:  # pip < 22.3
            self._run([_venv_python(venv), "-m", "ensurepip", "--default-pip"], cwd)
            result = self._run([_venv_python(venv), "-m", "pip", *install], cwd)
        return result, (venv_site.stdout.strip() if venv_site.ok else None)

    def _omitted(self, work: Path, tops: list[str], names: set[str]) -> list[str]:
        """Non-code files inside packaged directories that the wheel does not contain (E3 signal)."""
        omitted = []
        for rel in project_files(work):
            parts = rel.split("/")
            offset = 1 if parts[0] == "src" else 0
            if len(parts) <= offset + 1 or parts[offset] not in tops or rel.endswith((".py", ".pyc")):
                continue
            if "/".join(parts[offset:]) not in names:
                omitted.append("/".join(parts[offset:]))
        return sorted(omitted)

    def _tests_against_artifact(self, evidence: ArtifactEvidence, work: Path, tops: list[str], vpy: Path, tmp: Path) -> None:
        from .pytest_native import PytestNativeAdapter
        from .unittest_native import UnittestAdapter

        copy = snapshot(work, tmp / "tests-copy")
        for name in tops:
            for base in (copy, copy / "src"):
                shutil.rmtree(base / name, ignore_errors=True)
                (base / f"{name}.py").unlink(missing_ok=True)
        # the observer in the test process is told the wheel's names and the artifact's environment: the run proves
        # it imported the installed artifact only when every project module it loaded came from there (AXF-VN-04)
        venv_root = venv_root_of(vpy)
        identity_env = {"ASSERTIVA_PROJECT_NAMES": ",".join(tops), "ASSERTIVA_ARTIFACT_ROOT": venv_root}
        # the project's own runner, as for the source tree: pytest, else unittest (never converted to pytest)
        candidates = [PytestNativeAdapter(python=str(vpy), timeout_s=self.timeout_s, expect_installed=True, identity_env=identity_env),
                      UnittestAdapter(python=str(vpy), timeout_s=self.timeout_s, expect_installed=True, identity_env=identity_env)]
        runner = next((c for c in candidates if c.supports(copy) is SupportLevel.SUPPORTED), None)
        if runner is None:
            evidence.checks.append(ArtifactCheck("tests", StageStatus.NOT_RUN, detail="no test runner adapter for this project "
                                                 "(pytest and unittest are supported against an installed artifact; Django is not)"))
            evidence.limitations.append("only build, install and import were verified; no tests ran against the artifact")
            return
        run = runner.run(copy)
        failing = [inv.invocation_id for inv in run.invocations if inv.outcome and inv.outcome.value in {"FAILED", "ERROR"}]
        detail = f"{len(run.invocations)} invocations against the installed artifact: {run.status.value}"
        if failing:
            detail += "; failing: " + ", ".join(failing[:10])
        if run.collection_errors:
            detail += "; collection errors: " + ", ".join(run.collection_errors[:5])
        read = [checkout_file_read(inv.message, copy, work) for inv in run.invocations if inv.invocation_id in failing]
        # a file read while the test module is imported stops the collection, and then no test ran at all
        missing = run.metadata.get("collection_missing_files", {})
        read += [missing.get(node) if (work / missing.get(node, "")).is_file() else None for node in run.collection_errors]
        if read and all(read):
            evidence.environment["tests_read_the_checkout"] = {
                "failing_tests": len(failing), "uncollected": len(run.collection_errors), "files": sorted(set(read))}
        status = run.status
        identity = run.metadata.get("source_identity") or {}
        detail += f"; runner {runner.adapter_id}; code identity {identity.get('status', 'UNKNOWN')}"
        if identity.get("status") != "INSTALLED_ARTIFACT" and status is StageStatus.PASS:
            # green tests that did not (provably) import the wheel do not qualify it
            status = StageStatus.UNKNOWN
            evidence.limitations.append(
                "the tests passed but did not provably import the installed artifact (code identity "
                f"{identity.get('status', 'UNKNOWN')}): they do not qualify the wheel")
        evidence.checks.append(ArtifactCheck("tests", status, " ".join(run.command), run.wall_clock_s, detail))
        if run.status is StageStatus.UNKNOWN:
            evidence.limitations.append("no tests were collected against the installed artifact")
        if status is not StageStatus.PASS and evidence.status is StageStatus.PASS:
            evidence.status = status
