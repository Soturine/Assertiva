"""Mutation execution policy (PR #14, docs/dogfood/MUTATION_EXECUTION_POLICY_PROPOSAL.md): no fixed numeric ceiling.

A run is planned first (the tool's own planning), its planned work estimated from the measured baseline, and then
either executed, stopped for authorization, or shaped by optional budgets that leave the rest ``not_run``. Nothing
here makes a run smaller silently: a scope is a named rule, a sample a declared seeded draw, a budget a stop
condition, a shard a deterministic share that must be merged back with no gap or overlap.

This module is tool-neutral (no tool is named): adapters give it work items (stable id, file, first and last line)
and act on its decisions with their native mechanisms.
"""

from __future__ import annotations

import ast
import hashlib
import json
import random
import re
import subprocess
from dataclasses import asdict, dataclass, field
from pathlib import Path

# A run whose estimate exceeds this, with no authorization and no budget, stops after planning. It is not a limit
# on size: `--mutation-authorize full` or any budget lets the run proceed.
AUTHORIZATION_THRESHOLD_S = 1800.0
PER_MUTANT_OVERHEAD_S = 0.5  # tool bookkeeping per mutant on top of one test run (recorded as an assumption)


class PolicyError(ValueError):
    """A policy option that cannot be honoured as given (bad syntax, unknown scope)."""


@dataclass
class Budget:
    time_s: float | None = None
    mutants: int | None = None
    workers: int | None = None
    memory_mb: int | None = None

    @classmethod
    def parse(cls, text: str | None) -> "Budget":
        """``time=2h,mutants=500,workers=4,memory=2GiB`` (every key optional)."""
        budget = cls()
        for item in filter(None, (part.strip() for part in (text or "").split(","))):
            key, _, value = item.partition("=")
            key, value = key.strip().lower(), value.strip()
            if key == "time":
                budget.time_s = _duration(value)
            elif key == "mutants":
                budget.mutants = _positive(value, "mutants")
            elif key == "workers":
                budget.workers = _positive(value, "workers")
            elif key == "memory":
                budget.memory_mb = _memory(value)
            else:
                raise PolicyError(f"unknown budget {key!r}: use time, mutants, workers, memory")
        return budget

    def any(self) -> bool:
        return self.time_s is not None or self.mutants is not None


def _positive(value: str, what: str) -> int:
    if not value.isdigit() or int(value) < 1:
        raise PolicyError(f"{what} must be a positive whole number, not {value!r}")
    return int(value)


def _duration(value: str) -> float:
    match = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(s|m|min|h)?", value.strip().lower())
    if not match:
        raise PolicyError(f"{value!r} is not a duration (e.g. 90s, 30m, 2h)")
    return float(match.group(1)) * {"s": 1, None: 1, "m": 60, "min": 60, "h": 3600}[match.group(2)]


def _memory(value: str) -> int:
    match = re.fullmatch(r"(\d+)\s*(mib|mb|gib|gb)?", value.strip().lower())
    if not match:
        raise PolicyError(f"{value!r} is not a memory size (e.g. 512MiB, 2GiB)")
    return int(match.group(1)) * (1024 if (match.group(2) or "").startswith("g") else 1)


@dataclass
class Scope:
    kind: str  # lines | function | changed-since
    file: str | None
    spec: str

    @property
    def rule(self) -> str:
        return f"{self.kind} {self.file}:{self.spec}" if self.file else f"{self.kind} {self.spec}"

    @classmethod
    def parse(cls, text: str) -> "Scope":
        """``lines=calc.py:3-6,10-12``, ``function=calc.py:Cart.total``, ``changed-since=REV``."""
        kind, _, rest = text.partition("=")
        kind = kind.strip().lower()
        if kind == "changed-since" and rest.strip():
            return cls(kind, None, rest.strip())
        if kind in ("lines", "function") and ":" in rest:
            file, _, spec = rest.rpartition(":")
            if file and spec:
                if kind == "lines" and not re.fullmatch(r"\d+(-\d+)?(,\d+(-\d+)?)*", spec):
                    raise PolicyError(f"line ranges look like 3-6,10-12, not {spec!r}")
                return cls(kind, file.replace("\\", "/"), spec)
        raise PolicyError(f"{text!r}: use lines=FILE:A-B[,C-D], function=FILE:NAME or changed-since=REV")


@dataclass
class Policy:
    scopes: list[Scope] = field(default_factory=list)
    sample: str | None = None  # "N" mutants or "P%"
    seed: int | None = None
    budget: Budget = field(default_factory=Budget)
    authorize: str | None = None  # "full"
    plan_only: bool = False
    session: str | None = None

    @classmethod
    def from_options(cls, scopes=(), sample=None, seed=None, budget=None, authorize=None, plan_only=False, session=None) -> "Policy":
        if sample is not None and not re.fullmatch(r"\d+%?", str(sample)):
            raise PolicyError(f"--mutation-sample takes a count (200) or a percentage (10%), not {sample!r}")
        if sample is not None and seed is None:
            raise PolicyError("a sample needs --mutation-seed so the same draw can be reproduced")
        if authorize not in (None, "full"):
            raise PolicyError("--mutation-authorize takes 'full'")
        if session is not None and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", session):
            raise PolicyError(f"{session!r} is not a usable session name (letters, digits, . _ -)")
        return cls([Scope.parse(s) for s in scopes or ()], None if sample is None else str(sample), seed, Budget.parse(budget),
                   authorize, bool(plan_only), session)

    def describe(self) -> dict:
        return {"scopes": [s.rule for s in self.scopes], "sample": self.sample, "seed": self.seed,
                "budget": {k: v for k, v in asdict(self.budget).items() if v is not None},
                "authorize": self.authorize, "plan_only": self.plan_only, "session": self.session}

    def is_default(self) -> bool:
        return self == Policy()


# --- scope resolution: a declared region -> line ranges per file -------------------------------------------------------

def _function_span(root: Path, file: str, name: str) -> tuple[int, int]:
    """First and last line of ``name`` (``func`` or ``Class.method``) in a Python file, from its syntax tree."""
    try:
        tree = ast.parse((Path(root) / file).read_text(encoding="utf-8"))
    except (OSError, SyntaxError, ValueError) as exc:
        raise PolicyError(f"{file} cannot be parsed to find {name}: {type(exc).__name__}") from exc
    found = []

    def walk(nodes, prefix):
        for node in nodes:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                qual = f"{prefix}{node.name}"
                if qual == name:
                    start = min([node.lineno, *(d.lineno for d in node.decorator_list)])
                    found.append((start, node.end_lineno or node.lineno))
                walk(node.body, qual + ".")

    walk(tree.body, "")
    if len(found) != 1:
        raise PolicyError(f"{name} is {'not defined' if not found else 'defined more than once'} in {file}")
    return found[0]


def _changed_lines(root: Path, rev: str, files: list[str]) -> dict[str, list[tuple[int, int]]]:
    """Lines of ``files`` changed since ``rev`` (new side of ``git diff -U0``); an unknown revision is refused."""
    if not re.fullmatch(r"[A-Za-z0-9._/~^@{}-]{1,200}", rev) or rev.startswith("-"):
        raise PolicyError(f"{rev!r} is not a usable revision")
    done = subprocess.run(["git", "-C", str(root), "diff", "--unified=0", "--no-color", "--no-ext-diff", rev, "--", *files],
                          capture_output=True, text=True, timeout=60, check=False)
    if done.returncode != 0:
        raise PolicyError(f"git diff against {rev} failed: {(done.stderr or '').strip()[:200]}")
    out: dict[str, list[tuple[int, int]]] = {}
    current = None
    for line in done.stdout.splitlines():
        if line.startswith("+++ "):
            current = line[6:] if line.startswith("+++ b/") else None
        elif line.startswith("@@") and current:
            match = re.search(r"\+(\d+)(?:,(\d+))?", line)
            start, count = int(match.group(1)), int(match.group(2) or 1)
            if count:
                out.setdefault(current, []).append((start, start + count - 1))
    return out


def resolve_scopes(root: Path, scopes: list[Scope], targets: list[str]) -> dict[str, list[tuple[int, int]]] | None:
    """File -> selected line ranges (None when no scope is declared: the whole targets are in scope)."""
    if not scopes:
        return None
    ranges: dict[str, list[tuple[int, int]]] = {t: [] for t in targets}
    for scope in scopes:
        if scope.file is not None and scope.file not in targets:
            raise PolicyError(f"{scope.rule}: {scope.file} is not one of the mutated files ({', '.join(targets)})")
        if scope.kind == "lines":
            for part in scope.spec.split(","):
                a, _, b = part.partition("-")
                if int(b or a) < int(a):
                    raise PolicyError(f"{scope.rule}: range {part} ends before it starts")
                ranges[scope.file].append((int(a), int(b or a)))
        elif scope.kind == "function":
            ranges[scope.file].append(_function_span(root, scope.file, scope.spec))
        else:
            for file, spans in _changed_lines(root, scope.spec, targets).items():
                if file in ranges:
                    ranges[file] += spans
    return ranges


def in_scope(item: dict, ranges: dict[str, list[tuple[int, int]]] | None) -> bool:
    if ranges is None:
        return True
    first, last = item.get("line"), item.get("end_line") or item.get("line")
    if first is None:
        return False  # a mutant without a location cannot be shown to be inside a declared region
    return any(a <= last and first <= b for a, b in ranges.get(item["file"], []))


# --- sampling, budgets, shards ------------------------------------------------------------------------------------------

def draw_sample(ids: list[str], sample: str, seed: int) -> tuple[list[str], dict]:
    """A uniform seeded draw without replacement over the sorted ids: the same ids, size and seed give the same
    sample on any machine."""
    ordered = sorted(ids)
    size = round(len(ordered) * int(sample[:-1]) / 100) if sample.endswith("%") else min(int(sample), len(ordered))
    chosen = sorted(random.Random(seed).sample(ordered, size)) if size else []
    return chosen, {"method": "uniform_seeded", "seed": seed, "requested": sample, "size": size, "of": len(ordered),
                    "fraction": (size / len(ordered)) if ordered else 0.0}


def shards(ids: list[str], count: int) -> list[list[str]]:
    """Deterministic shards over the sorted ids (round robin): every id in exactly one shard."""
    ordered = sorted(ids)
    return [ordered[k::count] for k in range(count)]


def merge_shards(planned: list[str], plan_digest: str, results: list[dict]) -> dict:
    """Merge shard results: each ``{"shard": k, "of": n, "plan_digest": d, "ids": [...], "outcomes": {id: outcome}}``.
    Refused (``ok`` False) on a mixed plan digest or an id claimed by two shards; ids no shard reported stay
    ``not_run`` with the reason "missing shard". Never yields a complete result from incomplete shards."""
    problems, owner, merged = [], {}, {}
    counts = {r.get("of") for r in results}
    for r in results:
        if r.get("plan_digest") != plan_digest:
            problems.append(f"shard {r.get('shard')} ran another plan ({str(r.get('plan_digest'))[:12]})")
        for mid in r.get("ids") or []:
            if mid in owner:
                problems.append(f"{mid} is claimed by shards {owner[mid]} and {r.get('shard')}")
            owner[mid] = r.get("shard")
        merged.update(r.get("outcomes") or {})
    if len(counts) > 1:
        problems.append(f"shards disagree on their number ({sorted(counts)})")
    foreign = sorted(set(owner) - set(planned))
    if foreign:
        problems.append(f"{len(foreign)} ids are not in the plan (e.g. {foreign[0]})")
    missing = [mid for mid in planned if mid not in owner]
    return {"ok": not problems, "problems": problems, "outcomes": {mid: merged.get(mid) for mid in planned if mid in owner},
            "not_run": {mid: "missing shard" for mid in missing}, "complete": not problems and not missing}


# --- estimate, authorization, identity ------------------------------------------------------------------------------------

def estimate(pending: int, baseline_s: float, workers: int, startup_s: float = PER_MUTANT_OVERHEAD_S) -> dict:
    """Wall time for ``pending`` mutants: each runs the selected tests once (the baseline's duration is the cost of
    one run: an upper bound when the tool stops at the first failure, a lower bound when mutants slow tests down)."""
    per = max(baseline_s, 0.0) + startup_s
    seconds = pending * per / max(workers, 1)
    return {"pending": pending, "per_mutant_s": round(per, 3), "workers": workers, "seconds": round(seconds, 1),
            "basis": "baseline duration of the selected tests + a fixed per-mutant overhead, divided by workers; "
                     "no per-test coverage is used by this tool, so every mutant runs the whole selection",
            "uncertainty": "mutants that fail fast cost less; mutants that hang cost up to the per-mutant timeout"}


def authorization(policy: Policy, estimate_s: float) -> dict:
    """Whether the planned work may run: always with ``full`` or a budget (which bounds it); otherwise only when the
    estimate is within the threshold. A refusal is a stop after planning, never a smaller run."""
    if policy.plan_only:
        return {"decision": "PLAN_ONLY", "why": "plan only was requested"}
    if policy.authorize == "full":
        return {"decision": "AUTHORIZED", "by": "--mutation-authorize full", "limit": "none"}
    if policy.budget.any():
        return {"decision": "AUTHORIZED", "by": "budget", "limit": {k: v for k, v in asdict(policy.budget).items() if v is not None}}
    if estimate_s <= AUTHORIZATION_THRESHOLD_S:
        return {"decision": "AUTHORIZED", "by": f"estimate within {AUTHORIZATION_THRESHOLD_S:.0f}s", "limit": "none"}
    return {"decision": "REQUIRES_AUTHORIZATION", "threshold_s": AUTHORIZATION_THRESHOLD_S,
            "options": ["--mutation-authorize full (run the whole scope, no numeric limit)",
                        "--mutation-budget time=DURATION or mutants=N (stop there; the rest is reported not run)",
                        "--mutation-scope lines=FILE:A-B | function=FILE:NAME | changed-since=REV (a declared region)",
                        "--mutation-sample N|P% --mutation-seed S (a declared estimate)",
                        "--mutation-budget workers=N (parallel copies)"]}


def digest(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


def plan_digest(*, tool: str, tool_version: str | None, targets: list[str], operators: str, runner: list, scope: list[str],
                sample: dict | None, timeout_s: float, planned_ids: list[str]) -> str:
    """Identity of what is measured: the unit of resumption, shard merge and reuse."""
    return digest({"tool": tool, "version": tool_version, "targets": sorted(targets), "operators": operators, "runner": runner,
                   "scope": sorted(scope), "sample": {k: (sample or {}).get(k) for k in ("method", "seed", "requested")} if sample else None,
                   "timeout_s": timeout_s, "planned": sorted(planned_ids)})
