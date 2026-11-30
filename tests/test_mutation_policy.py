"""PR #14 mutation execution policy (AXF-FTD-02, AXF-DV-01, DG-0101-12): no fixed mutant ceiling. Failing before
(1.1.0 at 8ff4048): any target planning more than 300 mutants was refused at ``stage: budget`` whatever was authorized.
The planned work is now estimated, then run when authorized, or shaped by a declared scope, sample or budget; what is
not run stays visible, and nothing shrinks a denominator silently."""

from __future__ import annotations

import os
import subprocess
import sys

import pytest

from assertiva import mutation_policy as mp
from assertiva.adapters.mutation import run_mutation_tool
from assertiva.models import MutantStatus as S
from assertiva.mutation_accounting import accounting, not_comparable

from conftest import write

CALC = ("def price(qty, unit, member):\n"
        "    total = qty * unit\n"
        "    if member and qty >= 10:\n"
        "        total = total - total // 10\n"
        "    return total\n\n\n"
        "def label(total):\n"
        "    if total > 100:\n"
        "        return 'large'\n"
        "    return 'small'\n")
TESTS = ("import unittest\nfrom calc import label, price\n\n"
         "class T(unittest.TestCase):\n"
         "    def test_price(self):\n        self.assertEqual(price(2, 5, False), 10)\n"
         "    def test_discount(self):\n        self.assertEqual(price(10, 10, True), 90)\n"
         "    def test_no_discount_below_ten(self):\n        self.assertEqual(price(9, 10, True), 90)\n"
         "    def test_label(self):\n        self.assertEqual(label(101), 'large')\n        self.assertEqual(label(100), 'small')\n")


def project(root):
    write(root / "calc.py", CALC)
    write(root / "tests" / "test_calc.py", TESTS)
    write(root / ".assertiva.toml", '[tests]\nrunners = ["unittest"]\n')
    return root


def big(root):
    """The PR #14 synthetic module (make_big.py): one function that plans 7082 Cosmic Ray mutants."""
    lines = ["def score(a, b, c):", "    total = 0"]
    for i in range(60):
        lines += [f"    if a + {i} > b - {i} and c * {i} >= {i} // 2:", f"        total += a * {i} - b + c % {i + 1}"]
    lines.append("    return total")
    write(root / "big.py", "\n".join(lines) + "\n")
    write(root / "tests" / "test_big.py", "import unittest\nfrom big import score\n\nclass T(unittest.TestCase):\n"
                                           "    def test_score(self):\n        self.assertIsInstance(score(1, 2, 3), int)\n")
    write(root / ".assertiva.toml", '[tests]\nrunners = ["unittest"]\n')
    return root


def _python():
    python = os.environ.get("ASSERTIVA_MUTATION_PYTHON") or sys.executable
    if subprocess.run([python, "-c", "import cosmic_ray"], capture_output=True).returncode != 0:
        if os.environ.get("ASSERTIVA_REQUIRE_MUTATION"):
            pytest.fail("needs an interpreter with cosmic-ray (this one, or ASSERTIVA_MUTATION_PYTHON)")
        pytest.skip("needs an interpreter with cosmic-ray (this one, or ASSERTIVA_MUTATION_PYTHON)")
    return python


def policy(**kw):
    return mp.Policy.from_options(**kw)


def outcomes(run):
    return {m.mutant_id: m.status for m in run.mutants}


# --- policy parsing and pure decisions -----------------------------------------------------------------------------------

def test_options_are_parsed_or_refused_with_the_reason():
    p = policy(scopes=["lines=calc.py:3-4,9", "function=calc.py:price", "changed-since=HEAD~1"], sample="10%", seed=3,
               budget="time=90s,mutants=50,workers=2,memory=1GiB", authorize="full")
    assert [s.rule for s in p.scopes] == ["lines calc.py:3-4,9", "function calc.py:price", "changed-since HEAD~1"]
    assert (p.budget.time_s, p.budget.mutants, p.budget.workers, p.budget.memory_mb) == (90, 50, 2, 1024)
    for bad in ({"sample": "10%"}, {"budget": "cpu=2"}, {"budget": "time=soon"}, {"scopes": ["lines=calc.py:9-3x"]},
                {"authorize": "yes"}, {"session": "../x"}):
        with pytest.raises(mp.PolicyError):
            policy(**bad)
    assert policy().is_default()


def test_authorization_is_a_stop_after_planning_never_a_smaller_run():
    assert mp.authorization(policy(), 10)["decision"] == "AUTHORIZED"
    stop = mp.authorization(policy(), mp.AUTHORIZATION_THRESHOLD_S + 1)
    assert stop["decision"] == "REQUIRES_AUTHORIZATION" and any("authorize full" in o for o in stop["options"])
    assert mp.authorization(policy(authorize="full"), 10 ** 9)["limit"] == "none"
    assert mp.authorization(policy(budget="time=1h"), 10 ** 9)["by"] == "budget"
    assert mp.authorization(policy(plan_only=True), 1)["decision"] == "PLAN_ONLY"


def test_q4_a_seeded_sample_is_reproducible_and_declared():
    ids = [f"m{i}" for i in range(200)]
    a, design = mp.draw_sample(ids, "10%", 42)
    assert a == mp.draw_sample(list(reversed(ids)), "10%", 42)[0] and len(a) == 20
    assert design == {"method": "uniform_seeded", "seed": 42, "requested": "10%", "size": 20, "of": 200, "fraction": 0.1}
    assert a != mp.draw_sample(ids, "10%", 43)[0]


def test_q8_shards_cover_the_plan_once_and_a_missing_shard_stays_not_run():
    ids = [f"m{i}" for i in range(10)]
    parts = mp.shards(ids, 3)
    assert sorted(sum(parts, [])) == sorted(ids) and all(parts)
    results = [{"shard": k, "of": 3, "plan_digest": "P", "ids": parts[k], "outcomes": {i: "KILLED" for i in parts[k]}} for k in (0, 1)]
    merged = mp.merge_shards(ids, "P", results)
    assert merged["ok"] and not merged["complete"] and set(merged["not_run"]) == set(parts[2])
    assert all(v == "missing shard" for v in merged["not_run"].values())
    mixed = mp.merge_shards(ids, "P", [results[0], {**results[1], "plan_digest": "Q"}])
    assert not mixed["ok"] and "another plan" in mixed["problems"][0]
    overlap = mp.merge_shards(ids, "P", [results[0], {**results[1], "ids": parts[1] + parts[0][:1]}])
    assert not overlap["ok"] and any("claimed by shards" in p for p in overlap["problems"])


def test_scopes_resolve_to_lines_and_never_leave_the_targets(tmp_path):
    project(tmp_path)
    assert mp.resolve_scopes(tmp_path, [mp.Scope.parse("function=calc.py:label")], ["calc.py"]) == {"calc.py": [(8, 11)]}
    assert mp.resolve_scopes(tmp_path, [], ["calc.py"]) is None
    with pytest.raises(mp.PolicyError, match="not one of the mutated files"):
        mp.resolve_scopes(tmp_path, [mp.Scope.parse("lines=other.py:1-2")], ["calc.py"])
    with pytest.raises(mp.PolicyError, match="not defined"):
        mp.resolve_scopes(tmp_path, [mp.Scope.parse("function=calc.py:missing")], ["calc.py"])


def test_changed_since_selects_the_changed_lines_only(tmp_path):
    project(tmp_path)
    git = lambda *a: subprocess.run(["git", "-C", str(tmp_path), *a], capture_output=True, check=True)  # noqa: E731
    git("init", "-q")
    git("-c", "user.name=t", "-c", "user.email=t@example.invalid", "add", "-A")
    git("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "base")
    (tmp_path / "calc.py").write_text(CALC.replace("total > 100", "total >= 100"), encoding="utf-8")
    assert mp.resolve_scopes(tmp_path, [mp.Scope.parse("changed-since=HEAD")], ["calc.py"]) == {"calc.py": [(9, 9)]}
    with pytest.raises(mp.PolicyError):
        mp.resolve_scopes(tmp_path, [mp.Scope.parse("changed-since=no-such-rev")], ["calc.py"])


# --- real runs (Cosmic Ray) --------------------------------------------------------------------------------------------

@pytest.mark.integration
def test_the_7082_mutant_module_is_planned_not_refused(tmp_path):
    """Q1 (planning half): 1.1.0 refused this module at stage budget. Planning it is cheap; running it is authorized
    separately (see the ledger for the measured pilot)."""
    run = run_mutation_tool(big(tmp_path), _python(), ["big.py"], policy=policy(plan_only=True))
    assert run.stage == "plan" and run.plan["universe"] == 7082 and run.plan["estimate"]["pending"] == 7082
    acc = accounting(run)
    assert acc["universe"] == 7082 and acc["not_run"] == 7082 and acc["executed"] == 0 and acc["conserved"]
    assert set(acc["not_run_reasons"]) == {"plan only"}


@pytest.mark.integration
def test_an_estimate_over_the_threshold_stops_for_authorization(tmp_path, monkeypatch):
    monkeypatch.setattr(mp, "AUTHORIZATION_THRESHOLD_S", 0.0)
    run = run_mutation_tool(project(tmp_path), _python(), ["calc.py"])
    assert run.stage == "authorization" and "nothing was run" in run.error
    assert not any(m.status in (S.KILLED, S.SURVIVED) for m in run.mutants)
    authorized = run_mutation_tool(tmp_path, _python(), ["calc.py"], policy=policy(authorize="full"))
    assert authorized.error is None and accounting(authorized)["mode"] == "COMPLETE"


@pytest.mark.integration
def test_q1_one_and_two_workers_give_the_same_outcomes(tmp_path):
    root = project(tmp_path)
    one = run_mutation_tool(root, _python(), ["calc.py"])
    two = run_mutation_tool(root, _python(), ["calc.py"], policy=policy(budget="workers=2"))
    assert one.error is None and two.error is None, (one.error, two.error)
    assert outcomes(one) == outcomes(two) and accounting(two)["mode"] == "COMPLETE"
    assert two.plan["shards"]["count"] == 2 and sum(two.plan["shards"]["sizes"]) == accounting(two)["executed"]
    assert not_comparable(one, two) == []


@pytest.mark.integration
def test_q2_a_budgeted_session_resumes_to_the_complete_outcomes(tmp_path):
    root = project(tmp_path)
    full = run_mutation_tool(root, _python(), ["calc.py"])
    first = run_mutation_tool(root, _python(), ["calc.py"], policy=policy(budget="mutants=3", session="q2"))
    acc = accounting(first)
    assert acc["mode"] == "PARTIAL" and acc["executed"] == 3 and acc["not_run_reasons"] == {"mutant budget": acc["not_run"]}
    assert acc["detection"]["rate"] is None and acc["detection"]["bounds"]
    resumed = run_mutation_tool(root, _python(), ["calc.py"], policy=policy(session="q2"))
    assert resumed.plan["session"] == {"name": "q2", "resumed": True}
    assert outcomes(resumed) == outcomes(full) and accounting(resumed)["mode"] == "COMPLETE"


@pytest.mark.integration
def test_q6_q7_a_changed_test_refuses_the_stale_session(tmp_path):
    root = project(tmp_path)
    first = run_mutation_tool(root, _python(), ["calc.py"], policy=policy(budget="mutants=2", session="stale"))
    assert first.error is None
    write(root / "tests" / "test_calc.py", TESTS + "\n# a changed test file\n")
    again = run_mutation_tool(root, _python(), ["calc.py"], policy=policy(session="stale"))
    assert again.stage == "session" and "state_digest" in again.error and "stale" in again.error


@pytest.mark.integration
def test_q3_a_function_scope_is_targeted_and_keeps_the_universe(tmp_path):
    root = project(tmp_path)
    full = run_mutation_tool(root, _python(), ["calc.py"])
    scoped = run_mutation_tool(root, _python(), ["calc.py"], policy=policy(scopes=["function=calc.py:label"]))
    acc = accounting(scoped)
    assert acc["universe"] == accounting(full)["universe"] and acc["selection"] == "TARGETED"
    assert acc["excluded"] and acc["excluded"][0]["rule"] == "function calc.py:label" and acc["conserved"]
    assert all(m.line >= 8 for m in scoped.mutants if m.status not in (S.IGNORED,))
    assert any("selection" in r for r in not_comparable(full, scoped))


@pytest.mark.integration
def test_q4_a_seeded_sample_run_is_sampled_and_reproducible(tmp_path):
    root = project(tmp_path)
    a = run_mutation_tool(root, _python(), ["calc.py"], policy=policy(sample="5", seed=11))
    b = run_mutation_tool(root, _python(), ["calc.py"], policy=policy(sample="5", seed=11))
    acc = accounting(a)
    assert acc["mode"] == "SAMPLED" and acc["executed"] == 5 and acc["conserved"]
    assert {k for k, v in outcomes(a).items() if v is not S.UNKNOWN} == {k for k, v in outcomes(b).items() if v is not S.UNKNOWN}


@pytest.mark.integration
def test_q2_q5_a_time_budget_stops_the_tool_and_the_session_resumes(tmp_path):
    """The tool is stopped mid-run by the time budget (its process tree is ended); completed results are kept, the rest
    is not run with the reason, and the same session then completes with the outcomes of an uninterrupted run."""
    root = project(tmp_path)
    full = run_mutation_tool(root, _python(), ["calc.py"])
    cut = run_mutation_tool(root, _python(), ["calc.py"], policy=policy(budget="time=2s", session="cut"))
    acc = accounting(cut)
    assert cut.error is None and acc["mode"] == "PARTIAL" and acc["not_run"] > 0
    assert set(acc["not_run_reasons"]) == {"time budget reached"} and acc["conserved"]
    done = run_mutation_tool(root, _python(), ["calc.py"], policy=policy(session="cut"))
    assert outcomes(done) == outcomes(full) and accounting(done)["mode"] == "COMPLETE"
