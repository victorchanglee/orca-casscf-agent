"""database/literature.csv lookups for the literature cross-check (step F
and the convergence sanity check).

This never fabricates or estimates values not present in the CSV — rows
that don't match anything are reported as "no comparable literature entry
found", not filled in with a guess, per the CLAUDE.md policy.
"""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass

from . import config

HARTREE_TO_EV = 27.211386

# One line of the pasted ORCA state table in low_lying_states_eV:
#   "   0:    0    3  -5127.999384    EDIAG[0]  -5127.999383573"
# fields: state index, root within mult block, mult, absolute energy in Eh.
STATE_TABLE_LINE_RE = re.compile(r"^\s*\d+:\s+(\d+)\s+(\d+)\s+(-?\d+\.\d+)", re.MULTILINE)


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


def find_by_name(records: list[dict], terms: list[str]) -> list[dict]:
    """Rows whose compound_name or formula contains any of `terms`.

    The discovery path for molecules with no metal to key on. find_comparable()
    cannot serve them -- metal_center is the literal string 'none' on 739 of
    these rows, so it matches all of them at once -- yet the rows themselves
    are there: formaldehyde, ethene, butadiene and benzene are each documented
    many times over. Name matching is cruder than the metal/d-count/ligand
    query, and deliberately so: it is a way to FIND candidate rows, not a claim
    that any of them is analogous. That judgement stays with the caller.

    Substring rather than exact match, because the CSV names compounds as they
    appear in their papers ("Formaldehyde (FORM) in aqueous solution",
    "Ionic-character benchmark set: ethene, butadiene, ...") and a benchmark-set
    row naming ten molecules is often the most useful entry of all.
    """
    out: list[dict] = []
    lowered = [t.strip().lower() for t in terms if t.strip()]
    for r in records:
        haystack = f"{r.get('compound_name','')} {r.get('formula','')}".lower()
        if any(t in haystack for t in lowered):
            out.append(r)
    return out


def describes_active_space(row: dict) -> bool:
    """True if the row pins down an active space anywhere, structured or prose.

    active_space_nel/norb are frequently empty on exactly the rows that matter
    most for organics: a benchmark-set paper covering ten molecules cannot put
    one number in those columns, so it records "ethene (2,2); butadiene (4,4);
    hexatriene (6,6)" in active_space_protocol instead. Filtering on the
    structured columns alone discards those rows and reports "no entry records
    an active space" while the answer sits in the prose.
    """
    if (row.get("active_space_nel") or "").strip() and (row.get("active_space_norb") or "").strip():
        return True
    text = f"{row.get('active_space_protocol','')} {row.get('active_space_orbital_description','')}"
    return bool(re.search(r"\(\s*\d+\s*[e]?\s*,\s*\d+\s*[o]?\s*\)", text))


def find_cited(records: list[dict], entry_ids: list[str]) -> tuple[list[dict], list[str]]:
    """Rows named by entry_id, plus any ids that matched nothing.

    The comparison set for rule F when the metal-keyed find_comparable() has
    nothing to key on. Returning the unmatched ids rather than dropping them
    matters: a citation that resolves to no row is either a typo or a row that
    has since been removed -- literature.csv has had rows deleted before, when
    15 QUEST-sourced entries were purged on 2026-08-03 -- and an active space
    whose grounding has silently vanished should be surfaced, not ignored.
    """
    by_id = {r.get("entry_id", "").strip(): r for r in records}
    found, missing = [], []
    for eid in entry_ids:
        row = by_id.get(eid.strip())
        (found if row is not None else missing).append(row if row is not None else eid)
    return found, missing


@dataclass
class CrossCheckNote:
    severity: str  # "info" | "flag"
    message: str


def parse_energy_list(field: str) -> list[float] | None:
    """Parse a triplet/singlet_energies_eV field: semicolon-separated
    relative energies in eV. Returns None for empty or PLACEHOLDER-marked
    entries — those must never be compared against, per the
    never-fabricate-literature-values policy."""
    field = (field or "").strip()
    if not field or "PLACEHOLDER" in field.upper():
        return None
    try:
        return [float(x) for x in field.split(";") if x.strip()]
    except ValueError:
        return None


def parse_state_energy_block(field: str) -> list[tuple[int, float]] | None:
    """Parse the pasted ORCA state table format used in low_lying_states_eV
    (root, mult, absolute energy in Eh per line). Returns [(mult, e_eh), ...]
    or None if the field doesn't contain that table."""
    matches = STATE_TABLE_LINE_RE.findall(field or "")
    if not matches:
        return None
    return [(int(mult), float(e_eh)) for _root, mult, e_eh in matches]


def lit_relative_energies_eV(row: dict) -> list[float]:
    """All literature state energies of a row as eV relative to its ground
    state. Tries the absolute-Eh state table in low_lying_states_eV first,
    then the legacy semicolon columns (triplet/singlet_energies_eV).
    PLACEHOLDER-marked or unparseable data yields [] — never a guess."""
    block = row.get("low_lying_states_eV", "") or ""
    if "PLACEHOLDER" not in block.upper():
        states = parse_state_energy_block(block)
        if states:
            e0 = min(e for _m, e in states)
            return [(e - e0) * HARTREE_TO_EV for _m, e in states]
    energies: list[float] = []
    for col in ("triplet_energies_eV", "singlet_energies_eV"):
        parsed = parse_energy_list(row.get(col, ""))
        if parsed:
            energies.extend(parsed)
    return energies


def find_by_structure(records: list[dict], structure_name: str) -> list[dict]:
    """Rows whose structure_file matches (basename, extension-insensitive).
    The strongest match the database offers: the entry documents this exact
    structure, not just an analogous compound."""
    stem = structure_name.rsplit("/", 1)[-1].rsplit(".", 1)[0].lower()
    return [
        r for r in records
        if (r.get("structure_file", "") or "").rsplit(".", 1)[0].strip().lower() == stem
    ]


def cross_check(
    active_space_norb: int,
    ground_state_mult: int,
    comparable: list[dict],
    norb_mismatch_threshold: int = 4,
    computed_rel_energies_eV: list[float] | None = None,
    soc_enabled: bool | None = None,
    ssc_enabled: bool | None = None,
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

        # SOC comparability: an energy comparison against a SOC-including
        # reference is only apples-to-apples if this run also included SOC.
        # Mismatch is worth knowing but never a flag on its own.
        for col, run_flag, label in (
            ("soc_included", soc_enabled, "SOC"),
            ("ss_included", ssc_enabled, "spin-spin coupling"),
        ):
            lit_val = (row.get(col, "") or "").strip().lower()
            if run_flag is not None and lit_val in ("yes", "no"):
                if (lit_val == "yes") != run_flag:
                    notes.append(CrossCheckNote(
                        "info",
                        f"[{entry}] literature calculation {'includes' if lit_val == 'yes' else 'excludes'} {label} "
                        f"but this run {'includes' if run_flag else 'excludes'} it — state-energy comparisons "
                        "are approximate (ZFS-scale differences expected).",
                    ))

        # Energy ballpark check (sanity, not a hard constraint): compare the
        # lowest computed excitation against the lowest nonzero literature
        # state energy across the singlet/triplet columns. Only flags an
        # order-of-magnitude-level disagreement; smaller differences are
        # expected between non-identical systems and only noted as info.
        lit_gaps = sorted(e for e in lit_relative_energies_eV(row) if e > 1e-6)
        comp_gaps = sorted(e for e in (computed_rel_energies_eV or []) if e > 1e-6)
        if lit_gaps and comp_gaps:
            lit_gap, comp_gap = lit_gaps[0], comp_gaps[0]
            ratio = max(comp_gap, lit_gap) / max(min(comp_gap, lit_gap), 1e-6)
            if ratio > 5.0:
                notes.append(CrossCheckNote(
                    "flag",
                    f"[{entry}] lowest excitation {comp_gap:.3f} eV vs literature {lit_gap:.3f} eV "
                    f"({ratio:.0f}x apart) — wrong ballpark.",
                ))
            else:
                notes.append(CrossCheckNote(
                    "info",
                    f"[{entry}] lowest excitation {comp_gap:.3f} eV vs literature {lit_gap:.3f} eV — same ballpark.",
                ))

    if not notes:
        notes.append(CrossCheckNote("info", f"Consistent with {len(comparable)} comparable literature entr{'y' if len(comparable)==1 else 'ies'}."))
    return notes
