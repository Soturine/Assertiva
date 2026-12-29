"""Command-line knowledge: which known tool a shell command invokes, and as what kind of check.

This table is adapter knowledge, not core policy. Anything not recognized is returned
as UNKNOWN with the command preserved; it is never guessed to be a test or a gate.
"""

from __future__ import annotations

import posixpath
import re
import shlex
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any

from assertiva.verification import VerificationKind as K

_SPLIT = re.compile(r"\s*(?:&&|\|\||;)\s*")
_ENV_ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_PYTHON = re.compile(r"^(?:python(?:\d+(?:\.\d+)?)?|py)$")
_PYTHON_OPTIONS_WITH_VALUES = {"-X", "-W", "--check-hash-based-pycs"}
_WRAPPERS = {("python", "-m"), ("python3", "-m"), ("py", "-m"), ("uv", "run"), ("poetry", "run"), ("pipenv", "run"), ("npx",), ("bundle", "exec"), ("pnpm", "exec"), ("yarn",)}

# (tool, optional subcommand) -> kind. Subcommand None matches any.
_TOOLS: dict[tuple[str, str | None], K] = {
    ("pytest", None): K.TEST, ("py.test", None): K.TEST, ("unittest", None): K.TEST,
    ("jest", None): K.TEST, ("vitest", None): K.TEST, ("mocha", None): K.TEST,
    ("playwright", "test"): K.TEST, ("cypress", "run"): K.TEST,
    ("node", "--test"): K.TEST, ("go", "test"): K.TEST, ("go", "vet"): K.STATIC_ANALYSIS, ("go", "build"): K.BUILD,
    ("gotestsum", None): K.TEST, ("gofmt", None): K.FORMAT, ("goimports", None): K.FORMAT, ("golangci-lint", "fmt"): K.FORMAT,
    ("golangci-lint", None): K.LINT, ("staticcheck", None): K.STATIC_ANALYSIS, ("govulncheck", None): K.DEPENDENCY,
    ("gosec", None): K.SECURITY, ("gremlins", None): K.MUTATION,
    ("busted", None): K.TEST, ("luarocks", "test"): K.TEST, ("luacheck", None): K.LINT, ("stylua", None): K.FORMAT,
    ("cargo", "test"): K.TEST, ("cargo", "clippy"): K.LINT, ("cargo", "build"): K.BUILD, ("cargo", "fmt"): K.FORMAT,
    ("ctest", None): K.TEST, ("phpunit", None): K.TEST, ("pest", None): K.TEST, ("rspec", None): K.TEST, ("bats", None): K.TEST, ("swift", "test"): K.TEST,
    ("dart", "test"): K.TEST, ("flutter", "test"): K.TEST, ("mix", "test"): K.TEST, ("sbt", None): K.TEST, ("cargo", "nextest"): K.TEST, ("cargo", "mutants"): K.MUTATION,
    ("cmake", "--build"): K.BUILD, ("dotnet-stryker", None): K.MUTATION, ("infection", None): K.MUTATION, ("cargo", "audit"): K.DEPENDENCY, ("cargo", "deny"): K.DEPENDENCY,
    ("phpstan", None): K.STATIC_ANALYSIS, ("psalm", None): K.STATIC_ANALYSIS, ("php-cs-fixer", None): K.FORMAT, ("rubocop", None): K.LINT,
    ("clang-tidy", None): K.STATIC_ANALYSIS, ("cppcheck", None): K.STATIC_ANALYSIS, ("clang-format", None): K.FORMAT, ("shellcheck", None): K.LINT,
    ("dotnet", "test"): K.TEST, ("dotnet", "build"): K.BUILD, ("dotnet", "format"): K.FORMAT,
    ("mvn", None): K.TEST, ("gradle", None): K.TEST, ("./gradlew", None): K.TEST, ("./mvnw", None): K.TEST,
    ("ruff", "format"): K.FORMAT, ("ruff", None): K.LINT, ("flake8", None): K.LINT, ("pylint", None): K.LINT,
    ("eslint", None): K.LINT, ("black", None): K.FORMAT, ("isort", None): K.FORMAT, ("prettier", None): K.FORMAT,
    ("mypy", None): K.TYPECHECK, ("pyright", None): K.TYPECHECK, ("tsc", None): K.TYPECHECK,
    ("bandit", None): K.SECURITY, ("semgrep", None): K.SECURITY,
    ("pip-audit", None): K.DEPENDENCY, ("safety", None): K.DEPENDENCY, ("npm", "audit"): K.DEPENDENCY,
    ("build", None): K.PACKAGE, ("twine", "check"): K.PACKAGE, ("npm", "pack"): K.PACKAGE,
    ("coverage", None): K.COVERAGE, ("mutmut", None): K.MUTATION, ("cosmic-ray", None): K.MUTATION, ("stryker", None): K.MUTATION,
    ("docker", "build"): K.CONTAINER, ("alembic", "upgrade"): K.MIGRATION,
    ("npm", "test"): K.TEST, ("npm", "run"): K.UNKNOWN, ("pre-commit", "run"): K.CUSTOM,
    ("compileall", None): K.STATIC_ANALYSIS,
    ("docker", "run"): K.CONTAINER, ("docker", "compose"): K.CONTAINER, ("docker-compose", None): K.CONTAINER,
    ("mosquitto", None): K.CUSTOM, ("mosquitto_pub", None): K.CUSTOM, ("mosquitto_sub", None): K.CUSTOM,
    ("mysql", None): K.CUSTOM, ("mysqladmin", None): K.CUSTOM,
    ("twine", "upload"): K.DEPLOY, ("docker", "push"): K.DEPLOY, ("kubectl", "apply"): K.DEPLOY, ("helm", "upgrade"): K.DEPLOY,
    ("helm", "install"): K.DEPLOY, ("gh", "release"): K.DEPLOY,
    # API collection runners (AS-API-01): tests, but of a service they reach over the network
    ("hurl", None): K.TEST, ("bru", "run"): K.TEST, ("newman", "run"): K.TEST, ("postman", "collection"): K.TEST, ("inso", "run"): K.TEST,
}
# Their requests go to the hosts the collection or its environment names, outside the disposable copy: reproducing one
# needs the user's consent for that exact command, even though it is a test (see hurl.target_policy for Hurl files).
API_COLLECTION_TOOLS = frozenset({"hurl", "bru run", "newman run", "postman collection", "inso run"})
# Kinds whose recognized tools only read the (disposable) copy: reproducible without asking.
SAFE_KINDS = frozenset({K.LINT, K.FORMAT, K.TYPECHECK, K.STATIC_ANALYSIS, K.PACKAGE, K.BUILD})
# Kinds that run when named: the safe kinds and test runners (running the tests is what an audit asks for;
# they run project code in the copy with credentials withheld). Everything else needs an authorization.
RUN_WHEN_NAMED = SAFE_KINDS | {K.TEST}
# Build-tool goals/tasks that publish or deploy: such an invocation is a DEPLOY, whatever else it runs.
_BUILD_TOOLS = {"mvn", "./mvnw", "mvnw", "gradle", "./gradlew", "gradlew"}
# a project's own wrapper script, by every name a CI shell uses for it
_WRAPPER_SPELLINGS = {"gradlew": "./gradlew", "gradlew.bat": "./gradlew", "gradlew.cmd": "./gradlew",
                      "mvnw": "./mvnw", "mvnw.cmd": "./mvnw", "mvnw.bat": "./mvnw"}
PROJECT_WRAPPERS = frozenset(_WRAPPER_SPELLINGS.values())
_PUBLISHING_GOALS = re.compile(r"^(deploy|publish\w*|release:\w+|jib:build|dockerPush|uploadArchives|bintrayUpload)$", re.I)
_SHELL = re.compile(r"\$\{\{|&&|\|\||[;|<>`$*?]")
_MANAGE_PY = {"test": K.TEST, "check": K.STATIC_ANALYSIS, "migrate": K.MIGRATION, "makemigrations": K.MIGRATION, "compilemessages": K.LOCALIZATION}
_SETUP = {
    ("pip", "install"), ("pip", "download"), ("venv", None), ("cd", None), ("echo", None), ("mkdir", None), ("export", None),
    ("source", None), ("npm", "ci"), ("npm", "install"), ("apt-get", None), ("sudo", None), ("uv", "sync"), ("uv", "pip"),
    ("poetry", "install"), ("pipx", "install"), ("luarocks", "install"), ("go", "mod"), ("go", "install"), ("go", "get"),
    ("go", "env"), ("go", "version"), ("dotnet", "restore"), ("dotnet", "nuget"), ("cargo", "fetch"),
    ("cargo", "install"), ("bundle", "install"), ("composer", "install"), ("gem", "install"), ("rustup", None), ("cmake", "-S"), ("cmake", "-B"), ("cmake", "--preset"), ("ls", None), ("cat", None), ("set", None),
    # moving files and downloading browsers prepare a step; they verify nothing
    ("cp", None), ("mv", None), ("rm", None), ("playwright", "install"), ("playwright", "install-deps"),
}


@dataclass(frozen=True)
class CommandClass:
    kind: K
    tool: str
    runner_args: tuple[str, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)
    setup_only: bool = False
    unclassified: tuple[str, ...] = ()
    # every recognized command of the step, in order (AXF-02): {"tool", "kind", "runner_args", "command", "directory"};
    # `directory` is where a preceding literal `cd` leads, relative to the step's start ("" = unchanged), None when a
    # `cd` target is not literal (a variable, an absolute or parent path): then where the command runs is unknown
    invocations: tuple[dict, ...] = ()


def without_environment(tokens: list[str]) -> list[str]:
    """`CI=1 npm test`, `env -i CI=1 npm test` and `cross-env CI=1 npm test` run `npm test`. An `env` whose options say more
    than which variables the command gets (`-C DIR` runs it elsewhere), or that names no command, is left as it is."""
    start = 0
    if len(tokens) > 1 and tokens[0] == "cross-env":
        start = 1
    elif tokens and tokens[0] == "env":
        rest = _after_env_options(tokens[1:])
        if not rest:
            return tokens
        tokens = rest
    while start < len(tokens) and _ENV_ASSIGNMENT.match(tokens[start]):
        start += 1
    return tokens[start:]


def _after_env_options(rest: list[str]) -> list[str] | None:
    """What follows the options of `env` that only choose variables; None when another option is there."""
    while rest and rest[0].startswith("-"):
        option, _, value = rest[0].partition("=")
        if option in ("-", "-i", "--ignore-environment", "-v", "--debug") or option == "--unset" and value or re.fullmatch(r"-u\w+", option):
            rest = rest[1:]
        elif option in ("-u", "--unset"):
            rest = rest[2:]
        elif option in ("-S", "--split-string"):  # one string holding the options, the variables and the command
            given = value or (rest[1] if len(rest) > 1 else "")
            try:
                rest = [*shlex.split(given), *rest[1 if value else 2:]]
            except ValueError:
                return None
        else:
            return rest[1:] if option == "--" else None
    return rest


def without_corepack(tokens: list[str]) -> list[str]:
    """`corepack pnpm check` runs `pnpm check`: Corepack only picks the package manager's version (`corepack
    <pnpm|yarn|npm>[@version] ...`, nodejs/corepack README). Its own commands (`corepack enable`) are left as they are."""
    if len(tokens) > 1 and tokens[0] == "corepack" and (manager := tokens[1].partition("@")[0]) in {"npm", "pnpm", "yarn"}:
        return [manager, *tokens[2:]]
    return tokens


def _tokens(segment: str) -> list[str]:
    # a Windows path as the executable (`.\gradlew.bat`, `C:\venv\Scripts\pytest.exe`): POSIX splitting would drop
    # its backslashes as escapes
    segment = re.sub(r"^\s*([^\s\"']+)", lambda m: m.group(1).replace("\\", "/"), segment)
    try:
        tokens = shlex.split(segment, posix=True)
    except ValueError:
        tokens = segment.split()
    tokens = _without_redirections(tokens)
    tokens = without_environment(tokens)
    if tokens and ("/" in tokens[0] or "\\" in tokens[0]) and not tokens[0].startswith("./"):
        tokens[0] = PurePosixPath(tokens[0].replace("\\", "/")).name  # .venv/bin/pytest -> pytest
    if tokens and tokens[0].endswith(".exe"):
        tokens[0] = tokens[0][:-4]
    if tokens:  # gradlew, gradlew.bat, .\gradlew.bat, mvnw.cmd: one wrapper, whatever the shell spells it
        tokens[0] = _WRAPPER_SPELLINGS.get(PurePosixPath(tokens[0].replace("\\", "/")).name.lower(), tokens[0])
    if tokens and _PYTHON.match(tokens[0]):  # python -X utf8 -u -m unittest -> python -m unittest
        rest, i = tokens[1:], 0
        while i < len(rest) and rest[i].startswith("-") and rest[i] not in {"-m", "-c", "-"}:
            i += 2 if rest[i] in _PYTHON_OPTIONS_WITH_VALUES else 1
        tokens = ["python", *rest[i:]]
    tokens = without_corepack(tokens)
    changed = True
    while changed and tokens:
        changed = False
        for wrapper in _WRAPPERS:
            if tuple(tokens[: len(wrapper)]) == wrapper and len(tokens) > len(wrapper):
                tokens, changed = tokens[len(wrapper):], True
                break
    return tokens


_PIO = {"pio", "platformio"}


def _platformio(tokens: list[str]) -> tuple[K, str, tuple[str, ...], dict[str, Any]] | None:
    """PlatformIO (TCC-A04/A13): `pio test -e native` runs unit tests on this host; `pio test -e <board>` builds, uploads
    and runs them on a connected device (hardware in the loop); `pio run` builds firmware, which tests nothing."""
    sub = tokens[1] if len(tokens) > 1 else None
    envs = [tokens[i + 1] for i, t in enumerate(tokens[:-1]) if t in ("-e", "--environment")]
    meta: dict[str, Any] = {"environments": envs}
    if sub == "test":
        if "--without-testing" in tokens:
            return K.BUILD, "pio test", tuple(tokens[2:]), {**meta, "modality": "FIRMWARE_BUILD"}
        native = bool(envs) and all("native" in e.lower() or e.lower() in ("host", "desktop") for e in envs)
        modality = "NATIVE_HOST" if native else "TARGET_DEVICE"
        if not envs:
            meta["limitation"] = "no -e environment named: which targets run (host or device) depends on platformio.ini"
        return K.TEST, "pio test", tuple(tokens[2:]), {**meta, "modality": modality if envs else "UNKNOWN"}
    if sub == "run":
        uploads = any(t in ("upload", "-t", "--target") for t in tokens[2:]) and "upload" in tokens
        return (K.DEPLOY if uploads else K.BUILD), "pio run", tuple(tokens[2:]), {**meta, "modality": "FIRMWARE_UPLOAD" if uploads else "FIRMWARE_BUILD"}
    if sub == "check":
        return K.STATIC_ANALYSIS, "pio check", tuple(tokens[2:]), meta
    return None


def _classify_segment(segment: str) -> tuple[K | None, str, tuple[str, ...], dict[str, Any]] | None:
    """None for setup; (None, ...) for unknown; else (kind, tool, args, metadata)."""
    tokens = _tokens(segment)
    if tokens and tokens[0] in _PIO and (pio := _platformio(tokens)):
        return pio
    if tokens[:2] == ["coverage", "run"] and "-m" in tokens[2:-1]:  # coverage run [opts] -m pytest ... runs pytest, measured
        inner = tokens[tokens.index("-m", 2) + 1:]
        classified = _classify_segment(" ".join(shlex.quote(t) for t in ["python", "-m", *inner]))
        if classified and classified[0] not in (None, K.UNKNOWN):
            kind, tool, args, metadata = classified
            return kind, tool, args, {**metadata, "measured_by": "coverage"}
    if not tokens:
        return None
    head, sub = tokens[0], (tokens[1] if len(tokens) > 1 else None)
    if (head, sub) in _SETUP or (head, None) in _SETUP:
        return None
    if head in {"python", "python3", "py"} and sub and sub.endswith("manage.py") and len(tokens) > 2:
        kind = _MANAGE_PY.get(tokens[2])
        if kind:
            return kind, f"manage.py {tokens[2]}", tuple(tokens[3:]), {}
    if sub is not None and (head, sub) in _TOOLS:
        kind, tool, args = _TOOLS[(head, sub)], f"{head} {sub}", tuple(tokens[2:])
        if head == "pre-commit":
            hook_ids = [t for t in tokens[2:] if not t.startswith("-")]
            return kind, "pre-commit", args, {"runs_hooks": hook_ids or ["*"]}
        return kind, tool, args, {}
    if head in _BUILD_TOOLS and any(_PUBLISHING_GOALS.match(t.rsplit(":", 1)[-1] if t.startswith(":") else t) for t in tokens[1:]):
        return K.DEPLOY, head, tuple(tokens[1:]), {}
    if (head, None) in _TOOLS:
        return _TOOLS[(head, None)], head, tuple(tokens[1:]), {}
    return K.UNKNOWN, " ".join(tokens), (), {}


@dataclass(frozen=True)
class ReproductionPlan:
    argv: tuple[str, ...] | None
    needs_authorization: bool
    reason: str


def is_compound(command: str) -> bool:
    """More than one plain command line: pipes, chains, redirections, substitutions or several lines."""
    lines = [line for line in command.splitlines() if line.strip()]
    return len(lines) != 1 or bool(_SHELL.search(lines[0]))


def reproduction_plan(check, python: str) -> ReproductionPlan:
    """How (and whether) a discovered check may be reproduced locally in a disposable copy.

    DISCOVERED is not AUTHORIZED: only recognized, side-effect-free checks run without an
    explicit authorization; deploys never run; compound shell steps are not reproduced.
    """
    kind = check.kind
    if not check.command:
        return ReproductionPlan(None, False, "no command to reproduce (action or reusable workflow)")
    if (getattr(check, "metadata", None) or {}).get("declared_gate"):
        return ReproductionPlan(None, False, "a declared gate's own command is never executed, with or without consent")
    if kind is K.DEPLOY:
        return ReproductionPlan(None, False, "deploy/publish checks are never executed by Assertiva")
    if is_compound(check.command):
        return ReproductionPlan(None, False, "compound shell step is not reproduced")
    lines = [line for line in check.command.splitlines() if line.strip()]
    if check.metadata.get("working_directory"):
        return ReproductionPlan(None, False, "working-directory is not reproduced")
    try:
        argv = shlex.split(lines[0], posix=True)
    except ValueError:
        return ReproductionPlan(None, False, "command could not be parsed")
    if check.metadata.get("modality") in ("TARGET_DEVICE", "UNKNOWN") and str(check.tool).startswith("pio"):
        return ReproductionPlan(None, False, "runs on a connected device (hardware in the loop) or on targets not named: "
                                             "never run by Assertiva; a host build or native test is not device evidence")
    if check.tool in PROJECT_WRAPPERS:  # the same refusal on every OS: never a raw launch of ./gradlew or gradlew.bat
        return ReproductionPlan(None, False, f"the project's {check.tool[2:]} wrapper is never executed (it runs the committed "
                                             "wrapper jar and downloads a distribution); its build tool's adapter reproduces "
                                             "test tasks with a prepared distribution, and this step names none it can run")
    if argv and PurePosixPath(argv[0].replace("\\", "/")).name in {"python", "python3", "py", "python.exe"}:
        argv[0] = python
    if check.tool in API_COLLECTION_TOOLS:
        return ReproductionPlan(tuple(argv), True, "API collection run: it sends requests to the hosts the collection and its "
                                                   "environment name, outside the disposable copy; it runs only with consent for this command")
    return ReproductionPlan(tuple(argv), kind not in RUN_WHEN_NAMED, f"{kind.value} check")


def _strip_comment(line: str) -> str:
    """A shell line without its comment: `#` starts one only at the start of a word and outside quotes (`a#b` is a
    word), so `pytest tests/a  # tests/b nightly` selects tests/a only (DG-0101-08)."""
    quote, previous = None, " "
    for index, char in enumerate(line):
        if quote:
            quote = None if char == quote else quote
        elif char in "'\"":
            quote = char
        elif char == "#" and previous.isspace():
            return line[:index].rstrip()
        previous = char
    return line


def _pipeline(segment: str) -> tuple[str, bool]:
    """The first command of a pipeline and whether anything is piped after it (`pytest tests | tee log`): the rest of
    the pipeline is not the runner's arguments (DG-0101-10). `||` is split earlier; quotes are respected."""
    quote = None
    for index, char in enumerate(segment):
        if quote:
            quote = None if char == quote else quote
        elif char in "'\"":
            quote = char
        elif char == "|":
            return segment[:index].rstrip(), True
    return segment, False


# `cmd || true`, `|| :`, `|| exit 0`, `|| echo ...`: the line succeeds whatever cmd returned, in any shell (DG-0101-11)
_IGNORED = re.compile(r"\|\|\s*(?:true|:|exit\s+0|echo\b.*)\s*$")
_REDIRECTION = re.compile(r"^\d*(?:>>?|<|>&|&>)(.*)$")


def _without_redirections(tokens: list[str]) -> list[str]:
    """`2>&1`, `>out.txt`, `> out.txt`, `<in` are the shell's, not the command's arguments."""
    out, skip = [], False
    for token in tokens:
        if skip:
            skip = False
            continue
        match = _REDIRECTION.match(token)
        if match:
            skip = not match.group(1)  # `>` alone: the next token is its target
            continue
        out.append(token)
    return out


def _change_directory(current: str | None, segment: str) -> str | None:
    """The directory after `cd X` / `pushd X` (relative to the step's start), or None when X is not a literal path
    inside it. `cd` with no argument goes home: unknown too."""
    tokens = _tokens(segment)
    target = tokens[1] if len(tokens) > 1 else None
    if current is None or target is None or any(c in target for c in "$~`%") or target.startswith(("/", "\\")) or ":" in target:
        return None
    joined = posixpath.normpath(posixpath.join(current or ".", target.replace("\\", "/")))
    return None if joined == ".." or joined.startswith("../") else ("" if joined == "." else joined)


def classify_command(command: str) -> CommandClass:
    lines = [_strip_comment(line.strip()) for line in command.splitlines()]
    segments = [(s, bool(_IGNORED.search(line))) for line in lines for s in _SPLIT.split(line) if s]
    classified, directory, invocations = [], "", []
    for whole, ignored in segments:
        segment, piped = _pipeline(whole)
        head = (_tokens(segment) or [""])[0]
        if head in ("cd", "pushd"):
            directory = _change_directory(directory, segment)
        elif head == "popd":
            directory = None  # the stack is not followed
        found = _classify_segment(segment)
        classified.append((segment, found))
        if found is not None and found[0] is not K.UNKNOWN:
            invocations.append({"tool": found[1], "kind": found[0].value, "runner_args": list(found[2]), "command": segment,
                                "directory": directory, "piped": piped, "status_ignored": ignored})
    meaningful = [(s, c) for s, c in classified if c is not None]
    if not meaningful:
        return CommandClass(K.UNKNOWN, command.strip(), setup_only=True)
    known = [(s, c) for s, c in meaningful if c[0] is not K.UNKNOWN]
    unknown = tuple(s for s, c in meaningful if c[0] is K.UNKNOWN)
    if not known:
        return CommandClass(K.UNKNOWN, meaningful[0][1][1], unclassified=unknown)
    kind, tool, args, metadata = known[0][1]
    return CommandClass(kind, tool, args, metadata, unclassified=unknown, invocations=tuple(invocations))
