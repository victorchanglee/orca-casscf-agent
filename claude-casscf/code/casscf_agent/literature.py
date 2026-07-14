"""database/literature.csv lookups for the literature cross-check (step F
and the convergence sanity check).

This never fabricates or estimates values not present in the CSV — rows
that don't match anything are reported as "no comparable literature entry
found", not filled in with a guess, per the CLAUDE.md policy.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass

from . import config


def load_literature(csv_path=None) -> list[dict]:
    csv_path = csv_path or config.LITERATURE_CSV
    if not csv_path.exists():
        return []
    with open(csv_path, newline="") as f:
        return list(csv.DictReader(f))


def find_comparable(
    records: list[dict],
    metal_center: str,
    d_electron_count: str | None = None,
    ligand_keywords: list[str] | None = None,
) -> list[dict]:
    """Rows with the same metal_center, optionally filtered further by
    d_electron_count and keyword overlap in ligand_set. Broadens gradually
    rather than requiring an exact match on everything at once."""
    same_metal = [r for r in records if r.get("metal_center", "").strip().lower() == metal_center.strip().lower()]

    candidates = same_metal
    if d_electron_count:
        by_d = [r for r in same_metal if r.get("d_electron_count", "").strip().lower() == d_electron_count.strip().lower()]
        if by_d:
            candidates = by_d

    if ligand_keywords:
        kws = [k.lower() for k in ligand_keywords]
        by_ligand = [
            r for r in candidates
            if any(k in r.get("ligand_set", "").lower() for k in kws)
        ]
        if by_ligand:
            candidates = by_ligand

    return candidates


@dataclass
class CrossCheckNote:
    severity: str  # "info" | "flag"
    message: str


def cross_check(
    active_space_norb: int,
    ground_state_mult: int,
    comparable: list[dict],
    norb_mismatch_threshold: int = 4,
) -> list[CrossCheckNote]:
    """Heuristic sanity-check notes per the CLAUDE.md literature cross-check.

    This is deliberately conservative: it surfaces discrepancies for a
    human (or the calling agent) to weigh, rather than auto-deciding
    needs_review itself — CLAUDE.md rule F says this "needs a human
    chemist's judgment, not another automatic resubmission."
    """
    if not comparable:
        return [CrossCheckNote("info", "No comparable literature entry found in literature.csv for this metal/d-count/ligand set.")]

    notes: list[CrossCheckNote] = []
    for row in comparable:
        entry = row.get("entry_id", "?")
        lit_norb = row.get("active_space_norb", "").strip()
        if lit_norb.isdigit():
            diff = abs(active_space_norb - int(lit_norb))
            if diff >= norb_mismatch_threshold:
                notes.append(CrossCheckNote(
                    "flag",
                    f"[{entry}] literature active space uses {lit_norb} orbitals vs. {active_space_norb} here (diff={diff}).",
                ))

        lit_mult = row.get("ground_state_mult", "").strip()
        if lit_mult.isdigit() and int(lit_mult) != ground_state_mult:
            notes.append(CrossCheckNote(
                "flag",
                f"[{entry}] literature ground-state multiplicity is {lit_mult}, this run used {ground_state_mult}.",
            ))

    if not notes:
        notes.append(CrossCheckNote("info", f"Consistent with {len(comparable)} comparable literature entr{'y' if len(comparable)==1 else 'ies'}."))
    return notes
