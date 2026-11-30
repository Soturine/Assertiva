"""Runs the test plan Assertiva prepared for one mutation run; copied next to the run, never into the project.

``python _mutation_test_plan.py PLAN.json`` runs each part of the plan in order, in the current directory, with the
part's import path entries put first on ``PYTHONPATH`` (what ``unittest discover -s DIR`` does for its start
directory), and forwards each part's output. It stops at the first part that fails and exits with that part's code,
so a mutant is KILLED when any selected suite fails, as in the audit's own execution run. A part that ran no test
exits 5: an empty suite is never a pass. Each part ends with one line ``assertiva-plan: part N ran K tests`` (K is
``?`` when the runner printed no count). Stdlib only; must keep working on every supported Python.
"""

import json
import os
import re
import subprocess
import sys

_RAN = re.compile(r"^Ran (\d+) tests? in ", re.MULTILINE)


def main(argv):
    with open(argv[1], encoding="utf-8") as handle:
        plan = json.load(handle)
    for index, part in enumerate(plan["parts"], 1):
        env = dict(os.environ)
        entries = [os.path.abspath(entry) for entry in part.get("pythonpath") or []]
        if entries:
            env["PYTHONPATH"] = os.pathsep.join(entries + ([env["PYTHONPATH"]] if env.get("PYTHONPATH") else []))
        done = subprocess.run(part["argv"], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
        out, err = done.stdout.decode("utf-8", "replace"), done.stderr.decode("utf-8", "replace")
        sys.stdout.write(out)
        sys.stderr.write(err)
        found = _RAN.findall(err + "\n" + out) if part.get("counts_tests") else []
        ran = sum(int(n) for n in found) if found else None
        sys.stderr.write("assertiva-plan: part %d ran %s tests\n" % (index, "?" if ran is None else ran))
        if done.returncode != 0:
            sys.stderr.write("assertiva-plan: part %d (%s) exited %d\n" % (index, part.get("label", ""), done.returncode))
            sys.stderr.flush()
            return done.returncode
        if ran == 0:  # Python 3.11 exits 0 after "Ran 0 tests"
            sys.stderr.write("assertiva-plan: part %d (%s) ran no test\n" % (index, part.get("label", "")))
            sys.stderr.flush()
            return 5
    sys.stdout.flush()
    sys.stderr.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
