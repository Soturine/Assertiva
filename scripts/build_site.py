#!/usr/bin/env python3
"""Build the public page (site/) from this repository, in Portuguese and English.

    python scripts/build_site.py OUT

Nothing on the page is typed by hand twice: the version, the releases, the stacks and the counts are read from the
repository, and every result shown is produced here, now. The example service (examples/api-false-green) is run clean and
with each fault of tests/test_api_false_green.py planted; Assertiva audits it, and one whole `improve` runs on a copy. The
published report is that audit's own page. `.github/workflows/pages.yml` runs this on every push to main, so the page
follows the repository. If a result stops matching what the page says about it, the build fails and the last page stays.

In the template, `[[português||English]]` is a text in both languages and `{{name}}` a value built here.
"""

from __future__ import annotations

import ast
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from concurrent.futures import ProcessPoolExecutor
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site"
REPO = "https://github.com/Soturine/Assertiva"
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

e = html.escape


def bi(pt: str, en: str) -> str:
    return f"[[{pt}||{en}]]"


# --- the example, run for real -------------------------------------------------------------------

_SCENARIO = """
import json, sys
sys.path.insert(0, ".")
sys.dont_write_bytecode = True
from tests.test_transfers import balance, pay
from bank.app import serve
server, base = serve()
statuses = [pay(base, **request)[0] for request in json.loads(sys.argv[1])]
print(json.dumps({"statuses": statuses, "a": balance(base, "a"), "b": balance(base, "b")}))
server.shutdown()
"""

# What each scenario asks the service, in the example's own terms (accounts a and b, opening balances 100 and 0). The
# words are ours; the answers, balances and test outcomes are measured.
SCENARIOS = [
    {"id": "clean", "requests": [{}], "test": "test_transfer_moves_the_amount", "weak": "test_transfer_is_accepted",
     "label": ("Código correto", "Correct code"), "story": ("Ana envia 30 para Bruno.", "Ana sends 30 to Bruno."),
     "end": ("Os 30 chegaram.", "The 30 arrived.")},
    {"id": "persistence", "requests": [{}], "weak": "test_transfer_is_accepted",
     "label": ("Aceita, mas não transfere", "Accepts, but never transfers"), "story": ("Ana envia 30 para Bruno.", "Ana sends 30 to Bruno."),
     "end": ("O sistema respondeu que deu certo. Nada mudou.", "The system said it worked. Nothing moved.")},
    {"id": "amount", "requests": [{}], "weak": "test_transfer_is_accepted",
     "label": ("Credita o dobro", "Credits twice the amount"), "story": ("Ana envia 30 para Bruno.", "Ana sends 30 to Bruno."),
     "end": ("Saíram 30, entraram 60.", "30 left, 60 arrived.")},
    {"id": "authorization", "requests": [{"owner": "b"}], "weak": "test_transfer_is_accepted",
     "label": ("Não confere quem pediu", "Never checks who is asking"), "story": ("Bruno pede para tirar 30 da conta da Ana.", "Bruno asks to take 30 from Ana’s account."),
     "end": ("O sistema deixou.", "The system let him.")},
    {"id": "idempotency", "requests": [{"key": "k-1"}, {"key": "k-1"}], "weak": "test_transfer_is_accepted",
     "label": ("Paga duas vezes", "Pays twice"), "story": ("O mesmo envio de 30 chega repetido.", "The same transfer of 30 arrives twice."),
     "end": ("Cobrou as duas.", "It charged both.")},
    {"id": "rejection_state", "requests": [{"amount": "500"}], "weak": "test_an_overdraft_is_refused",
     "label": ("Recusa, mas debita", "Refuses, but debits"), "story": ("Ana tenta enviar 500 sem ter saldo.", "Ana tries to send 500 she does not have."),
     "end": ("O envio foi recusado e o saldo sumiu.", "The transfer was refused and the balance is gone.")},
]


def _plain_environment(home: Path) -> None:
    """Only what a run needs: the published report must not name this machine's variables, whoever builds it."""
    keep = {"PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "COMSPEC", "TEMP", "TMP", "TMPDIR", "HOME", "USERPROFILE", "LANG"}
    for name in [n for n in os.environ if n.upper() not in keep]:
        del os.environ[name]
    os.environ.update(ASSERTIVA_HOME=str(home), USERNAME="you", USER="you")


def _hide(text: str, names: dict[str, str]) -> str:
    """Replace each real path, in every form a report writes it (native, posix, JSON, HTML), with a short name."""
    for real, shown in names.items():
        forms = {form for path in (real, str(Path(real).resolve())) for form in (path, path.replace("\\", "/"))}
        forms |= {json.dumps(form)[1:-1] for form in forms}
        for form in sorted(forms | {e(form) for form in forms}, key=len, reverse=True):
            text = text.replace(form, shown)
    return text


def _last_check(source: str, test: str) -> str:
    """The last line the test checks, as written (`assert balance(self.base, "b") == "30"`)."""
    node = next(n for n in ast.walk(ast.parse(source)) if isinstance(n, ast.FunctionDef) and n.name == test)
    return ast.get_source_segment(source, [n for n in node.body if isinstance(n, ast.Assert)][-1]).replace("self.base, ", "")


def run_scenario(work: Path, scenario: dict) -> dict:
    """One scenario, in a process of its own: the audit's outcomes, and the balances with and without the fault."""
    import test_api_false_green as example

    from assertiva.audit import run_audit

    _plain_environment(work / f"home-{scenario['id']}")
    source = (example.EXAMPLE / "tests" / "test_transfers.py").read_text(encoding="utf-8")
    planted = scenario["id"] if scenario["id"] in example.FAULTS else None
    clean = example._copy(work, f"{scenario['id']}-clean")
    root = example._copy(work, planted, fault=planted) if planted else clean
    strong = example.FAULTS[planted][2] if planted else scenario["test"]
    outcomes = example._outcomes(run_audit(root, execute=True, python=sys.executable))

    def play(where: Path) -> dict:
        done = subprocess.run([sys.executable, "-c", _SCENARIO, json.dumps(scenario["requests"])], cwd=where, check=True, capture_output=True, text=True)
        return json.loads(done.stdout)

    seen, expected = play(root), play(clean)
    # the page says exactly this; if it stops being true, there is no page
    assert outcomes[scenario["weak"]] == "PASSED", (scenario["id"], outcomes)
    assert outcomes[strong] == ("FAILED" if planted else "PASSED"), (scenario["id"], outcomes)
    assert (seen == expected) is (planted is None), (scenario["id"], seen, expected)
    return {**{k: scenario[k] for k in ("id", "label", "story", "end")}, "amount": scenario["requests"][0].get("amount", "30"),
            "status": seen["statuses"][-1], "seen": [int(seen["a"]), int(seen["b"])], "expected": [int(expected["a"]), int(expected["b"])],
            "weak": {"name": scenario["weak"], "check": _last_check(source, scenario["weak"])},
            "strong": {"name": strong, "check": _last_check(source, strong), "passed": planted is None},
            "passed": sum(v == "PASSED" for v in outcomes.values()), "total": len(outcomes)}


# --- the command line, run for real ----------------------------------------------------------------

_NEW_TEST = '''import unittest

from bank.app import serve
from tests.test_transfers import call, pay


class ReceiptTests(unittest.TestCase):
    def test_the_receipt_says_what_was_sent(self):
        server, base = serve()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        _, created = pay(base)
        status, receipt = call(base, "GET", f"/transfers/{created['id']}")
        assert status == 200
        assert (receipt["from"], receipt["to"], receipt["amount"]) == ("a", "b", "30")
'''


def run_cli(work: Path) -> tuple[dict, dict]:
    """The four steps on a copy of the example: what the user types and what the engine answers, shortened to its first
    lines; and the full report of the second step."""
    from assertiva import cli
    from contextlib import redirect_stdout
    from io import StringIO

    _plain_environment(work / "home")
    project = work / "transfers"
    shutil.copytree(ROOT / "examples" / "api-false-green", project, ignore=shutil.ignore_patterns("__pycache__"))

    def run(*args: str) -> str:
        out = StringIO()
        with redirect_stdout(out):
            code = cli.main([args[0], str(project), *args[1:]])
        assert code == 0, (args, code, out.getvalue())
        return out.getvalue()

    python = ("--python", sys.executable)
    steps = {"read": run("audit"), "run": run("audit", "--execute", *python)}
    report = max((Path(os.environ["ASSERTIVA_HOME"]) / "reports").rglob("audit.json"), key=lambda p: p.stat().st_mtime)
    audit = json.loads(report.read_text(encoding="utf-8"))
    steps["improve"] = first = run("improve", *python)
    candidate = Path(re.search(r"Write candidate changes in: (.+)", first).group(1).strip())
    (candidate / "tests" / "test_receipt.py").write_text(_NEW_TEST, encoding="utf-8")
    steps["qualify"] = run("improve", *python)
    assert not (project / "tests" / "test_receipt.py").exists()  # still only a candidate
    steps["approve"] = run("improve", "--approve", "tests/test_receipt.py", *python)
    assert (project / "tests" / "test_receipt.py").is_file()
    return {name: _shorten(text, {str(candidate): "~/candidate", str(project): "transfers", os.environ["ASSERTIVA_HOME"]: "~/.assertiva"})
            for name, text in steps.items()}, audit


def _shorten(text: str, names: dict[str, str]) -> list[str]:
    text = _hide(text, names)
    lines = [re.sub(r"~/\.assertiva\S*[\\/](\w+\.html)", r"~/.assertiva/\1", line) for line in text.splitlines()]
    return [line for i, line in enumerate(lines) if line.strip() and line not in lines[:i]]


# --- what the repository says about itself ------------------------------------------------------------

def releases() -> list[dict]:
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    found = re.findall(r"^## \[(\d+\.\d+\.\d+)\] — (\d{4}-\d{2}-\d{2})(?: — (.+))?$", text, re.M)
    return [{"version": v, "date": d, "title": re.sub(r"\s*\(.*\)$", "", t)} for v, d, t in found]


_LEVEL = {  # README's word for how far the support goes -> (class, pt, en)
    "SUPPORTED": ("runs", "Executa", "Runs it"), "IMPORT_ONLY": ("reads", "Lê o resultado", "Reads the results"),
    "DECLARED": ("reads", "Lê a configuração", "Reads the configuration"), "AGENT_EXTERNAL": ("agent", "Pelo agente", "Through the agent"),
    "NAMED": ("none", "Aponta os testes, não roda", "Names the tests, does not run them"),
    "UNKNOWN": ("none", "Só resultados importados", "Imported results only"), "NOT_IMPLEMENTED": ("none", "Ainda não", "Not yet"),
}
_ROW_PT = {  # rows whose README wording is not just names; a new row shows in English until it is added here
    "Python: pytest, unittest, Django (runs, code identity, installed-wheel tests)": "Python: pytest, unittest e Django (execução, identidade do código e testes no pacote instalado)",
    "Python mutation (Cosmic Ray, including --mutate-tests)": "Mutação em Python (Cosmic Ray, com escolha de testes)",
    "JVM: Maven (Surefire/Failsafe), PIT via Maven; Gradle (Kotlin/Java/Android local tests)": "JVM: Maven (Surefire/Failsafe), PIT pelo Maven e Gradle (Kotlin, Java e testes locais de Android)",
    "PIT through Gradle": "PIT pelo Gradle",
    "Mutation in C# (Stryker.NET), Rust (cargo-mutants) and PHP (Infection), run by the engine": "Mutação em C# (Stryker.NET), Rust (cargo-mutants) e PHP (Infection), rodada pelo motor",
    "JUnit XML, TRX, CTRF, Allure, mutation reports, coverage reports, Pact, axe-core": "JUnit XML, TRX, CTRF, Allure, relatórios de mutação e de cobertura, Pact e axe-core",
    "CI providers (GitHub Actions, GitLab, Azure Pipelines, Jenkins), pre-commit, package scripts": "CI (GitHub Actions, GitLab, Azure Pipelines, Jenkins), pre-commit e scripts do package.json",
    "Go: go test in every module, tests read, change-based selection, race detector and fuzzing on request, Gremlins, preparation with consent": "Go: go test em cada módulo, leitura dos testes, seleção por mudança, detector de corridas e fuzzing quando pedidos, Gremlins e preparação com consentimento",
    ".NET: dotnet test (xUnit, NUnit, MSTest), C# tests read, change-based selection by test project, TRX imported": ".NET: dotnet test (xUnit, NUnit e MSTest), leitura dos testes C#, seleção por mudança por projeto de teste e importação de TRX",
    "Rust: cargo test, tests read, change-based selection by package": "Rust: cargo test, leitura dos testes e seleção por mudança por pacote",
    "C and C++ (CTest), PHP (PHPUnit), Ruby (RSpec), and what their tests check": "C e C++ (CTest), PHP (PHPUnit) e Ruby (RSpec), e o que os testes deles verificam",
    "Pest, Minitest, Elixir (ExUnit), Dart and Flutter, Swift packages, Scala (sbt)": "Pest, Minitest, Elixir (ExUnit), Dart e Flutter, pacotes Swift e Scala (sbt)",
    "Shell, Erlang, Haskell, Clojure, R, Julia, Perl, PowerShell and others": "Shell, Erlang, Haskell, Clojure, R, Julia, Perl, PowerShell e outros",
    "Lua: Busted runs; Busted, plenary and LuaUnit tests read": "Lua: Busted, e leitura dos testes de Busted, plenary e LuaUnit",
    "Any other tool, run by the agent and brought in with a receipt": "Qualquer outra ferramenta, rodada pelo agente e registrada no relatório",
}


def stacks() -> str:
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    table = text[text.index("### Capabilities and what was executed"):]
    rows = re.findall(r"^\| (.+?) \| (.+?) \| .*\|$", table[:table.index("Contract changes since")], re.M)[1:]
    rows = [(re.sub(r"[`*]|\s*\(\d[\d.]*\)", "", name), level) for name, level in rows if not name.startswith("---")]
    assert len(rows) >= 6, rows
    out = []
    for name, level in rows:
        kind, pt, en = _LEVEL[level.split()[0]]
        out.append(f'<li class="stack stack-{kind}" data-find="{e(name.lower())}"><span class="stack-name">{bi(e(_ROW_PT.get(name, name)), e(name))}</span>'
                   f'<span class="stack-level">{bi(pt, en)}</span></li>')
    return "\n".join(out)


def counts() -> dict[str, int]:
    import assertiva.adapters as adapters
    from assertiva.report_i18n import FINDINGS

    tests = sum(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name.startswith("test")
                for p in (ROOT / "tests").glob("test_*.py") for n in ast.walk(ast.parse(p.read_text(encoding="utf-8"))))
    modules = [p for p in Path(adapters.__file__).parent.glob("*.py") if not p.name.startswith("_")]
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    return {"tests": tests, "adapters": len(modules), "codes": len(FINDINGS), "releases": len(releases()), "dependencies": len(project["dependencies"])}


def _git(*args: str) -> str:
    done = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)
    return done.stdout.strip()


# --- fragments -----------------------------------------------------------------------------------------

def _day(iso: str) -> str:
    d = date.fromisoformat(iso)
    pt = "jan fev mar abr mai jun jul ago set out nov dez".split()[d.month - 1]
    return bi(f"{d.day} de {pt} de {d.year}", f"{d:%b} {d.day}, {d.year}")


def fault_options(demo: list[dict]) -> str:
    return "\n".join(f'<label class="fault"><input type="radio" name="fault" value="{s["id"]}"{" checked" if s["id"] == "clean" else ""}>'
                     f'<span>{bi(*map(e, s["label"]))}</span></label>' for s in demo)


def finding_rows(audit: dict) -> str:
    from assertiva.report_i18n import FINDINGS

    seen: dict[str, dict] = {}
    for f in audit["findings"]:
        seen.setdefault(f["code"], {"n": 0, "severity": f["severity"]})["n"] += 1
    out = []
    for code, info in seen.items():
        pt, en = FINDINGS[code]["title"][1], FINDINGS[code]["title"][0]
        times = f' <b class="times">×{info["n"]}</b>' if info["n"] > 1 else ""
        out.append(f'<li class="find find-{e(info["severity"])}">{bi(e(pt), e(en))}{times}</li>')
    return "\n".join(out)


def terminal(steps: dict[str, list[str]]) -> str:
    typed = {"read": "assertiva audit transfers", "run": "assertiva audit transfers --execute", "improve": "assertiva improve transfers",
             "qualify": "assertiva improve transfers", "approve": "assertiva improve transfers --approve tests/test_receipt.py"}
    out = []
    for name, lines in steps.items():
        body = "\n".join(e(line) for line in lines[:9]) + (f"\n… +{len(lines) - 9}" if len(lines) > 9 else "")
        out.append(f'<div class="term-page" data-step="{name}"><p class="term-cmd"><span aria-hidden="true">$ </span><span class="typed">{e(typed[name])}</span></p>'
                   f'<pre class="term-out" lang="en">{body}</pre></div>')
    return "\n".join(out)


def timeline(items: list[dict]) -> str:
    return "\n".join(f'<li><a href="{REPO}/releases/tag/v{r["version"]}"><b>{r["version"]}</b><span lang="en">{e(r["title"])}</span>'
                     f'<time datetime="{r["date"]}">{_day(r["date"])}</time></a></li>' for r in items)


def pick(text: str, language: int) -> str:
    return re.sub(r"\[\[(.*?)\|\|(.*?)\]\]", lambda m: m.group(1 + language), text, flags=re.S)


def build(out: Path) -> None:
    from assertiva import __version__
    from assertiva.report_html import render_html

    with tempfile.TemporaryDirectory(prefix="assertiva-site-") as tmp:
        work = Path(tmp).resolve()
        with ProcessPoolExecutor(max_workers=min(4, os.cpu_count() or 1)) as pool:  # each run has its own copy and home
            cli_run = pool.submit(run_cli, work)
            demo = list(pool.map(run_scenario, [work] * len(SCENARIOS), SCENARIOS))
            steps, audit = cli_run.result()
        names = {str(work): "~", sys.executable: "python", str(ROOT): "assertiva", str(Path.home()): "~"}
        reports = [_hide(render_html(audit, lang=lang), names) for lang in ("pt-BR", "en")]
        assert not any(real in page for page in reports for real in (work.name, str(Path.home()), Path.home().as_posix()))

    known, clean = releases(), demo[0]
    weak = sum(f["code"] in ("WEAK_ORACLE_SIGNAL", "ERROR_STATUS_ONLY_SIGNAL") for f in audit["findings"])
    assert weak and any(f["code"] == "API_OPERATION_NOT_EXERCISED" for f in audit["findings"])
    sha = os.environ.get("GITHUB_SHA") or _git("rev-parse", "HEAD")
    now = datetime.now(timezone.utc)
    values = {
        "version": __version__, "release_date": _day(next(r["date"] for r in known if r["version"] == __version__)),
        "faults": fault_options(demo), "demo_json": json.dumps(demo, ensure_ascii=False).replace("</", "<\\/"),
        "passed": str(clean["passed"]), "total": str(clean["total"]), "dots": "." * clean["total"], "findings": finding_rows(audit),
        "terminal": terminal(steps), "stacks": stacks(), "timeline": timeline(known[:10]), "sha": sha[:7], "sha_full": sha,
        "built": _day(now.date().isoformat()), "repo": REPO, "year": str(now.year),
        **{f"n_{k}": str(v) for k, v in counts().items()},
    }
    template = (SITE / "index.template.html").read_text(encoding="utf-8")

    shutil.rmtree(out, ignore_errors=True)
    for language, folder in enumerate((out, out / "en")):
        # the template's language first, then the values (also bilingual), so a date can sit inside a sentence
        text = re.sub(r"\{\{(\w+)\}\}", lambda m: pick(values[m.group(1)], language), pick(template, language))
        assert "[[" not in re.sub(r"<script.*?</script>", "", text, flags=re.S), "a bilingual text was not resolved"
        report = folder / ("report" if language else "relatorio")
        report.mkdir(parents=True)
        (folder / "index.html").write_text(text, encoding="utf-8")
        (report / "index.html").write_text(reports[language], encoding="utf-8")
    for name in ("site.css", "site.js", "favicon.svg", "og.png"):
        shutil.copy2(SITE / name, out / name)
    shutil.copytree(SITE / "fonts", out / "fonts")
    (out / ".nojekyll").write_text("", encoding="utf-8")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__.split("\n\n")[1].strip())
    build(Path(sys.argv[1]).resolve())
    print(f"site built in {sys.argv[1]}")
