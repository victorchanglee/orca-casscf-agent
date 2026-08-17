"""Convert the QUESTDB repository into test/questdb/ for validation use.

QUESTDB (https://github.com/pfloos/QUESTDB, CC BY-SA 4.0) is a benchmark set of
highly accurate vertical excitation energies. Two parts of it are ingested here:

  data/cas/json/*_mrpt.json  the active space (orbitals per irrep) and the
                             state-averaging scheme used for every CASSCF-based
                             calculation, with the CASSCF / CASPT2 / NEVPT2 /
                             CASPT3 excitation energies that came out of them.
  data/json/TM/*.json        the 11 transition-metal diatomics, which carry the
                             near-FCI theoretical best estimate (TBE) each
                             method is measured against.

Geometries for the ingested molecules are copied verbatim from geometries/xyz/
(Angstrom, ORCA-ready) into test/questdb/structures/.

This is a **validation set only**: it lives under test/ and must not be used
to ground active-space or convergence decisions during a run. Benchmarking
the agent against it is only meaningful if the agent did not consult it while
deciding. See "Databases" in CLAUDE.md.

Values are copied, never inferred. QUEST states its active spaces as orbitals
per irrep, so `active_space_norb` is the sum of that tuple and
`active_space_nel` has no counterpart in the source — it is left empty rather
than reconstructed. Method columns that don't map onto one of the CSV's
canonical columns (CASPT2C, MS-/XMS-PT2, QD-NEVPT2, and the non-default
frozen-core variants) are preserved verbatim in `notes`.

Usage:
    python questdb_ingest.py --source /path/to/QUESTDB
    python questdb_ingest.py --clone          # clone a fresh copy to a temp dir
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]
OUT_DIR = BASE_DIR / "test" / "questdb"
OUT_CSV = OUT_DIR / "questdb.csv"
OUT_STRUCTURES = OUT_DIR / "structures"

QUESTDB_URL = "https://github.com/pfloos/QUESTDB.git"

FIELDNAMES = [
    "molecule",
    "record_type",
    "subset",
    "state",
    "spin",
    "transition_type",
    "irrep_labels",
    "active_space_irreps",
    "active_space_norb",
    "active_space_nel",
    "state_average_irreps",
    "casscf_eV",
    "caspt2_ipea_eV",
    "caspt2_noipea_eV",
    "caspt3_ipea_eV",
    "caspt3_noipea_eV",
    "sc_nevpt2_eV",
    "pc_nevpt2_eV",
    "cc3_eV",
    "ccsdt_eV",
    "cc4_eV",
    "ccsdtq_eV",
    "tbe_avtz_eV",
    "tbe_method",
    "safe",
    "structure_file",
    "source_file",
    "notes",
]

# QUEST's tables were pasted out of Symbol-font documents, so a few glyphs land
# in the Unicode private use area and would otherwise be unreadable.
PUA_REPLACEMENTS = {"": "pi", "": "^2"}

# Molecules whose cas/json stem doesn't match a geometries/xyz basename.
# A molecule with several deposited geometries (ground state vs. the S1
# geometry used for fluorescence, or several chain lengths) gets all of them.
STRUCTURE_ALIASES = {
    "c2": ["carbon_dimer"],
    "c2h": ["ethynyl"],
    "c3": ["carbon_trimer"],
    "criegee": ["Criegee_intermediate"],
    "cyanoacetylene": ["cyanoacetylene_1", "cyanoacetylene_2"],
    "cyanogen": ["cyanogen_1", "cyanogen_2"],
    "diazomethane": ["diazomethane_1", "diazomethane_2"],
    "formaldehyde": ["formaldehyde_1", "formaldehyde_2"],
    "ketene": ["ketene_1", "ketene_2"],
    "nitrosomethane": ["nitrosomethane_1", "nitrosomethane_2"],
    "streptocyanine": ["streptocyanine-c1", "streptocyanine-c3", "streptocyanine-c5"],
}

# An active-space cell is one or more parenthesised tuples. QUEST writes them
# as bare counts '(7,3,3,2)', as label:count pairs '(a’:6,a":3)', and with a
# trailing footnote letter when a cell holds several spaces: '(3,2,2,0)a
# (4,2,2,0)b (6,3,3,1)c' — one per footnote-defined method or basis.
TUPLE_RE = re.compile(r"\(([^)]*)\)\s*([a-z]?)")


def clean(text: str) -> str:
    for bad, good in PUA_REPLACEMENTS.items():
        text = text.replace(bad, good)
    return text.strip()


def normalize_header(header: str) -> str:
    """Strip the footnote markers and spacing noise QUEST's headers carry, so
    'PC- NEVPT2 (10 core)b' and 'PC-NEVPT2' compare equal on their method part.
    """
    h = clean(header)
    h = re.sub(r"\s+", " ", h)
    h = re.sub(r"[a-z]$", "", h)  # trailing footnote letter: CASSCFa -> CASSCF
    return h.upper()


def map_method(header: str) -> str | None:
    """Canonical CSV column for a QUEST method header, or None if the header
    has no canonical column (it is kept verbatim in `notes` instead)."""
    h = normalize_header(header)
    core = re.sub(r"\s*\(.*?\)\s*", "", h).strip()  # drop '(10 core)' etc.
    core = core.replace("- ", "-")

    if core == "CASSCF":
        return "casscf_eV"
    if core == "CASPT2 NOIPEA":
        return "caspt2_noipea_eV"
    if core == "CASPT2 IPEA":
        return "caspt2_ipea_eV"
    if core == "CASPT3 NOIPEA":
        return "caspt3_noipea_eV"
    if core == "CASPT3 IPEA":
        return "caspt3_ipea_eV"
    if core == "SC-NEVPT2":
        return "sc_nevpt2_eV"
    if core in ("PC-NEVPT2", "PV-NEVPT2"):
        # PV-NEVPT2 appears once (butadiene) and is a typo for PC-NEVPT2;
        # the discrepancy is recorded in `notes` by ingest_cas_file.
        return "pc_nevpt2_eV"
    return None


def sum_irreps(value: str) -> list[int]:
    """Total orbitals for each tuple in an active-space cell.

    '(7,3,3,2)' -> [15]; '(a’:6,a":3)' -> [9]; a cell holding several
    footnote-tagged spaces -> one total per space. Returns [] if any tuple
    fails to parse, rather than a partial answer.
    """
    totals = []
    for body, _footnote in TUPLE_RE.findall(clean(value)):
        counts = []
        for part in body.split(","):
            digits = re.search(r"(\d+)\s*$", part.strip())
            if not digits:
                return []
            counts.append(int(digits.group(1)))
        totals.append(sum(counts))
    return totals


def irrep_labels(header: str) -> str:
    """'Active space (a1,b1,b2,a2)' -> 'a1,b1,b2,a2'."""
    m = re.search(r"\((.*)\)", clean(header))
    return m.group(1) if m else ""


def find_structures(stem: str, xyz_dir: Path) -> list[str]:
    if stem.lower() in STRUCTURE_ALIASES:
        names = STRUCTURE_ALIASES[stem.lower()]
    else:
        names = [stem]
    found = []
    by_lower = {p.stem.lower(): p for p in xyz_dir.glob("*.xyz")}
    for name in names:
        path = by_lower.get(name.lower())
        if path:
            found.append(path.name)
    return found


def copy_structures(names: list[str], xyz_dir: Path) -> None:
    by_lower = {p.name.lower(): p for p in xyz_dir.glob("*.xyz")}
    for name in names:
        src = by_lower[name.lower()]
        shutil.copy2(src, OUT_STRUCTURES / src.name)


def ingest_cas_file(path: Path, xyz_dir: Path) -> list[dict]:
    doc = json.loads(path.read_text(encoding="utf-8"))
    headers = doc["headers"]
    stem = path.name[: -len("_mrpt.json")]
    structures = find_structures(stem, xyz_dir)

    as_header = next((h for h in headers if h.startswith("Active space")), "")
    sa_header = next((h for h in headers if h.startswith("State-average")), "")

    # First header wins for each canonical column; QUEST lists the default
    # frozen-core result first and the tighter-core variants after it.
    column_for: dict[str, str] = {}
    extras: list[str] = []
    for h in headers:
        if h in ("State", as_header, sa_header):
            continue
        col = map_method(h)
        if col and col not in column_for.values():
            column_for[h] = col
        else:
            extras.append(h)

    rows = []
    for entry in doc["data"]:
        row = {k: "" for k in FIELDNAMES}
        row["molecule"] = stem
        row["record_type"] = "cas_active_space"
        row["subset"] = "CAS"
        row["state"] = clean(entry.get("State", ""))
        row["irrep_labels"] = irrep_labels(as_header)
        row["active_space_irreps"] = clean(entry.get(as_header, ""))
        row["state_average_irreps"] = clean(entry.get(sa_header, ""))
        for header, col in column_for.items():
            row[col] = clean(str(entry.get(header, "")))

        notes = []
        totals = sum_irreps(entry.get(as_header, ""))
        if len(totals) == 1:
            row["active_space_norb"] = str(totals[0])
        elif len(totals) > 1:
            # Several spaces in one cell — which one goes with which method is
            # only stated in the paper's footnotes, so norb stays empty.
            notes.append("active_space_norb variants: " + ";".join(str(t) for t in totals))

        cored = [h for h in column_for if "core" in h.lower()]
        if cored:
            notes.append("frozen-core variant in header: " + "; ".join(cored))
        for h in extras:
            value = clean(str(entry.get(h, "")))
            if value:
                notes.append(f"{clean(h)}={value}")
        if any(normalize_header(h).startswith("PV-NEVPT2") for h in headers):
            notes.append("source header reads PV-NEVPT2 (read as PC-NEVPT2)")
        row["notes"] = " | ".join(notes)

        row["structure_file"] = ";".join(structures)
        row["source_file"] = f"data/cas/json/{path.name}"
        rows.append(row)
    return rows


def ingest_tm_file(path: Path, xyz_dir: Path) -> list[dict]:
    doc = json.loads(path.read_text(encoding="utf-8"))
    entries = doc if isinstance(doc, list) else [doc]
    stem = path.stem
    structures = find_structures(stem, xyz_dir)

    simple = {
        "CC3": "cc3_eV",
        "CCSDT": "ccsdt_eV",
        "CC4": "cc4_eV",
        "CCSDTQ": "ccsdtq_eV",
        "CASPT2": "caspt2_ipea_eV",
        "CASPT2 (No IPEA)": "caspt2_noipea_eV",
        "SC-NEVPT2": "sc_nevpt2_eV",
        "PC-NEVPT2": "pc_nevpt2_eV",
        "TBE/AVTZ": "tbe_avtz_eV",
        "Method": "tbe_method",
        "Safe ? (~50 meV)": "safe",
        "Type": "transition_type",
        "Spin": "spin",
    }

    rows = []
    for entry in entries:
        row = {k: "" for k in FIELDNAMES}
        row["molecule"] = stem
        row["record_type"] = "tm_reference"
        row["subset"] = "TM"
        row["state"] = clean(str(entry.get("State", "")))
        for key, col in simple.items():
            if key in entry and entry[key] is not None:
                row[col] = clean(str(entry[key]))
        row["structure_file"] = ";".join(structures)
        row["source_file"] = f"data/json/TM/{path.name}"
        rows.append(row)
    return rows


def clone_questdb(dest: Path) -> Path:
    subprocess.run(
        ["git", "clone", "--depth", "1", QUESTDB_URL, str(dest)],
        check=True,
    )
    return dest


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="questdb_ingest")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--source", type=Path, help="path to an existing QUESTDB checkout")
    group.add_argument("--clone", action="store_true", help="clone QUESTDB to a temp dir first")
    args = parser.parse_args(argv)

    tmp = None
    if args.clone:
        tmp = tempfile.TemporaryDirectory()
        source = clone_questdb(Path(tmp.name) / "QUESTDB")
    else:
        source = args.source

    cas_dir = source / "data" / "cas" / "json"
    tm_dir = source / "data" / "json" / "TM"
    xyz_dir = source / "geometries" / "xyz"
    for d in (cas_dir, tm_dir, xyz_dir):
        if not d.is_dir():
            print(f"not a QUESTDB checkout: missing {d}", file=sys.stderr)
            return 1

    OUT_STRUCTURES.mkdir(parents=True, exist_ok=True)

    rows: list[dict] = []
    for path in sorted(cas_dir.glob("*_mrpt.json")):
        rows.extend(ingest_cas_file(path, xyz_dir))
    for path in sorted(tm_dir.glob("*.json")):
        rows.extend(ingest_tm_file(path, xyz_dir))

    wanted: set[str] = set()
    for row in rows:
        wanted.update(n for n in row["structure_file"].split(";") if n)
    copy_structures(sorted(wanted), xyz_dir)

    with open(OUT_CSV, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDNAMES)
        writer.writeheader()
        writer.writerows(rows)

    molecules = {r["molecule"] for r in rows}
    missing = sorted({r["molecule"] for r in rows if not r["structure_file"]})
    print(f"{OUT_CSV.relative_to(BASE_DIR)}: {len(rows)} rows, {len(molecules)} molecules")
    print(f"{OUT_STRUCTURES.relative_to(BASE_DIR)}: {len(wanted)} .xyz files")
    if missing:
        print(f"no geometry matched for: {', '.join(missing)}")

    if tmp:
        tmp.cleanup()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
