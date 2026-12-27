"""HTML rendering of the Assurance Report: one self-contained, offline, bilingual (en / pt-BR) page in two layers.

Layer 1, decision (marked ``data-layer="decision"``): what was examined and how strongly, the conclusion and why,
what is confirmed, what needs attention, what is not proven, and the next step only when the evidence ranks one.
Every text in it is localized. Layer 2, auditability: findings in full, every metric, every check, provenance, the
complete claim boundary and the canonical JSON. Both are drawn from the same report model; nothing here changes
or re-interprets it.

Localization is by stable key (report_i18n) and by the engine's exact sentence templates (report_narrative).
Engine text that matches no template is shown as written, marked ``lang="en"``, only in technical detail.
English is rendered unless ``lang="pt-BR"``; the strings a page uses in the other language are embedded and
swapped by a small script, so the page works without JavaScript and without any network access.
"""

from __future__ import annotations

import hashlib
import html
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .report_font import WOFF2
from .report_icons import PATHS as TECH_PATHS
from .report_i18n import ACTIONS, FACT_UNITS, FACTS, FINDINGS, METRIC_GROUPS, METRICS, NOTES, UI, VARIANTS
from .report_narrative import match as _narrative_match
from .report_narrative import strip_kinds, template as _narrative_template

Pair = tuple[str, str]

_SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2, "info": 3, "none": 4}
_STATE_ORDER = ("current", "baseline", "candidate", "applied")
_FIRST = ("NATIVE_COLLECTION_ERRORS", "NATIVE_TESTS_FAILING")  # their own recommendation says they come first
_LIST_LIMIT = 6
_DOT_SEP = '<span class="dot-sep" aria-hidden="true">·</span>'
_ARROW_SEP = '<span class="arrow" aria-hidden="true">→</span>'
_BAD = ("FAIL", "BLOCKED")
_OPEN = ("UNKNOWN", "NOT_RUN")


def _e(value: Any) -> str:
    return html.escape("" if value is None else str(value))


def _humanize(identifier: str) -> str:
    text = str(identifier).replace("_", " ").strip()
    return text[:1].upper() + text[1:].lower() if text else text


def _key(pair: Pair) -> str:
    return "x." + hashlib.sha1((pair[0] + "\x00" + pair[1]).encode("utf-8")).hexdigest()[:12]


def _num(value: Any, unit: str | None = None, digits: int = 2) -> Pair:
    if value is None:
        return ("—", "—")
    if isinstance(value, bool):
        value = int(value)
    if isinstance(value, float) and not value.is_integer():
        en = f"{value:,.{digits}f}"
    else:
        en = f"{int(value):,}"
    pt = en.replace(",", "\x00").replace(".", ",").replace("\x00", ".")
    if unit == "%":
        return (en + "%", pt + "%")
    if unit:
        return (f"{en} {unit}", f"{pt} {unit}")
    return (en, pt)


_MONTHS = (("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"),
           ("jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"))


def _when(iso: str) -> Pair:
    try:
        moment = datetime.fromisoformat(iso).astimezone(timezone.utc)
    except (TypeError, ValueError):
        return (str(iso), str(iso))
    clock = f"{moment.hour:02d}:{moment.minute:02d} UTC"
    return (f"{_MONTHS[0][moment.month - 1]} {moment.day}, {moment.year}, {clock}",
            f"{moment.day} {_MONTHS[1][moment.month - 1]} {moment.year}, {clock}")


def _join(pairs: list[Pair], sep: Pair = ("; ", "; ")) -> Pair:
    return (sep[0].join(p[0] for p in pairs), sep[1].join(p[1] for p in pairs))


def _and(pairs: list[Pair]) -> Pair:
    if len(pairs) <= 1:
        return pairs[0] if pairs else ("", "")
    head = _join(pairs[:-1], (", ", ", "))
    return (f"{head[0]} and {pairs[-1][0]}", f"{head[1]} e {pairs[-1][1]}")


def _ui(key: str, n: Any = None, **args: Any) -> tuple[str, Pair]:
    """(dictionary key, (en, pt)) for a UI key; arguments are filled per language, plurals chosen by ``n``."""
    full = key
    if n is not None and key + ".one" in UI:
        full = key + (".one" if n == 1 else ".other")
    en, pt = UI[full]
    if n is not None:
        args["n"] = n
    if not args:
        return full, (en, pt)
    values = [{}, {}]
    for name, value in args.items():
        if isinstance(value, tuple):
            values[0][name], values[1][name] = value
        elif isinstance(value, (int, float)) and not isinstance(value, bool):
            values[0][name], values[1][name] = _num(value)
        else:
            values[0][name] = values[1][name] = str(value)
    pair = (en.format(**values[0]), pt.format(**values[1]))
    return _key(pair), pair


def pair_of(key: str, n: Any = None, **args: Any) -> Pair:
    return _ui(key, n=n, **args)[1]


def _label(prefix: str, raw: str) -> Pair:
    entry = UI.get(prefix + raw)
    return entry if entry else (_humanize(raw), _humanize(raw))


def _lower(pair: Pair) -> Pair:
    return (pair[0][:1].lower() + pair[0][1:], pair[1][:1].lower() + pair[1][1:])


# --- engine narrative ------------------------------------------------------------------

def _kind_value(value: str, kind: str | None) -> Pair:
    if kind == "st":
        return _lower(_label("st.", value))
    if kind == "metrics":
        names = [METRICS.get(n, (n, n)) for n in value.split(", ")]
        return (", ".join(_lower(m)[0] for m in names), ", ".join(_lower(m)[1] for m in names))
    if kind == "check":
        return _label("q.", value)
    if kind == "num":
        return (value, value.replace(".", ","))
    return (value, value)


_CHECK_STATUS = re.compile(r"([A-Z_]+) \(([A-Z_]+)\): (.+)", re.S)
_CHECK_ONLY = re.compile(r"([A-Z_]+): (.+)", re.S)
_PREFIXED = re.compile(r"([^\s:][^:]*?): (.+)", re.S)


def narrate(text: str) -> Pair | None:
    """Localized presentation of an engine sentence, or None when no template covers the whole sentence."""
    found = _narrative_match(text)
    if found:
        index, values, kinds = found
        en, pt = _narrative_template(index)
        en_values = {k: _kind_value(v, kinds.get(k))[0] for k, v in values.items()}
        pt_values = {k: _kind_value(v, kinds.get(k))[1] for k, v in values.items()}
        return strip_kinds(en).format(**en_values), strip_kinds(pt).format(**pt_values)
    m = _CHECK_STATUS.fullmatch(text)
    if m and "q." + m.group(1) in UI:
        inner = narrate(m.group(3))
        if inner:
            check, status = _label("q.", m.group(1)), _lower(_label("st.", m.group(2)))
            return (f"{check[0]} ({status[0]}): {inner[0]}", f"{check[1]} ({status[1]}): {inner[1]}")
        return None
    m = _CHECK_ONLY.fullmatch(text)
    if m and "q." + m.group(1) in UI:
        inner = narrate(m.group(2))
        if inner:
            check = _label("q.", m.group(1))
            return (f"{check[0]}: {inner[0]}", f"{check[1]}: {inner[1]}")
        return None
    m = _PREFIXED.fullmatch(text)
    if m:
        inner = narrate(m.group(2))
        if inner:
            prefix = m.group(1)
            return (f"{prefix}: {inner[0]}", f"{prefix}: {inner[1]}")
    return None


# --- tones and icons -------------------------------------------------------------------

_TONE = {
    "pass": "pass", "executed": "pass", "improved": "pass", "killed": "pass",
    "fail": "fail", "regressed": "fail", "consistent_failure": "fail", "survived": "fail", "high": "fail",
    "historically_flaky": "fail", "observed_unstable_current_run": "fail",
    "blocked": "blocked", "medium": "warn", "findings": "warn", "needs_attention": "warn", "retire_candidate": "warn",
    "environment_specific": "warn", "bounded_by_unknowns": "warn",
    "unknown": "unknown", "not_run": "not_run", "insufficient_evidence": "unknown",
    "info": "neutral", "low": "neutral", "unchanged": "neutral", "changed": "neutral", "reused": "neutral",
    "no_findings_in_scope": "neutral", "full_suite": "neutral", "no_instability_observed": "neutral",
    "ready_for_review": "accent", "applied": "accent", "add": "accent", "modify": "accent", "proven_paths": "accent",
    "proposed": "accent",
}
_ICON = {"pass": "check", "fail": "cross", "blocked": "block", "warn": "alert", "unknown": "question", "not_run": "dash",
         "neutral": "dot", "accent": "dot"}


def _tone(raw: str) -> str:
    return _TONE.get(str(raw).lower(), "neutral")


class _R:
    def __init__(self, report: dict, lang: str):
        self.report, self.lang = report, lang
        self.used: dict[str, str] = {}  # key -> pt-BR text

    def pick(self, pair: Pair) -> str:
        return pair[1] if self.lang == "pt-BR" else pair[0]

    # --- localized nodes
    def node(self, key: str, pair: Pair, tag: str = "span", cls: str | None = None, attrs: str = "") -> str:
        self.used[key] = pair[1]
        klass = f' class="{cls}"' if cls else ""
        original = f' data-en="{_e(pair[0])}"' if self.lang != "en" else ""
        return f'<{tag}{klass} data-i18n="{key}"{original}{attrs}>{_e(self.pick(pair))}</{tag}>'

    def t(self, key: str, tag: str = "span", cls: str | None = None, attrs: str = "", n: Any = None, **args: Any) -> str:
        k, pair = _ui(key, n=n, **args)
        return self.node(k, pair, tag, cls, attrs)

    def p(self, pair: Pair, tag: str = "span", cls: str | None = None, attrs: str = "") -> str:
        if pair[0] == pair[1]:
            klass = f' class="{cls}"' if cls else ""
            return f"<{tag}{klass}{attrs}>{_e(pair[0])}</{tag}>"
        return self.node(_key(pair), pair, tag, cls, attrs)

    def s(self, key: str, n: Any = None, **args: Any) -> str:
        return self.pick(_ui(key, n=n, **args)[1])

    def attr(self, name: str, key: str, n: Any = None, **args: Any) -> str:
        k, pair = _ui(key, n=n, **args)
        self.used[k] = pair[1]
        original = f' data-en{name.replace("-", "")}="{_e(pair[0])}"' if self.lang != "en" else ""
        return f'{name}="{_e(self.pick(pair))}" data-i18n-{name}="{k}"{original}'

    def label_attr(self, key: str) -> str:
        return self.attr("data-label", key)

    def attr_text(self, key: str) -> str:
        """Translation hook for an element whose text is written directly (an <option>)."""
        k, pair = _ui(key)
        self.used[k] = pair[1]
        original = f' data-en="{_e(pair[0])}"' if self.lang != "en" else ""
        return f' data-i18n="{k}"{original}'

    def agent_text(self, text: str, tag: str = "span", cls: str | None = None) -> str:
        """Text written by the auditing agent: shown as written, in the language it declared, never machine-translated."""
        lang = (self.report.get("assessment") or {}).get("lang")
        klass = f"agent-text {cls}" if cls else "agent-text"
        return f'<{tag} class="{klass}"' + (f' lang="{_e(lang)}"' if lang else "") + f">{_e(text)}</{tag}>"

    def refs(self, values: list[str]) -> str:
        return self.items(values, kind="code", limit=8)

    def narr(self, text: str, tag: str = "span", cls: str | None = None) -> str:
        """Engine sentence: localized on a template match, otherwise as written (lang=en)."""
        pair = narrate(text)
        if pair:
            return self.p(pair, tag, cls)
        klass = f' class="{cls} raw-text"' if cls else ' class="raw-text"'
        return f'<{tag}{klass} lang="en">{_e(text)}</{tag}>'

    # --- small components
    def icon(self, name: str, cls: str = "ic") -> str:
        return f'<svg class="{cls}" aria-hidden="true" focusable="false"><use href="#i-{name}"></use></svg>'

    def pill(self, raw: str, prefix: str = "st.", tone: str | None = None) -> str:
        tone = tone or _tone(raw)
        key = prefix + str(raw)
        label = self.t(key) if key in UI else f"<span>{_e(_humanize(raw))}</span>"
        return f'<span class="pill tone-{tone}">{self.icon(_ICON[tone])}{label}</span>'

    def tier(self, tier: str | None) -> str:
        return self.t("tier." + tier if tier else "tier.none", cls="tier")

    def items(self, values: list[str], empty_key: str = "none", kind: str = "narr", limit: int = _LIST_LIMIT) -> str:
        if not values:
            return self.t(empty_key, tag="p", cls="empty")

        def one(v: str) -> str:
            return f"<li>{self.narr(v) if kind == 'narr' else '<code>' + _e(v) + '</code>'}</li>"

        head = "".join(one(v) for v in values[:limit])
        rest = values[limit:]
        more = (f'<details class="more"><summary>{self.t("show_all", n=len(values))}</summary>'
                f'<ul class="list">{"".join(one(v) for v in rest)}</ul></details>') if rest else ""
        return f'<ul class="list">{head}</ul>{more}'

    def state(self, key: str) -> str:
        return self.t("state." + key)

    def link(self, href: str, key: str, n: Any = None, **args: Any) -> str:
        return f'<a class="link" href="{href}">{self.t(key, n=n, **args)}{self.icon("arrow")}</a>'


# --- model readers (presentation only) -------------------------------------------------

def _states(report: dict) -> list[tuple[str, dict]]:
    return [(k, report["states"][k]) for k in _STATE_ORDER if report["states"].get(k)]


def _metric(state: dict | None, name: str) -> Any:
    return ((state or {}).get("metrics") or {}).get(name, {}).get("value")


def _checks(report: dict) -> list[dict]:
    q = report.get("candidate_qualification") or {}
    return [c for s in q.get("stages", []) for c in s["checks"]]


def _finding_meta(code: str) -> dict:
    return FINDINGS.get(code) or {}


def _prio(f: dict) -> str:
    """Effective priority: the engine severity unless the auditor's assessment restated it ('none': set aside)."""
    return f.get("priority") or f["severity"]


def _fid(f: dict) -> str:
    return f.get("id") or f["code"]  # reports written before finding ids: the code


def _agent(f: dict) -> bool:
    return f.get("origin") == "agent"


def _active(findings: list[dict]) -> list[dict]:
    return [f for f in findings if _prio(f) != "none"]


def _sorted_findings(findings: list[dict]) -> list[tuple[int, dict]]:
    return sorted(enumerate(findings), key=lambda item: (_SEVERITY_ORDER.get(_prio(item[1]), 9), item[0]))


def _category(code: str) -> str:
    return "assessment" if code == "AGENT_FINDING" else (_finding_meta(code).get("category") or "other")


def _recommendation_for(report: dict, f: dict) -> str | None:
    """The finding's open recommendation; a withdrawn one (the auditor set the finding aside) is no longer an action."""
    fid = _fid(f)
    return next((rec["recommendation"] for rec in report.get("recommendations") or []
                 if rec.get("finding_id", rec["finding"]) == fid and rec.get("status") != "WITHDRAWN"), None)


def _meta_of(f: dict) -> dict:
    """The catalog entry of an engine finding, in the form its summary has."""
    return {**_finding_meta(f["code"]), **VARIANTS.get(f.get("summary") or "", {})}


def _severity_counts(findings: list[dict]) -> dict[str, int]:
    counts = {"high": 0, "medium": 0, "info": 0}
    for f in _active(findings):
        counts[_prio(f) if _prio(f) in ("high", "medium") else "info"] += 1
    return counts


def _finding_title(f: dict) -> Pair:
    if _agent(f):
        return (f["title"], f["title"])
    meta = _meta_of(f)
    return meta["title"] if meta.get("title") else (_humanize(f["code"]), _humanize(f["code"]))


def _finding_why(f: dict) -> Pair | None:
    if _agent(f):
        return (f["why"], f["why"]) if f.get("why") else None
    return _meta_of(f).get("why")


def _finding_summary(f: dict) -> Pair | None:
    if _agent(f):
        return (f["summary"], f["summary"])
    summary = _meta_of(f).get("summary")
    if summary and summary[0] == f["summary"]:
        return summary
    return narrate(f["summary"])


def _rec_pair(code: str, text: str) -> Pair | None:
    variant = next((v for v in VARIANTS.values() if v["rec"][0] == text), None)
    rec = variant["rec"] if variant else _finding_meta(code).get("rec")
    if rec and rec[0] == text:
        return rec
    return narrate(text)


def _action(code: str, text: str) -> Pair | None:
    variant = next((v for v in VARIANTS.values() if v["rec"][0] == text), None)
    return variant["action"] if variant else ACTIONS.get(code) or _rec_pair(code, text)


def _act(report: dict, f: dict) -> Pair | None:
    text = _recommendation_for(report, f)
    if text is None:
        return None
    return (text, text) if _agent(f) else _action(f["code"], text)


def _next_step(report: dict) -> dict:
    """The next action only when the evidence ranks one; a tie is reported as a tie, never broken by guessing.
    Ranked by effective priority: an auditor's disposition can lower, raise or withdraw an engine default."""
    with_rec = [(i, f) for i, f in enumerate(report["findings"]) if _prio(f) != "none" and _recommendation_for(report, f)]
    for code in _FIRST:
        first = [(i, f) for i, f in with_rec if f["code"] == code and _prio(f) == "high"]
        if first:
            return {"kind": "one", "items": first[:1]}
    if not with_rec:
        return {"kind": "none", "items": []}
    top = min(_SEVERITY_ORDER.get(_prio(f), 9) for _, f in with_rec)
    at_top = [(i, f) for i, f in with_rec if _SEVERITY_ORDER.get(_prio(f), 9) == top]
    if _prio(at_top[0][1]) not in ("high", "medium"):
        return {"kind": "optional", "items": at_top}
    return {"kind": "one" if len(at_top) == 1 else "tie", "items": at_top}


# --- evidence facts --------------------------------------------------------------------

def _outcome_counts(runs: list[dict]) -> dict[str, int] | None:
    """Summed per-outcome counts; None when a run predates them (older report JSON), so nothing is claimed from totals."""
    if not runs or any("outcomes" not in run for run in runs):
        return None
    total: dict[str, int] = {}
    for run in runs:
        for outcome, count in run["outcomes"].items():
            total[outcome] = total.get(outcome, 0) + count
    return total


def _passed_detail(counts: dict[str, int], key: str = "conf.tests.passed") -> Pair:
    """"N passed" from passed cases only; skipped, not-run and expected failures are named, never folded into passed."""
    parts = [pair_of(key, n=counts.get("PASSED", 0))]
    skipped = counts.get("SKIPPED", 0) + counts.get("NOT_RUN", 0)
    if skipped:
        parts.append(pair_of("conf.tail.skipped", n=skipped))
    if counts.get("XFAILED"):
        parts.append(pair_of("conf.tail.xfailed", n=counts["XFAILED"]))
    return _join(parts, (" · ", " · "))


def _confirmed(state: dict | None) -> list[tuple[Pair, str | None]]:
    """Facts backed by execution or deterministic evidence; never by the absence of a finding, never by a heuristic."""
    if not state:
        return []
    out: list[tuple[Pair, str | None]] = []
    tier = ((state.get("metrics") or {}).get("passed") or {}).get("evidence_tier")
    for run in state.get("runs", []):
        if run["status"] != "PASS" or not run["invocations"]:
            continue
        counts = _outcome_counts([run])
        if counts is None:
            out.append((pair_of("conf.run_passed", adapter=run["adapter"]), tier))
        elif counts.get("PASSED"):
            out.append((_passed_detail(counts, "conf.ingested.passed" if run["mode"] == "report" else "conf.tests.passed"), tier))
    for artifact in state.get("artifacts", []):
        if artifact["status"] == "PASS":
            out.append((pair_of("conf.artifact", kind=artifact["kind"]), "E0"))
    evaluated = _metric(state, "mutation_evaluated")
    if evaluated and not _metric(state, "mutation_survived") and not _metric(state, "mutation_no_coverage"):
        out.append((pair_of("conf.mutation", n=evaluated), "E0"))
    killed = _metric(state, "negative_controls_killed")
    if killed and not _metric(state, "negative_controls_survived") and not _metric(state, "negative_controls_invalid"):
        out.append((pair_of("conf.controls", n=killed), "E0"))
    return out


_SHORT_FIXED = {
    "no tests were executed; test outcomes are UNKNOWN": "short.no_tests",
    "whether declared CI checks actually ran, on which revision, and whether they gate merges": "short.ci",
    "coverage": "short.coverage",
    "mutation / negative-control strength": "short.mutation",
    "build, package and installed-artifact behavior": "short.artifact",
    "startup, health and deployment behavior": "short.deploy",
    "preview/deployment behavior: no authorized non-production preview adapter; production is never used to qualify tests": "short.preview",
    "preview/deployment behavior: no authorized non-production preview adapter": "short.preview",
}
_SHORT_MATRIX = re.compile(r"(\S+) (\S+): (.+), not executed")
_SHORT_OUTCOMES = re.compile(r"test outcomes of (\S+): no result to rely on \(\w+\), so they are UNKNOWN")
_SHORT_LANGUAGE = re.compile(r"(.+) tests \((\d+) files, such as .+\): no runner of this audit takes them, so their outcomes are UNKNOWN")
_SHORT_SUITE = re.compile(r"full-suite outcome: (\d+) mapped test files were not run")


def _short_unknown(item: str, report: dict) -> Pair:
    """A short localized label for one 'not evidenced' entry of the claim boundary."""
    if item in _SHORT_FIXED:
        return pair_of(_SHORT_FIXED[item])
    m = _CHECK_STATUS.fullmatch(item)
    if m and "q." + m.group(1) in UI:
        check, status = _label("q.", m.group(1)), _lower(_label("st.", m.group(2)))
        return (f"{check[0]} ({status[0]})", f"{check[1]} ({status[1]})")
    m = _SHORT_MATRIX.fullmatch(item)
    if m:
        return pair_of("short.matrix", adapter=m.group(1), dimension=m.group(2))
    m = _SHORT_OUTCOMES.fullmatch(item)
    if m:
        return pair_of("short.outcomes", adapter=m.group(1))
    m = _SHORT_LANGUAGE.fullmatch(item)
    if m:
        return pair_of("short.language", language=m.group(1), n=int(m.group(2)))
    m = _SHORT_SUITE.fullmatch(item)
    if m:
        return pair_of("short.full_suite", n=int(m.group(1)))
    for state in report["states"].values():
        for a in (state or {}).get("artifacts", []):
            if item.startswith(f"{a['kind']} {a['artifact'] or '(not built)'}: "):
                return pair_of("short.artifact_kind", kind=a["kind"])
    return pair_of("short.other")


def _scope(report: dict) -> list[dict]:
    """What the audit examined and with which evidence strength. Values come only from the report model."""
    state = report["states"].get("current") or {}
    rows: list[dict] = []
    runs = state.get("runs", [])
    executed = [run for run in runs if run["mode"] != "report"]
    ingested = [run for run in runs if run["mode"] == "report"]
    if executed or ingested:
        group = executed or ingested
        total = sum(run["invocations"] for run in group)
        failing = [run for run in group if run["status"] in _BAD]
        unknown = [run for run in group if run["status"] in _OPEN]
        level = "FAILED" if failing else ("EXECUTED" if executed else "INGESTED")
        status = "FAIL" if failing else ("UNKNOWN" if unknown else "PASS")
        counts = _outcome_counts(group)
        if counts is None:
            detail = pair_of("scope.tests.run", n=total, status=_lower(_label("st.", status)))
        else:
            detail = _passed_detail(counts, "scope.tests.passed")
            bad = counts.get("FAILED", 0) + counts.get("ERROR", 0)
            if bad:
                detail = _join([detail, pair_of("conf.tail.failing", n=bad)], (" · ", " · "))
        if executed and ingested:
            detail = _join([detail, pair_of("scope.tests.also_ingested", n=sum(r["invocations"] for r in ingested))], (" · ", " · "))
        rows.append({"area": "tests", "level": level, "detail": detail, "href": "#runs"})
    elif any(c["kind"] == "TEST" and c["status"] not in ("NOT_RUN",) for c in report.get("declared_checks") or []):
        tested = [c for c in report["declared_checks"] if c["kind"] == "TEST" and c["status"] != "NOT_RUN"]
        failing = [c for c in tested if c["status"] in _BAD]
        rows.append({"area": "tests", "level": "FAILED" if failing else "EXECUTED", "href": "#claim",
                     "detail": pair_of("scope.tests.declared", n=len(tested), status=_lower(_label("st.", "FAIL" if failing else tested[0]["status"])))})
    elif _metric(state, "test_declarations") is not None:
        rows.append({"area": "tests", "level": "INSPECTED", "detail": pair_of("scope.tests.static", n=_metric(state, "test_declarations")), "href": "#metrics"})
    elif _metric(state, "weak_oracle_tests") is not None:
        rows.append({"area": "tests", "level": "INSPECTED", "detail": pair_of("scope.tests.static_only"), "href": "#domains"})
    else:
        rows.append({"area": "tests", "level": "NOT_EVIDENCED", "detail": pair_of("scope.tests.none"), "href": "#claim"})
    line, branch = _metric(state, "line_coverage"), _metric(state, "branch_coverage")
    if line is not None or branch is not None:
        parts = []
        if line is not None:
            parts.append(pair_of("scope.coverage.line", value=_num(line, "%", 1)))
        if branch is not None:
            parts.append(pair_of("scope.coverage.branch", value=_num(branch, "%", 1)))
        product = _metric(state, "product_line_coverage")
        if product is not None:
            parts.append(pair_of("scope.coverage.product", value=_num(product, "%", 1)))
        ingested = all(c.get("origin") == "INGESTED" for c in state.get("coverage") or []) and state.get("coverage")
        rows.append({"area": "coverage", "level": "INGESTED" if ingested else "MEASURED", "detail": _join(parts, (" · ", " · ")), "href": "#domains"})
    else:
        rows.append({"area": "coverage", "level": "NOT_EVIDENCED", "detail": pair_of("scope.coverage.none"), "href": "#claim"})
    weak = _metric(state, "weak_oracle_tests")
    if weak is not None:
        rows.append({"area": "quality", "level": "INSPECTED", "detail": pair_of("scope.quality", n=weak), "href": "#domains"})
    negative = _metric(state, "negative_path_tests")
    if negative:
        detail = pair_of("scope.negative", n=negative, m=_num(_metric(state, "negative_paths_without_contract_detail") or 0))
        post = _metric(state, "negative_paths_with_state_after_rejection")
        if post:  # a heuristic signal: shown with its inspected area, never as a confirmed fact
            detail = _join([detail, pair_of("scope.negative.post", n=post)], (" · ", " · "))
        rows.append({"area": "negative", "level": "INSPECTED", "detail": detail, "href": "#negative-paths"})
    usable = [m for m in state.get("mutation", []) if not m["error"] and m["matches_state"] is True]  # tied to this state
    killed, survived = _metric(state, "negative_controls_killed"), _metric(state, "negative_controls_survived")
    if usable:
        rows.append({"area": "fault", "level": "EXECUTED" if all(m.get("orchestrated") for m in usable) else "INGESTED",
                     "detail": pair_of("scope.mutation", n=sum(m["evaluated"] or 0 for m in usable), m=_num(_metric(state, "mutation_survived") or 0)),
                     "href": "#mutation-evidence"})
    elif killed is not None or survived is not None:
        rows.append({"area": "fault", "level": "EXECUTED", "detail": pair_of("scope.controls", n=(killed or 0) + (survived or 0), m=_num(killed or 0)),
                     "href": "#domains"})
    else:
        rows.append({"area": "fault", "level": "NOT_EVIDENCED", "detail": pair_of("scope.fault.none"), "href": "#claim"})
    artifacts = state.get("artifacts", [])
    if artifacts:
        bad = [a for a in artifacts if a["status"] != "PASS"]
        kinds = ", ".join(sorted({a["kind"] for a in artifacts}))
        rows.append({"area": "artifact", "level": "FAILED" if any(a["status"] in _BAD for a in bad) else ("VERIFIED" if not bad else "PARTIAL"),
                     "detail": pair_of("scope.artifact.bad" if bad else "scope.artifact.ok", kind=kinds), "href": "#artifact-evidence"})
    else:
        rows.append({"area": "artifact", "level": "NOT_EVIDENCED", "detail": pair_of("scope.artifact.none"), "href": "#claim"})
    surface = report.get("verification_surface") or []
    ci = [c for c in surface if c["origin"] == "CI"]
    local = [c for c in surface if c["origin"] in ("LOCAL", "HOOK")]
    if ci:
        rows.append({"area": "ci", "level": "DECLARED", "detail": pair_of("scope.ci", n=len(ci)), "href": "#surface-section"})
    else:
        rows.append({"area": "ci", "level": "NOT_EVIDENCED", "detail": pair_of("scope.ci.none"), "href": "#surface-section"})
    if local:
        rows.append({"area": "local", "level": "DECLARED", "detail": pair_of("scope.local", n=len(local)), "href": "#surface-section"})
    rows.append({"area": "deploy", "level": "NOT_EVIDENCED", "detail": pair_of("scope.deploy"), "href": "#claim"})
    order = {"FAILED": 0, "VERIFIED": 1, "EXECUTED": 1, "PARTIAL": 2, "MEASURED": 3, "INGESTED": 3, "INSPECTED": 4, "DECLARED": 5, "NOT_EVIDENCED": 6}
    return sorted(rows, key=lambda row: order[row["level"]])




# --- shared pieces ---------------------------------------------------------------------

# Evidence strength is a kind of evidence, not a scale: each level has its own glyph and label.
_LEVEL_GLYPH = {"VERIFIED": "checkc", "EXECUTED": "checkc", "FAILED": "crossc", "MEASURED": "half", "INGESTED": "half",
                "PARTIAL": "half", "INSPECTED": "diamond", "DECLARED": "ring", "NOT_EVIDENCED": "question"}
_LEVEL_TONE = {"FAILED": "fail", "VERIFIED": "pass", "EXECUTED": "pass", "MEASURED": "info", "INGESTED": "info", "PARTIAL": "warn",
               "INSPECTED": "info", "DECLARED": "muted", "NOT_EVIDENCED": "unknown"}
_AREA_ICON = {"tests": "flask", "coverage": "bars", "quality": "diamond", "negative": "branch", "fault": "shuffle",
              "artifact": "box", "ci": "branch", "local": "laptop", "deploy": "cloud"}


def _glyph(r: _R, level: str) -> str:
    return r.icon(_LEVEL_GLYPH[level], "ic lv")


def _legend(r: _R) -> str:
    items = "".join(f'<li class="tone-{_LEVEL_TONE[level]}">{_glyph(r, level)}{r.t("lvl." + level)}</li>'
                    for level in ("EXECUTED", "MEASURED", "INSPECTED", "DECLARED", "NOT_EVIDENCED"))
    return f'<ul class="legend" {r.attr("aria-label", "legend.label")}>{items}</ul>'


def _ledger_row(r: _R, area: Pair, level: str, detail: str, href: str | None = None, row_id: str = "", icon: str | None = None, ask: str = "") -> str:
    tone = _LEVEL_TONE[level]
    rid = f' id="{row_id}"' if row_id else ""
    more = f'<a class="l-go" href="{href}" {r.attr("aria-label", "ledger.open")}>{r.icon("chev-r")}</a>' if href else ""
    area_icon = r.icon(icon, "ic l-ic") if icon else ""
    return (f'<li class="lrow lvl-{level.lower()} tone-{tone}"{rid}><span class="l-area">{area_icon}{r.p(area)}</span>{r.t(ask, cls="l-ask") if ask else ""}'
            f'<span class="l-level">{_glyph(r, level)}{r.t("lvl." + level)}</span>'
            f'<span class="l-detail">{detail}</span>{more}</li>')


def _basis(r: _R, tier: str | None) -> str:
    """Human evidence basis; the E-tier code stays visible as metadata."""
    if not tier:
        return r.t("tier.none", cls="basis")
    return f'<span class="basis">{r.t("basis." + tier)} <abbr class="tier-code" title="{_e(r.s("tier." + tier))}">{_e(tier)}</abbr></span>'


def _chip(r: _R, key: str, n: int, cls: str = "") -> str:
    return f'<span class="chip {cls}"><b>{n}</b>{r.t(key, n=n)}</span>'


def _sev_chips(r: _R, counts: dict[str, int]) -> str:
    return "".join(_chip(r, "cnt." + sev, counts[sev], "sev-" + sev) for sev in ("high", "medium", "info") if counts[sev])


def _bar(fraction: float, tone: str = "pass") -> str:
    width = max(0.0, min(1.0, fraction)) * 100
    return f'<span class="bar tone-{tone}" aria-hidden="true"><span style="width:{width:.1f}%"></span></span>'


def _ring(percent: float, tone: str = "pass") -> str:
    """Decorative ring for a measured percentage; the number beside it is the information."""
    value = max(0.0, min(100.0, float(percent)))
    circumference = 2 * 3.14159 * 22
    dash = circumference * value / 100
    return (f'<svg class="ring tone-{tone}" viewBox="0 0 56 56" aria-hidden="true" focusable="false">'
            f'<circle cx="28" cy="28" r="22" class="ring-track"/><circle cx="28" cy="28" r="22" class="ring-val" '
            f'stroke-dasharray="{dash:.1f} {circumference:.1f}" transform="rotate(-90 28 28)"/></svg>')


# --- hero: identity, next step ------------------------------------------------------------

def _by_text(items: list[tuple[int, dict]], text: Any) -> list[tuple[Pair, int, int]]:
    """(text, how many times, index of the first) in order: the same words said five times are one line with a count."""
    seen: dict[Pair, list[int]] = {}
    for index, f in items:
        seen.setdefault(text(f), []).append(index)
    return [(pair, len(indexes), indexes[0]) for pair, indexes in seen.items()]


def _times(n: int) -> str:
    return f' <b class="times">×{n}</b>' if n > 1 else ""


def _rail(r: _R) -> str:
    report = r.report
    head = f'<h2 id="h-next">{r.t("next.title")}</h2>'
    foot = r.t("next.no_auto", tag="p", cls="rail-foot")
    if report["workflow"] == "improve":
        status = report["status"]
        if status == "APPLIED":
            body, foot = r.t("next.applied", tag="p", cls="rail-act quiet"), ""
        elif status == "READY_FOR_REVIEW":
            body = (r.t("next.review", tag="p", cls="rail-act")
                    + f'<dl class="rail-dl"><div><dt>{r.t("next.why")}</dt><dd>{r.t("next.review.why")}</dd></div>'
                    f'<div><dt>{r.t("next.command")}</dt><dd><code>assertiva improve --approve &lt;change_id&gt;</code></dd></div></dl>'
                    + f'<a class="btn" href="#changes">{r.t("next.review.go")}{r.icon("arrow")}</a>')
        else:
            blockers = [c for c in _checks(report) if c["status"] in _BAD]
            if blockers:
                items = "".join(f'<li><a href="#check-{_e(c["check"])}">{r.p(_label("q.", c["check"]))}</a>{r.pill(c["status"])}</li>' for c in blockers)
                body = (r.t("next.unblock", tag="p", cls="rail-act")
                        + f'<dl class="rail-dl"><div><dt>{r.t("next.why")}</dt><dd>{r.t("next.unblock.why")}</dd></div>'
                        f'<div><dt>{r.t("next.blockers")}</dt><dd><ul class="rail-list">{items}</ul></dd></div></dl>'
                        + f'<a class="btn" href="#candidate">{r.t("next.unblock.go")}{r.icon("arrow")}</a>')
            else:
                body, foot = r.t("next.none", tag="p", cls="rail-act quiet"), ""
        return f'<aside class="rail" aria-labelledby="h-next">{head}{body}{foot}</aside>'
    step = _next_step(report)
    if step["kind"] == "one":
        index, f = step["items"][0]
        meta = {} if _agent(f) else _meta_of(f)
        act = _act(report, f)
        why = _finding_why(f)
        rows = [("next.why", r.p(why) if why else ""),
                ("next.origin", f'<a href="#finding-{index}">{r.p(_finding_title(f))}</a>{r.pill(_prio(f), prefix="severity.")}'),
                ("next.done", r.p(meta["close"]) if meta.get("close") else "")]
        dl = "".join(f"<div><dt>{r.t(k)}</dt><dd>{v}</dd></div>" for k, v in rows if v)
        body = ((r.p(act, tag="p", cls="rail-act") if act else "") + f'<dl class="rail-dl">{dl}</dl>'
                + f'<a class="btn" href="#finding-{index}-fix">{r.t("next.how")}{r.icon("arrow")}</a>')
    elif step["kind"] == "tie":
        severity = _prio(step["items"][0][1])
        lines = _by_text(step["items"], lambda f: _act(report, f) or _finding_title(f))
        items = "".join(f'<li><a href="#finding-{first}">{r.p(pair)}</a>{_times(n)}</li>' for pair, n, first in lines[:4])
        rest = sum(n for _, n, _ in lines[4:])
        more = r.t("decision.more", tag="li", cls="muted", n=rest) if rest else ""
        body = (r.t("next.tie", tag="p", cls="rail-act", n=len(step["items"]), severity=_lower(pair_of("severity." + severity)))
                + f'<ul class="rail-list">{items}{more}</ul>' + r.t("next.tie.why", tag="p", cls="rail-note")
                + f'<a class="btn" href="#improvements">{r.t("next.plan")}{r.icon("arrow")}</a>')
    elif step["kind"] == "optional":
        body = r.t("next.optional", tag="p", cls="rail-act quiet") + f'<a class="btn ghost" href="#improvements">{r.t("next.optional.go")}{r.icon("arrow")}</a>'
    else:
        body, foot = r.t("next.none", tag="p", cls="rail-act quiet"), ""
    return f'<aside class="rail" aria-labelledby="h-next">{head}{body}{foot}</aside>'


def _identity(r: _R) -> str:
    report = r.report
    project, prov = report["project"], report.get("provenance") or {}
    runtime = prov.get("runtime") or {}
    mode = "mode.audit" if report["workflow"] == "audit" else ("mode.improve_applied" if report["states"].get("applied") else "mode.improve")
    revision = project.get("revision")
    revision_html = f'<code title="{_e(revision)}">{_e(revision[:12])}</code>' if revision else r.t("header.no_revision")
    dirty = bool(project.get("dirty"))
    when = r.p(_when(report["generated_at"]), tag="time", attrs=f' datetime="{_e(report["generated_at"])}" data-local')
    items = [("prov.generated", when), ("header.revision", revision_html),
             ("prov.state", r.t("header.dirty" if dirty else "header.clean", cls="ws " + ("dirty" if dirty else "clean")))]
    if runtime.get("install") == "source-checkout" and runtime.get("revision"):
        items.append(("hero.runtime", f'<span>{_e(prov.get("assertiva_version"))}</span> <code title="{_e(runtime["revision"])}">{_e(runtime["revision"][:10])}</code>'))
    elif runtime.get("install"):
        items.append(("hero.runtime", f'<span>{_e(prov.get("assertiva_version"))}</span> {r.t("prov.install." + runtime["install"], cls="muted")}'))
    if report["workflow"] == "improve":
        items.append(("states.shown", _ARROW_SEP.join(r.state(k) for k, _ in _states(report))))
    meta = "".join(f"<div><dt>{r.t(key)}</dt><dd>{value}</dd></div>" for key, value in items)
    return (f'<div class="ident"><div class="ident-name"><h1 id="h-project">{_e(project.get("name") or "project")}</h1>'
            f'{_project_version(r, project.get("version"))}{r.t(mode, tag="p", cls="mode")}</div>'
            f'{_technologies(r, project.get("technologies"))}<dl class="idline">{meta}</dl></div>')


def _project_version(r: _R, version: dict | None) -> str:
    """The version the project declares, with the manifest it comes from."""
    if not version:
        return ""
    return (f'<p class="proj-version">{r.t("header.version", cls="pv-label")}<code>{_e(version["value"])}</code>'
            f'<span class="pv-source">{_e(version["source"])}</span></p>')


def _technologies(r: _R, found: dict | None) -> str:
    """The project's primary language and up to three technologies, each saying how it is known."""
    found = found or {}
    entries = [t for t in [found.get("language"), *(found.get("technologies") or [])] if t]
    stack = list(found.get("stack") or [])
    if not entries and not stack:
        return ""
    chips = []
    for t in entries + stack:
        path = TECH_PATHS.get(t["id"])
        icon = (f'<svg class="tech-ic" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path fill="currentColor" d="{_e(path)}"/></svg>'
                if path else r.icon("code", "tech-ic generic"))
        basis = t.get("basis", "DECLARED")
        title = r.attr("title", "tech.basis." + basis, evidence=t.get("evidence") or "")
        group = " stack" if t in stack else ""
        if group and t is stack[0] and entries:
            chips.append('<li class="tech-sep" aria-hidden="true"></li>')
        chips.append(f'<li class="tech-chip{group} basis-{_e(basis.lower())}" {title}>{icon}<span class="tech-name">{_e(t["name"])}</span>'
                     f'<span class="sr-only"> — {r.t("tech.basis." + basis, evidence=t.get("evidence") or "")}</span></li>')
    omitted = found.get("omitted") or 0
    if omitted:
        chips.append(f'<li class="tech-more">{r.t("tech.more", n=omitted)}</li>')
    return f'<ul class="tech" {r.attr("aria-label", "tech.label")}>{"".join(chips)}</ul>'


# --- conclusion, KPIs, decision cards ------------------------------------------------------

def _conclusion(r: _R) -> str:
    report = r.report
    tone, icon, headline, reason = _verdict(r)
    lines = []
    if report["workflow"] == "improve":
        lines.append(r.p(reason, tag="p", cls="c-reason"))
        delta = report.get("evidence_delta") or {}
        if delta:
            improved, regressed = len(delta.get("improved") or []), len(delta.get("regressed") or [])
            lines.append(f'<p class="c-chips">{_chip(r, "dc.improved", improved, "sev-pass" if improved else "zero")}'
                         f'{_chip(r, "dc.regressed", regressed, "sev-high" if regressed else "zero")}'
                         f'<a class="c-more" href="#delta">{r.t("conc.delta")}</a></p>')
        applied = bool(report["states"].get("applied"))
        lines.append(f'<p class="c-scope">{r.icon("checkc" if applied else "ring", "ic")}{r.t("story.applied" if applied else "story.not_applied")}</p>')
    else:
        findings = _active(report["findings"])
        assessment = report.get("assessment") or {}
        if assessment.get("summary"):
            lines.append(f'<div class="c-auditor"><p class="mini-label">{r.icon("users", "ic")}{r.t("assess.conclusion")}</p>'
                         f'{r.agent_text(assessment["summary"], "p", "c-auditor-text")}</div>')
        if findings:
            lines.append(f'<p class="c-chips"><span class="c-total">{r.t("att.count", n=len(findings))}</span>{_sev_chips(r, _severity_counts(findings))}</p>')
        if report["status"] in ("UNKNOWN", "NO_FINDINGS_IN_SCOPE") or not findings or not any(_prio(f) in ("high", "medium") for f in findings):
            lines.append(r.p(reason, tag="p", cls="c-reason"))
        shape, evmode = _evidence_mode(r)
        glyph = {"solid": "checkc", "half": "half", "hollow": "diamond"}[shape]
        lines.append(f'<p class="c-scope mode-{shape}">{r.icon(glyph, "ic")}{r.p(evmode)}</p>')
    return (f'<div class="d-main"><p class="c-label" id="h-conclusion">{r.t("verdict.label")}</p>'
            f'<p class="c-headline">{r.p(headline)}</p>{"".join(lines)}</div>')


def _shown(r: _R) -> str:
    """What a test panel would show for this state, and only that. Nothing executed is unknown here, never green."""
    report = r.report
    states = _states(report)
    state = states[-1][1] if states else None
    invocations, passed = _metric(state, "test_invocations"), _metric(state, "passed")
    if invocations and passed is not None:
        bad = (_metric(state, "failed") or 0) + (_metric(state, "errors") or 0) + (_metric(state, "collection_errors") or 0)
        skipped = _metric(state, "skipped") or 0
        tone = "fail" if bad else "pass"
        body = (f'<p class="sh-value">{r.p(_num(passed))}<span class="of">/</span>{r.p(_num(invocations))}</p>'
                + r.t("snap.passed", tag="p", cls="sh-label")
                + (r.t("snap.failing", tag="p", cls="sh-note", n=bad) if bad else "")
                + (r.t("snap.skipped", tag="p", cls="sh-note", n=skipped) if skipped else ""))
    else:
        tone = "unknown"
        body = r.t("kpi.exec.none", tag="p", cls="sh-value words") + r.t("kpi.exec.none.sub", tag="p", cls="sh-label")
    line = _metric(state, "line_coverage")
    if line is not None:
        body += f'<div class="sh-cov">{_bar(line / 100, "ink")}{r.t("shown.coverage", tag="p", value=_num(line, "%", 1))}</div>'
    return f'<section class="shown tone-{tone}" aria-labelledby="h-shown"><h2 id="h-shown">{r.t("shown.title")}</h2>{body}'


def _fact(r: _R, cls: str, title_key: str, count: int, body: str, link: str = "") -> str:
    return (f'<section class="fact {cls}" aria-labelledby="h-{cls}"><h3 id="h-{cls}">{r.t(title_key)} '
            f'<span class="f-count">{count}</span></h3>{body}{link}</section>')


def _bullets(r: _R, pairs: list[Pair], limit: int = 3) -> str:
    if not pairs:
        return ""
    more = r.t("decision.more", tag="li", cls="more-n", n=len(pairs) - limit) if len(pairs) > limit else ""
    return '<ul class="flist">' + "".join(f"<li>{r.p(p)}</li>" for p in pairs[:limit]) + more + "</ul>"


def _facts_audit(r: _R) -> tuple[str, str, str]:
    """Confirmed, needs attention, not proven: each one sits beside what it explains."""
    report = r.report
    state = report["states"].get("current")
    confirmed = _confirmed(state)
    conf_body = _bullets(r, [p for p, _ in confirmed]) if confirmed else r.t("conf.none.why", tag="p", cls="fnote")
    counts = _severity_counts(report["findings"])
    serious = [(i, f) for i, f in _sorted_findings(report["findings"]) if _prio(f) in ("high", "medium")]
    if serious:
        lines = _by_text([(i, f) for i, f in serious], _finding_title)
        rest = sum(n for _, n, _ in lines[4:])
        att_body = ('<ul class="flist links">' + "".join(f'<li><a href="#finding-{first}">{r.p(pair)}</a>{_times(n)}</li>' for pair, n, first in lines[:4])
                    + (r.t("decision.more", tag="li", cls="more-n", n=rest) if rest else "") + "</ul>")
    else:
        att_body = r.t("att.none", tag="p", cls="fnote")
    if counts["info"]:
        att_body += r.t("att.info", tag="p", cls="fnote", n=counts["info"])
    dismissed = len(report["findings"]) - len(_active(report["findings"]))
    if dismissed:
        att_body += r.t("assess.dismissed", tag="p", cls="fnote", n=dismissed)
    shorts = [_short_unknown(item, report) for item in report["claim_boundary"].get("not_evidenced") or []]
    shorts += [(u, u) for u in (report.get("assessment") or {}).get("unknowns") or []]
    return (_fact(r, "d-conf", "conf.title", len(confirmed), conf_body),
            _fact(r, "d-att", "att.title", len(serious), att_body, r.link("#findings", "att.go") if report["findings"] else ""),
            _fact(r, "d-unk", "unk.title", len(shorts), _bullets(r, shorts, 6) or r.t("unk.none", tag="p", cls="fnote")))


def _facts_improve(r: _R) -> tuple[str, str, str]:
    report = r.report
    checks = _checks(report)
    passed = [c for c in checks if c["status"] == "PASS"]
    bad = [c for c in checks if c["status"] in _BAD]
    open_ = [c for c in checks if c["status"] in _OPEN]
    regressed = (report.get("evidence_delta") or {}).get("regressed") or []
    attention = [_label("q.", c["check"]) for c in bad] + [METRICS.get(d["name"], (d["name"], d["name"])) for d in regressed]
    unknown = [_label("q.", c["check"]) for c in open_] + [pair_of("short.preview")]
    return (_fact(r, "d-conf", "conf.title", len(passed), _bullets(r, [_label("q.", c["check"]) for c in passed]) or r.t("conf.none", tag="p", cls="fnote")),
            _fact(r, "d-att", "att.title", len(attention), _bullets(r, attention, 4) or r.t("att.none.improve", tag="p", cls="fnote"),
                  r.link("#candidate", "att.go.checks") if attention else ""),
            _fact(r, "d-unk", "unk.title", len(unknown), _bullets(r, unknown, 6)))


_LIFE_GLYPH = {"done": ("checkc", "pass"), "partial": ("half", "warn"), "fail": ("crossc", "fail"), "pending": ("ring", "accent"), "todo": ("dash", "muted")}


def _lifecycle(r: _R) -> str:
    """Candidate lifecycle from the states the report holds; no step is shown as done without its evidence."""
    report = r.report
    checks = _checks(report)
    ready = bool((report.get("candidate_qualification") or {}).get("ready_for_review"))
    applied = bool(report["states"].get("applied"))
    blockers = [c for c in checks if c["status"] in _BAD]
    candidate = "done" if ready else ("partial" if any(c["status"] == "PASS" for c in checks) else "fail")
    steps = [
        ("baseline", "done" if report["states"].get("baseline") else "todo", "life.baseline." + ("done" if report["states"].get("baseline") else "todo"), {}),
        ("candidate", candidate, "life.candidate." + candidate, {}),
        ("review", "done" if ready else "fail", "life.review.ready" if ready else "life.review.blocked", {} if ready else {"n": len(blockers)}),
        ("approval", "done" if applied else ("pending" if ready else "todo"),
         "life.approval." + ("done" if applied else ("pending" if ready else "todo")), {}),
        ("applied", "done" if applied else "todo", "life.applied." + ("done" if applied else "todo"), {}),
        ("verify", "done" if applied else "todo", "life.verify." + ("done" if applied else "todo"), {}),
    ]
    items = "".join(
        f'<li class="step st-{state} tone-{_LIFE_GLYPH[state][1]}">{r.icon(_LIFE_GLYPH[state][0], "ic lv")}'
        f'<span class="step-name">{r.t("life." + name)}</span>{r.t(key, cls="step-state", **args)}</li>'
        for name, state, key, args in steps
    )
    return (f'<div class="life"><p class="mini-label" id="h-life">{r.t("life.title")}</p>'
            f'<ol class="steps" aria-labelledby="h-life">{items}</ol></div>')


def _decision(r: _R, confirmed: str, attention: str) -> str:
    """What the test panel shows, beside what it does not; then what to do about it."""
    tone = _verdict(r)[0]
    improve = r.report["workflow"] == "improve"
    split = (f'<div class="split">{_shown(r)}{confirmed}</section>'
             f'<section class="decision tone-{tone}" aria-labelledby="h-conclusion"><h2 class="sr-only">{r.t("strip.title")}</h2>{_conclusion(r)}{attention}</section></div>')
    return _identity(r) + split + (_lifecycle(r) if improve else "") + _rail(r)


# --- "What does green prove?" ------------------------------------------------------------

def _green_audit(r: _R, unproven: str) -> str:
    report = r.report
    rows = "".join(
        _ledger_row(r, pair_of("area." + row["area"]), row["level"], r.p(row["detail"]), row.get("href"), f"scope-{row['area']}", _AREA_ICON.get(row["area"]), "ask." + row["area"])
        for row in _scope(report)
    )
    return (
        f'<section id="green" class="sub green" aria-labelledby="h-green">'
        f'<div class="sub-head"><h2 id="h-green">{r.t("green.title")}</h2>{r.t("green.lead.audit", tag="p", cls="lead")}'
        f'{r.link("#claim", "green.full")}</div>'
        f'<ol class="ledger" {r.attr("aria-label", "scope.title")}>{rows}</ol>'
        f'<div class="ledger-foot">{_legend(r)}</div>{unproven}{_limitations(r, report["claim_boundary"].get("limitations") or [])}</section>'
    )


def _check_summary(report: dict, c: dict) -> Pair | None:
    return (narrate(c["summary"]) or (_artifact_summary(report) if c["check"] == "BUILD_AND_ARTIFACT" else None)
            or (pair_of("qsum." + c["status"]) if "qsum." + c["status"] in UI else None))


def _green_improve(r: _R, unproven: str) -> str:
    report = r.report
    rows = []
    for c in sorted(_checks(report), key=lambda c: {"FAIL": 0, "BLOCKED": 0, "UNKNOWN": 1, "NOT_RUN": 1}.get(c["status"], 2)):
        level = {"PASS": "VERIFIED", "FAIL": "FAILED", "BLOCKED": "FAILED"}.get(c["status"], "NOT_EVIDENCED")
        summary = _check_summary(report, c)
        rows.append(_ledger_row(r, _label("q.", c["check"]), level, r.p(summary, cls="l-sum") if summary else "", f"#check-{c['check']}"))
    rows.append(_ledger_row(r, pair_of("area.deploy"), "NOT_EVIDENCED", r.t("scope.preview"), "#claim", icon="cloud"))
    return (
        f'<section id="green" class="sub green" aria-labelledby="h-green">'
        f'<div class="sub-head"><h2 id="h-green">{r.t("green.title")}</h2>{r.t("green.lead.improve", tag="p", cls="lead")}'
        f'{r.link("#claim", "green.full")}</div>'
        f'<ol class="ledger" {r.attr("aria-label", "qual.title")}>{"".join(rows)}</ol>'
        f'{unproven}{_limitations(r, report["claim_boundary"].get("limitations") or [])}</section>'
    )


def _overview(r: _R) -> str:
    improve = r.report["workflow"] == "improve"
    confirmed, attention, unproven = _facts_improve(r) if improve else _facts_audit(r)
    green = _green_improve(r, unproven) if improve else _green_audit(r, unproven)
    return (f'<section id="overview" class="area area-overview" data-layer="decision" aria-labelledby="h-project">'
            f"{_decision(r, confirmed, attention)}{green}</section>")


# --- findings ----------------------------------------------------------------------------

def _assessment_block(r: _R, f: dict) -> str:
    """The auditor's disposition beside the engine observation; the engine default stays visible."""
    a = f["assessment"]
    rows = [f'<p class="a-head">{r.pill(a["disposition"], prefix="disp.", tone=_DISP_TONE[a["disposition"]])}'
            f'<span class="a-engine">{r.t("assess.engine_said")} {r.pill(f["severity"], prefix="severity.")}</span></p>',
            r.agent_text(a["rationale"], "p", "a-rationale")]
    if a.get("scope"):
        rows.append(r.t("assess.reviewed", tag="p", cls="a-scope", n=a["scope"]["reviewed"], of=a["scope"]["of"]))
    if a.get("subjects"):
        items = "".join(f'<li><code>{_e(s_["subject"])}</code> {r.pill(s_["disposition"], prefix="disp.", tone=_DISP_TONE[s_["disposition"]])}'
                        + (f" {r.agent_text(s_['note'])}" if s_.get("note") else "") + "</li>" for s_ in a["subjects"])
        rows.append(f'<p class="tech-label">{r.t("assess.subjects")}</p><ul class="list">{items}</ul>')
    rows.append(f'<p class="tech-label">{r.t("assess.evidence")}</p>{r.refs(a["evidence"])}')
    return (f'<div class="f-block f-assess">{r.icon("users", "ic fb-ic")}<div><h4>{r.t("assess.title")}</h4>{"".join(rows)}</div></div>')


_DISP_TONE = {"CONFIRMED": "warn", "PARTIAL": "warn", "CONTEXTUAL": "neutral", "FALSE_POSITIVE": "pass", "UNRESOLVED": "unknown"}


def _finding(r: _R, index: int, f: dict, number: int) -> str:
    code, report = f["code"], r.report
    agent = _agent(f)
    meta = {} if agent else _meta_of(f)
    evidence = f.get("evidence") or {}
    affected, listed = _affected(evidence) if not agent else (None, [])
    rec = _recommendation_for(report, f)
    category = _category(code)
    fid = f"finding-{index}"
    why = _finding_why(f)
    priority = _prio(f)
    compact = priority not in ("high", "medium")
    summary = _finding_summary(f)
    meta_bits = [f'<span class="tag-area">{r.t("cat." + category)}</span>']
    if listed:  # five findings of one kind are told apart by where they are
        meta_bits.append(f'<code class="f-where">{_e(listed[0])}</code>' + (f'<span class="f-plus">+{len(listed) - 1}</span>' if len(listed) > 1 else ""))
    elif affected:
        meta_bits.append(r.p(affected))
    if agent:
        meta_bits += [r.t("assess.by_agent"), r.t("basis." + f["basis"], cls="tier")]
    else:
        meta_bits.append(_basis(r, meta.get("tier")))
        if f.get("assessment"):
            meta_bits.append(r.t("disp." + f["assessment"]["disposition"], cls="tier"))
    if agent:
        observed = r.agent_text(f["summary"], "p")
    else:
        observed = r.p(summary, tag="p") if summary else (r.t("finding.observed.original", tag="p") + f'<p class="original" lang="en">{_e(f["summary"])}</p>')
    left = [f'<div class="f-block">{r.icon("info", "ic fb-ic")}<div><h4>{r.t("assess.claim" if agent else "finding.observed")}</h4>{observed}</div></div>']
    if why:
        why_html = r.agent_text(why[0], "p") if agent else r.p(why, tag="p")
        left.append(f'<div class="f-block">{r.icon("alert", "ic fb-ic")}<div><h4>{r.t("finding.why")}</h4>{why_html}</div></div>')
    if agent:
        evidence_html = r.refs(evidence.get("refs") or [])
    else:
        evidence_html = ((f'<p class="affected">{r.p(affected)}</p>' if affected else "")
                         + (r.items(listed, kind="code", limit=8) if listed else "") + _facts(r, evidence))
    left.append(f'<div class="f-block" id="{fid}-evidence">{r.icon("doc", "ic fb-ic")}<div><h4>{r.t("finding.evidence")}</h4>'
                f'{evidence_html or r.t("finding.no_items", tag="p", cls="empty")}</div></div>')
    right = [_assessment_block(r, f)] if f.get("assessment") else []
    if rec:
        if agent:
            rec_html = r.agent_text(rec, "p")
        else:
            rec_pair = _rec_pair(code, rec)
            rec_html = r.p(rec_pair, tag="p") if rec_pair else f'<p lang="en" class="raw-text">{_e(rec)}</p>'
        right.append(f'<div class="f-block f-fix" id="{fid}-fix">{r.icon("wrench", "ic fb-ic")}<div><h4>{r.t("finding.recommendation")}'
                     f'<span class="pill tone-accent">{r.t("proposed.short")}</span></h4>{rec_html}</div></div>')
    if meta.get("close"):
        right.append(f'<div class="f-block f-close">{r.icon("checkc", "ic fb-ic")}<div><h4>{r.t("finding.close")}</h4>{r.p(meta["close"], tag="p")}</div></div>')
    basis = r.t("basis." + f["basis"]) if agent else r.tier(meta.get("tier"))
    tech = (f'<details class="tech"><summary>{r.t("finding.technical")}</summary><dl class="kv">'
            f'<dt>{r.t("finding.code")}</dt><dd><code>{_e(code)}</code></dd><dt>{r.t("finding.basis")}</dt><dd>{basis}</dd>'
            f'<dt>{r.t("original")}</dt><dd lang="en">{_e(f["summary"])}</dd></dl>'
            f'<p class="tech-label">{r.t("finding.raw")}</p><pre class="code">{_e(json.dumps(evidence, indent=2, ensure_ascii=False))}</pre></details>')
    title = r.agent_text(f["title"], "h3", "f-title") if agent else r.p(_finding_title(f), tag="h3", cls="f-title")
    title = title.replace("<h3 ", f'<h3 id="{fid}-t" ', 1)
    return (
        f'<details class="finding sev-{_e(priority)}{" compact" if compact else ""}" data-finding-id="{_e(_fid(f))}" id="{fid}" '
        f'data-severity="{_e(priority)}" data-category="{_e(category)}">'
        f'<summary class="f-row" data-layer="decision"><span class="f-num" aria-hidden="true">{number}</span>'
        f'<span class="f-sev">{r.pill(priority, prefix="severity.")}</span>'
        f'{title}'
        + ((r.agent_text(why[0], cls="f-why") if agent else r.p(why, cls="f-why")) if why and not compact else "")
        + f'<span class="f-meta">{_DOT_SEP.join(meta_bits)}</span>{r.icon("chev", "ic chev")}</summary>'
        f'<div class="f-body"><div class="f-col">{"".join(left)}</div><div class="f-col">{"".join(right)}</div>{tech}</div></details>'
    )


def _findings_area(r: _R) -> str:
    report = r.report
    findings = report["findings"]
    counts = _severity_counts(findings)
    head = (f'<div class="area-head"><h2 id="h-findings">{r.t("findings.heading")}</h2>'
            + (f'<p class="lead"><span class="chips">{_sev_chips(r, counts)}</span> {r.t("findings.lead")}</p>'
               if findings else r.t("findings.none", tag="p", cls="lead")) + "</div>")
    if not findings:
        return f'<section id="findings" class="area" aria-labelledby="h-findings">{head}</section>'
    categories = sorted({_category(f["code"]) for f in findings})
    sev_options = "".join(f'<option value="{s}"{r.attr_text("severity." + s)}>{_e(r.s("severity." + s))}</option>' for s in ("high", "medium", "info") if counts[s])
    cat_options = "".join(f'<option value="{c}"{r.attr_text("cat." + c)}>{_e(r.s("cat." + c))}</option>' for c in categories)
    empty_attrs = ' id="findings-empty" hidden'
    filters = (
        f'<div class="filters" role="search"><label class="search-box">{r.icon("search", "ic")}<span class="sr-only">{r.t("findings.filter.search")}</span>'
        f'<input id="q" class="search" type="search" {r.attr("placeholder", "findings.filter.search")}></label>'
        f'<label for="cat" class="fl">{r.t("findings.filter.category")}</label>'
        f'<select id="cat" class="select"><option value=""{r.attr_text("findings.filter.all")}>{_e(r.s("findings.filter.all"))}</option>{cat_options}</select>'
        f'<label for="sev" class="fl">{r.t("findings.filter.severity")}</label>'
        f'<select id="sev" class="select"><option value=""{r.attr_text("findings.filter.all")}>{_e(r.s("findings.filter.all"))}</option>{sev_options}</select>'
        f'<button type="button" id="clear-filters" class="btn ghost small" hidden>{r.t("findings.filter.clear")}</button>'
        f'<span id="findings-count" class="muted" aria-live="polite"></span></div>'
        f'{r.t("findings.filter.empty", tag="p", cls="empty", attrs=empty_attrs)}'
    ) if len(findings) > 3 else ""
    cards = "".join(_finding(r, i, f, n) for n, (i, f) in enumerate(_sorted_findings(findings), start=1))
    return (f'<section id="findings" class="area" aria-labelledby="h-findings">{head}{filters}'
            f'<div class="finding-list">{cards}</div></section>')


# --- improvements: a prioritized plan --------------------------------------------------------

def _improvements_area(r: _R) -> str:
    report = r.report
    recs = [rec for rec in report.get("recommendations") or [] if rec.get("status") != "WITHDRAWN"]
    head = (f'<div class="area-head"><h2 id="h-improvements">{r.t("improve.heading")}</h2>'
            f'{r.t("improve.lead", tag="p", cls="lead")}</div>')
    if not recs:
        return f'<section id="improvements" class="area" aria-labelledby="h-improvements">{head}{r.t("improve.none", tag="p", cls="empty")}</section>'
    index_of: dict[str, int] = {}
    for i, f in enumerate(report["findings"]):
        index_of.setdefault(_fid(f), i)
    step = _next_step(report)
    first = {_fid(f) for _, f in step["items"]} if step["kind"] == "one" else set()
    groups: dict[str, list[dict]] = {"first": [], "high": [], "medium": [], "info": []}
    for rec in recs:
        key = rec.get("finding_id", rec["finding"])
        index = index_of.get(key)
        f = report["findings"][index] if index is not None else {"code": rec["finding"], "severity": "medium", "summary": ""}
        group = "first" if key in first else ("info" if _prio(f) in ("info", "low") else _prio(f))
        groups[group].append({"rec": rec, "finding": f, "index": index})
    out, number = [], 0
    group_icon = {"first": "arrow-up", "high": "alert", "medium": "bars", "info": "ring"}
    for group in ("first", "high", "medium", "info"):
        items = groups[group]
        if not items:
            continue
        rows = []
        for item in items:
            number += 1
            rec, f, index = item["rec"], item["finding"], item["index"]
            code = rec["finding"]
            agent = _agent(f)
            meta = {} if agent else _meta_of(f)
            raw = (rec["recommendation"], rec["recommendation"])
            act = raw if agent else (_action(code, rec["recommendation"]) or raw)
            text = raw if agent else _rec_pair(code, rec["recommendation"])
            why = _finding_why(f)
            where = _affected(f.get("evidence") or {})[1][:1] if not agent else []
            link = f'<a href="#finding-{index}">{r.p(_finding_title(f))}</a>' if index is not None else f"<code>{_e(code)}</code>"
            rows.append(
                f'<li class="rec" id="rec-{_e(rec.get("finding_id", code))}"><details{" open" if group == "first" else ""}><summary>'
                f'<span class="rec-n" aria-hidden="true">{number}</span><span class="rec-main">{r.p(act, cls="rec-act")}'
                + (r.p(why, cls="rec-why") if why else "")
                + (f'<code class="f-where">{_e(where[0])}</code>' if where else "")
                + f'</span><span class="rec-side">{r.pill(_prio(f), prefix="severity.")}<span class="pill tone-accent">{r.t("proposed.short")}</span></span>'
                f'{r.icon("chev", "ic chev")}</summary><div class="rec-body">'
                + (r.p(text, tag="p", cls="rec-text") if text else f'<p class="rec-text raw-text" lang="en">{_e(rec["recommendation"])}</p>')
                + '<dl class="rec-meta">'
                + f'<div><dt>{r.t("improve.related")}</dt><dd>{link}</dd></div>'
                + f'<div><dt>{r.t("improve.area")}</dt><dd>{r.t("cat." + _category(code))}</dd></div>'
                + (f'<div><dt>{r.t("improve.closes")}</dt><dd>{r.p(meta["close"])}</dd></div>' if meta.get("close") else "")
                + f'<div><dt>{r.t("improve.state")}</dt><dd><ol class="rec-states"><li class="on">{r.t("rec.proposed")}</li>'
                f'<li>{r.t("rec.applied")}</li><li>{r.t("rec.verified")}</li></ol></dd></div>'
                + "</dl></div></details></li>"
            )
        note = r.t("improve.tie", tag="p", cls="group-note", n=len(step["items"])) if step["kind"] == "tie" and group == _prio(step["items"][0][1]) else ""
        out.append(f'<section class="rec-group g-{group}" aria-labelledby="h-rec-{group}"><h3 id="h-rec-{group}">{r.icon(group_icon[group], "ic")}{r.t("improve.group." + group)}'
                   f'<span class="count">{len(items)}</span></h3>{note}<ol class="rec-list">{"".join(rows)}</ol></section>')
    return f'<section id="improvements" class="area" data-layer="decision" aria-labelledby="h-improvements">{head}{"".join(out)}</section>'


# --- evidence snapshot -----------------------------------------------------------------------

def _tile(r: _R, domain: str, level: str, value: str, label: str, sub: str = "", change: str = "", tone: str | None = None, side: str = "") -> str:
    tone = tone or _LEVEL_TONE[level]
    return (f'<div class="tile tone-{tone}"><div class="tile-main"><p class="t-domain">{_glyph(r, level)}{r.t("metrics.group." + domain)}</p>'
            f'<p class="t-value">{value}</p><p class="t-label">{label}</p>{sub}{change}</div>{side}</div>')


def _snapshot(r: _R) -> str:
    report = r.report
    states = _states(report)
    if not states:
        return ""
    key, main = states[-1]
    base = states[0][1] if len(states) > 1 else None

    def num(state, name, digits=1):
        metric = ((state or {}).get("metrics") or {}).get(name)
        return r.p(_num(metric["value"], metric.get("unit"), digits)) if metric and metric.get("value") is not None else "—"

    def change(name):
        if not base:
            return ""
        bucket = _delta_state(report, name)
        if not bucket or bucket == "unchanged":
            return f'<p class="t-change same">{r.t("snap.unchanged")}</p>'
        note = next((d.get("note") for items in (report.get("evidence_delta") or {}).values() for d in items if d["name"] == name and d.get("note")), None)
        return (f'<p class="t-change dm-{bucket}">{r.state(states[0][0])} {num(base, name)}{_ARROW_SEP}{num(main, name)}'
                f' <span class="dmark dm-{bucket}">{r.t("st." + bucket)}</span></p>' + (r.narr(note, tag="p", cls="t-note") if note else ""))

    tiles = []
    invocations, passed = _metric(main, "test_invocations"), _metric(main, "passed")
    if invocations and passed is not None:
        failing = (_metric(main, "failed") or 0) + (_metric(main, "errors") or 0) + (_metric(main, "collection_errors") or 0)
        skipped = _metric(main, "skipped") or 0
        sub = (r.t("snap.failing", tag="p", cls="t-sub bad", n=failing) if failing else "") + (r.t("snap.skipped", tag="p", cls="t-sub", n=skipped) if skipped else "")
        tiles.append(_tile(r, "execution", "FAILED" if failing else "EXECUTED", f'{num(main, "passed")}<span class="of">/</span>{num(main, "test_invocations")}',
                           r.t("snap.passed"), sub + f'<div class="t-bar">{_bar(passed / invocations, "fail" if failing else "pass")}</div>', change("passed")))
    line = _metric(main, "line_coverage")
    if line is not None:
        branch = _metric(main, "branch_coverage")
        sub = f'<p class="t-sub">{r.t("snap.branches", value=_num(branch, "%", 1))}</p>' if branch is not None else ""
        tiles.append(_tile(r, "coverage", "MEASURED", num(main, "line_coverage"), r.t("snap.lines"), sub, change("line_coverage"), side=_ring(line, "info")))
    weak = _metric(main, "weak_oracle_tests")
    if weak is not None:
        broad = _metric(main, "broad_error_expectations") or 0
        sub = r.t("snap.broad", tag="p", cls="t-sub", n=broad) if broad else ""
        tiles.append(_tile(r, "static", "INSPECTED", num(main, "weak_oracle_tests"), r.t("snap.weak", n=weak), sub, change("weak_oracle_tests"),
                           tone="warn" if weak else "info"))
    negative = _metric(main, "negative_path_tests")
    if negative:
        missing = _metric(main, "negative_paths_without_contract_detail") or 0
        sub = r.t("snap.incomplete", tag="p", cls="t-sub", n=missing) if missing else ""
        tiles.append(_tile(r, "negative", "INSPECTED", num(main, "negative_path_tests"), r.t("snap.negative", n=negative), sub, change("negative_path_tests")))
    killed, survived = _metric(main, "negative_controls_killed"), _metric(main, "negative_controls_survived")
    evaluated = _metric(main, "mutation_evaluated")
    if killed is not None or survived is not None:
        total = (killed or 0) + (survived or 0)
        tiles.append(_tile(r, "fault", "FAILED" if survived else "EXECUTED", f'{_e(killed or 0)}<span class="of">/</span>{_e(total)}',
                           r.t("snap.controls"), "", change("negative_controls_killed")))
    elif evaluated:
        mutants = _metric(main, "mutation_survived") or 0
        tiles.append(_tile(r, "fault", "FAILED" if mutants else "INGESTED", num(main, "mutation_survived"), r.t("snap.survivors", n=mutants),
                           r.t("snap.evaluated", tag="p", cls="t-sub", n=evaluated)))
    qualified = _metric(main, "artifact_qualified")
    if qualified is not None:
        tiles.append(_tile(r, "artifact", "VERIFIED" if qualified else "FAILED", r.t("yes.qualified" if qualified else "no.qualified"),
                           r.t("dom.artifact"), "", change("artifact_qualified")))
    if not tiles:
        return ""
    note = r.t("snap.state", tag="p", cls="lead", state=pair_of("state." + key)) if base else ""
    return (f'<section id="domains" class="sub" aria-labelledby="h-domains">{_section_head(r, "domains", "dom.title", "dom.lead")}{note}'
            f'<div class="tiles">{"".join(tiles)}</div></section>')


def _evidence_area(r: _R) -> str:
    from .report_context_html import context_panel, external_panel

    panels = (context_panel(r) + external_panel(r) + _metrics_panel(r) + _effectiveness(r) + _test_kinds(r) + _surface(r) + _runs(r) + _ci_runs(r) + _negative(r) + _mutation(r) + _artifacts(r)
              + _delivery(r) + _selection(r) + _history(r) + _contracts(r) + _accessibility(r))
    return (f'<section id="evidence" class="area" aria-labelledby="h-evidence"><div class="area-head">'
            f'<h2 id="h-evidence">{r.t("evidence.heading")}</h2>{r.t("evidence.lead", tag="p", cls="lead")}</div>{_snapshot(r)}'
            f'<div class="sub-head panels-head"><h3>{r.t("ev.records")}</h3>{r.t("ev.records.lead", tag="p", cls="lead")}</div>'
            f'<div class="panels-d numbered">{panels}</div></section>')


# --- improve: candidate pillars ---------------------------------------------------------------

def _check_row(r: _R, c: dict) -> str:
    pair = _check_summary(r.report, c)
    summary = r.p(pair, tag="p", cls="q-sum") if pair else ""
    lims = list(c.get("limitations") or [])
    tech = (f'<details class="tech"><summary>{r.t("finding.technical")}</summary><dl class="kv"><dt>{r.t("original")}</dt>'
            f'<dd lang="en">{_e(c["summary"])}</dd><dt>{r.t("finding.code")}</dt><dd><code>{_e(c["check"])}</code> <code>{_e(c["status"])}</code></dd></dl>'
            + (f'<p class="tech-label">{r.t("surface.limitations")}</p>{r.items(lims, limit=50)}' if lims else "") + "</details>")
    return (f'<li class="qrow st-{_e(c["status"].lower())}" id="check-{_e(c["check"])}">{r.pill(c["status"])}'
            f'<div class="q-main"><p class="q-name">{r.p(_label("q.", c["check"]))}</p>{summary}{tech}</div></li>')


def _pillar(r: _R, s: dict) -> str:
    checks = s["checks"]
    passed = sum(c["status"] == "PASS" for c in checks)
    first = next((c for c in checks if c["status"] != "PASS"), None)
    if first:
        summary = _check_summary(r.report, first)
        reason = r.p(_label("q.", first["check"]), cls="p-check") + (": " + r.p(summary) if summary else "")
    else:
        reason = r.t("pillar.all", n=len(checks))
    status = s["status"]
    return (
        f'<details class="pillar st-{_e(status.lower())}" id="pillar-{_e(s["stage"])}"{" open" if status in _BAD else ""}>'
        f'<summary>{r.pill(status)}<span class="p-main"><h3 class="p-name" id="h-p-{_e(s["stage"])}">{r.p(_label("q.", s["stage"]))}</h3>'
        f'<span class="p-reason">{reason}</span></span><span class="p-count">{passed}/{len(checks)}</span>{r.icon("chev", "ic chev")}</summary>'
        f'<ol class="qlist">{"".join(_check_row(r, c) for c in checks)}</ol></details>'
    )


def _candidate_area(r: _R) -> str:
    report = r.report
    q = report.get("candidate_qualification")
    head = (f'<div class="area-head"><h2 id="h-candidate">{r.t("cand.heading")}</h2>'
            f'{r.t("cand.lead", tag="p", cls="lead")}</div>')
    if not q:
        return f'<section id="candidate" class="area" aria-labelledby="h-candidate">{head}</section>'
    order = {"FAIL": 0, "BLOCKED": 0, "UNKNOWN": 1, "NOT_RUN": 1}
    pillars = "".join(_pillar(r, s) for s in sorted(q["stages"], key=lambda s: order.get(s["status"], 2)))
    records = (q.get("stability") or {}).get("records") or []
    reruns = ""
    if records:
        rows = "".join(
            f'<tr><th scope="row"><code>{_e(rec["invocation_id"])}</code></th><td {r.label_attr("qual.outcomes")}><code>{_e(" / ".join(o or "?" for o in rec["outcomes"]))}</code></td>'
            f'<td {r.label_attr("qual.durations")} class="num-col"><code>{_e(" / ".join(f"{d:.3f}s" if d is not None else "?" for d in rec["durations_s"]))}</code></td>'
            f'<td {r.label_attr("qual.verdict")}>{r.pill(rec["verdict"])}</td></tr>' for rec in records
        )
        reruns = _panel(r, "reruns", "qual.reruns", r.t("qual.reruns.summary", n=len(records)),
                        f'<div class="table-wrap"><table class="responsive"><caption>{r.t("qual.reruns")}</caption><thead><tr><th scope="col">{r.t("hist.invocation")}</th>'
                        f'<th scope="col">{r.t("qual.outcomes")}</th><th scope="col">{r.t("qual.durations")}</th><th scope="col">{r.t("qual.verdict")}</th></tr></thead>'
                        f"<tbody>{rows}</tbody></table></div>", "qual.reruns.lead")
    return (f'<section id="candidate" class="area" data-layer="decision" aria-labelledby="h-candidate">{head}'
            f'<div class="pillars">{pillars}</div>{_changes(r)}<div class="panels-d">{_protection(r, q)}{reruns}</div></section>')


def _protection(r: _R, q: dict) -> str:
    """Breaks the candidate detects that the baseline missed (and the reverse), from evidence executed on both."""
    p = q.get("protection") or {}
    if not p.get("compared"):
        return ""
    rows = []
    for key, status, label in (("lost", "FAIL", "prot.lost"), ("gained", "PASS", "prot.gained"), ("still_undetected", "UNKNOWN", "prot.still"),
                               ("not_comparable", "UNKNOWN", "prot.notcomparable")):
        for e in p.get(key) or []:
            claim = f"<br>{_e(e['claim'])}" if e.get("claim") else ""
            if e.get("attribution") == "SUITE":  # the tool names no detecting test: the suite detects it, files are context
                by = r.t("prot.suite", files=_e(", ".join(e.get("changed_files") or [])))
            else:
                by = _e(e.get("detected_by") or e.get("reason") or "")
            rows.append(f'<tr><th scope="row"><code>{_e(e.get("label") or e["id"])}</code>{claim}</th>'
                        f'<td {r.label_attr("prot.change")}>{r.pill(status)} {r.t(label)}</td>'
                        f'<td {r.label_attr("prot.by")}>{by}</td></tr>')
    rows = "".join(rows)
    summary = r.t("prot.summary", gained=len(p.get("gained") or []), lost=len(p.get("lost") or []), still=len(p.get("still_undetected") or []))
    body = (f'<p class="muted">{r.t("prot.compared", what=_e("; ".join(p["compared"])))}</p>'
            f'<div class="table-wrap"><table class="responsive"><caption>{r.t("prot.title")}</caption><thead><tr>'
            f'<th scope="col">{r.t("prot.break")}</th><th scope="col">{r.t("prot.change")}</th><th scope="col">{r.t("prot.by")}</th></tr></thead>'
            f"<tbody>{rows}</tbody></table></div>")
    return _panel(r, "protection", "prot.title", summary, body, "prot.lead")


# --- technical details -------------------------------------------------------------------------

_CLAIM_DOMAINS = (
    ("deploy", ("deploy", "preview", "health", "startup")),
    ("artifact", ("artifact", "wheel", "sdist", "build", "package", "install", "bundle")),
    ("ci", ("ci ", " ci", "pipeline", "delivery", "gating", "gate ", "reproduced", "hook", "declared verification", "verification check")),
    ("fault", ("mutation", "mutant", "negative control", "negative-control")),
    ("coverage", ("coverage", "denominator")),
    ("static", ("static", "inventory", "ast ", "oracle", "heuristic")),
    ("tests", ("invocation", "executed", "collected", "test", "run ", "runner", "suite")),
)


def _claim_domain(text: str) -> str:
    lowered = f" {text.lower()} "
    return next((name for name, words in _CLAIM_DOMAINS if any(w in lowered for w in words)), "other")


def _claim(r: _R) -> str:
    boundary = r.report["claim_boundary"]
    groups = []
    for name, key, icon, tone in (("observed", "claim.observed", "checkc", "pass"), ("not_evidenced", "claim.not", "question", "warn"),
                                  ("limitations", "claim.limits", "info", "info")):
        values = boundary.get(name) or []
        by: dict[str, list[str]] = {}
        for value in values:
            by.setdefault(_claim_domain(value), []).append(value)
        index = "".join(f'<li><a href="#claim-{name}-{d}">{r.t("area." + d)}</a><span class="count">{len(v)}</span></li>' for d, v in by.items())
        body = "".join(
            f'<div class="cd" id="claim-{name}-{d}"><p class="cd-head">{r.t("area." + d)}<span class="count">{len(v)}</span></p>'
            f'{r.items(v, limit=50)}</div>' for d, v in by.items()
        )
        groups.append(
            f'<details class="claim-g cg-{name} tone-{tone}"{" open" if len(values) <= 6 else ""}><summary><span class="cg-title">{r.icon(icon, "ic lv")}{r.t(key)}<span class="count">{len(values)}</span></span>'
            f'<ul class="cd-index">{index}</ul>{r.icon("chev", "ic chev")}</summary><div class="cg-body">{body or r.t("none", tag="p", cls="empty")}</div></details>'
        )
    return (f'<section id="claim" class="sub" aria-labelledby="h-claim">{_section_head(r, "claim", "claim.title", "claim.lead")}'
            f'<div class="claim-groups">{"".join(groups)}</div></section>')


def _artifacts_table(r: _R) -> str:
    """Files and artifacts this report rests on, as recorded; nothing is listed that the report does not reference."""
    report = r.report
    rows = []
    for key, state in _states(report):
        for a in state.get("artifacts", []):
            name = a["artifact"] or r.s("art.not_built")
            rows.append((r.t("arts.wheel", kind=a["kind"]), f"<code>{_e(name)}</code>", f'<code title="{_e(a["sha256"] or "")}">{_e((a["sha256"] or "—")[:16])}</code>', r.pill(a["status"])))
        for c in state.get("coverage") or []:
            identity = f'<code class="wrap">{_e(c.get("source") or "—")}</code>'
            if c.get("source_sha256"):
                identity += f' <code title="{_e(c["source_sha256"])}">sha256 {_e(c["source_sha256"][:16])}</code>'
            if c.get("source_retained") is False:
                identity += f' <span class="muted">{r.t("arts.not_retained")}</span>'
            rows.append((r.t("arts.coverage"), f'<code>{_e(c.get("tool") or "unknown")}</code>', identity,
                         r.pill("FAIL" if c.get("error") else "PASS")))
    prov = report.get("provenance") or {}
    if prov.get("trace"):
        rows.append((r.t("arts.trace"), f'<code class="wrap">{_e(Path(prov["trace"]).name)}</code>', f'<code class="wrap">{_e(prov["trace"])}</code>', ""))
    if report.get("report_path"):
        rows.append((r.t("arts.page"), f'<code>{_e(Path(report["report_path"]).name)}</code>', f'<code class="wrap">{_e(report["report_path"])}</code>', ""))
    if not rows:
        return ""
    body = "".join(f'<tr><th scope="row">{a}</th><td {r.label_attr("arts.name")}>{b}</td><td {r.label_attr("arts.identity")}>{c}</td><td {r.label_attr("arts.status")}>{d}</td></tr>'
                   for a, b, c, d in rows)
    return (f'<div class="table-wrap arts"><table class="responsive"><caption>{r.t("arts.title")}</caption><thead><tr><th scope="col">{r.t("arts.kind")}</th>'
            f'<th scope="col">{r.t("arts.name")}</th><th scope="col">{r.t("arts.identity")}</th><th scope="col">{r.t("arts.status")}</th></tr></thead><tbody>{body}</tbody></table></div>'
            + _per_file_coverage(r))


PER_FILE_SHOWN = 50


def _per_file_coverage(r: _R) -> str:
    """Per-file coverage (#18), least covered first. The page shows a bounded number and says how many more the JSON
    report holds: nothing is dropped silently."""
    out = []
    for _key, state in _states(r.report):
        for c in state.get("coverage") or []:
            files = c.get("per_file") or {}
            if not files:
                continue
            def ratio(kinds):
                line = kinds.get("line") or next(iter(kinds.values()), None) or {}
                return (line["covered"] / line["total"]) if line.get("total") else 2.0  # no denominator sorts last
            ordered = sorted(files.items(), key=lambda item: (ratio(item[1]), item[0]))
            rows = "".join(
                f'<tr><td><code class="wrap">{_e(name)}</code></td>'
                + "".join(f'<td>{(kinds[k]["covered"]) if k in kinds else "—"}/{(kinds[k]["total"]) if k in kinds else "—"}</td>' for k in ("line", "branch"))
                + "</tr>" for name, kinds in ordered[:PER_FILE_SHOWN])
            more = len(ordered) - PER_FILE_SHOWN
            note = f'<p class="muted">{r.t("cov.files.more", shown=PER_FILE_SHOWN, total=len(ordered), rest=more)}</p>' if more > 0 else ""
            out.append(f'<details class="per-file"><summary>{r.t("cov.files.title", tool=_e(c.get("tool") or "unknown"), n=len(ordered))}</summary>'
                       f'<div class="table-wrap"><table><caption class="sr-only">{r.t("cov.files.title", tool=_e(c.get("tool") or "unknown"), n=len(ordered))}</caption><thead><tr><th scope="col">{r.t("cov.files.file")}</th><th scope="col">{r.t("cov.files.line")}</th>'
                       f'<th scope="col">{r.t("cov.files.branch")}</th></tr></thead><tbody>{rows}</tbody></table></div>{note}</details>')
    return "".join(out)


def _run_command(report: dict) -> str:
    for _key_, state in _states(report):
        for run in state.get("runs", []):
            if run["mode"] != "report" and run.get("command"):
                parts = [p["argv"] for p in run.get("declared_invocations") or () if p.get("argv")]
                if len(parts) > 1:  # one line per declared invocation that ran; the first alone would reproduce one part
                    return "\n".join(" ".join(argv) for argv in parts)
                return " ".join(run["command"]) if isinstance(run["command"], list) else str(run["command"])
    return ""


def _provenance(r: _R) -> str:
    from . import __version__ as rendered_by

    report = r.report
    project, prov = report["project"], report.get("provenance") or {}
    runtime = prov.get("runtime") or {}
    runs = [run for _, s in _states(report) for run in s.get("runs", [])]
    executed = any(run["mode"] != "report" for run in runs)
    mode = f'<code>{_e(report["workflow"])}</code> · ' + r.t("prov.executed" if executed else ("prov.ingested" if runs else "prov.static"))
    runners = sorted({run["adapter"] for run in runs} | set(prov.get("adapters") or []))
    produced = prov.get("assertiva_version")
    identity = f'<code>{_e(produced)}</code>'
    if runtime.get("install"):
        identity += " " + r.t("prov.install." + runtime["install"], cls="muted")
    if runtime.get("revision"):
        identity += f' <code title="{_e(runtime["revision"])}">{_e(runtime["revision"][:10])}</code>' + (r.t("prov.dirty_runtime", cls="ws dirty") if runtime.get("dirty") else "")
    compact = [
        ("tag", "prov.version", identity),
        ("commit", "prov.revision", f'<code title="{_e(project.get("revision") or "")}">{_e((project.get("revision") or "—")[:12])}</code>'),
        ("db", "prov.state", r.t("header.dirty" if project.get("dirty") else "header.clean")),
        ("play", "prov.mode", mode),
        ("users", "prov.adapters", " ".join(f"<code>{_e(a)}</code>" for a in runners) or "—"),
        ("calendar", "prov.generated", r.p(_when(report["generated_at"]), tag="time", attrs=f' datetime="{_e(report["generated_at"])}" data-local')),
    ]
    warning = (r.t("prov.mismatch", tag="p", cls="prov-warn", a=str(produced), b=rendered_by)
               if produced and produced != rendered_by else "")
    full = [
        ("prov.revision", f'<code class="wrap">{_e(project.get("revision") or "—")}</code>'),
        ("prov.generated_utc", f'<code>{_e(report["generated_at"])}</code>'),
        ("prov.root", f'<code class="wrap">{_e(project.get("root"))}</code>'),
        ("prov.produced", f"<code>{_e(produced)}</code>"),
        ("prov.rendered", f"<code>{_e(rendered_by)}</code>"),
    ]
    if runtime:
        full.append(("prov.runtime", f'<code class="wrap">{_e(json.dumps(runtime, ensure_ascii=False))}</code>'))
    if prov.get("interpreter"):
        full.append(("prov.interpreter", f'<code class="wrap">{_e(prov["interpreter"])}</code>'))
    if "read_only_verified" in prov:
        full.append(("prov.readonly", r.t("yes" if prov["read_only_verified"] else "no")))
    if prov.get("read_only_scope"):
        full.append(("prov.readonly_scope", r.narr(prov["read_only_scope"]["measured"])))
    manifest = report.get("execution_manifest") or {}
    if manifest:
        code = manifest.get("code") or {}
        full.append(("prov.identity", f'<code class="wrap">{_e(code.get("tree_digest"))}</code> · {_e(code.get("files"))} · '
                     f'<code>{_e(manifest.get("started_at"))}</code> → <code>{_e(manifest.get("ended_at"))}</code>'))
    if "read_only_until_approval" in prov:
        full.append(("prov.until", r.t("yes" if prov["read_only_until_approval"] else "no")))
    if project.get("baseline_digest"):
        full.append(("prov.digest", f'<code class="wrap">{_e(project["baseline_digest"])}</code>'))
    full.append(("prov.trace", f'<code class="wrap">{_e(prov["trace"])}</code>' if prov.get("trace") else r.t("prov.unavailable")))
    full.append(("prov.status", f'<code>{_e(report["status"])}</code>'))
    full.append(("prov.report_version", f'<code>{_e(report.get("report_version"))}</code>'))
    pairs = "".join(f'<div>{r.icon(icon, "ic p-ic")}<dt>{r.t(k)}</dt><dd>{v}</dd></div>' for icon, k, v in compact)
    more = "".join(f"<dt>{r.t(k)}</dt><dd>{v}</dd>" for k, v in full)
    command = _run_command(report)
    cmd = (f'<div class="cmd"><div class="cmd-head">{r.icon("terminal", "ic")}{r.t("prov.cmd")}{_copy(r)}</div><pre class="code"><code>{_e(command)}</code></pre></div>'
           if command else "")
    return (f'<section id="provenance" class="sub" aria-labelledby="h-provenance">{_section_head(r, "provenance", "prov.title")}'
            f'{warning}<dl class="prov">{pairs}</dl>{cmd}{_artifacts_table(r)}<details class="more"><summary>{r.t("prov.more")}</summary><dl class="kv">{more}</dl></details></section>')


def _raw(r: _R) -> str:
    data = json.dumps(r.report, indent=2, ensure_ascii=False, default=str)
    body = f'<div class="cmd"><div class="cmd-head">{r.t("raw.summary")}{_copy(r)}</div><pre class="code raw-json">{_e(data)}</pre></div>'
    return _panel(r, "raw", "raw.title", r.t("raw.summary"), body, "raw.lead")


def _details_area(r: _R) -> str:
    return (f'<section id="details" class="area area-tech" aria-labelledby="h-details"><div class="area-head">'
            f'<h2 id="h-details">{r.t("details.heading")}</h2>'
            f'{r.t("details.lead", tag="p", cls="lead")}</div>{_provenance(r)}{_claim(r)}{_unknowns(r)}<div class="panels-d">'
            f'{_v11_details(r)}{_budget(r)}{_raw(r)}</div></section>')


def _v11_details(r: _R) -> str:
    from .report_context_html import dogfood_panel, previous_panel, reviews_panel

    return dogfood_panel(r) + reviews_panel(r) + previous_panel(r)


# --- retained evidence panels and helpers ------------------------------------------------

def _limitations(r: _R, values: list[str], title_key: str = "limits.count") -> str:
    if not values:
        return f'<p class="limits-none">{r.t("limits.none")}</p>'
    localized = [v for v in values if narrate(v)]
    raw = [v for v in values if not narrate(v)]
    body = (f'<ul class="list">{"".join("<li>" + r.p(narrate(v)) + "</li>" for v in localized)}</ul>' if localized else "")
    if raw:
        body += (f'<div class="original"><p class="original-label">{r.t("original.label")}</p>'
                 f'<ul class="list">{"".join("<li lang=" + chr(34) + "en" + chr(34) + ">" + _e(v) + "</li>" for v in raw)}</ul></div>')
    return f'<details class="limits"><summary>{r.icon("info")}{r.t(title_key, n=len(values))}</summary>{body}</details>'


def _section_head(r: _R, sid: str, title_key: str, lead_key: str | None = None, level: int = 3, count: str = "") -> str:
    lead = r.t(lead_key, tag="p", cls="lead") if lead_key else ""
    return f'<div class="sub-head"><h{level} id="h-{sid}">{r.t(title_key)}{count}</h{level}>{lead}</div>'


def _panel(r: _R, sid: str, title_key: str, summary: str, body: str, lead_key: str | None = None, open_: bool = False) -> str:
    """A collapsible evidence panel (Layer 2) with a one-line summary visible while closed."""
    lead = r.t(lead_key, tag="p", cls="lead") if lead_key else ""
    return (f'<details class="panel-d" id="{sid}"{" open" if open_ else ""}><summary><span class="pd-title">'
            f'<h3 id="h-{sid}">{r.t(title_key)}</h3><span class="pd-sum">{summary}</span></span>{r.icon("chev", "ic chev")}</summary>'
            f'<div class="pd-body">{lead}{body}</div></details>')


def _verdict(r: _R) -> tuple[str, str, Pair, Pair]:
    """(tone, icon, headline, reason) for the report status, explained from the model."""
    report = r.report
    status = report["status"]
    if report["workflow"] == "improve":
        checks = _checks(report)
        blockers = [c for c in checks if c["status"] in _BAD]
        if status == "APPLIED":
            n = len((report.get("change_set") or {}).get("applied") or [])
            return "accent", "check", pair_of("verdict.applied"), pair_of("verdict.applied.reason", n=n)
        if status == "READY_FOR_REVIEW":
            open_ = [c for c in checks if c["status"] in _OPEN]
            reason = pair_of("verdict.ready.reason.open", n=len(open_)) if open_ else pair_of("verdict.ready.reason")
            return "accent", "check", pair_of("verdict.ready"), reason
        if blockers:
            items = [pair_of("verdict.blocker", check=_lower(_label("q.", c["check"])), status=_lower(_label("st.", c["status"]))) for c in blockers]
            return "warn", "alert", pair_of("verdict.not_ready"), pair_of("verdict.blockers", n=len(blockers), list=_join(items))
        return "warn", "alert", pair_of("verdict.not_ready"), pair_of("verdict.not_ready.generic")
    counts = _severity_counts(report["findings"])
    if status != "UNKNOWN":  # the auditor's findings and dispositions decide whether anything remains to act on
        status = "FINDINGS" if _active(report["findings"]) else "NO_FINDINGS_IN_SCOPE"
    if status == "UNKNOWN":
        return "unknown", "question", pair_of("verdict.unknown"), pair_of("verdict.unknown.reason")
    if status == "NO_FINDINGS_IN_SCOPE":
        return "neutral", "dot", pair_of("verdict.clean"), pair_of("verdict.clean.reason", n=len(report["claim_boundary"].get("not_evidenced") or []))
    parts = []
    if counts["high"]:
        parts.append(pair_of("reason.high", n=counts["high"]))
    if counts["medium"]:
        parts.append(pair_of("reason.medium_tail" if counts["high"] else "reason.medium", n=counts["medium"]))
    if parts:
        reason = _and(parts)
        if counts["info"]:
            reason = _join([reason, pair_of("reason.info_tail", n=counts["info"])], (" ", " "))
        return "warn", "alert", pair_of("verdict.review"), reason
    # Only informational findings: say so without implying the rest is fine; unproven areas stay in the reason.
    reason = pair_of("verdict.info.reason", n=counts["info"])
    unproven = len(report["claim_boundary"].get("not_evidenced") or [])
    if unproven:
        reason = _join([reason, pair_of("verdict.unproven", n=unproven)], (" ", " "))
    return "neutral", "info", pair_of("verdict.info"), reason


def _evidence_mode(r: _R) -> tuple[str, Pair]:
    report = r.report
    if report["workflow"] == "improve":
        return "solid", pair_of("evmode.improve")
    runs = (report["states"].get("current") or {}).get("runs", [])
    executed = [run for run in runs if run["mode"] != "report"]
    if executed:
        return "solid", pair_of("evmode.executed", n=sum(run["invocations"] for run in executed))
    if any(c["status"] != "NOT_RUN" for c in report.get("declared_checks") or []):
        return "half", pair_of("evmode.declared_checks")
    if runs:
        return "half", pair_of("evmode.ingested")
    return "hollow", pair_of("evmode.static")


def _delta_counts(r: _R, delta: dict | None, target: str = "#delta") -> str:
    if not delta:
        return ""
    order = ("improved", "regressed", "changed", "unchanged", "unknown")
    items = "".join(
        f'<li class="dc dc-{b}{" zero" if not delta.get(b) else ""}"><a href="{target}-{b}"><span class="dc-n">{len(delta.get(b) or [])}</span>'
        f'{r.t("dc." + b, n=len(delta.get(b) or []))}</a></li>'
        for b in order
    )
    return f'<ul class="dcounts">{items}</ul>'


def _facts(r: _R, evidence: dict) -> str:
    """Single values and caveats of a finding in plain words. What has no plain name or translation is left to the
    finding's technical details, which carry the whole evidence as the engine wrote it."""
    rows, notes = [], []
    for key, value in evidence.items():
        if key in NOTES:
            notes += [r.p(pair, tag="p", cls="f-note") for text in (value if isinstance(value, list) else [value])
                      if isinstance(text, str) and (pair := narrate(text))]
        elif key in FACTS and not (value is None or value is False or value == "" or isinstance(value, (list, dict))):
            if value is True:
                shown = r.t("yes")
            elif isinstance(value, (int, float)):
                shown = r.p(_num(value, FACT_UNITS.get(key), 1))
            else:
                shown = f"<code>{_e(value)}</code>"
            rows.append(f"<dt>{r.p(FACTS[key])}</dt><dd>{shown}</dd>")
    return (f'<dl class="kv">{"".join(rows)}</dl>' if rows else "") + "".join(notes)


# Lists that say where a finding comes from, never what it is about.
_CONTEXT_LISTS = ("documents", "ci_commands", "wcag")


def _affected(evidence: dict) -> tuple[Pair | None, list[str]]:
    listed: list[str] = []
    for key, value in evidence.items():
        if key not in NOTES and key not in _CONTEXT_LISTS and isinstance(value, list) and all(isinstance(v, (str, int, float)) for v in value):
            listed = [str(v) for v in value]
            break
    if isinstance(evidence.get("smoke_like"), int) and isinstance(evidence.get("total"), int):
        return pair_of("finding.of", a=evidence["smoke_like"], b=evidence["total"]), listed
    if isinstance(evidence.get("count"), int):
        return pair_of("finding.count", n=evidence["count"]), listed
    if listed:
        return pair_of("finding.count", n=len(listed)), listed
    return None, listed


def _metric_name(r: _R, name: str) -> str:
    entry = METRICS.get(name)
    return r.p(entry, cls="m-name") if entry else f'<span class="m-name">{_e(_humanize(name))}</span>'


def _value(r: _R, state: dict | None, name: str) -> str:
    metric = ((state or {}).get("metrics") or {}).get(name)
    if not metric or metric.get("value") is None:
        return "—"
    return r.p(_num(metric["value"], metric.get("unit"), 1 if metric.get("unit") == "%" else 2))


def _delta_state(report: dict, name: str) -> str | None:
    for bucket, items in (report.get("evidence_delta") or {}).items():
        if any(d["name"] == name for d in items):
            return bucket
    return None


def _metrics_tables(r: _R) -> str:
    report = r.report
    states = _states(report)
    order = {name: i for i, name in enumerate(METRICS)}
    names = sorted({name for _, s in states for name in s["metrics"]}, key=lambda n: (order.get(n, len(order)), n))
    if not names:
        return r.t("metrics.none", tag="p", cls="empty")
    delta = {d["name"]: bucket for bucket, items in (report.get("evidence_delta") or {}).items() for d in items}
    notes = {d["name"]: d.get("note") for items in (report.get("evidence_delta") or {}).values() for d in items}
    show_delta = bool(report.get("evidence_delta"))
    groups: dict[str, list[str]] = {}
    for name in names:
        group = METRIC_GROUPS.get(name) or ("coverage" if "coverage" in name or name.endswith(("_covered", "_total")) else "other")
        groups.setdefault(group, []).append(name)
    head = "".join(f'<th scope="col" class="num-col">{r.state(k)}</th>' for k, _ in states)
    tables = []
    for group in ("execution", "imported", "coverage", "static", "negative", "fault", "artifact", "other"):
        if group not in groups:
            continue
        rows = []
        for name in groups[group]:
            first = next(s["metrics"][name] for _, s in states if name in s["metrics"])
            cells = "".join(f'<td class="num-col" {r.label_attr("state." + k)}>{_value(r, s, name)}</td>' for k, s in states)
            direction = first.get("direction") or ""
            dir_html = r.t("dir." + direction) if "dir." + direction in UI else _e(direction)
            delta_cell = ""
            if show_delta:
                bucket = delta.get(name, "")
                note = r.narr(notes[name], cls="th-note") if notes.get(name) else ""
                delta_cell = f'<td {r.label_attr("metrics.delta")}>{r.pill(bucket) if bucket else ""}{note}</td>'
            rows.append(f'<tr><th scope="row">{_metric_name(r, name)}<code class="m-id">{_e(name)}</code></th>{cells}'
                        f'<td {r.label_attr("metrics.direction")}><span class="dir">{dir_html}</span> {r.tier(first.get("evidence_tier"))}</td>{delta_cell}</tr>')
        delta_head = f'<th scope="col">{r.t("metrics.delta")}</th>' if show_delta else ""
        tables.append(f'<div class="table-wrap"><table class="metrics responsive"><caption>{r.t("metrics.group." + group)}</caption>'
                      f'<thead><tr><th scope="col">{r.t("metrics.metric")}</th>{head}<th scope="col">{r.t("metrics.direction")}</th>{delta_head}</tr></thead>'
                      f'<tbody>{"".join(rows)}</tbody></table></div>')
    sources = [
        f'<li>{r.state(k)}: <code>{_e(c.get("tool") or "unknown tool")}</code>'
        + (f' <span class="raw-text" lang="en">({_e(c["scope"])})</span>' if c.get("scope") else "")
        + (f' <span class="raw-text" lang="en">— {_e(c["error"])}</span>' if c.get("error") else "")
        + "".join(f" · {r.narr(lim)}" for lim in c.get("limitations") or ()) + "</li>"
        for k, s in states for c in s.get("coverage") or []
    ]
    coverage = f'<div class="sources"><p class="tech-label">{r.t("metrics.coverage_sources")}</p><ul class="list">{"".join(sources)}</ul></div>' if sources else ""
    return "".join(tables) + coverage


def _metrics_panel(r: _R) -> str:
    states = _states(r.report)
    total = len({name for _, s in states for name in s["metrics"]})
    return _panel(r, "metrics", "metrics.title", r.t("metrics.summary", n=total), _metrics_tables(r), "metrics.lead")


def _surface(r: _R) -> str:
    checks = r.report.get("verification_surface") or []
    if not checks:
        return _panel(r, "surface-section", "surface.title", r.t("surface.summary.none"), r.t("surface.none", tag="p", cls="empty"))
    origins: dict[str, list[dict]] = {}
    for c in checks:
        origins.setdefault(c["origin"], []).append(c)
    reproduced = {d["check_id"]: d for d in r.report.get("declared_checks") or []}
    order = ["LOCAL", "HOOK", "CI", "BUILD", "PACKAGE", "DEPLOY", "DECLARED", "UNKNOWN"]
    groups = []
    for origin in sorted(origins, key=lambda o: order.index(o) if o in order else len(order)):
        rows = []
        for c in origins[origin]:
            meta = c.get("metadata") or {}
            name = c.get("tool") or (c.get("command") or c["check_id"]).split("\n")[0][:60]
            where = " · ".join(str(v) for v in (meta.get("job"), meta.get("step"), meta.get("script")) if v)
            kind = r.t("kind." + c["kind"]) if "kind." + c["kind"] in UI else _e(_humanize(c["kind"]))
            gate = r.t("gate." + c["gate"]) if "gate." + c["gate"] in UI else _e(c["gate"])
            detail = []
            if c.get("command"):
                detail.append(f'<div class="cmd"><div class="cmd-head">{r.t("surface.command")}{_copy(r)}</div><pre class="code"><code>{_e(c["command"])}</code></pre></div>')
            detail.append(f'<dl class="kv"><dt>{r.t("surface.check")}</dt><dd><code>{_e(c["check_id"])}</code></dd>'
                          + (f'<dt>{r.t("surface.source")}</dt><dd><code>{_e(c["source"])}</code></dd>' if c.get("source") else "")
                          + f'<dt>{r.t("surface.gate")}</dt><dd><code>{_e(c["gate"])}</code></dd><dt>{r.t("surface.tier")}</dt><dd>{r.tier(c.get("evidence_tier"))}</dd></dl>')
            if c.get("limitations"):
                detail.append(f'<p class="tech-label">{r.t("surface.limitations")}</p>{r.items(list(c["limitations"]))}')
            if c["check_id"] in reproduced:
                detail.append(_reproduction(r, reproduced[c["check_id"]]))
            rows.append(
                f'<li class="check" data-kind="{_e(c["kind"])}"><details><summary><span class="kind kind-{_e(c["kind"].lower())}">{kind}</span>'
                f'<span class="check-title"><span class="check-name">{_e(name)}</span>' + (f'<span class="check-where">{_e(where)}</span>' if where else "")
                + f'</span><span class="gate gate-{_e(c["gate"].lower())}">{gate}</span>{r.icon("chev", "ic chev")}</summary>'
                f'<div class="check-body">{"".join(detail)}</div></details></li>'
            )
        label = r.t("origin." + origin) if "origin." + origin in UI else _e(origin)
        groups.append(f'<section class="origin" aria-label="{_e(origin)}"><h4 class="origin-head">{label}<span class="count">{r.t("surface.checks", n=len(origins[origin]))}</span></h4>'
                      f'<ul class="check-list">{"".join(rows)}</ul></section>')
    kinds = sorted({c["kind"] for c in checks})
    options = "".join(f'<option value="{_e(k)}"{r.attr_text("kind." + k) if "kind." + k in UI else ""}>{_e(r.s("kind." + k) if "kind." + k in UI else k)}</option>' for k in kinds)
    body = (f'<div class="filters"><label for="kind">{r.t("surface.filter.kind")}</label><select id="kind" class="select">'
            f'<option value=""{r.attr_text("surface.filter.all")}>{_e(r.s("surface.filter.all"))}</option>{options}</select></div>'
            f'<div class="origins">{"".join(groups)}</div>')
    return _panel(r, "surface-section", "surface.title", r.t("surface.summary", n=len(checks), m=len(origins)), body, "surface.lead")


def _reproduction(r: _R, d: dict) -> str:
    """One reproduced check: what ran, its own exit status, and its equivalence with the declared step."""
    run = d.get("execution") or {}
    exit_status = ("signal " + run["signal"]) if run.get("signal") else ("timeout" if run.get("timed_out") else run.get("exit_code"))
    rows = [("surface.repro.status", f'<code>{_e(d["status"])}</code> {_e(d.get("detail", ""))}')]
    rows += [(key, f"<code>{_e(value)}</code>") for key, value in (
        ("surface.repro.scope", d.get("scope")), ("surface.repro.via", run.get("via")),
        ("surface.repro.exit", exit_status), ("surface.repro.duration", f'{run["duration_s"]} s' if run.get("duration_s") is not None else None),
    ) if value is not None]
    kv = "".join(f"<dt>{r.t(key)}</dt><dd>{value}</dd>" for key, value in rows)
    parity = "".join(f'<dt>{r.t("parity." + p["dimension"]) if "parity." + p["dimension"] in UI else _e(p["dimension"])}</dt>'
                     f'<dd><code>{_e(p["status"])}</code> {_e(p["detail"])}</dd>' for p in d.get("parity") or [])
    return (f'<p class="tech-label">{r.t("surface.reproduced")}</p><dl class="kv">{kv}</dl>'
            + (f'<p class="tech-label">{r.t("surface.repro.parity")}</p><dl class="kv">{parity}</dl>' if parity else ""))


def _copy(r: _R) -> str:
    return f'<button type="button" class="copy" {r.attr("aria-label", "copy.label")}>{r.icon("copy")}{r.t("copy")}</button>'


def _runs(r: _R) -> str:
    rows = []
    total = 0
    for key, state in _states(r.report):
        for run in state.get("runs", []):
            total += 1
            how = r.t("runs.ingested") if run["mode"] == "report" else r.t("runs.executed")
            if run.get("provenance"):
                how += f' · <code class="raw">{_e(run["provenance"])}</code>'
            if run.get("cases_duration_sum_s") is not None:
                how += " · " + r.t("runs.accumulated", value=_num(run["cases_duration_sum_s"], " s", 1))
            command = " ".join(run["command"]) if isinstance(run["command"], list) else str(run["command"] or "")
            matrix = "".join(f'<li><code>{_e(n)}</code> <code class="raw">{_e(v)}</code></li>' for n, v in (run.get("matrix") or {}).items())
            rows.append(
                f'<li class="run"><div class="run-head"><span class="run-title"><code>{_e(run["adapter"])}</code> {r.state(key)}</span>{r.pill(run["status"])}</div>'
                f'<p class="run-how">{how} · {r.t("runs.invocations", n=run["invocations"])}'
                + (f' · {r.t("runs.exit")} <code>{_e(run["exit_code"])}</code>' if run.get("exit_code") is not None else "") + "</p>"
                + _run_facts(r, run)
                + (f'<p class="tech-label">{r.t("runs.matrix")}</p><ul class="matrix">{matrix}</ul>' if matrix else "")
                + (f'<div class="cmd"><div class="cmd-head">{r.t("surface.command")}{_copy(r)}</div><pre class="code"><code>{_e(command)}</code></pre></div>' if command else "")
                + (f'<p class="tech-label">{r.t("surface.limitations")}</p>{r.items(run["limitations"])}' if run.get("limitations") else "")
                + "</li>"
            )
    body = f'<ul class="runs">{"".join(rows)}</ul>' if rows else r.t("runs.none", tag="p", cls="empty")
    return _panel(r, "runs", "runs.title", r.t("runs.summary", n=total) if total else r.t("runs.summary.none"), body)


def _run_facts(r: _R, run: dict) -> str:
    """What the run really used: the copy of the code it imported (with how many modules were inspected) and its limit."""
    parts = []
    identity = run.get("source_identity") or {}
    if identity.get("status"):
        parts.append(f'{r.t("runs.identity")} <code class="raw">{_e(identity["status"])}</code>'
                     + (f' ({r.t("runs.inspected", n=identity["inspected"])})' if identity.get("inspected") is not None else ""))
    limits = run.get("limits") or {}
    if limits.get("timeout_s") is not None:
        parts.append(f'{r.t("runs.limit")} <code>{float(limits["timeout_s"]):g} s</code> ({_e(limits.get("timeout_source"))})')
    declared = run.get("declared_invocations") or []
    if declared:  # several declared commands reproduced one by one (AXF-05): each with its status and test count
        each = ", ".join(f'<code>{_e(p["status"])}</code> {_e(p.get("invocations", "—"))}' for p in declared)
        parts.append(f'{r.t("runs.declared", n=len(declared))}: {each}')
    return f'<p class="run-how">{" · ".join(parts)}</p>' if parts else ""


def _effectiveness(r: _R) -> str:
    """What the tests prove, per language and dimension, and each candidate with what would settle it."""
    data = r.report.get("test_effectiveness") or {}
    languages = data.get("languages") or {}
    if not languages:
        return ""
    dims = data.get("dimensions") or {}
    rows = "".join(f'<tr><th scope="row"><code>{_e(lang)}</code></th><td>{_e(info["tests"])}</td>'
                   f'<td>{r.items(info.get("limitations") or [], kind="narr")}</td></tr>' for lang, info in languages.items())
    table = (f'<div class="table-wrap"><table class="responsive"><caption>{r.t("eff.languages")}</caption><thead><tr>'
             f'<th scope="col">{r.t("eff.language")}</th><th scope="col">{r.t("eff.tests")}</th><th scope="col">{r.t("surface.limitations")}</th></tr></thead>'
             f"<tbody>{rows}</tbody></table></div>")
    oracles = (dims.get("oracle_strength") or {}).get("oracles") or {}
    fidelity = dims.get("fidelity") or {}
    facts = [("eff.oracles", ", ".join(f"{k} {v}" for k, v in sorted(oracles.items())) or "—"),
             ("eff.levels", ", ".join(f"{k} {v}" for k, v in sorted((fidelity.get("declared_levels") or {}).items())) or "—"),
             ("eff.crossed", ", ".join(f"{k} {v}" for k, v in sorted((fidelity.get("boundaries_crossed") or {}).items())) or "—"),
             ("eff.simulated", ", ".join(f"{k} {v}" for k, v in sorted((fidelity.get("boundaries_simulated") or {}).items())) or "—")]
    ladder = (fidelity.get("ladder") or {}).get("boundaries") or {}
    if ladder:
        facts.append(("eff.ladder", "; ".join(f"{b}: " + ", ".join(f"{k} {v}" for k, v in rungs.items()) for b, rungs in ladder.items())))
    basis = (dims.get("oracle_strength") or {}).get("oracle_basis")
    if basis:
        facts.append(("eff.oracle_basis", f'{basis["contract"]} / {basis["characterization"]} / {basis["undetermined"]}'))
    mutation = dims.get("mutation_sensitivity") or {}
    if mutation.get("available"):
        exclusive = mutation.get("exclusive_protection") or {}
        facts.append(("eff.exclusive", ", ".join(f"{t} ({len(m)})" for t, m in list(exclusive.items())[:8]) or "—"))
        subsumed = mutation.get("subsumed") or {}
        if subsumed:
            facts.append(("eff.subsumed", "; ".join(f"{t} ⊂ {', '.join(w)}" for t, w in list(subsumed.items())[:8])))
    kv = "".join(f"<dt>{r.t(k)}</dt><dd><code class=\"wrap\">{_e(v)}</code></dd>" for k, v in facts)
    cards = []
    for c in data.get("candidates") or []:
        tests = "".join(f"<li><code>{_e(t)}</code></li>" for t in c["tests"][:8])
        cards.append(
            f'<li class="run"><div class="run-head"><span class="run-title"><code>{_e(c["kind"])}</code> <code class="raw">{_e(c.get("language"))}</code></span>'
            f'<span class="tech-label">{r.t("eff.basis." + (c.get("basis") or "UNKNOWN"))}</span></div>'
            f'<dl class="kv"><dt>{r.t("eff.shows")}</dt><dd>{r.narr(c["shows"])}</dd><dt>{r.t("eff.why")}</dt><dd>{r.narr(c["why"])}</dd>'
            f'<dt>{r.t("eff.resolve")}</dt><dd>{r.narr(c["resolve_with"])}</dd><dt>{r.t("eff.recommend")}</dt><dd>{r.narr(c["recommendation"])}</dd></dl>'
            f'<p class="tech-label">{r.t("eff.affected")}</p><ul class="list">{tests}</ul></li>')
    body = table + f'<dl class="kv">{kv}</dl>' + (f'<ul class="runs">{"".join(cards)}</ul>' if cards else r.t("eff.none", tag="p", cls="empty"))
    return _panel(r, "effectiveness", "eff.title", r.t("eff.summary", n=len(data.get("candidates") or []), m=len(languages)), body, "eff.lead")


def _test_kinds(r: _R) -> str:
    """What the product has and no test looks at, as suggestions; the kinds a test already names are listed apart."""
    data = r.report.get("test_kinds") or {}
    kinds = data.get("kinds") or []
    if not kinds:
        return ""
    cards = []
    for k in (k for k in kinds if k["status"] != "SEEN"):
        where = "".join(f"<li><code>{_e(w)}</code></li>" for w in k["where"])
        options = "".join(f'<li>{_e(o["stack"]) + ": " if o["stack"] != "Any" else ""}'
                          f'{r.narr(o["tools"]) if narrate(o["tools"]) else _e(o["tools"])}</li>' for o in k["options"])
        cards.append(
            f'<li class="run"><div class="run-head"><span class="run-title">{r.t("test-kind." + k["kind"])}</span>'
            f'<span class="tech-label">{r.t("kinds." + k["status"])}</span></div><p>{r.narr(k["question"])}</p>'
            f'<p class="tech-label">{r.t("kinds.where", n=k["count"])}</p><ul class="list">{where}</ul>'
            f'<p class="tech-label">{r.t("kinds.options")}</p><ul class="list">{options}</ul></li>')
    seen = [k for k in kinds if k["status"] == "SEEN"]
    looked = "".join(f'<li>{r.t("test-kind." + k["kind"])} <code>{_e(k["evidence"][0]["file"])}</code></li>' for k in seen)
    body = ((f'<ul class="runs">{"".join(cards)}</ul>' if cards else r.t("kinds.none", tag="p", cls="empty"))
            + (f'<p class="tech-label">{r.t("kinds.seen")}</p><ul class="list">{looked}</ul>' if seen else "")
            + f'<p class="run-how">{r.narr(data["note"])}</p><p class="run-how">{r.narr(data["how"])}</p>')
    return _panel(r, "test-kinds", "kinds.title", r.t("kinds.summary", n=len(cards), m=len(seen)), body, "kinds.lead")


def _ci_runs(r: _R) -> str:
    """CI runs the provider reported, each tied (or not) to the audited revision."""
    runs = r.report.get("ci_runs") or []
    if not runs:
        return ""
    rows = []
    for run in runs:
        if run.get("error"):
            rows.append(f'<li class="run"><p class="run-how"><code>{_e(run["source"])}</code> {r.t("ci.unreadable")}</p></li>')
            continue
        jobs = "".join(f'<li><code>{_e(j["name"])}</code> <code class="raw">{_e(j["conclusion"])}</code></li>' for j in run.get("jobs") or [])
        rows.append(
            f'<li class="run"><div class="run-head"><span class="run-title"><code>{_e(run["provider"])}</code> {_e(run.get("name") or "")}</span>'
            f'{r.pill(run.get("conclusion") or "UNKNOWN")}</div>'
            f'<p class="run-how">{r.t("ci.identity." + run["identity"])} · <code>{_e(run["head_sha"][:12])}</code> · <code class="raw">{_e(run["provenance"])}</code></p>'
            + (f'<ul class="matrix">{jobs}</ul>' if jobs else "") + "</li>")
    return _panel(r, "ci-runs", "ci.title", r.t("ci.summary", n=len(runs)), f'<ul class="runs">{"".join(rows)}</ul>', "ci.lead")


def _negative(r: _R) -> str:
    states = [(k, s) for k, s in _states(r.report) if s.get("negative_paths")]
    if not states:
        return ""
    tests = sorted({t for _, s in states for t in s["negative_paths"]})
    head = "".join(f'<th scope="col">{r.state(k)}</th>' for k, _ in states)
    any_html = r.t("neg.any", cls="muted")
    rows = "".join(
        f'<tr><th scope="row"><code>{_e(t)}</code></th>'
        + "".join(f'<td {r.label_attr("state." + k)}>'
                  + ((" ".join(f'<span class="tag">{_e(d)}</span>' for d in s["negative_paths"][t]) or any_html) if t in s["negative_paths"] else "—")
                  + "</td>" for k, s in states)
        + "</tr>" for t in tests
    )
    table = (f'<div class="table-wrap"><table class="responsive"><caption>{r.t("neg.caption")}</caption><thead><tr><th scope="col">{r.t("neg.test")}</th>{head}</tr></thead>'
             f"<tbody>{rows}</tbody></table></div>")
    return _panel(r, "negative-paths", "neg.title", r.t("neg.summary", n=len(tests)), table, "neg.lead")


_SITES_SHOWN = 50


def _mutation_accounting(r: _R, acc: dict | None) -> str:
    """Mode, populations and the score with its basis (PR #14 policy); a partial run shows bounds, never one score."""
    if not acc:
        return ""
    pct = lambda v: "—" if v is None else f"{v:.0%}"  # noqa: E731
    score = acc["detection"]
    p = lambda key, **kw: r.t(key, tag="p", cls="muted", **kw)  # noqa: E731
    lines = [p("mut.mode", mode=acc["mode"], selection=acc["selection"], completion=acc["completion"]),
             p("mut.populations", universe=acc["universe"], excluded=sum(e["count"] for e in acc["excluded"]),
                 unsampled=acc["unsampled"], executed=acc["executed"], reused=acc["reused"], not_run=acc["not_run"])]
    if score.get("bounds"):
        lines.append(p("mut.bounds", lower=pct(score["bounds"]["lower"]), upper=pct(score["bounds"]["upper"])))
    elif score.get("rate") is not None:
        lines.append(p("mut.score", detected=score["detected"], eligible=score["eligible"], killed=score["killed"],
                       timeout=score["timeout"], pct=pct(score["rate"])))
    if not acc.get("conserved", True):
        lines.append(p("mut.unconserved", problem=acc.get("conservation_problem", "")))
    return "".join(lines)


def _mutation(r: _R) -> str:
    rows = []
    for key, state in _states(r.report):
        for run in state.get("mutation", []):
            counts = ", ".join(f"{k.lower()}: {v}" for k, v in sorted(run["counts"].items())) or "—"
            status = (f'{r.t("mut.unreadable")}: <span class="raw-text" lang="en">{_e(run["error"])}</span>' if run["error"]
                      else r.t("mut.mismatch") if run["matches_state"] is False else f"<code>{_e(counts)}</code>")
            status += _mutation_accounting(r, run.get("accounting"))
            sites = [f'{s["mutant"]} — {s["original"]}' if s.get("original") else s["mutant"] for s in run.get("survivor_sites") or []]
            if len(sites) > _SITES_SHOWN:  # the page stays readable; the JSON report keeps every undetected mutant
                sites = sites[:_SITES_SHOWN] + [r.t("mut.more", n=len(sites) - _SITES_SHOWN)]
            survivors = (r.items(sites, kind="code") if sites
                         else r.items(run["survivors"], kind="code") if run["survivors"]
                         else r.t("mut.none_listed" if run["per_mutant"] else "mut.no_identity", tag="p", cls="muted"))
            rows.append(f'<tr><th scope="row">{r.state(key)}</th><td {r.label_attr("mut.tool")}><code>{_e(run["tool"] or "unknown")}</code></td>'
                        f'<td {r.label_attr("mut.result")}>{status}</td><td {r.label_attr("mut.survivors")}>{survivors}</td>'
                        f'<td {r.label_attr("surface.limitations")}>{r.items(run["limitations"])}</td></tr>')
    if not rows:
        return ""
    table = (f'<div class="table-wrap"><table class="responsive"><caption>{r.t("mut.caption")}</caption><thead><tr><th scope="col">{r.t("prov.state.label")}</th>'
             f'<th scope="col">{r.t("mut.tool")}</th><th scope="col">{r.t("mut.result")}</th><th scope="col">{r.t("mut.survivors")}</th>'
             f'<th scope="col">{r.t("surface.limitations")}</th></tr></thead><tbody>{"".join(rows)}</tbody></table></div>')
    return _panel(r, "mutation-evidence", "mut.title", r.t("mut.summary", n=len(rows)), table, "mut.lead")


def _artifacts(r: _R) -> str:
    cards = []
    for key, state in _states(r.report):
        for a in state.get("artifacts", []):
            checks = "".join(f'<li>{r.pill(c["status"])}<code>{_e(c["name"])}</code> <span class="raw-text" lang="en">{_e(c["detail"])}</span></li>' for c in a["checks"])
            built = f'<code>{_e(a["artifact"])}</code>' if a["artifact"] else r.t("art.not_built")
            omitted = (f'<p class="muted">{r.t("art.missing")}: <code>{_e(", ".join(a["omitted_files"][:10]))}</code></p>' if a["omitted_files"] else "")
            fidelity = "".join(f'<li>{r.pill(v)}<code>{_e(k.lower().replace("_", " "))} {_e(v)}</code></li>' for k, v in (a.get("fidelity") or {}).items())
            fidelity = (f'<p class="tech-label">{r.t("art.proves")}</p><ul class="checks-list">{fidelity}</ul>' if fidelity else "")
            cards.append(
                f'<li class="artifact"><div class="run-head"><span class="run-title"><code>{_e(a["kind"])}</code> {built} {r.state(key)}</span>{r.pill(a["status"])}</div>'
                f'<p class="muted">sha256 <code>{_e((a["sha256"] or "—")[:16])}</code></p><ul class="checks-list">{checks}</ul>{fidelity}'
                + (f'<p class="tech-label">{r.t("surface.limitations")}</p>{r.items(a["limitations"])}' if a["limitations"] else "") + f"{omitted}</li>"
            )
    if not cards:
        return ""
    return _panel(r, "artifact-evidence", "art.title", r.t("art.summary", n=len(cards)), f'<ul class="runs">{"".join(cards)}</ul>', "art.lead")


def _delivery(r: _R) -> str:
    report = r.report
    delivery = report.get("delivery")
    review = report.get("review_candidates") or []
    if not delivery and not review:
        return ""
    matrix = (delivery or {}).get("matrix") or {}
    declared = [f'{dim}: {", ".join(info["values"])} ({info["source"]})' for dim, info in sorted((matrix.get("declared") or {}).items())]
    ci = [f'{dim}: {", ".join(values)}' for dim, values in sorted((matrix.get("ci") or {}).items())]
    lineage = [f'{item["artifact"]} sha256 {(item["sha256"] or "?")[:12]} · tested {item["tested"]}' for item in (delivery or {}).get("artifact_lineage") or []]
    candidates = [f'{c["kind"]}: {c["subject"]} ({c["tests"]})' for c in review]
    body = (
        '<div class="cols">'
        f'<div><h4>{r.t("delivery.declared")}</h4>{r.items(declared, "delivery.declared.none", kind="code")}</div>'
        f'<div><h4>{r.t("delivery.ci")}</h4>{r.items(ci, "delivery.ci.none", kind="code")}</div>'
        f'<div><h4>{r.t("delivery.lineage")}</h4>{r.items(lineage, "delivery.lineage.none", kind="code")}</div>'
        f'<div><h4>{r.t("delivery.review")}</h4>{r.t("delivery.review.note", tag="p", cls="muted")}{r.items(candidates, kind="code")}</div>'
        "</div>"
    )
    return _panel(r, "delivery", "delivery.title", r.t("delivery.summary"), body)


def _selection(r: _R) -> str:
    selection = r.report.get("test_selection")
    if not selection:
        return ""
    counts = selection["counts"]
    rows = "".join(
        f'<tr><th scope="row"><code>{_e(test)}</code></th><td {r.label_attr("sel.reason")}>{r.narr(reasons[0]["reason"])}</td>'
        f'<td {r.label_attr("sel.tier")}><code>{_e(reasons[0]["tier"] or reasons[0]["trigger"] or "")}</code></td>'
        f'<td {r.label_attr("sel.path")}><code>{_e(" → ".join(reasons[0]["path"]))}</code></td></tr>'
        for test, reasons in sorted(selection["selected"].items())[:200]
    )
    widening = [f'{w["trigger"]}{" (full suite)" if w["full"] else ""}: {w["path"] or ""} {w["reason"]}'.strip() for w in selection["widening"]]
    unknowns = [f'{u["node"]}: {u["reason"]}' for u in selection["unknown_dependencies"]]
    affected = sorted((selection.get("affected_components") or {}).items())
    components = (f'<h4>{r.t("sel.components")}</h4>' + r.items([f"{n}: {why}" for n, why in affected], kind="code")) if affected else ""
    body = (
        f'<p class="meta-row"><span>{r.t("sel.base")} <code>{_e(selection["base"] or "none")}</code></span>'
        f'<span>{r.t("sel.changed", n=len(selection["changes"]))}</span><span>{r.t("sel.confidence")} {r.pill(selection["confidence"])}</span></p>'
        f'{components}<div class="cols"><div><h4>{r.t("sel.widening")}</h4>{r.items(widening, "sel.widening.none", kind="code")}</div>'
        f'<div><h4>{r.t("sel.unknowns")}</h4>{r.items(unknowns, "sel.unknowns.none", kind="code")}</div></div>'
        f'<div class="table-wrap"><table class="responsive"><caption>{r.t("sel.caption")}</caption><thead><tr><th scope="col">{r.t("neg.test")}</th>'
        f'<th scope="col">{r.t("sel.reason")}</th><th scope="col">{r.t("sel.tier")}</th><th scope="col">{r.t("sel.path")}</th></tr></thead>'
        f"<tbody>{rows}</tbody></table></div>" + (r.items(selection["limitations"]) if selection["limitations"] else "")
    )
    return _panel(r, "selection", "sel.title", r.t("sel.selected", a=counts["selected"], b=counts["mapped"]), body)


def _history(r: _R) -> str:
    history = r.report.get("history")
    if not history:
        return ""
    if not history.get("enabled"):
        return _panel(r, "history", "hist.title", r.t("hist.unused"), r.items(history.get("limitations") or [], "hist.unused"))
    rows = "".join(
        f'<tr><th scope="row"><code>{_e(e["invocation_id"])}</code></th><td {r.label_attr("hist.stability")}>{r.pill(e["stability"])}</td>'
        f'<td {r.label_attr("finding.evidence")}>{r.narr(e["note"])}</td>'
        f'<td {r.label_attr("hist.signature")}><code>{_e(e["failure_signature"] or "")}</code></td>'
        f'<td {r.label_attr("hist.failure")}>{_failure_cell(r, e)}</td></tr>'
        for e in history["invocations"]
    )
    table = (f'<div class="table-wrap"><table class="responsive"><caption>{r.t("hist.caption")}</caption><thead><tr><th scope="col">{r.t("hist.invocation")}</th>'
             f'<th scope="col">{r.t("hist.stability")}</th><th scope="col">{r.t("finding.evidence")}</th><th scope="col">{r.t("hist.signature")}</th>'
             f'<th scope="col">{r.t("hist.failure")}</th></tr></thead><tbody>{rows}</tbody></table></div>') if rows else r.t("hist.none", tag="p", cls="empty")
    timings = [f'{t["invocation_id"]}: p50 {t["p50"]}s' + (f', p95 {t["p95"]}s' if t["p95"] is not None else "") + f' ({t["samples"]})' for t in history["durations"]]
    groups = [f'{g["exception"]} @ {g["raised_at"]}: {g["count"]} — {", ".join(g["invocations"][:5])}'
              for g in history.get("failure_clusters") or []]
    body = (f'{table}<div class="cols"><div><h4>{r.t("hist.durations")}</h4>{r.items(timings, "hist.durations.none", kind="code")}</div>'
            f'<div><h4>{r.t("hist.clusters")}</h4>{r.items(groups, "hist.clusters.none", kind="code")}</div></div>'
            + (r.items(history["limitations"]) if history["limitations"] else ""))
    return _panel(r, "history", "hist.title", r.t("hist.states", n=history["states_recorded"]), body)


def _contracts(r: _R) -> str:
    """Contract files and provider verifications, with the status that says what they prove."""
    items = r.report.get("contracts") or []
    if not items:
        return ""
    rows = []
    for item in items:
        if item.get("error"):
            counts = _e(item["error"])
        elif item["kind"] == "verification":
            counts = f'{item["interactions"]} ({item["verified"]} / {item["failed"]} / {item["pending_failed"]})'
        elif item["kind"] == "api-diff":
            removed = item.get("removed_operations") or []
            counts = (r.t("contracts.not_compared") if item["status"] == "NOT_COMPARED" else
                      r.t("contracts.api_diff", n=item["changes"], m=item["breaking"]) + (f' {r.items(removed, kind="code")}' if removed else ""))
        else:
            counts = f'{item["interactions"]} · {_e(item.get("consumer"))} → {_e(item.get("provider"))}'
        rows.append(f'<tr><th scope="row"><code>{_e(item["source"])}</code></th>'
                    f'<td {r.label_attr("contracts.status")}><code>{_e(item.get("status") or "UNKNOWN")}</code></td>'
                    f'<td {r.label_attr("contracts.interactions")}>{counts}</td></tr>')
    table = (f'<div class="table-wrap"><table class="responsive"><caption>{r.t("contracts.caption")}</caption><thead><tr>'
             f'<th scope="col">{r.t("contracts.item")}</th><th scope="col">{r.t("contracts.status")}</th>'
             f'<th scope="col">{r.t("contracts.interactions")}</th></tr></thead><tbody>{"".join(rows)}</tbody></table></div>')
    return _panel(r, "contracts", "contracts.title", r.t("contracts.summary", n=len(items)), table + r.t("contracts.claim", tag="p", cls="muted"))


def _accessibility(r: _R) -> str:
    """Pages an automated accessibility engine checked: violations, items it could not decide, and the claim boundary."""
    reports = r.report.get("accessibility") or []
    if not reports:
        return ""
    rows = []
    for report in reports:
        if report.get("error"):
            rows.append(f'<tr><th scope="row"><code>{_e(report["source"])}</code></th><td colspan="3" class="raw-text" lang="en">{_e(report["error"])}</td></tr>')
        for page in report.get("pages") or []:
            violations = [f'{v["rule"]} ({v["impact"]}, {v["nodes"]})' for v in page["violations"]]
            review = [f'{v["rule"]} ({v["nodes"]})' for v in page["needs_review"]]
            rows.append(f'<tr><th scope="row"><code>{_e(page["url"] or page["source"])}</code></th>'
                        f'<td {r.label_attr("a11y.violations")}>{r.items(violations, "a11y.none", kind="code")}</td>'
                        f'<td {r.label_attr("a11y.review")}>{r.items(review, "a11y.none", kind="code")}</td>'
                        f'<td {r.label_attr("a11y.engine")}><code>{_e(page["engine"])} {_e(page["engine_version"])}</code> · {page["passed_rules"]}</td></tr>')
    table = (f'<div class="table-wrap"><table class="responsive"><caption>{r.t("a11y.caption")}</caption><thead><tr>'
             f'<th scope="col">{r.t("a11y.page")}</th><th scope="col">{r.t("a11y.violations")}</th><th scope="col">{r.t("a11y.review")}</th>'
             f'<th scope="col">{r.t("a11y.engine")}</th></tr></thead><tbody>{"".join(rows)}</tbody></table></div>')
    pages = sum(len(report.get("pages") or []) for report in reports)
    return _panel(r, "accessibility", "a11y.title", r.t("a11y.summary", n=pages), table + r.t("a11y.claim", tag="p", cls="muted"))


def _failure_cell(r: _R, entry: dict) -> str:
    """Novelty from history and the inferred origin of a failing invocation; empty for non-failures."""
    if not entry.get("novelty"):
        return ""
    since = f' · {r.t("hist.passed_before", rev=entry["passed_before_at"])}' if entry.get("passed_before_at") else ""
    return (f'<code>{_e(entry["novelty"])}</code> · <code>{_e(entry.get("origin") or "UNKNOWN")}</code>{since}'
            + r.narr(entry.get("origin_basis") or "", tag="p", cls="muted"))


def _artifact_summary(report: dict) -> Pair | None:
    artifacts = (report["states"].get("candidate") or {}).get("artifacts") or []
    parts = [pair_of("conf.artifact" if a["status"] == "PASS" else "short.artifact_kind", kind=a["kind"]) for a in artifacts]
    return _join(parts) if parts else None


def _changes(r: _R) -> str:
    cs = r.report.get("change_set")
    if not cs:
        return ""
    applied = set(cs.get("applied") or [])
    items = "".join(
        f'<li class="change"><details><summary>{r.pill(c["kind"])}<code class="path">{_e(c["path"])}</code>'
        f'{r.pill("APPLIED") if c["change_id"] in applied else r.t("changes.not_applied", cls="pill tone-not_run")}{r.icon("chev", "ic chev")}</summary>'
        f'<div class="change-body">{r.narr(c["reason"], tag="p")}'
        f'<p class="muted">{r.t("changes.fingerprints")} <code>{_e((c["original_fingerprint"] or "none")[:12])}</code> → <code>{_e((c["candidate_fingerprint"] or "none")[:12])}</code></p>'
        f'<pre class="code diff">{_e(c["diff"])}</pre></div></details></li>'
        for c in cs["changes"]
    )
    return (f'<section id="changes" class="sub" aria-labelledby="h-changes">{_section_head(r, "changes", "changes.title", "changes.lead")}'
            + (f'<ul class="changes">{items}</ul>' if items else r.t("changes.none", tag="p", cls="empty")) + "</section>")


_DELTA_GLYPH = {"improved": "+", "regressed": "−", "changed": "~", "unknown": "?", "unchanged": "="}


def _delta_rows(r: _R, items: list[dict], bucket: str, before: str, after: str) -> str:
    rows = []
    for d in items:
        unit = d.get("unit")
        digits = 1 if unit == "%" else 2
        values = f'{r.p(_num(d.get(before), unit, digits))}<span class="arrow" aria-hidden="true">→</span>{r.p(_num(d.get(after), unit, digits))}'
        note = r.narr(d["note"], tag="p", cls="d-note") if d.get("note") else ""
        rows.append(f'<li class="drow d-{bucket}"><span class="d-glyph" aria-hidden="true">{_DELTA_GLYPH[bucket]}</span>'
                    f'<span class="d-name">{_metric_name(r, d["name"])}</span><span class="d-vals">{values}</span>{note}</li>')
    return f'<ul class="drows">{"".join(rows)}</ul>'


def _delta_block(r: _R, delta: dict, prefix: str, after: str) -> str:
    out = [_delta_counts(r, delta, "#" + prefix)]
    for bucket in ("regressed", "improved", "changed", "unknown"):
        items = delta.get(bucket) or []
        if not items:
            continue
        out.append(f'<section class="dgroup dg-{bucket}" id="{prefix}-{bucket}" aria-labelledby="h-{prefix}-{bucket}">'
                   f'<h3 id="h-{prefix}-{bucket}">{r.t("dg." + bucket)}<span class="count">{len(items)}</span></h3>'
                   f'{r.t("dg." + bucket + ".lead", tag="p", cls="dg-lead")}{_delta_rows(r, items, bucket, "baseline", after)}</section>')
    unchanged = delta.get("unchanged") or []
    if unchanged:
        out.append(f'<details class="dgroup dg-unchanged" id="{prefix}-unchanged"><summary>{r.t("dg.unchanged", n=len(unchanged))}{r.icon("chev", "ic chev")}</summary>'
                   f'{_delta_rows(r, unchanged, "unchanged", "baseline", after)}</details>')
    return "".join(out)


def _delta_area(r: _R) -> str:
    report = r.report
    delta = report.get("evidence_delta")
    head = f'<div class="area-head"><h2 id="h-delta">{r.t("delta.title")}</h2>{r.t("delta.lead", tag="p", cls="lead")}</div>'
    body = _delta_block(r, delta, "delta", "candidate") if delta else r.t("delta.none", tag="p", cls="empty")
    applied = report.get("applied_delta")
    if applied:
        body += (f'<section class="sub" id="applied-delta" aria-labelledby="h-applied-delta">{_section_head(r, "applied-delta", "delta.applied", "delta.applied.lead")}'
                 f'{_delta_block(r, applied, "adelta", "candidate")}</section>')
    return f'<section id="delta" class="area" data-layer="decision" aria-labelledby="h-delta">{head}{body}</section>'


def _unknowns(r: _R) -> str:
    report = r.report
    unknowns = report.get("remaining_unknowns") or []
    shown = set(report["claim_boundary"].get("not_evidenced") or [])
    extra = [u for u in unknowns if u not in shown]
    same = len(unknowns) - len(extra)
    note = r.t("unknowns.dedup", tag="p", cls="muted", n=same) if same else ""
    body = (r.items(extra, limit=50) if extra else "") + note
    return (f'<section id="unknowns" class="sub" aria-labelledby="h-unknowns">{_section_head(r, "unknowns", "unknowns.title")}'
            f'{body or r.t("unknowns.none", tag="p", cls="empty")}</section>')


def _budget(r: _R) -> str:
    budget = r.report.get("execution_budget")
    if not budget:
        return ""
    rows = "".join(f'<li class="budget-row">{r.pill(d["decision"])}<code class="budget-stage">{_e(d["stage"])}</code>'
                   f'{r.narr(d["reason"], cls="budget-reason")}</li>' for d in budget["decisions"])
    body = (f'<p class="meta-row">{r.t("budget.level", l=budget["level"], d=budget["depth"], m=budget["max_depth"])}</p><ul class="budget">{rows}</ul>')
    return _panel(r, "budget", "budget.title", r.t("budget.summary", n=len(budget["decisions"])), body, "budget.lead")


_ICONS = {
    "check": '<path d="M3.5 8.5l3 3 6-7" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>',
    "checkc": '<circle cx="8" cy="8" r="7" fill="currentColor"/><path d="M4.8 8.3l2.2 2.2 4.2-4.8" fill="none" stroke="var(--on-tone)" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/>',
    "cross": '<path d="M4.5 4.5l7 7M11.5 4.5l-7 7" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/>',
    "crossc": '<circle cx="8" cy="8" r="7" fill="currentColor"/><path d="M5.6 5.6l4.8 4.8M10.4 5.6l-4.8 4.8" fill="none" stroke="var(--on-tone)" stroke-width="1.7" stroke-linecap="round"/>',
    "half": '<circle cx="8" cy="8" r="6.2" fill="none" stroke="currentColor" stroke-width="1.6"/><path d="M8 1.8a6.2 6.2 0 010 12.4z" fill="currentColor"/>',
    "ring": '<circle cx="8" cy="8" r="6.2" fill="none" stroke="currentColor" stroke-width="1.6"/>',
    "alert": '<path d="M8 2.5l6 11H2z" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round"/><path d="M8 6.5v3.2M8 11.6v.1" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/>',
    "question": '<circle cx="8" cy="8" r="6.2" fill="none" stroke="currentColor" stroke-width="1.5" stroke-dasharray="2.2 1.8"/><path d="M6.4 6.3a1.7 1.7 0 113 1.1c-.6.4-1.4.8-1.4 1.6M8 11.3v.1" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/>',
    "block": '<circle cx="8" cy="8" r="6" fill="none" stroke="currentColor" stroke-width="1.5"/><path d="M4 12L12 4" stroke="currentColor" stroke-width="1.5"/>',
    "dash": '<path d="M4 8h8" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/>',
    "dot": '<circle cx="8" cy="8" r="3" fill="currentColor"/>',
    "diamond": '<path d="M8 1.8L14.2 8 8 14.2 1.8 8z" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round"/>',
    "info": '<circle cx="8" cy="8" r="6" fill="none" stroke="currentColor" stroke-width="1.5"/><path d="M8 7.3v4M8 4.8v.1" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/>',
    "arrow": '<path d="M3 8h9M8.5 4.5L12 8l-3.5 3.5" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/>',
    "arrow-up": '<path d="M8 13V3.5M4.5 7L8 3.5 11.5 7" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/>',
    "chev": '<path d="M4 6l4 4 4-4" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/>',
    "chev-r": '<path d="M6 4l4 4-4 4" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/>',
    "copy": '<rect x="5.5" y="5.5" width="8" height="8" rx="1.5" fill="none" stroke="currentColor" stroke-width="1.4"/><path d="M3.5 10.5v-7a1 1 0 011-1h7" fill="none" stroke="currentColor" stroke-width="1.4"/>',
    "moon": '<path d="M13 9.5A5.5 5.5 0 016.5 3a5.5 5.5 0 106.5 6.5z" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round"/>',
    "sun": '<circle cx="8" cy="8" r="3" fill="none" stroke="currentColor" stroke-width="1.5"/><path d="M8 1.5v1.6M8 12.9v1.6M1.5 8h1.6M12.9 8h1.6M3.4 3.4l1.1 1.1M11.5 11.5l1.1 1.1M3.4 12.6l1.1-1.1M11.5 4.5l1.1-1.1" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/>',
    "globe": '<circle cx="8" cy="8" r="6" fill="none" stroke="currentColor" stroke-width="1.4"/><path d="M2 8h12M8 2c1.8 1.7 2.6 3.7 2.6 6S9.8 12.3 8 14C6.2 12.3 5.4 10.3 5.4 8S6.2 3.7 8 2z" fill="none" stroke="currentColor" stroke-width="1.2"/>',
    "home": '<path d="M2.5 7.5L8 3l5.5 4.5V13a.5.5 0 01-.5.5H9.5V10h-3v3.5H3a.5.5 0 01-.5-.5z" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"/>',
    "doc": '<path d="M4 1.8h5.2L12 4.6V14H4z" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"/><path d="M9 2v3h3M6 8h4M6 10.5h4" stroke="currentColor" stroke-width="1.3" stroke-linecap="round"/>',
    "bulb": '<path d="M5.5 10.5a4.5 4.5 0 115 0V12h-5z" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"/><path d="M6 14h4" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/>',
    "code": '<path d="M5.5 4.5L2 8l3.5 3.5M10.5 4.5L14 8l-3.5 3.5" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/>',
    "shield": '<path d="M8 1.8l5 2v4.1c0 3.1-2.1 5.4-5 6.3-2.9-.9-5-3.2-5-6.3V3.8z" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"/>',
    "calendar": '<rect x="2" y="3" width="12" height="11" rx="1.6" fill="none" stroke="currentColor" stroke-width="1.4"/><path d="M2 6.5h12M5 1.8v2.4M11 1.8v2.4" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/>',
    "commit": '<circle cx="8" cy="8" r="2.6" fill="none" stroke="currentColor" stroke-width="1.4"/><path d="M1.5 8h3.9M10.6 8h3.9" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/>',
    "branch": '<circle cx="4.5" cy="3.5" r="1.6" fill="none" stroke="currentColor" stroke-width="1.3"/><circle cx="4.5" cy="12.5" r="1.6" fill="none" stroke="currentColor" stroke-width="1.3"/><circle cx="11.5" cy="5.5" r="1.6" fill="none" stroke="currentColor" stroke-width="1.3"/><path d="M4.5 5.1v5.8M11.5 7.1c0 2.4-3.2 2.2-6.4 4" fill="none" stroke="currentColor" stroke-width="1.3"/>',
    "db": '<ellipse cx="8" cy="3.8" rx="5" ry="1.9" fill="none" stroke="currentColor" stroke-width="1.3"/><path d="M3 3.8v8.4c0 1 2.2 1.9 5 1.9s5-.9 5-1.9V3.8M3 8c0 1 2.2 1.9 5 1.9s5-.9 5-1.9" fill="none" stroke="currentColor" stroke-width="1.3"/>',
    "layers": '<path d="M8 2l6 3-6 3-6-3zM2 8l6 3 6-3M2 11l6 3 6-3" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linejoin="round"/>',
    "play": '<circle cx="8" cy="8" r="6.2" fill="none" stroke="currentColor" stroke-width="1.4"/><path d="M6.6 5.4l4 2.6-4 2.6z" fill="currentColor"/>',
    "bars": '<path d="M3 13.5V9M6.3 13.5V5.5M9.7 13.5V7.5M13 13.5V2.5" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/>',
    "delta": '<path d="M8 2.5l5.8 10.5H2.2z" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round"/>',
    "flask": '<path d="M6 1.8h4M6.6 1.8v4.3L3 13.2a.8.8 0 00.7 1.1h8.6a.8.8 0 00.7-1.1L9.4 6.1V1.8" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linejoin="round"/>',
    "box": '<path d="M8 1.8l5.5 2.9v6.6L8 14.2l-5.5-2.9V4.7z M2.5 4.7L8 7.6l5.5-2.9M8 7.6v6.6" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linejoin="round"/>',
    "cloud": '<path d="M4.5 12.5h7a2.8 2.8 0 00.4-5.6 4 4 0 00-7.7-.6A3.1 3.1 0 004.5 12.5z" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"/>',
    "laptop": '<rect x="3" y="3" width="10" height="7" rx="1" fill="none" stroke="currentColor" stroke-width="1.4"/><path d="M1.5 12.5h13" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/>',
    "shuffle": '<path d="M2 4.5h2.5l6 7H14M2 11.5h2.5l1.6-1.9M10 6.4l.5-.6.5-1.3H14M12 2.5l2 2-2 2M12 9.5l2 2-2 2" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linecap="round" stroke-linejoin="round"/>',
    "search": '<circle cx="7" cy="7" r="4.5" fill="none" stroke="currentColor" stroke-width="1.5"/><path d="M10.4 10.4L14 14" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/>',
    "wrench": '<path d="M10.5 2.5a3 3 0 00-3.2 4L2.8 11a1.4 1.4 0 002 2l4.5-4.5a3 3 0 004-3.2l-1.8 1.8-1.7-.4-.4-1.7z" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linejoin="round"/>',
    "terminal": '<rect x="1.8" y="2.8" width="12.4" height="10.4" rx="1.6" fill="none" stroke="currentColor" stroke-width="1.3"/><path d="M4.5 6.5L6.5 8l-2 1.5M8 10h3" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linecap="round" stroke-linejoin="round"/>',
    "tag": '<path d="M2 2.5h5.5l6.5 6.5-5 5L2.5 7.5z" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linejoin="round"/><circle cx="5" cy="5.5" r="1" fill="currentColor"/>',
    "users": '<circle cx="6" cy="5.5" r="2.4" fill="none" stroke="currentColor" stroke-width="1.3"/><path d="M1.8 13.5c.5-2.4 2.2-3.6 4.2-3.6s3.7 1.2 4.2 3.6M10.6 3.4a2.3 2.3 0 010 4.3M12 9.9c1.3.5 2 1.6 2.3 3.6" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linecap="round"/>',
}


def _sprite() -> str:
    symbols = "".join(f'<symbol id="i-{name}" viewBox="0 0 16 16">{body}</symbol>' for name, body in _ICONS.items())
    return f'<svg class="sprite" aria-hidden="true" focusable="false">{symbols}</svg>'


_LOGO = ('<svg class="logo" viewBox="0 0 32 32" aria-hidden="true" focusable="false"><path class="logo-l" d="M4 17l8 8"/><path d="M12 25L28 7"/></svg>')


def _nav(r: _R) -> str:
    report = r.report
    if report["workflow"] == "improve":
        changes = len((report.get("change_set") or {}).get("changes") or [])
        areas = [("overview", "nav.overview", ""),
                 ("candidate", "nav.candidate", str(changes) if changes else ""),
                 ("delta", "nav.delta", ""),
                 ("evidence", "nav.evidence", ""),
                 ("details", "nav.details", "")]
    else:
        recs = len(report.get("recommendations") or [])
        areas = [("overview", "nav.overview", ""),
                 ("findings", "nav.findings", str(len(report["findings"])) if report["findings"] else ""),
                 ("improvements", "nav.improvements", str(recs) if recs else ""),
                 ("evidence", "nav.evidence", ""),
                 ("details", "nav.details", "")]
    items = "".join(
        f'<li data-area="{aid}"><a class="nav-area" href="#{aid}">{r.t(key)}'
        + (f'<span class="badge">{badge}</span>' if badge else "") + "</a>"
        + "</li>"
        for aid, key, badge in areas
    )
    return f'<nav class="sidenav" {r.attr("aria-label", "nav.label")}><ul>{items}</ul></nav>'


_JS_STRINGS = {
    "en": {"copied": "Copied", "show_full": "Show complete", "collapse": "Collapse", "count": "{a} of {b} findings", "local": "local time"},
    "pt-BR": {"copied": "Copiado", "show_full": "Mostrar completo", "collapse": "Recolher", "count": "{a} de {b} achados", "local": "horário local"},
}


def render_html(report: dict, lang: str = "en") -> str:
    from . import __version__ as rendered_by
    from .report import REPORT_VERSION  # the model module owns the report format version

    lang = lang if lang in ("en", "pt-BR") else "en"
    r = _R(report, lang)
    project = report["project"]
    improve = report["workflow"] == "improve"
    areas = ([_candidate_area(r), _delta_area(r)] if improve else [_findings_area(r), _improvements_area(r)])
    main = _overview(r) + "".join(areas) + _evidence_area(r) + _details_area(r)
    title = r.t("page.title", tag="title", workflow=pair_of("wf." + report["workflow"]), name=project.get("name") or "project")
    selected = (" selected", "") if lang == "pt-BR" else ("", " selected")
    header = (
        f'<header class="topbar"><a class="brand" href="#overview">{_LOGO}<span>Assertiva</span></a>{_nav(r)}<div class="controls">'
        f'<label class="lang"><span class="sr-only">{r.t("lang.label")}</span>'
        f'<select id="lang" class="select" {r.attr("aria-label", "lang.label")}><option value="en" lang="en"{selected[1]}>English</option>'
        f'<option value="pt-BR" lang="pt-BR"{selected[0]}>Português</option></select></label>'
        f'<button id="theme" type="button" class="toggle" aria-pressed="false" {r.attr("aria-label", "theme.label")}>'
        f'<span class="tg-sun">{r.icon("sun")}</span><span class="tg-moon">{r.icon("moon")}</span></button></div></header>'
    )
    skip = r.t("skip", tag="a", cls="skip", attrs=' href="#main"')
    footer = f'<footer class="footer">{r.t("about.body", tag="p")}{r.t("footer", tag="p", v=REPORT_VERSION, a=rendered_by)}</footer>'
    data = json.dumps({"pt-BR": dict(sorted(r.used.items())), "js": _JS_STRINGS}, ensure_ascii=False).replace("</", "<\\/")
    return (
        f'<!doctype html>\n<html lang="{lang}" data-rendered="{lang}"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="color-scheme" content="light dark">'
        f'<meta name="generator" content="Assertiva {_e(rendered_by)}">'
        f"{title}<style>{_CSS}</style></head>\n<body>\n{skip}\n{_sprite()}\n"
        f'{header}<main id="main" tabindex="-1">{main}</main>{footer}\n'
        '<div id="live" class="sr-only" aria-live="polite"></div>\n'
        f'<script type="application/json" id="i18n">{data}</script>\n<script>{_JS}</script>\n</body></html>\n'
    )


_CSS = f"@font-face{{font-family:Anybody;src:url(data:font/woff2;base64,{WOFF2}) format('woff2');font-weight:800}}" + """
:root{color-scheme:light;
--bg:#f2f6fb;--surface:#ffffff;--surface-2:#f7faff;--sunk:#e9eff8;--rule:#dbe3f0;--rule-strong:#b9c5da;
--ink:#0c1a3a;--ink-2:#2c3a5c;--muted:#526080;--faint:#6b7893;--accent:#0c1a3a;--accent-soft:#e3eafb;
--pass:#0b7a40;--fail:#c4162f;--warn:#8a5600;--unknown:#4a55a0;--info:#0b7a40;
--green:#1fc46c;--red:#ff5263;--amber:#ffd54a;--mist:#c5ceff;--panel:#0c1a3a;--on-panel:#f2f6ff;--mint:#d5f6e2;--hatch-bg:#f7f9ff;
--on-tone:var(--surface);--r-sm:7px;--r:12px;--r-lg:18px;--gut:clamp(1rem,4vw,4rem);--ease:cubic-bezier(.6,0,.15,1);--snap:cubic-bezier(.2,.9,.25,1.15);
--hatch:repeating-linear-gradient(-45deg,var(--mist) 0 5px,transparent 5px 11px);
--display:Anybody,ui-sans-serif,system-ui,"Segoe UI",sans-serif;
--sans:ui-sans-serif,system-ui,-apple-system,"Segoe UI Variable Text","Segoe UI",Inter,Roboto,"Helvetica Neue",Arial,sans-serif;
--mono:ui-monospace,SFMono-Regular,"SF Mono","Cascadia Mono",Menlo,Consolas,"Liberation Mono",monospace}
@media (prefers-color-scheme: dark){:root:not([data-theme="light"]){color-scheme:dark;
--bg:#081128;--surface:#101d3f;--surface-2:#142449;--sunk:#0c1733;--rule:#22335f;--rule-strong:#3b4f82;
--ink:#eef3ff;--ink-2:#c6d1ee;--muted:#9babd0;--faint:#8494bb;--accent:#eef3ff;--accent-soft:#1c2f60;
--pass:#4be08f;--fail:#ff8a96;--warn:#ffd54a;--unknown:#c5ceff;--info:#4be08f;
--green:#1fc46c;--red:#ff5263;--amber:#ffd54a;--mist:#3a4a86;--panel:#17295a;--on-panel:#f2f6ff;--mint:#123c33;--hatch-bg:#101d3f;}}
:root[data-theme="dark"]{color-scheme:dark;
--bg:#081128;--surface:#101d3f;--surface-2:#142449;--sunk:#0c1733;--rule:#22335f;--rule-strong:#3b4f82;
--ink:#eef3ff;--ink-2:#c6d1ee;--muted:#9babd0;--faint:#8494bb;--accent:#eef3ff;--accent-soft:#1c2f60;
--pass:#4be08f;--fail:#ff8a96;--warn:#ffd54a;--unknown:#c5ceff;--info:#4be08f;
--green:#1fc46c;--red:#ff5263;--amber:#ffd54a;--mist:#3a4a86;--panel:#17295a;--on-panel:#f2f6ff;--mint:#123c33;--hatch-bg:#101d3f;}
*,*::before,*::after{box-sizing:border-box}
html{scroll-padding-top:84px;-webkit-text-size-adjust:100%;interpolate-size:allow-keywords}
@media (prefers-reduced-motion: no-preference){html{scroll-behavior:smooth}}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.58 var(--sans);-webkit-font-smoothing:antialiased}
h1,h2,.c-headline,.sh-value,.t-value,.dc-n{font-family:var(--display);font-weight:800;text-wrap:balance}
a{color:var(--accent);text-decoration-thickness:1px;text-underline-offset:3px}
code,pre{font-family:var(--mono);font-size:.84em}
code{overflow-wrap:anywhere;word-break:break-word}
p{margin:0}
abbr[title]{text-decoration:none;cursor:help}
[hidden]{display:none!important}
.sr-only{position:absolute;width:1px;height:1px;padding:0;margin:-1px;overflow:hidden;clip:rect(0,0,0,0);white-space:nowrap;border:0}
.sprite{display:none}
.times{font-weight:700;color:var(--muted)}
.ic{width:16px;height:16px;flex:none;vertical-align:-3px}
.lv{color:var(--tone,var(--muted))}
:focus-visible{outline:2px solid var(--accent);outline-offset:3px;border-radius:5px}
.skip{position:absolute;left:16px;top:-60px;background:var(--surface);color:var(--ink);padding:8px 14px;border-radius:var(--r-sm);z-index:40}
.skip:focus{top:10px}
.quiet,.muted{color:var(--muted)}
.empty{color:var(--muted);margin:6px 0}
.c-auditor{margin:10px 0 6px;padding:10px 14px;border-left:3px solid var(--accent);background:var(--accent-soft);border-radius:0 var(--r-sm) var(--r-sm) 0}
.c-auditor .mini-label{display:flex;gap:6px;align-items:center;margin:0 0 4px}
.c-auditor-text{margin:0;color:var(--ink)}
.f-assess{border:1px solid var(--rule-strong);border-radius:var(--r-sm);padding:10px;background:var(--surface-2)}
.a-head{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:0 0 6px}
.a-engine{color:var(--muted);font-size:.85rem;display:inline-flex;gap:6px;align-items:center}
.a-rationale,.a-scope{margin:4px 0}
.tone-pass{--tone:var(--pass)}.tone-fail{--tone:var(--fail)}.tone-warn{--tone:var(--warn)}.tone-blocked{--tone:var(--warn)}
.tone-unknown{--tone:var(--unknown)}.tone-not_run{--tone:var(--faint)}.tone-neutral{--tone:var(--muted)}.tone-accent{--tone:var(--accent)}
.tone-info{--tone:var(--info)}.tone-muted{--tone:var(--faint)}
/* shell */
.topbar{position:sticky;top:0;z-index:20;display:flex;align-items:center;gap:8px clamp(14px,2.4vw,34px);padding:10px var(--gut);background:color-mix(in srgb,var(--bg) 90%,transparent);backdrop-filter:blur(14px)}
.brand{display:flex;align-items:center;gap:8px;color:var(--ink);text-decoration:none;font:800 1.2rem/1 var(--display);letter-spacing:-.02em}
.logo{width:26px;height:26px;fill:none;stroke:currentColor;stroke-width:5;stroke-linecap:round}
.logo-l{stroke-dasharray:1.5 5.6}
.sidenav{margin-left:auto;min-width:0}
.sidenav ul{list-style:none;margin:0;padding:0;display:flex;gap:clamp(10px,1.8vw,26px)}
.nav-area{display:inline-flex;align-items:center;gap:7px;padding:9px 0;color:var(--ink);text-decoration:none;font-weight:560;font-size:.95rem;white-space:nowrap;background:linear-gradient(currentColor,currentColor) 0 88%/0 2px no-repeat;transition:background-size .3s var(--ease)}
.nav-area:hover,li.active>.nav-area{background-size:100% 2px}
.badge,.count,.f-count{font-size:.8rem;font-weight:700;line-height:1.6;padding:0 8px;border-radius:7px;background:var(--sunk);color:var(--ink-2);font-variant-numeric:tabular-nums}
.controls{display:flex;align-items:center;gap:10px}
.select,.search{font:inherit;font-size:.95rem;color:var(--ink);background:var(--surface);border:1.5px solid var(--rule-strong);border-radius:10px;padding:7px 11px;min-height:40px}
.select{appearance:none;padding-right:32px;background-image:linear-gradient(45deg,transparent 50%,var(--ink) 50%),linear-gradient(135deg,var(--ink) 50%,transparent 50%);background-position:calc(100% - 17px) 52%,calc(100% - 12px) 52%;background-size:5px 5px;background-repeat:no-repeat;transition:border-color .2s}
.select:hover,.search-box:hover{border-color:var(--ink)}
.toggle{display:grid;place-items:center;width:40px;height:40px;border-radius:10px;border:1.5px solid var(--rule-strong);background:var(--surface);color:var(--ink);cursor:pointer;transition:border-color .2s,transform .2s var(--snap)}
.toggle:hover{border-color:var(--ink);transform:rotate(18deg)}
.toggle>span{grid-area:1/1;display:grid}
.toggle[aria-pressed="false"] .tg-moon,.toggle[aria-pressed="true"] .tg-sun{display:none}
main{min-width:0;padding:0 var(--gut) 96px;max-width:1500px;margin:0 auto}
main:focus{outline:none}
.decision,.shown,.ledger,.finding,.rec-list,.tile,.panels-d,.prov,.claim-g,.pillar,.drows,.dcounts,.changes,.table-wrap,.life{border-radius:var(--r-lg)}
/* who */
.area.area-overview{padding-top:20px;margin-top:0}
.ident{display:flex;flex-wrap:wrap;align-items:center;gap:10px 26px;margin-bottom:20px}
.ident-name{display:flex;flex-wrap:wrap;align-items:baseline;gap:4px 16px;margin-right:auto}
h1{font-size:clamp(1.6rem,2.6vw,2.3rem);line-height:1.05;letter-spacing:-.03em;margin:0;overflow-wrap:anywhere}
.mode{color:var(--muted)}
.proj-version{display:flex;flex-wrap:wrap;align-items:baseline;gap:4px 8px;font-size:.92rem}
.proj-version code{font-weight:640}
.pv-label,.pv-source{color:var(--muted);font-size:.86rem}
.tech{display:flex;flex-wrap:wrap;gap:6px 16px;list-style:none;margin:0;padding:0;min-width:0}
.tech-chip,.tech-more{display:inline-flex;align-items:center;gap:6px;font-size:.92rem;font-weight:560;max-width:100%}
.tech-ic{width:17px;height:17px;flex:none}
.tech-ic.generic{color:var(--muted)}
.tech-name{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.tech-chip.basis-declared{color:var(--muted)}
.tech-more{color:var(--muted);font-weight:500}
.tech-sep{width:1px;align-self:stretch;margin:4px 0;background:var(--rule-strong)}
.idline{flex-basis:100%;display:flex;flex-wrap:wrap;gap:4px 24px;margin:0;font-size:.92rem}
.idline div{display:flex;gap:7px}
.idline dt{color:var(--muted)}
.idline dd{margin:0;font-weight:560}
.ws.dirty{color:var(--warn)}
.arrow{color:var(--faint);margin:0 6px;font-weight:400}
/* what the panel shows, beside what it does not */
.split{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.35fr);border-radius:26px;overflow:hidden;min-height:clamp(380px,58vh,560px);background:var(--under)}
.split:has(.shown.tone-pass){--under:var(--green)}.split:has(.shown.tone-fail){--under:var(--red)}.split:has(.shown.tone-unknown){--under:var(--hatch-bg)}
.shown,.decision{border-radius:0;padding:clamp(22px,3vw,44px);display:flex;flex-direction:column;min-width:0}
.shown{color:#0c1a3a;--pass:#0c1a3a;--fail:#0c1a3a;--tone:#0c1a3a;--muted:#0c1a3a;--ink-2:#0c1a3a}
.shown.tone-pass{background:var(--green)}.shown.tone-fail{background:var(--red)}
.shown.tone-unknown{background:var(--hatch),var(--hatch-bg);color:var(--ink);--tone:var(--ink);--muted:var(--ink);--ink-2:var(--ink)}
.shown>h2,.c-label{font:650 1.06rem/1.3 var(--sans);margin:0;letter-spacing:0}
.sh-value{font-size:clamp(4.2rem,9.5vw,8.4rem);line-height:.92;letter-spacing:-.06em;margin:clamp(12px,2.6vh,28px) 0 8px;font-variant-numeric:tabular-nums}
.sh-value.words{font-size:clamp(2.2rem,4.4vw,3.9rem);letter-spacing:-.035em;line-height:1}
.sh-label{font-size:1.16rem;font-weight:600;max-width:26em}
.sh-note{font-weight:600;margin-top:4px}
.shown.tone-unknown :is(h2,.sh-value,.sh-label,.fact){background:var(--hatch-bg);width:fit-content;box-shadow:0 0 0 .3em var(--hatch-bg);border-radius:4px}
.of{opacity:.55;font-weight:inherit;margin:0 .02em}
.sh-cov{margin-top:20px;max-width:25em}
.bar{display:block;height:12px;border-radius:4px;background:color-mix(in srgb,currentColor 16%,transparent);overflow:hidden}
.bar>span{display:block;height:100%;background:var(--tone,currentColor)}
.sh-cov .bar{margin-bottom:8px}
.decision{--on-tone:var(--panel);background:var(--panel);color:var(--on-panel);--ink:var(--on-panel);--ink-2:var(--on-panel);--muted:#b9c6ea;--rule:rgb(242 246 255/.2);--rule-strong:rgb(242 246 255/.45);--accent:var(--on-panel);--sunk:rgb(242 246 255/.12)}
.c-headline{font-size:clamp(2.1rem,4.3vw,4rem);line-height:1;letter-spacing:-.035em;margin:clamp(12px,2.6vh,28px) 0 0}
.c-reason{font-size:1.1rem;margin-top:14px;max-width:36em}
.c-chips{display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin-top:18px}
.c-total{font-size:1.1rem;font-weight:650;margin-right:6px}
.c-more{font-weight:600;margin-left:4px}
.chip{display:inline-flex;align-items:baseline;gap:6px;font-size:.95rem;font-weight:600;padding:3px 11px;border-radius:8px;background:var(--sunk);color:var(--ink)}
.chip b{font-variant-numeric:tabular-nums;font-weight:750}
.chip.sev-high{background:var(--red);color:#0c1a3a}.chip.sev-medium{background:var(--amber);color:#0c1a3a}.chip.sev-pass{background:var(--green);color:#0c1a3a}
.chip.sev-info{background:#c5ceff;color:#0c1a3a}
.c-scope{display:flex;align-items:baseline;gap:8px;margin-top:16px}
.c-scope .ic{align-self:center}
.fact{min-width:0}
.fact h3{display:flex;align-items:center;gap:9px;font-size:1.08rem;margin:0 0 8px}
.shown .fact{margin-top:auto;padding-top:26px}.shown .f-count{background:rgb(12 26 58/.14);color:inherit}
.shown.tone-unknown .fact{margin-top:auto;padding:4px 0}
.decision .fact{margin-top:auto;padding-top:26px}
.flist{list-style:none;margin:0;padding:0;display:grid}
.flist li{overflow-wrap:anywhere;padding:3px 0}
.decision .flist li{padding:9px 0 9px 26px;border-top:1px solid var(--rule);position:relative;font-size:1.06rem}
.decision .flist li::before{content:"";position:absolute;left:0;top:16px;width:14px;height:14px;border-radius:4px;background:var(--amber)}
.decision .flist .more-n::before{display:none}
.flist .more-n{color:var(--muted)}
.fnote{margin-top:4px}
.link{display:inline-flex;align-items:center;gap:7px;margin-top:14px;font-weight:620}
.link .ic{width:14px;height:14px;transition:transform .25s var(--snap)}
.link:hover .ic{transform:translateX(4px)}
@media (prefers-reduced-motion: no-preference){.decision{animation:truth .95s var(--ease) .3s both}.shown .bar>span{animation:grow .9s var(--ease) .5s both}}
@keyframes truth{from{clip-path:inset(0 0 0 100%)}to{clip-path:inset(0 0 0 0)}}
@keyframes grow{from{width:0}}
::view-transition-old(root),::view-transition-new(root){animation:none;mix-blend-mode:normal}
/* what to do */
.rail{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.35fr);gap:10px 0;margin:clamp(34px,6vh,64px) 0 0;padding:0}
.rail h2{grid-row:1/9;font-size:clamp(1.7rem,3vw,2.6rem);line-height:1.04;letter-spacing:-.025em;margin:0;padding-right:clamp(22px,3vw,44px)}
.rail>:not(h2){grid-column:2;padding-left:clamp(22px,3vw,44px)}
.rail-act{font-size:1.4rem;line-height:1.3;font-weight:650;letter-spacing:-.01em;max-width:34em}
.rail-act.quiet{font-size:1.15rem;font-weight:520}
.rail-dl{margin:6px 0 0;display:grid;gap:10px;max-width:44em}
.rail-dl dt{font-weight:650}
.rail-dl dd{margin:0;color:var(--ink-2)}
.rail-dl a{margin-right:8px}
.rail-list{list-style:none;margin:0;padding:0;display:grid;gap:8px;font-size:1.08rem}
.rail-note,.rail-foot{color:var(--muted)}
.btn{display:inline-flex;align-items:center;gap:8px;justify-self:start;font:650 1rem/1.2 var(--sans);color:var(--bg);background:var(--ink);border:2px solid var(--ink);border-radius:12px;padding:12px 18px;text-decoration:none;cursor:pointer;transition:transform .18s var(--snap),box-shadow .18s var(--snap)}
.rail>.btn{margin:8px 0 0 clamp(22px,3vw,44px);padding:12px 18px}
.btn .ic{width:15px;height:15px}
.btn:hover{transform:translate(-2px,-3px);box-shadow:4px 5px 0 var(--green)}
.btn:active{transform:none;box-shadow:none}
.btn.ghost{background:transparent;color:var(--ink)}
.btn.small{padding:7px 12px;font-size:.92rem}
/* lifecycle */
.life{margin-top:18px}
.mini-label{font-weight:650;margin:0 0 8px}
.steps{list-style:none;margin:0;padding:0;display:grid;grid-template-columns:repeat(6,minmax(0,1fr));gap:8px;counter-reset:step}
.step{display:grid;grid-template-columns:20px minmax(0,1fr);gap:1px 8px;align-items:center;counter-increment:step;padding:11px 13px;border-radius:12px;background:var(--surface)}
.step .lv{width:18px;height:18px}
.step-name{font-weight:640}
.step-name::before{content:counter(step) ". "}
.step-state{grid-column:2;font-size:.92rem;color:var(--ink-2)}
.step.st-done{background:var(--mint)}.step.st-fail{background:var(--red);color:#0c1a3a;--tone:#0c1a3a;--ink-2:#0c1a3a}
.step.st-todo,.step.st-pending{background:var(--hatch),var(--hatch-bg)}
.step.st-todo>*,.step.st-pending>*{background:var(--hatch-bg);box-shadow:0 0 0 2px var(--hatch-bg)}
.ring{width:62px;height:62px;flex:none;align-self:center}
.ring-track{fill:none;stroke:var(--sunk);stroke-width:7}
.ring-val{fill:none;stroke:var(--green);stroke-width:7}
.fnote{color:var(--ink-2)}
.tier-code{font-family:var(--mono);font-size:.78rem;color:var(--muted);border:1px solid var(--rule-strong);border-radius:4px;padding:0 4px;margin-left:2px}
/* the map: each area wears the material of what is known about it */
.sub{margin-top:clamp(48px,9vh,92px)}
.sub-head{margin-bottom:20px}
.sub-head h2,.area-head h2{font-size:clamp(1.9rem,3.7vw,3.1rem);letter-spacing:-.03em;line-height:1.03;margin:0}
.sub-head h3{font-size:1.25rem;margin:0}
.lead{color:var(--ink-2);margin-top:10px;font-size:1.08rem;max-width:44em}
.ledger{list-style:none;margin:0;padding:0;display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px}
.lrow{position:relative;display:flex;flex-direction:column;gap:3px;min-height:196px;padding:17px 18px 16px;border-radius:16px;overflow:hidden;isolation:isolate;transition:transform .25s var(--snap)}
.lrow:hover{transform:translateY(-4px)}
.l-area{display:flex;align-items:center;gap:8px;font-weight:650}
.l-ic{width:18px;height:18px}
.l-ask{font-size:1.16rem;line-height:1.28;font-weight:600;margin-top:4px;text-wrap:balance}
.l-level{display:flex;align-items:center;gap:7px;margin-top:auto;padding-top:14px;font:800 1.16rem/1.2 var(--display);letter-spacing:-.01em}
.l-level .lv{width:18px;height:18px;color:inherit}
.l-detail{font-size:.94rem;line-height:1.42;overflow-wrap:anywhere}
.l-go{position:absolute;inset:0;z-index:2;border-radius:16px;display:flex;justify-content:flex-end;padding:18px 16px;color:inherit}
.l-go .ic{opacity:.45;transition:opacity .2s,transform .25s var(--snap)}
.l-go:hover .ic{opacity:1;transform:translateX(4px)}
.lvl-executed,.lvl-verified{--on-tone:var(--green);background:var(--green);color:#0c1a3a}
.lvl-measured,.lvl-ingested,.lvl-partial{background:var(--mint);color:var(--ink)}
.lvl-failed{--on-tone:var(--red);background:var(--red);color:#0c1a3a}
.lvl-inspected{background:var(--surface);color:var(--ink);box-shadow:inset 0 0 0 2px var(--green)}
.lvl-declared{background:var(--surface);color:var(--ink);border:2px dashed var(--rule-strong)}
.lvl-not_evidenced{background:var(--hatch),var(--hatch-bg);color:var(--ink)}
.lvl-not_evidenced>span{background:var(--hatch-bg);box-shadow:0 0 0 3px var(--hatch-bg);width:fit-content;border-radius:2px}
.lvl-not_evidenced .l-level{padding-top:0;align-items:baseline}
/* the reveal: at first everything looks green */
.moves .lrow::after{content:"";position:absolute;inset:-2px;z-index:3;background:var(--green);clip-path:inset(0 0 0 0);transition:clip-path .7s var(--ease);transition-delay:calc(var(--i,0)*70ms + .15s)}
.moves .ledger.seen .lrow::after{clip-path:inset(0 0 100% 0)}
.ledger-foot{margin-top:14px}
.legend{list-style:none;margin:0;padding:0;display:flex;flex-wrap:wrap;gap:6px 20px;color:var(--ink-2)}
.legend li{display:flex;align-items:center;gap:8px}
.legend .lv{display:none}
.legend li::before{content:"";width:22px;height:15px;border-radius:4px;background:var(--green)}
.legend li:nth-child(2)::before{background:var(--mint);box-shadow:inset 0 0 0 1px var(--rule-strong)}
.legend li:nth-child(3)::before{background:var(--surface);box-shadow:inset 0 0 0 2px var(--green)}
.legend li:nth-child(4)::before{background:var(--surface);border:2px dashed var(--rule-strong)}
.legend li:nth-child(5)::before{background:var(--hatch),var(--hatch-bg)}
.d-unk{margin-top:34px}
.d-unk h3{font-size:1.25rem}
.d-unk .flist{display:flex;flex-wrap:wrap;gap:8px}
.d-unk .flist li{padding:6px 13px;border-radius:9px;background:var(--surface);box-shadow:inset 0 0 0 1.5px var(--mist)}
.limits{margin-top:20px}
.limits{max-width:46em}
.limits>summary{display:inline-flex;align-items:center;gap:8px;font-weight:600}
.limits[open]>summary{margin-bottom:8px}
.limits-none{color:var(--muted)}
.original{margin-top:10px;padding:10px 12px;background:var(--sunk);border-radius:var(--r-sm)}
.original-label,.tech-label{font-size:.8rem;color:var(--muted);font-weight:620;margin:12px 0 4px}
.original .original-label{margin-top:0}
.raw-text{color:var(--ink-2)}
summary{cursor:pointer;list-style:none}
summary::-webkit-details-marker{display:none}
.chev{transition:transform .35s var(--snap);color:var(--muted)}
details[open]>summary .chev{transform:rotate(180deg)}
/* opening a detail grows it from its own line */
@supports (interpolate-size:allow-keywords){details::details-content{block-size:0;overflow:clip;transition:block-size .38s var(--ease),content-visibility .38s allow-discrete}details[open]::details-content{block-size:auto}}
:target{animation:flash 1.6s ease}
@keyframes flash{0%{box-shadow:0 0 0 4px var(--green)}100%{box-shadow:0 0 0 4px transparent}}
@media (prefers-reduced-motion: reduce){:target{animation:none;outline:3px solid var(--green)}}
/* areas */
.area{padding-top:clamp(64px,12vh,120px)}
.area-head{margin-bottom:26px}
.area-head+.sub{margin-top:0}
.area-head .lead{display:flex;flex-wrap:wrap;align-items:center;gap:10px}
.chips{display:inline-flex;flex-wrap:wrap;gap:6px}
.pill{display:inline-flex;align-items:center;gap:6px;font-size:.86rem;font-weight:650;line-height:1.3;padding:3px 10px 3px 8px;border-radius:7px;color:var(--ink);background:var(--sunk);white-space:nowrap;vertical-align:middle}
.pill .ic{width:12px;height:12px}
.pill.tone-pass{background:var(--green);color:#0c1a3a}.pill.tone-fail{background:var(--red);color:#0c1a3a}
.pill.tone-warn{background:var(--amber);color:#0c1a3a}.pill.tone-blocked{background:var(--red);color:#0c1a3a;outline:2px dashed #0c1a3a;outline-offset:-4px}
.pill.tone-unknown,.pill.tone-not_run{background:#c5ceff;color:#0c1a3a}
.pill.tone-not_run{background:transparent;color:var(--ink);outline:1.5px dashed var(--rule-strong);outline-offset:-1.5px}
.pillar>summary>.pill,.qrow>.pill{justify-self:start}
.tier,.basis{color:var(--muted)}
.tag{display:inline-block;font-family:var(--mono);font-size:.8rem;background:var(--sunk);border-radius:5px;padding:1px 6px;margin:1px 4px 1px 0}
.tag-area{font-weight:620;color:var(--ink-2)}
.dot-sep{color:var(--faint);margin:0 2px}
/* findings */
.filters{display:flex;flex-wrap:wrap;align-items:center;gap:10px;margin:0 0 18px}
.search-box{display:flex;align-items:center;gap:8px;flex:1 1 260px;max-width:420px;min-width:0;border:1.5px solid var(--rule-strong);border-radius:10px;padding:0 12px;background:var(--surface);transition:border-color .2s}
.search{flex:1;min-width:0;border:0;background:transparent;padding-left:0}
.search:focus{outline:none}
.search-box:focus-within{outline:3px solid var(--ink);outline-offset:2px}
.fl{margin-left:6px;color:var(--ink-2)}
#findings-count{margin-left:auto;font-variant-numeric:tabular-nums}
.finding-list{display:grid;gap:8px}
.finding{background:var(--surface);--tone:var(--mist)}
.finding.sev-high{--tone:var(--red)}.finding.sev-medium{--tone:var(--amber)}
.f-row{display:grid;grid-template-columns:44px minmax(0,1fr) auto 20px;grid-template-areas:"num title sev chev" "num why why why" "num meta meta meta";gap:3px 16px;padding:18px 22px;align-items:center}
.f-num{grid-area:num;align-self:start;display:grid;place-items:center;width:44px;height:44px;border-radius:12px;font:800 1.15rem/1 var(--display);color:#0c1a3a;background:var(--tone);transition:border-radius .35s var(--snap),transform .35s var(--snap)}
.finding.sev-info .f-num{background:#c5ceff}
.f-row:hover .f-num{transform:rotate(-6deg) scale(1.06)}
.finding[open] .f-num{border-radius:50%}
.f-sev{grid-area:sev}.f-row>.f-title{grid-area:title;margin:0}.f-why{grid-area:why}.f-meta{grid-area:meta}.f-row>.chev{grid-area:chev}
.f-title{font-size:1.22rem;line-height:1.3;font-weight:660;letter-spacing:-.01em}
.f-row:hover .f-title{text-decoration:underline;text-decoration-thickness:2px;text-underline-offset:4px}
.f-why{color:var(--ink-2);max-width:48em}
.f-meta{display:flex;flex-wrap:wrap;align-items:center;gap:4px 8px;margin-top:3px;font-size:.92rem;color:var(--muted)}
.f-where{font-size:.8rem;color:var(--ink-2)}
.f-plus{font-weight:650}
.finding.compact .f-title{font-size:1.08rem}
.f-body{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:20px 34px;padding:8px 22px 24px 82px}
.f-col{display:grid;gap:20px;align-content:start;min-width:0}
.f-body>.tech{grid-column:1/-1}
.fb-ic{display:none}
.f-block{min-width:0}
.f-block h4{font-size:1rem;margin:0 0 4px;display:flex;flex-wrap:wrap;align-items:center;gap:6px 10px}
.f-block p{color:var(--ink-2)}
.f-fix{padding:18px 20px;border-radius:14px;background:var(--mint)}
.f-fix p{font-weight:560;color:var(--ink)}
.f-fix .pill{background:transparent;box-shadow:inset 0 0 0 1.5px currentColor}
.affected{font-weight:640;margin-bottom:4px}
.f-note{margin-top:8px;color:var(--muted);font-size:.92rem}
.f-note::first-letter{text-transform:uppercase}
.tech>summary,.more>summary{display:inline-flex;align-items:center;gap:8px;font-weight:620;text-decoration:underline;text-underline-offset:3px;text-decoration-thickness:1px}
.kv{display:grid;grid-template-columns:max-content minmax(0,1fr);gap:5px 16px;margin:8px 0;font-size:.92rem}
.kv dt{color:var(--muted)}
.kv dd{margin:0;min-width:0;overflow-wrap:anywhere}
pre.code{margin:6px 0 0;padding:14px 16px;background:var(--sunk);border-radius:12px;white-space:pre-wrap;overflow-wrap:anywhere;word-break:break-word;max-height:420px;overflow:auto;font-size:.82rem;line-height:1.55}
pre.code.clamped{max-height:13.5em;overflow:hidden;-webkit-mask-image:linear-gradient(#000 70%,transparent);mask-image:linear-gradient(#000 70%,transparent)}
pre.code.full{max-height:none}
.expand{margin-top:6px;font:inherit;font-weight:620;color:var(--ink);text-decoration:underline;text-underline-offset:3px;background:none;border:0;padding:2px 0;cursor:pointer}
pre.diff{white-space:pre;overflow-x:auto}
.list{margin:4px 0;padding-left:1.15em}
.list li{margin:3px 0;overflow-wrap:anywhere}
/* improvements */
.rec-group{margin-top:30px}
.rec-group>h3{display:flex;align-items:center;gap:10px;font-size:1.25rem;margin:0 0 12px}
.rec-group>h3 .ic{display:none}
.group-note{color:var(--ink-2);margin:-6px 0 12px}
.rec-list{list-style:none;margin:0;padding:0;background:var(--surface);overflow:hidden}
.g-first .rec-list{background:var(--mint)}
.rec+.rec{border-top:1px solid var(--rule)}
.rec summary{display:grid;grid-template-columns:34px minmax(0,1fr) auto 20px;gap:6px 14px;align-items:start;padding:16px 22px;transition:background-color .2s}
.rec summary:hover,.panel-d>summary:hover,.check summary:hover{background:var(--sunk)}
.rec-n{font:800 1.15rem/1.5 var(--display);font-variant-numeric:tabular-nums}
.rec-main{display:flex;flex-direction:column;align-items:flex-start;gap:2px;min-width:0}
.rec-act{font-weight:650;font-size:1.1rem;line-height:1.35}
.rec-why{color:var(--ink-2)}
.rec-side{display:flex;gap:6px;align-items:center;flex-wrap:wrap;justify-content:flex-end}
.rec-side .tone-accent{background:transparent;box-shadow:inset 0 0 0 1.5px var(--rule-strong)}
.rec-body{padding:0 22px 20px 70px}
.rec-text{max-width:48em}
.rec-meta{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:12px 28px;margin:14px 0 0;font-size:.95rem}
.rec-meta dt{color:var(--muted)}
.rec-meta dd{margin:2px 0 0}
.rec-states{list-style:none;margin:0;padding:0;display:flex;gap:6px;flex-wrap:wrap}
.rec-states li{font-size:.86rem;padding:1px 9px;border-radius:7px;border:1.5px dashed var(--rule-strong);color:var(--muted)}
.rec-states li.on{border-style:solid;border-color:var(--ink);color:var(--ink);font-weight:640}
/* evidence */
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,230px),1fr));gap:14px}
.tile{display:flex;justify-content:space-between;gap:10px;padding:18px 20px;background:var(--surface);min-width:0}
.tile-main{min-width:0;flex:1}
.t-domain{display:flex;align-items:center;gap:7px;font-weight:620;margin-bottom:8px}
.t-domain .lv{width:15px;height:15px}
.t-value{font-size:2.3rem;letter-spacing:-.035em;line-height:1.05;font-variant-numeric:tabular-nums}
.tile.tone-fail .t-value{color:var(--fail)}
.t-label{font-size:.85rem;color:var(--ink-2);margin-top:2px}
.t-sub{font-size:.8rem;color:var(--muted);margin-top:5px}
.t-sub.bad{color:var(--fail);font-weight:620}
.t-bar{margin-top:10px}
.t-note{font-size:.76rem;color:var(--warn);margin-top:4px}
.t-change{font-size:.78rem;color:var(--muted);margin-top:8px;padding-top:8px;border-top:1px dashed var(--rule)}
.dmark{font-size:.72rem;font-weight:680;padding:0 6px;border-radius:4px}
.dm-improved{color:var(--pass);background:color-mix(in srgb,var(--pass) 14%,transparent)}.dm-regressed{color:var(--fail);background:color-mix(in srgb,var(--fail) 14%,transparent)}
.dm-changed{color:var(--muted);background:var(--sunk)}.dm-unknown{color:var(--unknown);background:var(--sunk)}
.t-change.dm-improved,.t-change.dm-regressed,.t-change.dm-changed,.t-change.dm-unknown{background:none}
.panels-head{margin-top:34px}
.panels-d{margin-top:12px;background:var(--surface);overflow:hidden}
.panel-d+.panel-d{border-top:1px solid var(--rule)}
.panel-d>summary{display:flex;align-items:center;justify-content:space-between;gap:12px;padding:16px 22px;transition:background-color .2s}
.panel-d>summary:hover{background:color-mix(in srgb,var(--sunk) 55%,transparent)}
.pd-title{display:flex;align-items:baseline;flex-wrap:wrap;gap:2px 14px;min-width:0;flex:1}
.pd-title h3{font-size:1.08rem;margin:0;font-weight:640}
.pd-sum{color:var(--muted)}
.pd-body{padding:4px 22px 24px;font-size:.97rem}
.pd-body>.lead{margin:0 0 12px;font-size:.86rem}
.table-wrap{background:var(--surface);border:1px solid var(--rule);overflow:hidden;margin:0 0 12px}
table{border-collapse:collapse;width:100%;font-size:.84rem}
caption{text-align:left;font-size:.84rem;font-weight:660;color:var(--ink-2);padding:11px 14px 7px}
th,td{text-align:left;vertical-align:top;padding:8px 14px;border-top:1px solid var(--rule)}
thead th{font-size:.76rem;font-weight:660;color:var(--muted);background:var(--surface-2)}
tbody th{font-weight:520}
.num-col{text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums}
.m-name{display:block}
.m-id{display:block;font-size:.72rem;color:var(--faint)}
.th-note{display:block;font-size:.78rem;color:var(--muted);margin-top:3px;white-space:normal}
.dir{color:var(--muted)}
.origins{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,400px),1fr));gap:12px;margin-top:10px}
.origin{border:1px solid var(--rule);border-radius:var(--r);min-width:0;overflow:hidden}
.origin-head{display:flex;justify-content:space-between;align-items:center;margin:0;padding:9px 14px;border-bottom:1px solid var(--rule);font-size:.9rem;background:var(--surface-2)}
.origin-head .count{background:none;border:0;padding:0}
.check-list{list-style:none;margin:0;padding:0}
.check{border-top:1px solid var(--rule)}
.check:first-child{border-top:0}
.check summary{display:grid;grid-template-columns:auto minmax(0,1fr) auto auto;gap:10px;align-items:center;padding:8px 14px}
.check summary:hover{background:color-mix(in srgb,var(--sunk) 55%,transparent)}
.kind{font-size:.74rem;font-weight:660;padding:1px 7px;border-radius:6px;background:var(--accent-soft);color:var(--accent);white-space:nowrap}
.kind-unknown,.kind-custom{background:var(--sunk);color:var(--muted)}
.check-title{display:flex;flex-direction:column;min-width:0}
.check-name{font-weight:580;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.check-where{font-size:.8rem;color:var(--muted);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.gate{font-size:.8rem;color:var(--muted);white-space:nowrap}
.gate-blocking{color:var(--ink);font-weight:640}
.check-body{padding:2px 14px 12px}
.cmd{margin-top:10px}
.cmd-head{display:flex;align-items:center;gap:8px;font-size:.8rem;color:var(--muted);font-weight:640}
.cmd-head .copy{margin-left:auto}
.copy{font:inherit;font-size:.78rem;display:inline-flex;gap:5px;align-items:center;color:var(--muted);background:var(--surface);border:1px solid var(--rule-strong);border-radius:8px;padding:3px 9px;cursor:pointer;transition:color .15s ease,border-color .15s ease}
.copy:hover{color:var(--ink)}
.copy.done{color:var(--pass);border-color:var(--pass)}
.copy .ic{width:13px;height:13px}
code.wrap{white-space:pre-wrap}
.runs{list-style:none;margin:0;padding:0;display:grid;gap:10px}
.run,.artifact{border:1px solid var(--rule);border-radius:var(--r);padding:12px 14px;background:var(--surface-2)}
.run-head{display:flex;justify-content:space-between;gap:12px;align-items:center;flex-wrap:wrap}
.run-title{display:flex;gap:10px;align-items:baseline;flex-wrap:wrap}
.run-how{color:var(--muted);font-size:.86rem;margin-top:4px}
.matrix{list-style:none;margin:0;padding:0;display:flex;flex-wrap:wrap;gap:6px}
.checks-list{list-style:none;margin:8px 0 0;padding:0;display:grid;gap:5px;font-size:.84rem}
.checks-list li{display:flex;gap:8px;align-items:baseline;flex-wrap:wrap}
.cols{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,240px),1fr));gap:14px 24px;margin-bottom:12px}
.cols h4{font-size:.875rem;margin:0 0 4px}
.meta-row{display:flex;flex-wrap:wrap;gap:6px 18px;color:var(--muted);font-size:.86rem;margin-bottom:10px;align-items:center}
/* candidate */
.pillars{display:grid;gap:10px}
.pillar{background:var(--surface);overflow:hidden}
.pillar>summary{display:grid;grid-template-columns:118px minmax(0,1fr) auto 20px;gap:14px;align-items:center;padding:14px 18px 14px 22px}
.pillar>summary:hover{background:color-mix(in srgb,var(--sunk) 45%,transparent)}
.p-main{display:flex;flex-direction:column;gap:2px;min-width:0}
.p-name{font-size:1rem;margin:0;font-weight:660}
.p-reason{font-size:.89rem;color:var(--ink-2)}
.p-check{font-weight:620}
.pillar.st-pass .p-reason{color:var(--muted)}
.p-count{font-family:var(--mono);font-size:.8rem;color:var(--muted)}
.qlist{list-style:none;margin:0;padding:14px 22px 18px 154px;display:grid;gap:12px;border-top:1px solid var(--rule)}
.qrow{display:grid;grid-template-columns:110px minmax(0,1fr);gap:10px;align-items:start;margin-left:-118px}
.q-name{font-weight:620}
.q-sum{color:var(--ink-2);font-size:.91rem;margin-top:1px}
.q-main .tech{margin-top:4px}
.qrow.st-fail .q-name,.qrow.st-blocked .q-name{color:var(--fail)}
.changes{list-style:none;margin:0;padding:0;background:var(--surface);overflow:hidden}
.change+.change{border-top:1px solid var(--rule)}
.change summary{display:flex;align-items:center;gap:10px;padding:16px 22px;flex-wrap:wrap}
.change summary .chev{margin-left:auto}
.path{font-weight:620}
.change-body{padding:0 18px 16px}
/* delta */
.dcounts{list-style:none;margin:0;padding:0;display:flex;flex-wrap:wrap;background:var(--surface);border:1px solid var(--rule);overflow:hidden}
.dc{flex:1 1 140px;min-width:0}
.dc+.dc{border-left:1px solid var(--rule)}
.dc a{display:flex;flex-direction:column;gap:1px;padding:13px 16px;color:var(--ink-2);text-decoration:none;font-size:.84rem}
.dc a:hover{background:color-mix(in srgb,var(--sunk) 55%,transparent)}
.dc-n{font-size:2.6rem;letter-spacing:-.04em;line-height:1;color:var(--ink);font-variant-numeric:tabular-nums}
.dc-improved .dc-n{color:var(--pass)}.dc-regressed .dc-n{color:var(--fail)}
.dc.zero .dc-n{color:var(--faint)}
.dc-regressed:not(.zero){background:color-mix(in srgb,var(--fail) 9%,transparent)}
.dc-unknown:not(.zero){background:var(--sunk)}
.dgroup{margin-top:22px}
.dgroup>h3{display:flex;align-items:center;gap:10px;font-size:1rem;margin:0}
.dg-lead{color:var(--muted);font-size:.86rem;margin:2px 0 8px}
.dg-regressed>h3{color:var(--fail)}.dg-improved>h3{color:var(--pass)}
.drows{list-style:none;margin:0;padding:0;background:var(--surface);border:1px solid var(--rule);overflow:hidden}
.drow{display:grid;grid-template-columns:22px minmax(0,1fr) auto;gap:2px 14px;align-items:baseline;padding:10px 16px;border-top:1px solid var(--rule)}
.drow:first-child{border-top:0}
.d-glyph{font-family:var(--mono);font-weight:700;text-align:center;color:var(--muted)}
.d-improved .d-glyph{color:var(--pass)}.d-regressed .d-glyph{color:var(--fail)}
.d-regressed{background:color-mix(in srgb,var(--fail) 8%,transparent)}
.d-name .m-name{font-weight:580}
.d-vals{font-variant-numeric:tabular-nums;font-weight:680;white-space:nowrap}
.d-note{grid-column:2/-1;font-size:.84rem;color:var(--muted)}
.dg-unchanged>summary{display:flex;align-items:center;justify-content:space-between;padding:11px 16px;color:var(--ink-2);font-weight:580;background:var(--surface);border:1px solid var(--rule);border-radius:var(--r-lg)}
.dg-unchanged[open]>summary{border-radius:var(--r-lg) var(--r-lg) 0 0}
.dg-unchanged .drows{border-top:0;border-radius:0 0 var(--r-lg) var(--r-lg)}
.dg-unchanged .drow{color:var(--muted)}
/* technical details */
.prov{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:0;margin:0 0 12px;background:var(--surface);border:1px solid var(--rule);overflow:hidden}
.prov div{display:grid;grid-template-columns:auto minmax(0,1fr);grid-template-rows:auto auto;column-gap:12px;padding:14px 16px;border-top:1px solid var(--rule);border-left:1px solid var(--rule);min-width:0}
.prov div:nth-child(-n+3){border-top:0}.prov div:nth-child(3n+1){border-left:0}
.p-ic{grid-row:1/3;width:18px;height:18px;margin-top:4px}
.prov dt{font-size:.76rem;color:var(--muted);font-weight:620}
.prov dd{margin:2px 0 0;font-size:.92rem;font-weight:560;overflow-wrap:anywhere}
.prov-warn{margin:0 0 10px;padding:10px 14px;border-radius:var(--r);background:color-mix(in srgb,var(--warn) 12%,transparent);color:var(--ink);border:1px solid color-mix(in srgb,var(--warn) 38%,transparent);font-size:.9rem}
.arts{margin-top:12px}
.claim-groups{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:14px;align-items:start}
.claim-g{background:var(--surface);min-width:0}
.cg-observed{background:var(--mint)}.cg-not_evidenced{background:var(--hatch),var(--hatch-bg)}
.cg-not_evidenced>:is(summary,.cg-body){background:var(--hatch-bg);margin:8px;border-radius:12px}
.claim-g>summary{display:grid;grid-template-columns:minmax(0,1fr) 20px;gap:8px 12px;align-items:center;padding:13px 16px}
.cg-title{display:flex;align-items:center;gap:8px;font-weight:680}
.cg-title .lv{width:18px;height:18px}
.cd-index{grid-column:1/-1;grid-row:2;list-style:none;margin:0;padding:0;display:flex;flex-wrap:wrap;gap:4px 12px;font-size:.8rem;color:var(--muted)}
.cd-index li{display:flex;gap:5px;align-items:center}
.cd-index a{color:var(--ink-2);text-decoration:none}
.cd-index .count{background:none;border:0;padding:0}
.cg-body{padding:2px 16px 14px;border-top:1px solid var(--rule)}
.cd{padding-top:10px}
.cd-head{display:flex;align-items:center;gap:8px;font-size:.83rem;font-weight:660;color:var(--ink-2)}
.cd .list{font-size:.86rem}
.budget{list-style:none;margin:0;padding:0}
.budget-row{display:grid;grid-template-columns:auto minmax(110px,220px) minmax(0,1fr);gap:12px;align-items:baseline;padding:8px 0;border-top:1px solid var(--rule);font-size:.84rem}
.budget-reason{color:var(--muted)}
.more{margin:8px 0}
.footer{padding:34px var(--gut);background:#0c1a3a;color:#dce4ff;display:grid;gap:8px}
/* responsive */
@media (max-width:1180px){.ledger{grid-template-columns:repeat(3,minmax(0,1fr))}.steps{grid-template-columns:repeat(3,minmax(0,1fr))}.claim-groups{grid-template-columns:minmax(0,1fr)}
.topbar{flex-wrap:wrap}.controls{margin-left:auto}.sidenav{order:3;flex-basis:100%;overflow-x:auto;scrollbar-width:none}.nav-area{padding:5px 0}html{scroll-padding-top:120px}}
@media (max-width:860px){.split,.rail,.f-body{grid-template-columns:minmax(0,1fr)}.split{min-height:0}.ledger{grid-template-columns:repeat(2,minmax(0,1fr))}
.rail h2{grid-row:auto;padding:0}.rail>:not(h2){grid-column:1;padding-left:0}.rail>.btn{margin-left:0;padding:12px 18px}
.f-body{padding:4px 18px 22px}.prov{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media (max-width:560px){body{font-size:15.5px}.split{border-radius:20px}.ledger{gap:8px}.lrow{min-height:0;padding:14px}.l-ask{font-size:1.04rem}
.f-row{grid-template-columns:36px minmax(0,1fr) 20px;grid-template-areas:"num title chev" "why why why" "sev sev sev" "meta meta meta";padding:15px 16px;gap:6px 12px}.f-num{width:36px;height:36px}
.fl{flex-basis:100%;margin:0}.select{flex:1}.controls .select{flex:none}#findings-count{margin:0}
.steps{grid-template-columns:minmax(0,1fr)}.rec summary{grid-template-columns:26px minmax(0,1fr) 20px;padding:15px 16px}.rec-side{grid-row:2;grid-column:2;justify-content:flex-start}.rec-body{padding:0 16px 16px}
.qlist{padding-left:18px}.qrow{margin-left:0;grid-template-columns:minmax(0,1fr)}
.pillar>summary{grid-template-columns:minmax(0,1fr) auto 20px}.pillar>summary>.pill{grid-column:1/-1;justify-self:start}
.dcounts{display:grid;grid-template-columns:repeat(2,minmax(0,1fr))}.dc+.dc{border-left:0}
.prov{grid-template-columns:minmax(0,1fr)}.prov div{border-left:0!important}
table.responsive thead{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0,0,0,0)}
table.responsive tr{display:block;border-top:1px solid var(--rule);padding:6px 0}
table.responsive th,table.responsive td{display:block;border:0;padding:3px 12px;text-align:left}
table.responsive td[data-label]::before{content:attr(data-label);display:block;font-size:.74rem;color:var(--muted)}
.num-col{text-align:left}
.check summary{grid-template-columns:minmax(0,1fr) auto}.check summary .kind{grid-column:1/-1;justify-self:start}
.budget-row{grid-template-columns:minmax(0,1fr)}.kv{grid-template-columns:minmax(0,1fr)}.kv dt{margin-top:6px}
.drow{grid-template-columns:20px minmax(0,1fr)}.d-vals{grid-column:2}}
@media (prefers-reduced-motion: reduce){*,*::before,*::after{transition:none!important;animation:none!important;scroll-behavior:auto!important}}
.no-anim *{transition:none!important}
@media print{
@page{margin:14mm}
body{background:#fff;color:#000;font-size:11pt}
.topbar,.filters,.copy,.skip,.expand,.l-go,.btn,.chev{display:none!important}
.moves .lrow::after{display:none}
*{print-color-adjust:exact;-webkit-print-color-adjust:exact}main{padding:0;max-width:none}
.split,.lrow,.pillar,.tile,.fact,.rec,.claim-g,.prov,.rail{break-inside:avoid}
.area{padding-top:18px}
pre.code,pre.code.clamped{max-height:none;-webkit-mask-image:none;mask-image:none;overflow:visible}
a{color:inherit;text-decoration:none}
.footer{border:0}}
"""

_JS = r"""
(function(){
var root=document.documentElement,data={};
try{data=JSON.parse(document.getElementById('i18n').textContent)||{};}catch(e){}
var dict={'pt-BR':data['pt-BR']||{}},S=data.js||{};
function load(k){try{return localStorage.getItem(k);}catch(e){return null;}}
function save(k,v){try{localStorage.setItem(k,v);}catch(e){}}
var lang=root.getAttribute('data-rendered')||'en';
function str(k){return ((S[lang]||S.en||{})[k])||((S.en||{})[k])||k;}
var ATTRS=['aria-label','placeholder','title','data-label'];
function apply(next){lang=next;root.setAttribute('lang',lang);var d=dict[lang]||{};
 document.querySelectorAll('[data-i18n]').forEach(function(el){
  if(el.dataset.en===undefined)el.dataset.en=el.textContent;
  var t=lang==='en'?el.dataset.en:(d[el.dataset.i18n]||el.dataset.en);
  if(el.textContent!==t)el.textContent=t;});
 ATTRS.forEach(function(a){var store='en'+a.replace(/-/g,'');
  document.querySelectorAll('[data-i18n-'+a+']').forEach(function(el){
   if(el.dataset[store]===undefined)el.dataset[store]=el.getAttribute(a)||'';
   var key=el.getAttribute('data-i18n-'+a);el.setAttribute(a,lang==='en'?el.dataset[store]:(d[key]||el.dataset[store]));});});
 var s=document.getElementById('lang');if(s)s.value=lang;localTimes();counts();expanders();}
function localTimes(){document.querySelectorAll('time[data-local]').forEach(function(t){
 var dt=new Date(t.getAttribute('datetime'));if(isNaN(dt))return;
 try{t.textContent=new Intl.DateTimeFormat(lang,{dateStyle:'medium',timeStyle:'short'}).format(dt)+' ('+str('local')+')';}catch(e){return;}
 t.title=t.getAttribute('datetime');});}
var saved=load('assertiva.lang'),nav=(navigator.language||'').toLowerCase();
var initial=saved==='pt-BR'||saved==='en'?saved:(nav.indexOf('pt')===0?'pt-BR':lang);
var sel=document.getElementById('lang');
if(sel)sel.addEventListener('change',function(){save('assertiva.lang',sel.value);apply(sel.value);});
var btn=document.getElementById('theme');
function dark(){var t=root.getAttribute('data-theme');return t?t==='dark':matchMedia('(prefers-color-scheme: dark)').matches;}
function sync(){if(btn)btn.setAttribute('aria-pressed',String(dark()));}
/* a change of state the reader asked for is shown as one movement, where the browser can and motion is welcome */
var calm=matchMedia('(prefers-reduced-motion: reduce)');
function moving(change,origin){if(!document.startViewTransition||calm.matches)return change();
 var t=document.startViewTransition(change);
 if(origin)t.ready.then(function(){var b=origin.getBoundingClientRect(),at=(b.left+b.width/2)+'px '+(b.top+b.height/2)+'px';
  root.animate({clipPath:['circle(0 at '+at+')','circle(150vmax at '+at+')']},{duration:650,easing:'cubic-bezier(.6,0,.15,1)',pseudoElement:'::view-transition-new(root)'});},function(){});}
var savedTheme=load('assertiva.theme');if(savedTheme==='dark'||savedTheme==='light')root.setAttribute('data-theme',savedTheme);
if(btn)btn.addEventListener('click',function(){var next=dark()?'light':'dark';save('assertiva.theme',next);
 moving(function(){root.setAttribute('data-theme',next);sync();},btn);});
sync();
/* findings filters, mirrored in the URL */
var F={sev:document.getElementById('sev'),cat:document.getElementById('cat'),q:document.getElementById('q')},clear=document.getElementById('clear-filters');
function counts(){var c=document.getElementById('findings-count');if(!c)return;var shown=document.querySelectorAll('.finding:not([hidden])').length,all=document.querySelectorAll('.finding').length;
 c.textContent=str('count').replace('{a}',shown).replace('{b}',all);var em=document.getElementById('findings-empty');if(em)em.hidden=shown>0;}
function filter(push){var s=(F.sev||{}).value||'',c=(F.cat||{}).value||'',q=((F.q||{}).value||'').toLowerCase();
 document.querySelectorAll('.finding').forEach(function(e){e.hidden=!!((s&&e.dataset.severity!==s)||(c&&e.dataset.category!==c)||(q&&e.textContent.toLowerCase().indexOf(q)<0));});
 if(clear)clear.hidden=!(s||c||q);counts();
 if(push){try{var p=new URLSearchParams();if(s)p.set('sev',s);if(c)p.set('cat',c);if(q)p.set('q',q);var qs=p.toString();history.replaceState(null,'',(qs?'?'+qs:location.pathname)+location.hash);}catch(e){}}}
['sev','cat','q'].forEach(function(i){F[i]&&F[i].addEventListener('input',function(){if(i==='q')filter(true);else moving(function(){filter(true);});});});
if(clear)clear.addEventListener('click',function(){['sev','cat','q'].forEach(function(i){if(F[i])F[i].value='';});filter(true);F.q&&F.q.focus();});
var rows=document.querySelectorAll('.finding');if(rows.length<=40)rows.forEach(function(e,i){e.style.viewTransitionName='finding-'+i;});
try{var P=new URLSearchParams(location.search);['sev','cat','q'].forEach(function(i){if(F[i]&&P.get(i))F[i].value=P.get(i);});if(P.toString())filter(false);}catch(e){}
var k=document.getElementById('kind');k&&k.addEventListener('input',function(){
 document.querySelectorAll('.check[data-kind]').forEach(function(t){t.hidden=!!k.value&&t.dataset.kind!==k.value;});
 document.querySelectorAll('.origin').forEach(function(o){o.hidden=!o.querySelector('.check:not([hidden])');});});
/* deep links open the collapsed detail they point to */
function reveal(){var id=decodeURIComponent(location.hash.slice(1));if(!id)return;var el=document.getElementById(id);if(!el)return;
 var opened=false;for(var n=el;n;n=n.parentElement){if(n.tagName==='DETAILS'&&!n.open){n.open=true;opened=true;}}
 if(opened&&el.scrollIntoView)el.scrollIntoView({block:'start'});}
window.addEventListener('hashchange',reveal);reveal();
/* bounded raw blocks */
function expanders(){document.querySelectorAll('pre.code').forEach(function(pre){
 var b=pre.nextElementSibling&&pre.nextElementSibling.classList.contains('expand')?pre.nextElementSibling:null;
 if(!b){if(pre.scrollHeight<=260||pre.classList.contains('diff'))return;b=document.createElement('button');b.type='button';b.className='expand';
  pre.classList.add('clamped');pre.after(b);b.addEventListener('click',function(){var full=pre.classList.toggle('full');pre.classList.toggle('clamped',!full);
   b.setAttribute('aria-expanded',String(full));b.textContent=str(full?'collapse':'show_full');});b.setAttribute('aria-expanded','false');}
 b.textContent=str(pre.classList.contains('full')?'collapse':'show_full');});}
document.addEventListener('toggle',function(ev){if(ev.target.open)expanders();},true);
/* active section */
root.classList.add('no-anim');requestAnimationFrame(function(){requestAnimationFrame(function(){root.classList.remove('no-anim');});});
var areas=[].slice.call(document.querySelectorAll('main .area')),links={};
document.querySelectorAll('.sidenav [data-area]').forEach(function(li){links[li.getAttribute('data-area')]=li;});
function mark(id){Object.keys(links).forEach(function(a){var li=links[a],on=a===id;li.classList.toggle('active',on);var link=li.querySelector('.nav-area');
 if(on){link.setAttribute('aria-current','location');var bar=li.closest('.sidenav');if(bar&&bar.scrollWidth>bar.clientWidth){var r=li.getBoundingClientRect(),b=bar.getBoundingClientRect();if(r.left<b.left||r.right>b.right)bar.scrollLeft+=r.left-b.left-16;}}
 else link.removeAttribute('aria-current');});}
function current(){var best=areas[0],line=window.innerHeight*0.3;areas.forEach(function(a){if(a.getBoundingClientRect().top<=line)best=a;});if(best)mark(best.id);}
var ticking=false;window.addEventListener('scroll',function(){if(!ticking){ticking=true;requestAnimationFrame(function(){ticking=false;current();});}},{passive:true});
current();
/* the map: everything looks green until each area shows what is known about it (once, on first sight) */
var map=document.querySelector('.ledger');
if(map&&!calm.matches&&'IntersectionObserver' in window){[].forEach.call(map.children,function(li,i){li.style.setProperty('--i',i);});root.classList.add('moves');
 new IntersectionObserver(function(all,self){if(all.some(function(x){return x.isIntersecting;})){map.classList.add('seen');self.disconnect();}},{threshold:.3}).observe(map);}
/* copy */
var live=document.getElementById('live');
document.addEventListener('click',function(ev){var b=ev.target.closest&&ev.target.closest('.copy');if(!b)return;
 var pre=b.closest('.cmd').querySelector('pre');var text=pre?pre.textContent:'';
 function done(){if(live)live.textContent=str('copied');b.classList.add('done');setTimeout(function(){b.classList.remove('done');},1500);}
 if(navigator.clipboard&&navigator.clipboard.writeText){navigator.clipboard.writeText(text).then(done,function(){});}
 else{var rg=document.createRange();rg.selectNodeContents(pre);var s=getSelection();s.removeAllRanges();s.addRange(rg);try{document.execCommand('copy');done();}catch(e){}}});
/* print: every collapsed detail is part of the audit record */
var reopened=[];
window.addEventListener('beforeprint',function(){reopened=[].slice.call(document.querySelectorAll('details:not([open])'));reopened.forEach(function(d){d.open=true;});});
window.addEventListener('afterprint',function(){reopened.forEach(function(d){d.open=false;});reopened=[];});
if(initial!==lang)apply(initial);else{localTimes();counts();expanders();}
})();
"""
