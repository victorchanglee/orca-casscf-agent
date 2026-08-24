"""Step 7: append-only per-molecule audit log at runs/<mol_id>/verdict.md.

One file per molecule (not one flat file across the whole sweep) so the
audit trail lives next to the runs it documents and reads as a single
narrative for that molecule, in decision order.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path

from . import config

_HEADER_RE = re.compile(r"^Attempt (?P<attempt>\d+) — (?P<timestamp>\S+)\s*$")
_FIELD_RE = re.compile(r"^\*\*(?P<key>diagnosis|action):\*\* (?P<value>.*)$")
_REASONING_PREFIX = "Reasoning:"


def verdict_path(mol_id: str) -> Path:
    return config.RUNS_DIR / mol_id / "verdict.md"


def log_decision(mol_id: str, attempt: int, diagnosis: str, action_taken: str, reasoning: str) -> None:
    path = verdict_path(mol_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    is_new = not path.exists()
    with open(path, "a") as f:
        if is_new:
            f.write(f"# Decision log — {mol_id}\n\n")
        f.write(f"## Attempt {attempt} — {timestamp}\n")
        f.write(f"**diagnosis:** {diagnosis}\n")
        f.write(f"**action:** {action_taken}\n\n")
        f.write(f"{_REASONING_PREFIX} {reasoning}\n\n")


def load_verdicts(mol_id: str) -> dict[int, dict]:
    """Parse runs/<mol_id>/verdict.md back into {attempt: {timestamp, diagnosis, action_taken, reasoning}}.

    Reasoning may span several lines in the file; they're rejoined with a
    single space each, since every consumer here (build_results_csv.py's
    "comments" column) wants one cell, not the original line breaks.
    """
    path = verdict_path(mol_id)
    rows: dict[int, dict] = {}
    if not path.exists():
        return rows
    text = path.read_text()
    for block in re.split(r"(?m)^## ", text)[1:]:
        lines = block.splitlines()
        if not lines:
            continue
        header = _HEADER_RE.match(lines[0])
        if not header:
            continue
        attempt = int(header.group("attempt"))
        diagnosis = action_taken = ""
        reasoning_parts: list[str] = []
        in_reasoning = False
        for line in lines[1:]:
            field = _FIELD_RE.match(line)
            if field:
                if field.group("key") == "diagnosis":
                    diagnosis = field.group("value")
                else:
                    action_taken = field.group("value")
                continue
            stripped = line.strip()
            if stripped.startswith(_REASONING_PREFIX):
                in_reasoning = True
                reasoning_parts.append(stripped[len(_REASONING_PREFIX):].strip())
            elif in_reasoning and stripped:
                reasoning_parts.append(stripped)
        rows[attempt] = {
            "timestamp": header.group("timestamp"),
            "diagnosis": diagnosis,
            "action_taken": action_taken,
            "reasoning": " ".join(reasoning_parts).strip(),
        }
    return rows
