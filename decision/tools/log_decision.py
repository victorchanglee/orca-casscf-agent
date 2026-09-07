"""Write a verdict.md entry and its decisions.csv row in ONE step, or raise.

decision/TASK.md asks for exactly this and says why: "Two files written as two
steps do not stay in sync over a long session, and the drift is silent in both
directions -- the reasoning is sound and only one destination receives it."

verdict.md is written FIRST, so a failure can never leave a CSV row with no
per-molecule entry (the CSV is the index; the verdict is the record).

Usage (from a Python step, which is how the reasoning actually gets in):

    from tools.log_decision import log
    log(mol_id="NO2__s01", attempt=1,
        diagnosis="rule E occupied edge",
        action="re-add MO7, nel 7->9 norb 12->13",
        reasoning="one line for the CSV",
        verdict_body="## attempt 01 ...multi-paragraph markdown...")

`results()` appends finished-spec rows to logs/results.csv, whose columns are
fixed by TASK.md and deliberately carry NO reference or residual column -- this
arm has no access to that data and must not fabricate placeholders for it.
"""
from __future__ import annotations

import csv
import datetime
from pathlib import Path

BASE = Path("/anvil/projects/x-phy250069/Claude/decision")
DECISIONS = BASE / "logs" / "decisions.csv"
RESULTS = BASE / "logs" / "results.csv"
RESULT_COLS = ["mol_id", "state_label", "ci_character", "method", "computed_eV",
               "grounding_type", "grounded_in", "outcome"]


def _now() -> str:
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def log(mol_id: str, attempt, diagnosis: str, action: str, reasoning: str,
        verdict_body: str) -> str:
    """Append to runs/<mol_id>/verdict.md, THEN logs/decisions.csv."""
    v = BASE / "runs" / mol_id / "verdict.md"
    if not v.parent.exists():
        raise SystemExit(f"{mol_id}: no runs/{mol_id}/ -- spec not started")
    ts = _now()
    body = verdict_body.rstrip() + "\n"
    # The timestamp goes into verdict.md as well as the CSV, for two reasons.
    # CLAUDE.md specifies the verdict entry carries one ("timestamp, attempt,
    # diagnosis, action taken, reasoning"), and TASK.md asks for a periodic audit
    # that "every molecule with a same-day decisions.csv row also has a same-day
    # verdict.md entry" -- which was impossible while the timestamp existed only
    # in the CSV. Written on its own line before the body so it is greppable
    # without disturbing the narrative the body opens with.
    with v.open("a") as fh:
        fh.write(f"\n_logged {ts} · attempt {attempt}_\n\n{body}")
    # only now the index row -- if the write above raised, nothing is claimed
    with DECISIONS.open("a", newline="") as fh:
        csv.writer(fh).writerow([ts, mol_id, attempt, diagnosis, action, reasoning])
    return f"{mol_id} attempt {attempt}: verdict.md + decisions.csv written ({ts})"


def results(rows: list[dict]) -> str:
    """Append finished-spec rows to logs/results.csv. Columns fixed by TASK.md."""
    for r in rows:
        missing = set(RESULT_COLS) - set(r)
        if missing:
            raise SystemExit(f"results row missing {sorted(missing)}: {r}")
        extra = set(r) - set(RESULT_COLS)
        if extra:
            raise SystemExit(
                f"results row has columns TASK.md does not define {sorted(extra)} "
                f"-- no reference/residual columns in this arm")
    with RESULTS.open("a", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=RESULT_COLS)
        for r in rows:
            w.writerow(r)
    return f"results.csv: {len(rows)} row(s) appended"
