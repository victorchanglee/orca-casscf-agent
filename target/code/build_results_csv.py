"""Build a single human-readable CSV combining, per attempt, for every molecule
under MOLECULES_DIR/RUNS_DIR:
  - the escalation-ladder decision and reasoning (from logs/decisions.csv,
    including the attempt-0 "initial grounding" row a sidecar's author logs)
  - the excitation energies parsed straight from that attempt's .out, when
    the attempt reached the SA-CASSCF transition-energies table

One row per (mol_id, attempt). excitation_energies_eV packs every state as
"mult/root=dE_eV" separated by ';' so the file stays one-row-per-attempt
instead of exploding into one row per state -- the per-state detail is
still all there, just packed into one cell.

Usage:
    CASSCF_AGENT_BASE_DIR=test/questdb/benchmark \
    CASSCF_AGENT_SITE_CONFIG=site/config.json \
    python3 build_results_csv.py [--out logs/results.csv]
"""

from __future__ import annotations

import argparse
import csv
from pathlib import Path

from casscf_agent import config, parsing, state


def _load_decisions() -> dict[tuple[str, int], dict]:
    rows: dict[tuple[str, int], dict] = {}
    if not config.DECISIONS_LOG.exists():
        return rows
    with open(config.DECISIONS_LOG, newline="") as f:
        for row in csv.DictReader(f):
            try:
                key = (row["mol_id"], int(row["attempt"]))
            except (KeyError, ValueError):
                continue
            # last write wins if a mol_id/attempt pair was logged more than
            # once (e.g. a session override re-recorded the same attempt)
            rows[key] = row
    return rows


def _format_excitations(roots_by_mult: dict[int, dict[int, float]]) -> str:
    parts = []
    for mult in sorted(roots_by_mult):
        for root in sorted(roots_by_mult[mult]):
            de = roots_by_mult[mult][root]
            parts.append(f"{mult}/{root}={de:.4f}")
    return ";".join(parts)


def build_rows() -> list[dict]:
    decisions = _load_decisions()
    out_rows = []
    for mol_id in state.discover_molecules():
        st = state.load_state(mol_id)
        mol_dir = config.RUNS_DIR / mol_id
        if not mol_dir.exists():
            continue
        attempt_dirs = sorted(mol_dir.glob("attempt_*"))
        for adir in attempt_dirs:
            attempt_no = int(adir.name.split("_")[1])
            out_path = adir / f"{mol_id}.out"
            excitations_casscf = ""
            excitations_nevpt2 = ""
            casscf_converged = ""
            nel = norb = ""
            if out_path.exists():
                orca_result = parsing.parse_orca_output(out_path)
                # Two separate ORCA tables (parsing.py: SA-CASSCF TRANSITION
                # ENERGIES vs the later, separate NEVPT2 TRANSITION ENERGIES) --
                # kept as two columns rather than one, because the two are only
                # comparable to a matching QUEST reference column each
                # (casscf_eV vs sc_nevpt2_eV): conflating them into a single
                # "excitation_energies_eV" column (the old behavior) silently
                # scored NEVPT2 numbers against QUEST's bare-CASSCF column
                # whenever do_nevpt2 succeeded, without anything recording
                # that the level of theory had switched attempt-to-attempt.
                excitations_casscf = _format_excitations(orca_result.roots_by_mult)
                excitations_nevpt2 = _format_excitations(orca_result.nevpt2_roots_by_mult)
                casscf_converged = orca_result.casscf_converged
            row = decisions.get((mol_id, attempt_no), {})
            if st is not None:
                nel, norb = st.active_space.nel, st.active_space.norb
            out_rows.append({
                "mol_id": mol_id,
                "attempt": attempt_no,
                "timestamp": row.get("timestamp", ""),
                "diagnosis": row.get("diagnosis", ""),
                "action_taken": row.get("action_taken", ""),
                "comments": row.get("reasoning", ""),
                "casscf_converged": casscf_converged,
                "active_space_nel": nel,
                "active_space_norb": norb,
                "mults": st.mults if st else "",
                "nroots": st.nroots if st else "",
                "grounded_in": ";".join(st.grounded_in) if st else "",
                "grounding_type": (st.grounding_type or "literature") if st else "",
                "excitation_energies_eV_casscf": excitations_casscf,
                "excitation_energies_eV_nevpt2": excitations_nevpt2,
                "molecule_status": st.status if st else "",
            })
    return out_rows


FIELDNAMES = [
    "mol_id", "attempt", "timestamp", "molecule_status", "diagnosis", "action_taken",
    "active_space_nel", "active_space_norb", "mults", "nroots",
    "excitation_energies_eV_casscf", "excitation_energies_eV_nevpt2",
    "grounded_in", "grounding_type", "casscf_converged", "comments",
]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default=None, help="output CSV path (default: logs/results.csv)")
    args = parser.parse_args()
    out_path = Path(args.out) if args.out else config.LOGS_DIR / "results.csv"

    rows = build_rows()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDNAMES)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)

    print(f"{len(rows)} attempt row(s) written to {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
