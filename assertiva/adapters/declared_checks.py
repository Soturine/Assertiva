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
    adapter_id = "declared-checks"

    def supports(self, root: Path) -> SupportLevel:
        return SupportLevel.SUPPORTED if load_config(root).checks else SupportLevel.UNSUPPORTED

    def discover(self, root: Path) -> list[VerificationCheck]:
        config = load_config(root)
        checks = []
        for gate in config.checks:
            invocations = [inv for run in gate.runs for inv in classify_command(run).invocations]
            own = classify_command(gate.command)
            tests = [inv for inv in invocations if inv.get("kind") == VerificationKind.TEST.value]
            kind = VerificationKind.TEST if tests else (VerificationKind(invocations[0]["kind"]) if invocations else own.kind)
            limitations = [_LIMIT]
            unclassified = [run for run in gate.runs if not classify_command(run).invocations]
            if unclassified:
                limitations.append("declared runs no adapter classifies: " + "; ".join(unclassified))
            checks.append(VerificationCheck(
                check_id=f"declared:{gate.check_id}", kind=kind, origin=VerificationOrigin.LOCAL, command=gate.command,
                tool=(tests or invocations or [{"tool": own.tool}])[0]["tool"], source=config.source,
                adapter_id=self.adapter_id, evidence_tier="E2", limitations=tuple(limitations),
                metadata={"invocations": invocations, "runs": list(gate.runs), "enforced": gate.enforced},
            ))
        return checks
