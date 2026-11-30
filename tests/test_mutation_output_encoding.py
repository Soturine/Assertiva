"""DG-12-03 (found in CP4 by Assertiva mutating its own accounting module): Cosmic Ray decodes the test command's stdout
as UTF-8 and records a mutant the tests *killed* as ``incompetent`` when that output is in another encoding (pytest on a
Windows console printing "±" in a failure). Assertiva mapped it to ERROR, an invalid mutant outside the denominator.
unittest writes failures to stderr, which Cosmic Ray does not decode, so the defect needs a runner that reports on
stdout. Failing before on Windows (8ff4048 .. 492937a): the killed mutants were ERROR. The tool now runs with UTF-8 test
output, and a crash inside the tool is not run, never an invalid mutant or a kill (unit tests in
test_mutation_accounting.py). On a UTF-8 console (Linux CI) this test passes before and after: it is a Windows regression."""

from __future__ import annotations

import os
import subprocess
import sys

import pytest

from assertiva.adapters.mutation import run_mutation_tool
from assertiva.models import MutantStatus as S

from conftest import write


@pytest.mark.integration
def test_killed_mutants_with_non_ascii_failure_output_are_killed(tmp_path):
    python = os.environ.get("ASSERTIVA_MUTATION_PYTHON") or sys.executable
    if subprocess.run([python, "-c", "import cosmic_ray"], capture_output=True).returncode != 0:
        pytest.skip("needs an interpreter with cosmic-ray (this one, or ASSERTIVA_MUTATION_PYTHON)")
    write(tmp_path / "calc.py", "def tolerance(x):\n    return x * 2\n")
    write(tmp_path / "tests" / "test_calc.py", "from calc import tolerance\n\n\ndef test_tolerance():\n"
          "    assert tolerance(3) == 6, 'expected 6 \\u00b1 0'\n")
    write(tmp_path / "pytest.ini", "[pytest]\ntestpaths = tests\npythonpath = .\n")
    run = run_mutation_tool(tmp_path, python, ["calc.py"])
    assert run.error is None, run.error
    assert run.count(S.KILLED) > 0 and run.count(S.ERROR) == 0
    assert not [m for m in run.mutants if (m.status_reason or "").startswith("not run:")]
