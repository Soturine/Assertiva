"""Local gates the project declares in `.assertiva.toml` (`[[checks]]`).

Projects without CI (no Git by policy, offline machines) enforce their suite with a local script; with CI, a release
gate may still run elsewhere. Neither is observable from the repository, so a declared gate is the project's claim:
origin LOCAL, gate UNKNOWN, and its `runs` (runner commands) are classified like a CI step so the runner adapters
reproduce them. Declaring a gate never executes its command and never grants consent.
"""

from __future__ import annotations

from pathlib import Path

from assertiva.config import load_config
from assertiva.verification import SupportLevel, VerificationCheck, VerificationKind, VerificationOrigin

from .commands import classify_command

_LIMIT = "declared by the project: whether it runs, and before which delivery, is not observable"


class DeclaredChecksAdapter:
    """One check for the gate itself and one for each runner command it declares.

    The gate keeps its own command's kind (a project script is UNKNOWN) and is never executed: neither by an adapter nor
    as a raw command, with or without consent (`declared_gate`). Each declared run is a check of its own, classified like a
    CI step, so a recognized runner is reproduced through its adapter and anything else needs authorization like any
    other command. A project's configuration can describe its gate; it can never give a script a runner's privileges.
    """

    adapter_id = "declared-checks"

    def supports(self, root: Path) -> SupportLevel:
        return SupportLevel.SUPPORTED if load_config(root).checks else SupportLevel.UNSUPPORTED

    def discover(self, root: Path) -> list[VerificationCheck]:
        config = load_config(root)
        checks = []
        for gate in config.checks:
            invocations = [inv for run in gate.runs for inv in classify_command(run).invocations]
            own = classify_command(gate.command)
            limitations = [_LIMIT, "the gate's own command is never executed by Assertiva; the runs it declares are "
                                   "reproduced as checks of their own"]
            unclassified = [run for run in gate.runs if not classify_command(run).invocations]
            if unclassified:
                limitations.append("declared runs no adapter classifies: " + "; ".join(unclassified))
            checks.append(VerificationCheck(
                check_id=f"declared:{gate.check_id}", kind=own.kind, origin=VerificationOrigin.LOCAL, command=gate.command,
                tool=own.tool, source=config.source, adapter_id=self.adapter_id, evidence_tier="E2",
                limitations=tuple(limitations),
                metadata={"declared_gate": True, "invocations": [],  # its runs carry them, once
                          "declared_invocations": invocations, "runs": list(gate.runs), "enforced": gate.enforced},
            ))
            for index, run in enumerate(gate.runs, 1):
                step = classify_command(run)
                if not step.invocations:
                    continue
                checks.append(VerificationCheck(
                    check_id=f"declared:{gate.check_id}:run{index}", kind=step.kind, origin=VerificationOrigin.LOCAL,
                    command=run, tool=step.tool, source=config.source, adapter_id=self.adapter_id, evidence_tier="E2",
                    limitations=(_LIMIT, f"declared by gate {gate.check_id!r}: that the gate runs it is the project's statement"),
                    metadata={"declared_by": gate.check_id, "invocations": list(step.invocations)},
                ))
        return checks
