"""What a project needs to run its tests, what is already here, and how to prepare the rest in isolation.

Discovery reads files only (manifests, lockfiles, build files, CI); it never runs project code. Preparation
needs the user's consent (`audit --provision`, or `provision = true` in <ASSERTIVA_HOME>/consent.toml) because
it downloads and runs third-party installers; without it the plan is reported (BLOCKED) and everything that can
run without it still runs. Each ecosystem picks the path that matches the project, never every manager:

- Python: a compatible interpreter (`requires-python`) among the given one and those installed; a virtual
  environment in the run workspace; pip installs from the project's requirement files or declared dependencies
  (hash-pinned requirements are honored by pip). Lockfiles pip cannot read (uv, Poetry, PDM, Pipenv) are not
  honored, and that divergence is reported.
- Node: `npm ci --ignore-scripts` from package-lock.json into the run workspace (the project's node_modules is
  never created or used); other lockfiles are reported, not converted.
- JVM: a Temurin JDK (version from the build's toolchain declaration, else 21) from Adoptium (link and checksum from
  its API, or from its release page on GitHub when the API gives none) and a Gradle
  distribution (the wrapper's declared version) from services.gradle.org, both verified against the publisher's
  sha256, into the tools cache; Gradle's caches go to the tools cache, never the user's ~/.gradle. The project's
  `gradle-wrapper.jar` is never executed.
- Go: the official Go from go.dev, by its published sha256, into the tools cache when none is installed or the installed
  one is older than `go.mod` asks for; then `go mod download` into a module cache of the tools folder, checked against the
  project's `go.sum`. The runs that follow download nothing.
- .NET and Rust: the packages of the test projects, with the installed `dotnet restore` or `cargo fetch`, on a disposable copy
  of the project and into a package cache of the tools folder. The SDK and the toolchain themselves are not installed.
"""

from __future__ import annotations

import http.client
import json
import os
import platform
import re
import shutil
import sys
import tempfile
import time
import tomllib
import urllib.error
from pathlib import Path

from assertiva.environment import Prepared, ProvisioningError, Step, download, extract, published_sha256, tools_dir
from assertiva.process import probe_directory, run_command

from .workspaces import REQUIREMENT_NAME

_LOCKFILES = {"uv.lock": "uv", "poetry.lock": "Poetry", "pdm.lock": "PDM", "Pipfile.lock": "Pipenv"}
_NODE_LOCKS = {"package-lock.json": "npm", "npm-shrinkwrap.json": "npm", "yarn.lock": "Yarn", "pnpm-lock.yaml": "pnpm", "bun.lockb": "Bun"}
_TEST_GROUPS = ("test", "tests", "testing", "dev")
_JDK_DECLARED = (re.compile(r"JavaLanguageVersion\.of\(\s*(\d+)\s*\)"), re.compile(r"jvmToolchain\(\s*(\d+)\s*\)"),
                 re.compile(r"<maven\.compiler\.(?:release|source)>\s*(\d+)\s*<"), re.compile(r"<release>\s*(\d+)\s*</release>"))
DEFAULT_JDK = 21
MIN_GRADLE_JDK = 17  # current Gradle releases run on JDK 17+


# --- versions ------------------------------------------------------------------------------------

def _version_tuple(text: str) -> tuple[int, ...]:
    return tuple(int(p) for p in re.findall(r"\d+", text)[:3])


def satisfies(version: str, spec: str | None) -> bool:
    """Whether a Python version satisfies a `requires-python` specifier (>=, >, <=, <, ==, !=, ~=; wildcards)."""
    if not spec:
        return True
    have = _version_tuple(version)
    for clause in (c.strip() for c in spec.split(",") if c.strip()):
        match = re.match(r"(~=|==|!=|>=|<=|>|<)\s*([\d.*]+)", clause)
        if not match:
            continue
        op, raw = match.groups()
        want = _version_tuple(raw.replace("*", "0"))
        size = len(want)
        mine = (have + (0, 0, 0))[:size]
        if raw.endswith(".*"):
            prefix = want[:-1]
            equal = have[: len(prefix)] == prefix
            if (op == "==" and not equal) or (op == "!=" and equal):
                return False
            continue
        if op == "~=":
            if mine < want or have[: size - 1] != want[: size - 1]:
                return False
        elif not {"==": mine == want, "!=": mine != want, ">=": mine >= want, "<=": mine <= want,
                  ">": mine > want, "<": mine < want}[op]:
            return False
    return True


# --- Python ------------------------------------------------------------------------------------

def _pyproject(root: Path) -> dict:
    try:
        return tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return {}


UNVERIFIABLE = "<path or URL requirement>"


def python_requirements(root: Path) -> tuple[list[str], list[str], list[Path]]:
    """(distribution names, install arguments, requirement files) the tests need, from the project's own files.
    A path, URL or included file cannot be checked by name: it is listed as UNVERIFIABLE, so it is installed."""
    files = sorted(p for p in root.glob("requirements*.txt") if p.is_file())
    names: list[str] = []
    for path in files:
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.split(" #")[0].strip()
            if not line or line.startswith("#") or line.startswith(("--hash", "--index", "--extra-index", "--find-links", "--trusted")):
                continue
            if line.startswith((".", "/", "-e", "-r", "-c")) or "://" in line or "@" in line.split(";")[0] and " @ " in line:
                names.append(UNVERIFIABLE)
            elif (m := REQUIREMENT_NAME.match(line)) and not line.startswith("-"):
                names.append(m.group(1))
    if files:
        return list(dict.fromkeys(names)), [arg for path in files for arg in ("-r", str(path))], files
    project = _pyproject(root).get("project", {})
    specs = list(project.get("dependencies") or [])
    for group in _TEST_GROUPS:
        specs += list((project.get("optional-dependencies") or {}).get(group) or [])
        specs += [s for s in (_pyproject(root).get("dependency-groups") or {}).get(group) or [] if isinstance(s, str)]
    names = [m.group(1) for s in specs if (m := REQUIREMENT_NAME.match(s))]
    return names, specs, []


_INDEX_OPTION = re.compile(r"^\s*(--index-url|-i|--extra-index-url|--find-links|-f|--trusted-host)(?:\s*=\s*|\s+)(\S+)")


def declared_sources(files: list[Path]) -> list[str]:
    """Where the project's requirement files tell pip to download from (index, extra index, find-links) or to trust
    without TLS verification; pip honors them, so the plan must name them instead of PyPI. Credentials are redacted."""
    from assertiva.process import redact

    out = []
    for path in files:
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            if match := _INDEX_OPTION.match(line):
                option = {"-i": "--index-url", "-f": "--find-links"}.get(match.group(1), match.group(1))
                out.append(f"{option} {redact(match.group(2))} ({path.name})")
    return list(dict.fromkeys(out))


def _probe(python: str) -> dict | None:
    script = "import json, platform, sys; print(json.dumps({'version': platform.python_version(), 'executable': sys.executable}))"
    with probe_directory() as cwd:  # never where the user stands: its modules would shadow the standard library
        result = run_command([python, "-B", "-c", script], cwd, timeout_s=60)
    try:
        return json.loads(result.stdout.strip().splitlines()[-1]) if result.ok else None
    except (ValueError, IndexError):
        return None


def _managed_interpreters() -> list[str]:
    """Interpreters already installed by version managers and per-user installers (never downloaded here):
    uv (UV_PYTHON_INSTALL_DIR or its default), pyenv / pyenv-win, python.org per-user installs on Windows."""
    home = Path.home()
    roots = [Path(os.environ["UV_PYTHON_INSTALL_DIR"])] if os.environ.get("UV_PYTHON_INSTALL_DIR") else []
    if os.name == "nt":
        appdata, local = Path(os.environ.get("APPDATA", home)), Path(os.environ.get("LOCALAPPDATA", home))
        roots += [appdata / "uv" / "python"]
        patterns = [(r, "cpython-*/python.exe") for r in roots] + [
            (home / ".pyenv" / "pyenv-win" / "versions", "*/python.exe"), (local / "Programs" / "Python", "Python3*/python.exe")]
    else:
        roots += [Path(os.environ.get("XDG_DATA_HOME", home / ".local" / "share")) / "uv" / "python"]
        patterns = [(r, "cpython-*/bin/python3") for r in roots] + [(Path(os.environ.get("PYENV_ROOT", home / ".pyenv")) / "versions", "*/bin/python3")]
    found = []
    for base, pattern in patterns:
        if base.is_dir():
            found += sorted((str(p) for p in base.glob(pattern) if p.is_file()), reverse=True)
    return found


def candidate_interpreters(given: str | None) -> list[str]:
    """The interpreter the caller named first, then this one, then those installed (the py launcher, PATH, version
    managers). Interpreters are found, never downloaded: a missing compatible one leaves the run BLOCKED."""
    out = [p for p in (given, sys.executable) if p]
    if os.name == "nt" and shutil.which("py"):
        listed = run_command(["py", "-0p"], Path.cwd(), timeout_s=30)
        out += [line.split()[-1] for line in listed.stdout.splitlines() if line.strip().endswith(".exe")]
    for minor in range(14, 7, -1):
        found = shutil.which(f"python3.{minor}")
        if found:
            out.append(found)
    out += _managed_interpreters()
    return list(dict.fromkeys(out))


def _missing(python: str, names: list[str]) -> list[str]:
    script = ("import importlib.metadata as m, json, sys\nout = []\nfor n in json.loads(sys.argv[1]):\n"
              "    try:\n        m.version(n)\n    except m.PackageNotFoundError:\n        out.append(n)\nprint(json.dumps(out))")
    with probe_directory() as cwd:
        result = run_command([python, "-B", "-c", script, json.dumps(names)], cwd, timeout_s=60)
    try:
        return json.loads(result.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return list(names)


def _python_plan(root: Path, given: str | None, runner_needs: list[str], prepared: Prepared) -> list[Step]:
    from .python_discovery import declared_runners, python_runners

    if not (any(root.glob("**/test*.py")) or declared_runners(root)):
        return []
    spec = _pyproject(root).get("project", {}).get("requires-python")
    names, install, files = python_requirements(root)
    runner = sorted({{"pytest": "pytest", "django": "Django"}.get(r, "") for r in python_runners(root)} - {""})
    names = list(dict.fromkeys([*names, *runner, *runner_needs]))
    current = _probe(given or sys.executable)
    prepared.requirements.append({"ecosystem": "python", "requires_python": spec, "distributions": names,
                                  "files": [p.name for p in files], "interpreter": current})
    divergences = [f"{tool} lockfile {name} is not honored: dependencies come from "
                   + ("the requirement files" if files else "pyproject.toml ranges") for name, tool in _LOCKFILES.items() if (root / name).is_file()]
    compatible = current if current and satisfies(current["version"], spec) else None
    probed = {current["version"]} if current else set()
    if compatible is None:
        for candidate in candidate_interpreters(given)[1:]:
            probe = _probe(candidate)
            if probe:
                probed.add(probe["version"])
            if probe and satisfies(probe["version"], spec):
                compatible = probe
                break
    if compatible is None:
        return [Step("python-interpreter", "python", "select a compatible interpreter",
                     f"requires-python {spec}; available {current['version'] if current else 'none'}", status="BLOCKED",
                     detail=f"no installed Python satisfies {spec} (probed: {', '.join(sorted(probed)) or 'none'}); interpreters are "
                            "found, never downloaded by this version: install a matching one (python.org, uv python install, pyenv) "
                            "and pass --python, or rerun; runtime incompatible, not a project defect")]
    missing = _missing(compatible["executable"], [n for n in names if n != UNVERIFIABLE])
    if UNVERIFIABLE in names:
        missing.append(UNVERIFIABLE)
    if compatible is current and not missing:
        prepared.python = current["executable"]
        return [Step("python-env", "python", "use the given interpreter", "every declared distribution is installed",
                     status="NOT_NEEDED", divergences=divergences)]
    # coverage.py is the engine's measuring instrument: added to an environment being created anyway, and said so
    instrument = ["coverage"] if "coverage" not in {n.lower() for n in names} else []
    if instrument:
        divergences.append("coverage.py is added to the prepared environment by Assertiva to measure coverage; the project does not declare it")
    sources = declared_sources(files)
    if sources:
        divergences.append("the project's requirement files direct pip beyond PyPI: " + "; ".join(sources))
    return [Step("python-env", "python", f"create a virtual environment with Python {compatible['version']} and install "
                 + (", ".join(missing[:8]) + ("…" if len(missing) > 8 else "") if missing else "nothing"),
                 ("interpreter " + (current or {}).get("version", "none") + f" does not satisfy {spec}; " if compatible is not current else "")
                 + (f"{len(missing)} declared distributions are not installed" if missing else "all distributions present"),
                 # an --index-url replaces PyPI; extra indexes and find-links add to it
                 downloads=([] if any(s.startswith("--index-url") for s in sources) else ["PyPI (pip)"])
                 + [f"declared by the project: {s}" for s in sources] if missing else [],
                 runs_third_party_code=bool(missing), divergences=divergences,
                 detail=json.dumps({"root": str(root), "base": compatible["executable"],
                                    "install": [*(install if files else [*install, *runner, *runner_needs]), *instrument],
                                    "missing": missing}))]


def _prepare_python(step: Step, prepared: Prepared) -> None:
    data = json.loads(step.detail)
    venv = prepared.workspace / "env" / "py"
    with probe_directory() as cwd:  # `-m venv` searches the start directory first, like any `-m`
        created = run_command([data["base"], "-m", "venv", str(venv)], cwd, timeout_s=300)
    if not created.ok:
        hint = (f"; the path ({len(str(venv))} characters) may exceed the Windows 260-character limit: a shorter ASSERTIVA_HOME helps"
                if os.name == "nt" and len(str(venv)) > 120 else "")
        raise ProvisioningError(f"virtual environment could not be created: {created.summary()}{hint}")
    python = str(venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python"))
    if data["missing"]:
        from assertiva.workspace import snapshot

        # pip resolves relative requirement paths from its working directory, and builds may write next to the
        # sources (egg-info): it runs in a copy of the project in the run workspace, never in the project.
        source = snapshot(data["root"], prepared.workspace / "env" / "install-source")
        install = [str(source / Path(a).relative_to(data["root"])) if Path(a).is_absolute() and Path(a).is_relative_to(data["root"]) else a
                   for a in data["install"]]
        env = {**os.environ, "PIP_CACHE_DIR": str(tools_dir() / "pip-cache"), "PIP_DISABLE_PIP_VERSION_CHECK": "1", "PIP_NO_INPUT": "1"}
        installed = run_command([python, "-m", "pip", "install", *install], source, env=env, timeout_s=1800)
        if not installed.ok:
            raise ProvisioningError(f"dependencies could not be installed: {installed.summary()}")
    prepared.python = python
    step.detail = f"virtual environment {venv}"


# --- Node --------------------------------------------------------------------------------------

def _node_plan(root: Path, prepared: Prepared) -> list[Step]:
    package = root / "package.json"
    if not package.is_file():
        return []
    try:
        data = json.loads(package.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    deps = {**(data.get("dependencies") or {}), **(data.get("devDependencies") or {})}
    locks = [name for name in _NODE_LOCKS if (root / name).is_file()]
    prepared.requirements.append({"ecosystem": "node", "dependencies": len(deps), "lockfiles": locks,
                                  "engines": (data.get("engines") or {}).get("node"), "installed": (root / "node_modules").is_dir()})
    if not deps or (root / "node_modules").is_dir():
        return [Step("node-modules", "node", "use the project's installed node_modules (linked, not copied)" if deps else "no dependencies",
                     "already installed" if deps else "package.json declares none", status="NOT_NEEDED")]
    npm_lock = next((n for n in locks if _NODE_LOCKS[n] == "npm"), None)
    if not npm_lock:
        manager = _NODE_LOCKS[locks[0]] if locks else None
        return [Step("node-modules", "node", "install dependencies", "node_modules is missing", status="BLOCKED",
                     detail=(f"the project locks dependencies with {manager}; only npm lockfiles are provisioned" if manager
                             else "no lockfile: installing unlocked dependency ranges would not reproduce the project"))]
    if not shutil.which("npm"):
        return [Step("node-modules", "node", "install dependencies with npm ci", "node_modules is missing", status="BLOCKED",
                     detail="npm was not found on PATH; this version does not download Node.js")]
    return [Step("node-modules", "node", f"npm ci --ignore-scripts from {npm_lock} into the run workspace", "node_modules is missing",
                 downloads=["npm registry"], runs_third_party_code=False,
                 divergences=["package install scripts are not run (--ignore-scripts); packages that need them can fail"],
                 detail=json.dumps({"lock": npm_lock}))]


def _prepare_node(step: Step, prepared: Prepared, root: Path) -> None:
    lock = json.loads(step.detail)["lock"]
    target = prepared.workspace / "env" / "node"
    target.mkdir(parents=True, exist_ok=True)
    for name in ("package.json", lock, ".npmrc"):
        if (root / name).is_file() and name != ".npmrc":
            shutil.copy2(root / name, target / name)
    env = {**os.environ, "npm_config_cache": str(tools_dir() / "npm-cache"), "npm_config_audit": "false", "npm_config_fund": "false"}
    installed = run_command([shutil.which("npm"), "ci", "--ignore-scripts", "--no-audit", "--no-fund"], target, env=env, timeout_s=1800)
    if not installed.ok:
        raise ProvisioningError(f"npm ci failed: {installed.summary()}")
    prepared.dirs["node_modules"] = target / "node_modules"
    step.detail = f"node_modules in {target}"


# --- JVM ---------------------------------------------------------------------------------------

def _java_home() -> str | None:
    home = os.environ.get("JAVA_HOME")
    if home and (Path(home) / "bin" / ("java.exe" if os.name == "nt" else "java")).is_file():
        return home
    java = shutil.which("java")
    return str(Path(java).resolve().parent.parent) if java else None


def jdk_major(home: str | Path) -> int | None:
    """The feature version of the JDK at ``home``, from its ``release`` file (``JAVA_VERSION="21.0.5"`` or ``"1.8.0_402"``)."""
    try:
        text = (Path(home) / "release").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    match = re.search(r'^JAVA_VERSION="(\d+)(?:\.(\d+))?', text, re.M)
    if not match:
        return None
    major = int(match.group(1))
    return int(match.group(2) or 0) if major == 1 else major


def declared_jdk(root: Path) -> int | None:
    for path in [*root.glob("*.gradle"), *root.glob("*.gradle.kts"), *root.glob("*/build.gradle*"), root / "pom.xml"]:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for pattern in _JDK_DECLARED:
            if match := pattern.search(text):
                return int(match.group(1))
    return None


def gradle_wrapper(root: Path) -> dict | None:
    """Declared Gradle version and checksum from gradle/wrapper/gradle-wrapper.properties (read, never executed)."""
    path = root / "gradle" / "wrapper" / "gradle-wrapper.properties"
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return None
    props = dict(line.split("=", 1) for line in text.splitlines() if "=" in line and not line.lstrip().startswith("#"))
    url = props.get("distributionUrl", "").replace("\\:", ":")
    match = re.search(r"gradle-([0-9][0-9A-Za-z.\-]*?)-(bin|all)\.zip$", url)
    return {"version": match.group(1), "sha256": props.get("distributionSha256Sum", "").strip() or None, "url": url} if match else None


def _os_arch() -> tuple[str, str]:
    system = {"Windows": "windows", "Darwin": "mac", "Linux": "linux"}.get(platform.system(), platform.system().lower())
    machine = platform.machine().lower()
    arch = {"amd64": "x64", "x86_64": "x64", "arm64": "aarch64", "aarch64": "aarch64"}.get(machine, machine)
    return system, arch


def _jvm_plan(root: Path, prepared: Prepared) -> list[Step]:
    gradle = any((root / n).is_file() for n in ("build.gradle", "build.gradle.kts", "settings.gradle", "settings.gradle.kts"))
    maven = (root / "pom.xml").is_file()
    if not (gradle or maven):
        return []
    feature = declared_jdk(root)
    home = _java_home()
    installed = jdk_major(home) if home else None
    wrapper = gradle_wrapper(root) if gradle else None
    prepared.requirements.append({"ecosystem": "jvm", "build": "gradle" if gradle else "maven", "jdk_declared": feature,
                                  "jdk_available": home, "gradle_wrapper": wrapper})
    steps = []
    # the installed JDK serves when the build's toolchain is that version (or none is declared) and it can run Gradle
    mismatch = home is not None and ((feature is not None and installed != feature) or (gradle and (installed or 0) < MIN_GRADLE_JDK))
    if home is None or mismatch:
        version = feature or DEFAULT_JDK
        why = ("no JDK on this machine" if home is None else
               f"the installed JDK ({installed or 'unknown version'}) is not the build's toolchain {feature}" if feature is not None
               else f"the installed JDK ({installed or 'unknown version'}) cannot run Gradle (needs {MIN_GRADLE_JDK}+)")
        steps.append(Step("jdk", "jvm", f"Temurin JDK {version} into the tools cache",
                          why + ("" if feature else f"; the build declares no toolchain, JDK {DEFAULT_JDK} is used"),
                          downloads=["api.adoptium.net / github.com/adoptium"], detail=json.dumps({"feature": version})))
    else:
        prepared.tools["java_home"] = home
        steps.append(Step("jdk", "jvm", f"use the JDK at {home}", "a JDK is installed", status="NOT_NEEDED"))
    if gradle and any(re.search(r"com\.android\.(application|library)", p.read_text(encoding="utf-8", errors="replace"))
                      for p in [*root.glob("*/build.gradle*"), *root.glob("build.gradle*")] if "apply false" not in p.read_text(encoding="utf-8", errors="replace")):
        sdk = os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT")
        steps.append(Step("android-sdk", "jvm", f"use the Android SDK at {sdk}" if sdk else "an Android SDK",
                          "the build applies the Android Gradle plugin", status="NOT_NEEDED" if sdk else "BLOCKED",
                          detail="" if sdk else "this version does not download the Android SDK (a large download): set ANDROID_HOME to an "
                          "installed SDK; local unit tests stay BLOCKED and instrumented tests need a device or emulator either way"))
    if gradle:
        version = (wrapper or {}).get("version")
        steps.append(Step("gradle", "jvm", f"Gradle {version or 'current'} distribution into the tools cache",
                          "the build declares Gradle" + ("" if wrapper else " without a wrapper; the current release is used"),
                          downloads=["services.gradle.org"],
                          divergences=[] if wrapper else ["no wrapper: the Gradle version the project expects is unknown"],
                          detail=json.dumps(wrapper or {})))
    return steps


def _jdk_from_api(feature: int, system: str, arch: str) -> dict:
    """The current GA build as the Adoptium API states it: link and checksum in one answer."""
    from assertiva.environment import _read_url

    query = f"https://api.adoptium.net/v3/assets/latest/{feature}/hotspot?architecture={arch}&image_type=jdk&os={system}&vendor=eclipse"
    for asset in json.loads(_read_url(query, 1 << 20)):
        binary, package = asset["binary"], asset["binary"]["package"]
        if ((binary["os"], binary["architecture"], binary["image_type"], binary["jvm_impl"]) == (system, arch, "jdk", "hotspot")
                and asset["version"]["major"] == feature and package["link"].startswith("https://github.com/adoptium/")):
            return {"release": asset["release_name"], "link": package["link"], "sha256": package["checksum"], "name": package["name"]}
    raise ProvisioningError(f"it lists no Temurin JDK {feature} for {system} {arch}")


def _temurin_file_version(release: str) -> str:
    """How a GA release tag spells its version in file names: jdk-17.0.9+1 -> 17.0.9_1, jdk8u514-b01 -> 8u514b01."""
    match = re.fullmatch(r"jdk-(\d+(?:\.\d+)*)\+(\d+)", release)
    old = re.fullmatch(r"jdk(8u\d+)-(b\d+)", release)
    if not (match or old):
        raise ProvisioningError(f"the latest release {release!r} is not named like a GA release")
    return "_".join(match.groups()) if match else "".join(old.groups())


def _jdk_from_github(feature: int, system: str, arch: str) -> dict:
    """The same build from the publisher's own release page, where the API's links point: the tag of the latest release
    gives the file name, and the file's metadata must say it is the JDK asked for. No GitHub API, so no rate limit."""
    from urllib.parse import quote, unquote

    from assertiva.environment import _read_url, resolved_url

    releases = f"https://github.com/adoptium/temurin{feature}-binaries/releases"
    release = unquote(resolved_url(f"{releases}/latest").rpartition("/tag/")[2])
    name = f"OpenJDK{feature}U-jdk_{arch}_{system}_hotspot_{_temurin_file_version(release)}.{'zip' if system == 'windows' else 'tar.gz'}"
    link = f"{releases}/download/{quote(release)}/{name}"
    meta = json.loads(_read_url(f"{link}.json", 4 << 20))
    stated = (meta["os"], meta["arch"], meta["binary_type"], meta["version"]["major"], meta["version"]["pre"])
    if stated != (system, arch, "jdk", feature, None):
        raise ProvisioningError(f"the metadata of {name} describes another build: {stated}")
    sha256 = published_sha256(f"{link}.sha256.txt")
    if meta["sha256"].lower() != sha256:
        raise ProvisioningError(f"the two published checksums of {name} differ")
    return {"release": release, "link": link, "sha256": sha256, "name": name}


_JDK_SOURCES = (("api.adoptium.net", _jdk_from_api), ("github.com/adoptium", _jdk_from_github))


def _unavailable(exc: Exception) -> str:
    if isinstance(exc, urllib.error.HTTPError):
        return f"HTTP {exc.code}"
    if isinstance(exc, TimeoutError) or isinstance(getattr(exc, "reason", None), TimeoutError):
        return "timed out"
    if isinstance(exc, (OSError, http.client.HTTPException)):
        return f"unreachable ({getattr(exc, 'reason', None) or exc})"
    return str(exc) if isinstance(exc, ProvisioningError) else "the answer is not the expected JSON"


def _jdk_package(feature: int, system: str, arch: str) -> dict:
    """Link and checksum of the JDK from the first official source that gives them. Each is asked once (issue #55)."""
    unavailable = []
    for source, find in _JDK_SOURCES:
        try:
            return {**find(feature, system, arch), "source": source, "unavailable": unavailable}
        except (ProvisioningError, OSError, http.client.HTTPException, ValueError, LookupError, TypeError, AttributeError) as exc:
            unavailable.append(f"{source}: {_unavailable(exc)}")
    raise ProvisioningError("no official source gave the JDK's link and checksum: " + "; ".join(unavailable))


def _prepare_jdk(step: Step, prepared: Prepared) -> None:
    from assertiva.environment import _extended

    feature = json.loads(step.detail)["feature"]
    system, arch = _os_arch()
    home = tools_dir() / "jdk" / f"temurin-{feature}-{system}-{arch}"
    if (home / "bin").is_dir() and jdk_major(home) == feature:
        step.status = "REUSED"
    else:
        package = _jdk_package(feature, system, arch)
        archive = download(package["link"], package["sha256"], package["name"])  # a mismatch ends here: no other source
        staging = home.with_name(home.name + ".staging")
        shutil.rmtree(_extended(staging), ignore_errors=True)  # deep entries: extended-length paths on Windows
        extract(archive, staging)
        [top] = [p for p in staging.iterdir() if p.is_dir()]
        if (top / "Contents" / "Home").is_dir():  # a macOS bundle keeps the Java home inside
            top = top / "Contents" / "Home"
        if jdk_major(top) != feature:
            raise ProvisioningError(f"{package['name']} holds JDK {jdk_major(top)}, not {feature}")
        (top / "assertiva-source.json").write_text(json.dumps(package, indent=2), encoding="utf-8")
        shutil.rmtree(_extended(home), ignore_errors=True)
        os.replace(top, home)
        shutil.rmtree(_extended(staging), ignore_errors=True)
        if package["unavailable"]:
            step.divergences.append(f"the JDK's link and checksum come from {package['source']} ({'; '.join(package['unavailable'])})")
        step.status = "DONE"
    prepared.tools["java_home"] = str(home)
    step.detail = str(home)


def _prepare_gradle(step: Step, prepared: Prepared) -> None:
    wrapper = json.loads(step.detail) if step.detail else {}
    version = wrapper.get("version")
    if not version:
        from assertiva.environment import _read_url

        version = json.loads(_read_url("https://services.gradle.org/versions/current", 1 << 16))["version"]
    home = tools_dir() / "gradle" / version
    if not (home / "bin").is_dir():
        url = f"https://services.gradle.org/distributions/gradle-{version}-bin.zip"
        sha = wrapper.get("sha256") if wrapper.get("url", "").endswith("-bin.zip") else None
        sha = sha or published_sha256(url + ".sha256")
        archive = download(url, sha, f"gradle-{version}-bin.zip")
        staging = home.with_name(version + ".staging")
        shutil.rmtree(staging, ignore_errors=True)
        extract(archive, staging)
        [top] = [p for p in staging.iterdir() if p.is_dir()]
        home.parent.mkdir(parents=True, exist_ok=True)
        shutil.rmtree(home, ignore_errors=True)
        os.replace(top, home)
        shutil.rmtree(staging, ignore_errors=True)
        if os.name != "nt":
            os.chmod(home / "bin" / "gradle", 0o755)
        step.status = "DONE"
    else:
        step.status = "REUSED"
    prepared.tools["gradle"] = str(home / "bin" / ("gradle.bat" if os.name == "nt" else "gradle"))
    prepared.env["GRADLE_USER_HOME"] = str(tools_dir() / "gradle-home")
    step.detail = str(home)


# --- Go ---

def _go_version(text: str | None) -> tuple[int, ...]:
    """go1.27.5 -> (1, 27, 5); a release candidate counts as its release."""
    return tuple(int(n) for n in re.findall(r"\d+", re.split(r"rc|beta", text or "")[0])[:3])


def _go_plan(root: Path, prepared: Prepared) -> list[Step]:
    from .go_project import modules
    from .go_test import GoTestAdapter, go_executable

    found = [m for m in modules(root) if GoTestAdapter._tested(root, m)]
    if not found:
        return []
    wanted = max((v for m in found for v in (m.go, m.toolchain) if _go_version(v)), key=_go_version, default=None)
    go = go_executable()
    has = run_command([go, "env", "GOVERSION"], root, env={**os.environ, "GOTOOLCHAIN": "local"}, timeout_s=60).stdout.strip() if go else None
    prepared.requirements.append({"ecosystem": "go", "modules": [m.path for m in found], "go_declared": wanted, "go_available": has})
    if go and _go_version(has) >= _go_version(wanted):
        steps = [Step("go", "go", f"use {has}", "Go is installed", status="NOT_NEEDED")]
    else:
        exact = next((m.toolchain.removeprefix("go") for m in found if m.toolchain and m.toolchain.startswith("go")), None)
        steps = [Step("go", "go", f"Go {exact or 'current'} into the tools cache", "no Go on this machine" if not go else f"{has} is older than the project asks for ({wanted})",
                      downloads=["go.dev/dl"], detail=json.dumps({"version": exact}))]
    needing = [m for m in found if m.requires and not (root / m.folder / "vendor/modules.txt").is_file()]
    if needing:
        steps.append(Step("go-modules", "go", "go mod download into the tools cache", "the modules declare dependencies", downloads=["proxy.golang.org", "sum.golang.org"],
                          detail=json.dumps([m.folder for m in needing])))
    return steps


def _go_package(version: str | None, system: str, arch: str) -> dict:
    """File name and checksum of a Go release, from the index go.dev publishes."""
    from assertiva.environment import _read_url

    goos, goarch = {"mac": "darwin"}.get(system, system), {"x64": "amd64", "aarch64": "arm64"}.get(arch, arch)
    index = json.loads(_read_url("https://go.dev/dl/?mode=json" + ("&include=all" if version else ""), 32 << 20))
    for release in index:
        if release["version"] == f"go{version}" if version else release["stable"]:
            for file in release["files"]:
                if (file["os"], file["arch"], file["kind"]) == (goos, goarch, "archive"):
                    return {"version": release["version"], "name": file["filename"], "sha256": file["sha256"], "link": f"https://go.dev/dl/{file['filename']}"}
    raise ProvisioningError(f"go.dev lists no Go {version or 'release'} for {goos} {goarch}")


def _prepare_go(step: Step, prepared: Prepared) -> None:
    from assertiva.environment import _extended

    package = _go_package(json.loads(step.detail)["version"], *_os_arch())
    home = tools_dir() / "go" / package["version"]
    binary = home / "bin" / ("go.exe" if os.name == "nt" else "go")
    if binary.is_file():
        step.status = "REUSED"
    else:
        archive = download(package["link"], package["sha256"], package["name"])
        staging = home.with_name(home.name + ".staging")
        shutil.rmtree(_extended(staging), ignore_errors=True)
        extract(archive, staging)
        (staging / "go" / "assertiva-source.json").write_text(json.dumps(package, indent=2), encoding="utf-8")
        shutil.rmtree(_extended(home), ignore_errors=True)
        os.replace(staging / "go", home)
        shutil.rmtree(_extended(staging), ignore_errors=True)
        step.status = "DONE"
    prepared.tools["go"] = str(binary)
    prepared.path_prefix.insert(0, str(binary.parent))
    step.detail = str(home)


def _prepare_go_modules(step: Step, prepared: Prepared, root: Path) -> None:
    """The dependencies of each module, in a cache of the tools folder. No project code runs, Go checks `go.sum`, and it
    works on a copy of `go.mod` and `go.sum`, so the project's own files are never written."""
    from .go_test import go_executable

    go = prepared.tools.get("go") or go_executable()
    if not go:
        raise ProvisioningError("there is no Go to download the modules with")
    prepared.env["GOMODCACHE"] = str(tools_dir() / "go-modules")
    env = {**os.environ, **prepared.env, "GOTOOLCHAIN": "local", "GOWORK": "off", "GOFLAGS": "-modcacherw"}  # a cache a person can delete
    for folder in json.loads(step.detail):
        with tempfile.TemporaryDirectory(prefix="assertiva-gomod-") as tmp:
            for name in ("go.mod", "go.sum"):
                if (root / folder / name).is_file():
                    shutil.copy2(root / folder / name, tmp)
            result = run_command([go, "mod", "download", f"-modfile={Path(tmp) / 'go.mod'}"], root / folder, env=env, timeout_s=900)
        if not result.ok:
            raise ProvisioningError(f"go mod download in {folder or '.'}: {result.summary()}")
    step.detail = prepared.env["GOMODCACHE"]


def _packages_plan(root: Path, prepared: Prepared) -> list[Step]:
    """NuGet packages and crates. Only the packages: a missing SDK or toolchain is reported, not installed."""
    from .cargo_test import cargo_executable
    from .dotnet_test import dotnet_executable, test_projects
    from .rust_tests import packages, tested

    steps = []
    if projects := test_projects(root):
        prepared.requirements.append({"ecosystem": "dotnet", "projects": projects, "dotnet_available": bool(dotnet_executable())})
        if dotnet_executable():
            steps.append(Step("nuget-packages", "dotnet", "dotnet restore on a copy of the project, into the tools cache", "the test projects reference packages",
                              downloads=["api.nuget.org or the project's NuGet sources"], runs_third_party_code=True, detail=json.dumps(projects)))
    if crates := [f for f in packages(root) if tested(root, f)]:
        prepared.requirements.append({"ecosystem": "rust", "packages": [f or "." for f in crates], "cargo_available": bool(cargo_executable())})
        needing = [f for f in crates if _external_crates(root / f / "Cargo.toml")]
        if needing and cargo_executable() and not (root / "vendor").is_dir():
            steps.append(Step("cargo-crates", "rust", "cargo fetch on a copy of the project, into the tools cache", "the packages declare dependencies",
                              downloads=["index.crates.io", "static.crates.io"], detail=json.dumps(needing)))
    return steps


def _external_crates(manifest: Path) -> bool:
    """Whether a package needs a crate that is not a folder of the project."""
    try:
        data = tomllib.loads(manifest.read_text(encoding="utf-8", errors="replace"))
    except (OSError, tomllib.TOMLDecodeError):
        return False
    tables = [data, *(t for t in (data.get("target") or {}).values() if isinstance(t, dict))]
    wanted = [spec for t in tables for key in ("dependencies", "dev-dependencies", "build-dependencies") for spec in (t.get(key) or {}).values()]
    return any(not (isinstance(spec, dict) and "path" in spec) for spec in wanted)


def _prepare_packages(step: Step, prepared: Prepared, root: Path) -> None:
    """Download with the project's own package manager, on a copy, so that no lockfile or `obj` folder is written in the project.
    MSBuild evaluates the project's files to restore them: like every installer, this runs only with consent."""
    from assertiva.workspace import remove_tree, snapshot

    from .cargo_test import CargoTestAdapter, cargo_executable
    from .dotnet_test import DotnetTestAdapter, dotnet_executable

    dotnet = step.step_id == "nuget-packages"
    variable, cache = ("NUGET_PACKAGES", tools_dir() / "nuget-packages") if dotnet else ("CARGO_HOME", tools_dir() / "cargo-home")
    base = DotnetTestAdapter.environment if dotnet else {k: v for k, v in CargoTestAdapter.environment.items() if k != "CARGO_NET_OFFLINE"}
    cache.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, **prepared.env, **base, variable: str(cache)}
    copy = snapshot(root)
    try:
        for part in json.loads(step.detail):
            command = [dotnet_executable(), "restore", str(copy / part)] if dotnet else [cargo_executable(), "fetch"]
            result = run_command(command, copy if dotnet else copy / part, env=env, timeout_s=900)
            if not result.ok:
                raise ProvisioningError(f"{'dotnet restore' if dotnet else 'cargo fetch'} in {part or '.'}: {result.summary().replace(str(copy), '.')}")
    finally:
        remove_tree(copy)
    prepared.env[variable] = step.detail = str(cache)


# --- plan and prepare --------------------------------------------------------------------------

def plan(root: str | Path, python: str | None, prepared: Prepared) -> list[Step]:
    root = Path(root)
    steps = [*_python_plan(root, python, [], prepared), *_node_plan(root, prepared), *_jvm_plan(root, prepared), *_go_plan(root, prepared), *_packages_plan(root, prepared)]
    from .services import service_plan

    steps += service_plan(root, prepared)
    return steps


def prepare(root: str | Path, steps: list[Step], prepared: Prepared, consented: bool) -> None:
    """Carry out the plan in the run workspace when the user consented; otherwise mark what needed consent BLOCKED."""
    from .services import prepare_service

    root = Path(root)
    handlers = {"python-env": lambda s: _prepare_python(s, prepared), "node-modules": lambda s: _prepare_node(s, prepared, root),
                "jdk": lambda s: _prepare_jdk(s, prepared), "gradle": lambda s: _prepare_gradle(s, prepared),
                "go": lambda s: _prepare_go(s, prepared), "go-modules": lambda s: _prepare_go_modules(s, prepared, root),
                **dict.fromkeys(("nuget-packages", "cargo-crates"), lambda s: _prepare_packages(s, prepared, root))}
    for step in steps:
        if step.status != "PLANNED":
            continue
        handler = handlers.get(step.step_id) or (lambda s: prepare_service(s, prepared))
        if not consented:
            step.status = "BLOCKED"
            step.detail = "needs the user's consent to download and install (audit --provision, or provision = true in consent.toml)"
            continue
        started = time.perf_counter()
        try:
            handler(step)
            if step.status == "PLANNED":
                step.status = "DONE"
        except (ProvisioningError, OSError, ValueError, KeyError, IndexError) as exc:
            step.status = "FAILED"
            step.detail = f"{type(exc).__name__}: {exc}"[:400]
        step.duration_s = round(time.perf_counter() - started, 3)
    if "java_home" in prepared.tools:
        prepared.env["JAVA_HOME"] = prepared.tools["java_home"]
        prepared.path_prefix.insert(0, str(Path(prepared.tools["java_home"]) / "bin"))
