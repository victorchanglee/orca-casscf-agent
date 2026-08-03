"""Surface literature evidence for the initial active-space choice.

molecule_setup refuses to invent an active space, so every molecule needs a
molecules/<mol_id>.json sidecar before it can run. CLAUDE.md puts that choice
with the driving Claude session, grounded in database/literature.csv.

This module is the lookup half of that: given a geometry, it finds the
analogous systems the CSV already documents and prints what they used --
active space, protocol, multiplicities, method, citation. It deliberately
stops there. It does NOT pick an active space and does NOT write the
sidecar, because reading a number out of the nearest row is not the same as
judging whether that row is actually analogous. That judgement is the
session's, and it is recorded by citing entry_ids in the sidecar and in
logs/decisions.csv.

Usage:
    python -m casscf_agent propose --mol-id <mol_id>
    python -m casscf_agent propose --mol-id <mol_id> --d-count d6 --ligands porphyrin,imidazole
"""

from __future__ import annotations

from pathlib import Path

from . import config, literature

# Metals whose open d/f shells are what a CASSCF active space is usually
# built around. Used only to guess which atom to search the CSV for -- an
# unrecognized geometry just means the caller passes --metal explicitly.
TRANSITION_METALS = {
    "Sc", "Ti", "V", "Cr", "Mn", "Fe", "Co", "Ni", "Cu", "Zn",
    "Y", "Zr", "Nb", "Mo", "Tc", "Ru", "Rh", "Pd", "Ag", "Cd",
    "Hf", "Ta", "W", "Re", "Os", "Ir", "Pt", "Au", "Hg",
    "La", "Ce", "Pr", "Nd", "Pm", "Sm", "Eu", "Gd", "Tb", "Dy",
    "Ho", "Er", "Tm", "Yb", "Lu",
    "Ac", "Th", "Pa", "U", "Np", "Pu",
}

# Sidecar fields and the literature.csv column each corresponds to. The
# mapping is close to 1:1, which is why the CSV can ground the sidecar --
# but the values still have to be judged, not copied.
SIDECAR_FROM_CSV = (
    ("nel", "active_space_nel"),
    ("norb", "active_space_norb"),
    ("mults", "multiplicities_studied"),
    ("nroots", "nroots_per_mult"),
    ("mult_ground", "ground_state_mult"),
    ("basis", "basis_set"),
    ("rel_method", "relativistic_treatment"),
    ("do_soc", "soc_included"),
    ("do_ssc", "ss_included"),
)


def read_xyz_symbols(path: Path) -> list[str]:
    """Element symbols from an .xyz, in file order."""
    symbols: list[str] = []
    for line in path.read_text().splitlines()[2:]:
        parts = line.split()
        if parts:
            symbols.append(parts[0].strip().capitalize())
    return symbols


def detect_metal(symbols: list[str]) -> str | None:
    """The transition/f-block metal in the geometry, if there is exactly one
    kind. Ambiguous cases (none, or several different metals) return None so
    the caller states the intent explicitly rather than getting a silent pick.
    """
    found = {s for s in symbols if s in TRANSITION_METALS}
    return found.pop() if len(found) == 1 else None


def _fmt(row: dict, key: str, default: str = "-") -> str:
    value = (row.get(key) or "").strip()
    return value or default


def format_candidate(row: dict) -> str:
    """One literature row rendered as evidence for the active-space choice."""
    lines = [
        f"[{_fmt(row, 'entry_id', '?')}] {_fmt(row, 'compound_name', '(unnamed)')}",
        f"    metal={_fmt(row, 'metal_center')} ox={_fmt(row, 'metal_ox_state')} "
        f"d={_fmt(row, 'd_electron_count')}  ligands: {_fmt(row, 'ligand_set')}",
        f"    active space : CAS({_fmt(row, 'active_space_nel')},{_fmt(row, 'active_space_norb')})"
        f"   ground mult={_fmt(row, 'ground_state_mult')}"
        f"   mults={_fmt(row, 'multiplicities_studied')}"
        f"   nroots={_fmt(row, 'nroots_per_mult')}",
    ]
    for label, key in (
        ("orbitals", "active_space_orbital_description"),
        ("protocol", "active_space_protocol"),
    ):
        text = _fmt(row, key, "")
        if text:
            lines.append(f"    {label:<9}: {text}")
    lines.append(
        f"    method   : {_fmt(row, 'method')} / {_fmt(row, 'basis_set')}"
        f"   rel={_fmt(row, 'relativistic_treatment')}"
        f"   soc={_fmt(row, 'soc_included')} ss={_fmt(row, 'ss_included')}"
    )
    ref = _fmt(row, "reference_short")
    doi = _fmt(row, "reference_doi", "")
    lines.append(f"    reference: {ref} {_fmt(row, 'year', '')}".rstrip() + (f"  doi:{doi}" if doi else ""))
    return "\n".join(lines)


def propose(
    mol_id: str,
    metal: str | None = None,
    d_count: str | None = None,
    ligands: list[str] | None = None,
    limit: int = 8,
) -> str:
    """Evidence report for choosing this molecule's initial active space."""
    xyz = config.MOLECULES_DIR / f"{mol_id}.xyz"
    out: list[str] = []

    symbols: list[str] = []
    if xyz.exists():
        symbols = read_xyz_symbols(xyz)
        out.append(f"{mol_id}: {len(symbols)} atoms from {xyz.name}")
    else:
        out.append(f"{mol_id}: no {xyz.name} found (searching literature by the given flags only)")

    metal = metal or detect_metal(symbols)
    if not metal:
        out.append(
            "\nNo single transition/f-block metal identified in the geometry. "
            "Pass --metal to search the literature database, or -- if this is a "
            "main-group/organic system -- choose the active space from the "
            "chemistry directly and record that reasoning in the sidecar."
        )
        return "\n".join(out)
    out.append(f"metal center: {metal}" + (f"   d-count: {d_count}" if d_count else ""))

    records = literature.load_literature()
    if not records:
        out.append(f"\nliterature.csv is empty or missing at {config.LITERATURE_CSV}.")
        return "\n".join(out)

    # Strongest evidence first: an entry documenting this exact structure.
    exact = literature.find_by_structure(records, f"{mol_id}.xyz")
    rows = literature.find_comparable(records, metal, d_count, ligands)
    # An entry for the structure itself outranks merely analogous ones.
    rows = exact + [r for r in rows if r not in exact]

    with_space = [
        r for r in rows
        if (r.get("active_space_nel") or "").strip() and (r.get("active_space_norb") or "").strip()
    ]

    out.append(
        f"\n{len(rows)} comparable entr{'y' if len(rows) == 1 else 'ies'}, "
        f"{len(with_space)} with an active space recorded."
    )
    if exact:
        out.append(
            f"NOTE: {len(exact)} entr{'y' if len(exact) == 1 else 'ies'} document this exact "
            "structure, not merely an analogue -- weigh accordingly."
        )
    if not with_space:
        out.append(
            "\nNo comparable entry records an active space. Do not invent one from a "
            "non-analogous row: either widen the search (--d-count / --ligands), add a "
            "properly cited entry to literature.csv, or set needs_review."
        )
        return "\n".join(out)

    out.append("")
    for row in with_space[:limit]:
        out.append(format_candidate(row))
        out.append("")
    if len(with_space) > limit:
        out.append(f"... {len(with_space) - limit} further entries not shown (raise --limit).")

    out.append(
        "These are evidence, not an answer. Judge which rows are genuinely analogous "
        "(same metal AND oxidation state AND coordination environment), then write "
        f"molecules/{mol_id}.json yourself. Required: nel, norb, mults, nroots. "
        "Cite the entry_ids you relied on in the sidecar notes and in logs/decisions.csv. "
        "If nothing is genuinely analogous, that is a needs_review, not a guess."
    )
    return "\n".join(out)
