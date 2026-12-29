"""`cargo test` in every package, one command per target (library, binaries, each file of `tests/`, documentation), so every
result has its target. libtest writes text: a test that was started and has no result is an error here, because a test that
ends the process hides the others and Cargo still ends with code 0.

A run is offline: a crate that is not on this machine is BLOCKED (`--provision` prepares it).
"""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
from pathlib import Path, PurePosixPath

from assertiva.models import Outcome, RunEvidence
from assertiva.verification import SupportLevel

from .native_run import NativeRunner, Read, Unit, distinct, in_project, last_lines, named

_RESULT = re.compile(r"^test (?P<name>.+?)(?: - should panic)? \.\.\. (?P<rest>.*)$", re.M)
_ENDS = re.compile(r"(?P<state>ok|FAILED|ignored)(?:, (?P<why>.*)| <.*>)?\s*\Z")
_ALONE = re.compile(r"^(?P<state>ok|FAILED)\s*$", re.M)
_DOC = re.compile(r"(?P<file>\S+\.(?:rs|md)) - (?P<name>.*)\Z")
_DETAIL = re.compile(r"^---- (?P<name>.+?) stdout ----\n(?P<text>.*?)(?=^---- .+? stdout ----$|^failures:$|\Z)", re.M | re.S)
_COUNTS = re.compile(r"^test result: \w+\. (\d+) passed; (\d+) failed; (\d+) ignored; (\d+) measured; (\d+) filtered out", re.M)
_STARTED = re.compile(r"^running (\d+) tests?$", re.M)
_BLOCKED = (
    (re.compile(r"no matching package named|failed to (?:download|get|load source)|--offline was specified|you're using offline mode|unable to update registry", re.I),
     "crates of the project are not on this machine"),
    (re.compile(r"requires rustc \S+|is not installed|not a supported edition|feature `\S+` is required", re.I), "the project needs another Rust toolchain"),
    (re.compile(r"linker `[^`]+` not found|link\.exe not found|could not find native static library", re.I), "a linker or native library is not on this machine"),
)
_STATES = {"ok": Outcome.PASSED, "FAILED": Outcome.FAILED, "ignored": Outcome.SKIPPED}
_FLAGS = {"lib": ["--lib"], "rlib": ["--lib"], "dylib": ["--lib"], "cdylib": ["--lib"], "staticlib": ["--lib"], "proc-macro": ["--lib"]}


def cargo_executable() -> str | None:
    """The Cargo to run: ASSERTIVA_CARGO when set (and present), otherwise `cargo` on PATH."""
    configured = os.environ.get("ASSERTIVA_CARGO")
    if configured:
        return configured if Path(configured).is_file() else None
    return shutil.which("cargo")


def read_libtest(text: str, identify, root: Path, folder: str = "") -> Read:
    """The results of one or more test binaries. ``identify`` gives the project's id of a reported name; a documentation test
    is named by its file, from ``folder`` (the package) or from the project."""
    read = Read()
    text = text.replace("\r\n", "\n")
    details: dict[str, list[str]] = {}
    for found in _DETAIL.finditer(text):
        details.setdefault(found["name"], []).append(found["text"].strip())
    matches = list(_RESULT.finditer(text))
    for index, found in enumerate(matches):
        ends = _ENDS.search(found["rest"])
        if ends is None:  # what the test printed came between its name and its result
            stop = matches[index + 1].start() if index + 1 < len(matches) else len(text)
            ends = _ALONE.search(text, found.end(), stop)
        if ends is None:
            read.errors.append(f"{found['name']}: started and has no result")
            continue
        outcome = _STATES[ends["state"]]
        document = _DOC.match(found["name"])
        if document:
            inside = "/".join(filter(None, (folder, document["file"].replace("\\", "/"))))
            test_id = f"{inside if (root / inside).is_file() else document['file']}::doc {document['name'].strip()}"
        else:
            test_id = identify(found["name"])
        said = details.get(found["name"], [])
        message = in_project(said.pop(0) if said else None, root) if outcome is Outcome.FAILED else None
        if outcome is Outcome.SKIPPED:
            message = ends.groupdict().get("why") or None
        read.invocations.append(named(test_id, outcome, message=message, file=test_id.partition("::")[0] if ".rs::" in test_id or ".md::" in test_id else None))
    started, shown = sum(int(n) for n in _STARTED.findall(text)), len(matches)
    counted = sum(int(a) + int(b) + int(c) + int(d) for a, b, c, d, _ in _COUNTS.findall(text))
    if (lost := max(started, counted) - shown - len(re.findall(r"^test .+ \.\.\. bench:", text, re.M))) > 0:
        read.errors.append(f"{lost} test(s) were started and have no result: the process ended before them")
    read.invocations = distinct(read.invocations)
    return read


def why_blocked(text: str) -> str | None:
    for pattern, reason in _BLOCKED:
        if found := pattern.search(text):
            return f"{reason}: {next(li.strip() for li in text.splitlines() if found.group() in li)[:240]}"
    return None


def _names(root: Path, folder: str, source: Path) -> dict[str, str | None]:
    """The id of each test libtest may name in the target whose root file is ``source``; None when two files could be meant."""
    from .rust_tests import parse, sources

    base, out = source.parent, {}
    for path in sources(root / folder):
        if path != source and (not path.is_relative_to(base) or (path.parent == base and path.name in ("lib.rs", "main.rs"))):
            continue
        parts = [] if path == source else list(PurePosixPath(path.relative_to(base).with_suffix("").as_posix()).parts)
        if parts and parts[-1] == "mod":
            parts.pop()
        rel = path.relative_to(root).as_posix()
        for test in parse(path.read_text(encoding="utf-8", errors="replace"), rel).tests:
            name = "::".join([*parts, *test.modules, test.name])
            out[name] = None if name in out else "::".join([rel, *test.modules, test.name])
    return out


class CargoTestAdapter(NativeRunner):
    adapter_id = "cargo-test"
    test_languages = ("Rust",)
    tool = "cargo test"
    missing = "Cargo was not found (PATH or ASSERTIVA_CARGO)"
    variable = "ASSERTIVA_CARGO"
    limits = ("results are what cargo test writes for each target of a package, with its default features: a test behind another feature is not run",)
    environment = {"CARGO_TERM_COLOR": "never", "CARGO_NET_OFFLINE": "true", "RUST_BACKTRACE": "0", "RUSTUP_AUTO_INSTALL": "0"}
    covers = (SupportLevel.UNSUPPORTED, "cargo test measures no coverage; an LCOV report of cargo-llvm-cov can be imported")

    def executable(self, root: Path) -> str | None:
        return cargo_executable()

    def units(self, root: Path) -> list[Unit]:
        from .rust_tests import packages, tested

        return [Unit(re.search(r"(?m)^\s*name\s*=\s*\"([^\"]+)\"", (root / f / "Cargo.toml").read_text(encoding="utf-8", errors="replace"))[1], f)
                for f in packages(root) if tested(root, f) and re.search(r"(?m)^\s*name\s*=\s*\"", (root / f / "Cargo.toml").read_text(encoding="utf-8", errors="replace"))]

    def owns(self, test: str) -> bool:
        return test.partition("::")[0].endswith(".rs")

    def choose(self, root: Path, units: list[Unit], args: list[str]) -> list[Unit]:
        if not args or not all(self.owns(a) for a in args):
            return [Unit("the project's own arguments", arguments=list(args))]
        out = {}
        for arg in args:
            file = arg.partition("::")[0]
            unit = max((u for u in units if not u.folder or file.startswith(u.folder + "/")), key=lambda u: len(u.folder), default=None)
            if unit and (root / file).is_file():
                out.setdefault(unit.name, Unit(unit.name, unit.folder, [], [])).data.append(arg)
        return list(out.values())

    def execute(self, tool: str, root: Path, unit: Unit, tmp: Path, left: float, run: RunEvidence):
        if unit.arguments or unit.data is None and not unit.folder and unit.name == "the project's own arguments":
            before, dash, after = (unit.arguments, [], []) if "--" not in unit.arguments else \
                (unit.arguments[:unit.arguments.index("--")], ["--"], unit.arguments[unit.arguments.index("--") + 1:])
            result = self._command([tool, "test", "--offline", "--no-fail-fast", *before, *dash, *after], root, left)
            names = {}
            for other in self.units(root):
                for source in self._roots(root / other.folder):
                    for name, test_id in _names(root, other.folder, source).items():
                        names[name] = None if names.get(name, test_id) != test_id else test_id
            return [result], self._read(result, lambda name: names.get(name) or name, root)
        place = root / unit.folder
        listed = self._command([tool, "metadata", "--offline", "--no-deps", "--format-version", "1"], place, min(left, 120))
        try:
            package = next(p for p in json.loads(listed.stdout)["packages"] if Path(p["manifest_path"]).parent.resolve() == place.resolve())
        except (ValueError, KeyError, StopIteration):
            blocked = why_blocked(listed.stderr)
            return [listed], Read(blocked=blocked, errors=[] if blocked else [f"cargo could not read the package: {last_lines(listed.stderr)}"])
        results, read, spent = [], Read(), listed.duration_s
        default = set(package.get("features", {}).get("default", []))
        for flags, name, source in self._targets(package):
            needs = [f for f in (name.get("required-features") or []) if f not in default]
            label = " ".join(flags)
            if needs:
                read.limitations.append(f"{unit.name} {label}: not run: it needs the features {', '.join(needs)}")
                continue
            names = _names(root, unit.folder, source)
            chosen = None
            if unit.data is not None:
                chosen = [n for n, test_id in names.items() if test_id and any(test_id == a or test_id.partition("::")[0] == a for a in unit.data)]
                files = {test_id.partition("::")[0] for test_id in names.values() if test_id}
                start = Path(source).resolve().relative_to(root.resolve()).as_posix()
                if start in unit.data and (flags == ["--doc"] or files <= set(unit.data)) or flags != ["--doc"] and files and files <= set(unit.data):
                    chosen = []  # the whole target: no filter, or a test a macro makes would be left out
                elif not chosen or flags == ["--doc"]:
                    continue
            if left - spent < 1:
                read.errors.append(f"{label}: not run: the time limit was used by the targets before it")
                continue
            command = [tool, "test", "--offline", "--no-fail-fast", *flags, *(["--", "--exact", *chosen] if chosen else [])]
            result = self._command(command, place, left - spent)
            spent += result.duration_s
            results.append(result)
            prefix = f"{unit.name} {label}"
            one = self._read(result, lambda n, names=names, prefix=prefix: names.get(n) or f"{prefix}::{n}", root, unit.folder)
            read.invocations += one.invocations
            read.errors += [f"{label}: {e}" for e in one.errors]
            read.blocked = read.blocked or one.blocked
            if one.blocked:
                break
        read.invocations = distinct(read.invocations)
        return results or [listed], read

    @staticmethod
    def _roots(folder: Path) -> list[Path]:
        return [p for p in (folder / "src/lib.rs", folder / "src/main.rs", *sorted((folder / "tests").glob("*.rs"))) if p.is_file()]

    @staticmethod
    def _targets(package: dict):
        """(flags, target, root file) of each target whose tests Cargo runs by default."""
        for target in package.get("targets", []):
            kind, source = (target.get("kind") or [""])[0], Path(target.get("src_path", ""))
            flags = _FLAGS.get(kind) or {"bin": ["--bin", target["name"]], "test": ["--test", target["name"]], "example": ["--example", target["name"]],
                                         "bench": ["--bench", target["name"]]}.get(kind)
            if flags and target.get("test", True):
                yield flags, target, source
            if target.get("doctest") and kind in _FLAGS and any("```" in p.read_text(encoding="utf-8", errors="replace") for p in source.parent.rglob("*.rs")):
                yield ["--doc"], target, source

    def _read(self, result, identify, root: Path, folder: str = "") -> Read:
        read = read_libtest(result.stdout, identify, root, folder)
        if result.returncode and not read.invocations and not read.errors:
            read.blocked = why_blocked(result.stderr)
            if not read.blocked:
                errors = [li.strip() for li in result.stderr.splitlines() if re.match(r"\s*error(?:\[E\d+\])?:", li)]
                read.errors.append(f"the target did not build: {in_project(' | '.join(errors[:3]), root, 500) or last_lines(result.stderr)}")
        elif result.returncode and not any(i.outcome is Outcome.FAILED for i in read.invocations) and not read.errors:
            read.errors.append(f"cargo test ended with code {result.returncode}: {in_project(last_lines(result.stderr), root)}")
        return read

    def declared_matrix(self, root) -> dict[str, dict]:
        """The lowest Rust the project's first package declares."""
        for unit in self.units(Path(root)):
            text = (Path(root) / unit.folder / "Cargo.toml").read_text(encoding="utf-8", errors="replace")
            if found := re.search(r"(?m)^\s*rust-version\s*=\s*\"(\d+\.\d+)", text):
                return {"rust": {"values": [found[1]], "source": f"{(unit.folder + '/') if unit.folder else ''}Cargo.toml rust-version"}}
        return {}

    def own_args(self, command: str) -> list[str] | None:
        try:
            tokens = shlex.split(command, posix=True)
        except ValueError:
            return None
        if len(tokens) > 1 and tokens[1].startswith("+"):
            tokens.pop(1)  # the toolchain is the machine's
        if tokens[:2] != ["cargo", "test"] or "--no-run" in tokens or any(t in ("&&", "||", "|", ";", ">") for t in tokens):
            return None
        return [t for t in tokens[2:] if t not in ("--offline", "--no-fail-fast")]

    def equivalent_to_default(self, args: list[str]) -> bool:
        return not [a for a in args if a not in ("--workspace", "--all", "--locked", "-v", "--verbose")]
