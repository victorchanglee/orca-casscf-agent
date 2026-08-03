"""Step 7: append-only audit log at logs/decisions.csv."""

from __future__ import annotations

import csv
from datetime import datetime, timezone

from . import config

FIELDNAMES = ["timestamp", "mol_id", "attempt", "diagnosis", "action_taken", "reasoning"]


def log_decision(mol_id: str, attempt: int, diagnosis: str, action_taken: str, reasoning: str) -> None:
    config.DECISIONS_LOG.parent.mkdir(parents=True, exist_ok=True)
    is_new = not config.DECISIONS_LOG.exists()
    with open(config.DECISIONS_LOG, "a", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDNAMES)
        if is_new:
            writer.writeheader()
        writer.writerow({
            "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "mol_id": mol_id,
            "attempt": attempt,
            "diagnosis": diagnosis,
            "action_taken": action_taken,
            "reasoning": reasoning,
        })
