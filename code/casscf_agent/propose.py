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
runs/<mol_id>/verdict.md.

Usage:
    python -m casscf_agent propose --mol-id <mol_id>
    python -m casscf_agent propose --mol-id <mol_id> --d-count d6 --ligands porphyrin,imidazole
"""

from __future__ import annotations

import re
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
        ("states", "low_lying_states_eV"),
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


# Names that differ between a mol_id and how papers write the compound. Kept
# deliberately short: it exists because ethylene/ethene silently returned
# nothing, not as an attempt at a synonym dictionary. Anything not here is what
# --name is for.
NAME_SYNONYMS = {
    "ethylene": ["ethene"],
    "ethene": ["ethylene"],
    "acetylene": ["ethyne"],
    "ethyne": ["acetylene"],
    "formaldehyde": ["methanal", "ch2o"],
    "acetaldehyde": ["ethanal"],
    "acetone": ["propanone"],
    "benzoquinone": ["quinone"],
    "water": ["h2o"],
    "ammonia": ["nh3"],
}


def _search_terms(mol_id: str, names: list[str] | None) -> list[str]:
    """Search terms for a name-based lookup: the mol_id, its synonyms, and any
    explicit --name terms. Trailing _1/_2 disambiguators are stripped, since
    QUEST ships e.g. formaldehyde_1 (ground) and formaldehyde_2 (excited)."""
    base = re.sub(r"_\d+$", "", mol_id).strip().lower()
    terms = [base] + NAME_SYNONYMS.get(base, [])
    # mol_ids are filename-shaped ("carbon_dimer", "nitrous_acid") while papers
    # write them with spaces, so the raw id substring-matches nothing.
    spaced = base.replace("_", " ")
    if spaced != base:
        terms.append(spaced)
        terms += NAME_SYNONYMS.get(spaced, [])
    if names:
        terms += [n.strip().lower() for n in names if n.strip()]
    seen, ordered = set(), []
    for t in terms:
        if t and t not in seen:
            seen.add(t)
            ordered.append(t)
    return ordered


def _propose_by_name(mol_id: str, records: list[dict], names: list[str] | None, limit: int) -> list[str]:
    """Evidence report for a molecule with no metal to key the search on."""
    terms = _search_terms(mol_id, names)
    out = [f"\nNo transition/f-block metal in the geometry -- searching literature.csv "
           f"by name instead.\nterms: {', '.join(terms)}"]

    exact = literature.find_by_structure(records, f"{mol_id}.xyz")
    rows = literature.find_by_name(records, terms)
    rows = exact + [r for r in rows if r not in exact]

    if not rows:
        out.append(
            f"\nNo row mentions any of those terms. Try --name with the compound's other "
            "names (papers may use a systematic or trivial name the mol_id does not), or a "
            "parent chromophore -- for a substituted carbonyl, 'formaldehyde' is often the "
            "row that grounds it. If nothing genuinely analogous exists, adding a properly "
            "cited row to literature.csv is the legitimate way forward; a guess is not."
        )
        return out

    with_space = [r for r in rows if literature.describes_active_space(r)]
    prose_only = [r for r in with_space
                  if not ((r.get("active_space_nel") or "").strip()
                          and (r.get("active_space_norb") or "").strip())]

    out.append(f"\n{len(rows)} row(s) mention these terms; {len(with_space)} pin down an active space.")
    if exact:
        out.append(f"NOTE: {len(exact)} row(s) document this exact structure_file, not merely a "
                   "name match -- weigh accordingly.")
    if prose_only:
        out.append(f"NOTE: {len(prose_only)} of those record the space only in the protocol text "
                   "(the nel/norb columns are empty) -- typical of benchmark-set papers covering "
                   "many molecules at once. Read the protocol line, not the CAS(-,-) field.")
    if not with_space:
        out.append("\nRows matched by name, but none records an active space. Do not take a number "
                   "from a row that does not have one; widen with --name, add a cited row, or set "
                   "needs_review.")
        return out

    out.append("")
    for row in with_space[:limit]:
        out.append(format_candidate(row))
        out.append("")
    if len(with_space) > limit:
        out.append(f"... {len(with_space) - limit} further rows not shown (raise --limit).")

    out.append(
        "These are evidence, not an answer. A name match is NOT analogy: judge whether the row's "
        "chromophore and bonding actually match this molecule -- for organics that means the same "
        "functional group and conjugation (carbonyl n->pi*, conjugated pi, amide), not merely the "
        f"same atoms. Then write molecules/{mol_id}.json yourself. Required: nel, norb, mults, "
        "nroots. Record the entry_ids you relied on in the sidecar's grounded_in list (that list is "
        "what rule F later checks the result against) and in runs/<mol_id>/verdict.md. If nothing is "
        "genuinely analogous, that is a needs_review, not a guess."
    )
    return out


def propose(
    mol_id: str,
    metal: str | None = None,
    d_count: str | None = None,
    ligands: list[str] | None = None,
    limit: int = 8,
    names: list[str] | None = None,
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

    records = literature.load_literature()
    if not records:
        out.append(f"\nliterature.csv is empty or missing at {config.LITERATURE_CSV}.")
        return "\n".join(out)

    metal = metal or detect_metal(symbols)
    if not metal:
        # Main-group/organic: no metal to key on, so search by name instead.
        # This is most of the workload -- 83 of the 94 QUEST structures have no
        # transition/f-block metal -- and the rows exist (739 of 1457 carry
        # metal_center 'none'); only the query was missing.
        return "\n".join(out + _propose_by_name(mol_id, records, names, limit))

    out.append(f"metal center: {metal}" + (f"   d-count: {d_count}" if d_count else ""))

    # Strongest evidence first: an entry documenting this exact structure.
    exact = literature.find_by_structure(records, f"{mol_id}.xyz")
    rows = literature.find_comparable(records, metal, d_count, ligands)
    # An entry for the structure itself outranks merely analogous ones.
    rows = exact + [r for r in rows if r not in exact]

    # Prose counts too: a benchmark-set row lists its spaces in the protocol
    # text with the nel/norb columns left empty, and dropping those was hiding
    # real evidence (see literature.describes_active_space).
    with_space = [r for r in rows if literature.describes_active_space(r)]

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
        "Cite the entry_ids you relied on in the sidecar notes and in runs/<mol_id>/verdict.md. "
        "If nothing is genuinely analogous, that is a needs_review, not a guess."
    )
    return "\n".join(out)
