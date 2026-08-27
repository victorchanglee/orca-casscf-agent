"""Symmetry probe: label every orbital by irrep, without constraining anything.

Rule D's character checks infer sigma-vs-pi from Loewdin weights, which forces
a threshold between an sp hybrid (~50% p) and an s-dominated contaminant
(~12%), and leaves a delocalised orbital's "dominant atom" decided by a few
tenths of a percent of numerical noise. A point group answers both directly.

This probe is DIAGNOSTIC ONLY in the sense that matters: it reads a converged
.gbw, does no iterations, and writes nothing into any production input.
Constraining a CASSCF to an irrep is a separate decision with a hard failure
mode -- pick the wrong irrep and the target states are never computed at all.

It is NOT, however, free of side effects on what it describes. `! UseSym`
reorients, centres and *idealises* the geometry to match the detected point
group (manual 2.19), so the orbitals labelled here belong to the symmetrised
structure, not byte-for-byte to the input one. For labelling sigma vs pi that
is immaterial. Do not reuse these orbital energies as if they came from the
production geometry, and check `point_group` against what the molecule should
have -- SymThresh defaults to 1e-4 Bohr and ordinary coordinate noise silently
yields a lower group.

Writes runs/<mol>/orbital_irreps.json:
    {"point_group": "Cs",
     "orbitals": [{"no":10,"occ":2.0,"E":-0.42,"irrep":"A''"}, ...],
     "homo": 11, "lumo": 12}

Two uses:
  - rule D: an active orbital's irrep, instead of a p-character percentage.
  - recovering an active-electron count when a source gives the orbital count
    but not the electrons: take the n orbitals closest to the HOMO-LUMO
    midpoint in each irrep and count the occupied ones; nel is twice that.

Usage:
    python code/sym_probe.py --mol-id <mol_id> [--submit]
    python code/sym_probe.py --parse --mol-id <mol_id>
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from casscf_agent import config, state as state_mod  # noqa: E402

MO_RE = re.compile(r"^\s*(\d+)\s+([\d.]+)\s+(-?[\d.]+)\s+(-?[\d.]+)\s+(\d+)-(\S+)\s*$")
PG_RE = re.compile(r"Auto-detected point group\s*\.+\s*(\S+)")
# S174: ORCA supports only D2h and its subgroups; anything higher is silently
# REDUCED, and the irrep labels on every orbital belong to the reduced group,
# not the detected one. Recording only the detected group made ci_irrep refuse
# benzene ("unsupported point group 'D6h'") when ORCA had actually worked in
# D2h all along and the labels were perfectly usable.
RPG_RE = re.compile(r"Reduced point group\s*\.+\s*(\S+)")
# "  Irrep   A1 has   54 symmetry adapted basis functions (ofs=   0)" -- one
# line per irrep, in the ORDER ORCA lists them, and manual 3.13's own worked
# D2h example confirms that listing order IS the 0-based %casscf `irrep`
# index (its "Symmetries of active orbitals" block labels MO irreps 0..7 in
# exactly this listing order: Ag=0, B1g=1, B2g=2, ..., B3u=7). The trailing
# "N-LABEL" tag on each ORBITAL ENERGIES line (matched by MO_RE above) is NOT
# this index -- it is a per-irrep ORBITAL COUNTER (1st A1, 2nd A1, ...),
# confirmed on a real run where it read 10/5/4 instead of small integers.
IRREP_LIST_RE = re.compile(r"^\s*Irrep\s+(\S+)\s+has\s+\d+\s+symmetry adapted basis functions", re.MULTILINE)

# `{ri}` is normally "AutoAux RIJCOSX". A handful of molecules (linear ones with
# diffuse functions -- diacetylene, cyanoacetylene, allyl) die in the RI/J metric
# decomposition with "SHARK is not equipped to deal with this", and the manual's
# documented pivoted-Cholesky trim does NOT rescue them: measured on
# diacetylene__s00, PCDTrimAuxJ/PCDTrimAuxC both engaged (`PCD(Thresh=Auto)-ok`
# twice) and SHARK still bailed out of shark_setup_ri.cpp.
#
# The probe does ZERO iterations and only needs orbital labels, so it does not
# need an auxiliary basis at all. Dropping RI removes the failing step outright
# instead of trying to make it converge, and cannot change the labels: the
# orbitals are read from the .gbw, not recomputed.
INP = """! {basis} {ri}NormalPrint TightSCF {sym}NoIter MOREAD
%moinp "ref.gbw"
%PAL NPROCS 4 END
%maxcore 3000
{extra}* xyzfile {charge} {mult} {mol}.xyz
"""

# Pivoted-Cholesky trim of redundant auxiliary shells (manual 2.7.10.2), for the
# probes that die in the RI/J metric decomposition with
#
#   WARNING! Potentially linear dependencies in the auxiliary basis
#   ===>>    At the moment, SHARK is not equipped to deal with this
#
# It trims the AUXILIARY basis only, so the orbital basis -- which is a control
# -- is untouched and the probe still describes the same calculation. -1 is the
# documented automatic threshold; do not hand-pick one. Opt-in rather than
# default, so probes that already work are not silently changed, and the run
# must be checked for `PCD(Thresh=Auto)-ok` rather than assumed to have engaged.
# Loewdin reduced populations PER MO. CLAUDE.md: "`! LargePrint` does NOT print
# the Loewdin populations rule D reads -- a separate switch, without which rule D
# is unusable". The irrep label alone says which symmetry block an orbital sits
# in; it does not say whether an A1 orbital is a metal dz2, a metal 4s or a
# ligand sigma, which is exactly what character-based state identification needs
# (CLAUDE.md scoring: "Match by character, never by energy order"). Opt-in, since
# it makes the output substantially longer and existing probes do not need it.
POPULATIONS = """%Output
  Print[P_ReducedOrbPopMO_L] 1
end
"""

PCD_TRIM = """%basis
  PCDTrimAuxJ  Coulomb
  PCDTrimAuxC  Coulomb
  PCDThresh    -1
end
"""

# Fresh-guess variant: no prior .gbw needed, ordinary SCF iterations run (not
# NoIter/MOREAD) so a brand-new molecule can be probed for its point group and
# irrep-index<->label convention before any CASSCF attempt is built. This is
# reconnaissance, not a chemistry attempt -- it never writes into any
# production input, only orbital_irreps.json.
INP_FRESH = """! {basis} AutoAux RIJCOSX NormalPrint TightSCF UseSym
%PAL NPROCS 4 END
%maxcore 3000
* xyzfile {charge} {mult} {mol}.xyz
"""

SB = """#!/bin/bash
#SBATCH --account=phy250069
#SBATCH -p {partition}
#SBATCH --time=00:30:00
#SBATCH --nodes=1 --ntasks-per-node=4 --mem=16G
#SBATCH --job-name=sym_{mol}
#SBATCH --output=job.o%j --error=job.e%j
cd "$SLURM_SUBMIT_DIR"
module purge
export PATH=$HOME/codes/openmpi416/ompi416/bin:$PATH
export LD_LIBRARY_PATH=$HOME/codes/openmpi416/ompi416/lib:$LD_LIBRARY_PATH
{orca} s.inp > s.out
echo "$SLURM_JOB_ID $? $(date -Is)" > JOB_FINISHED
"""


def probe_dir(mol_id: str) -> str:
    return str(config.RUNS_DIR / mol_id / "sym")


def submit(mol_id: str, fresh: bool = False, basis: str | None = None,
           charge: int | None = None, mult: int | None = None,
           trim_aux: bool = False, no_ri: bool = False,
           populations: bool = False, no_usesym: bool = False) -> None:
    """fresh=True: no prior .gbw needed -- plain SCF+UseSym from scratch, for
    a molecule that has no CASSCF attempts yet. basis/charge/mult override the
    molecule's state.json (or are required outright if there's no state.json
    yet, i.e. this is being run before molecule_setup.init_state)."""
    st = state_mod.load_state(mol_id)
    d = probe_dir(mol_id)
    os.makedirs(d, exist_ok=True)
    subprocess.run(["cp", str(config.MOLECULES_DIR / f"{mol_id}.xyz"), d], check=True)

    use_basis = basis or (st.basis if st else None) or "aug-cc-pVTZ"
    use_charge = charge if charge is not None else (st.charge if st else 0)
    use_mult = mult if mult is not None else (st.mult_ground if st else None)
    if use_mult is None:
        raise SystemExit(f"{mol_id}: no --mult given and no state.json to read mult_ground from")

    if fresh:
        open(f"{d}/s.inp", "w").write(INP_FRESH.format(
            basis=use_basis, charge=use_charge, mult=use_mult, mol=mol_id))
    else:
        gbw = st.last_converged_gbw or st.last_gbw
        if not gbw or not os.path.exists(gbw):
            cand = sorted(glob.glob(str(config.RUNS_DIR / mol_id / "attempt_*" / f"{mol_id}.gbw")))
            gbw = cand[-1] if cand else None
        if not gbw:
            print(f"{mol_id}: no converged .gbw to probe (use --fresh for a molecule with no attempts yet)")
            return
        subprocess.run(["cp", gbw, f"{d}/ref.gbw"], check=True)
        open(f"{d}/s.inp", "w").write(INP.format(
            ri=("" if no_ri else "AutoAux RIJCOSX "),
            sym=("" if no_usesym else "UseSym "),
            extra=((PCD_TRIM if trim_aux else "")
                   + (POPULATIONS if populations else "")),
            basis=use_basis, charge=use_charge, mult=use_mult, mol=mol_id))

    from casscf_agent import site_config
    cfg = site_config.load()
    open(f"{d}/s.sbatch", "w").write(SB.format(
        mol=mol_id, partition=cfg.get("default_partition", "shared"),
        orca=site_config.orca_bin()))
    r = subprocess.run(["sbatch", "s.sbatch"], cwd=d, capture_output=True, text=True)
    print(f"{mol_id}: {r.stdout.strip() or r.stderr.strip()[:80]}")


def parse(mol_id: str) -> dict | None:
    out = f"{probe_dir(mol_id)}/s.out"
    if not os.path.exists(out):
        return None
    txt = open(out, errors="replace").read()
    pg = PG_RE.search(txt)
    i = txt.find("ORBITAL ENERGIES")
    if i < 0:
        return None
    j = txt.find("MOLECULAR ORBITALS", i)
    orbs = []
    for ln in txt[i: j if j > 0 else len(txt)].splitlines():
        m = MO_RE.match(ln)
        if m:
            # m.group(5) is a per-irrep orbital COUNTER, not the irrep index
            # -- see IRREP_LIST_RE's comment. Only the label (group 6) is
            # trustworthy from this line.
            orbs.append(dict(no=int(m.group(1)), occ=float(m.group(2)),
                             E=float(m.group(3)), irrep=m.group(6)))
    if not orbs:
        return None
    occ = [o for o in orbs if o["occ"] > 1.0]
    vir = [o for o in orbs if o["occ"] <= 1.0]
    # The irrep INDEX <-> LABEL convention ORCA used for THIS point group and
    # THIS molecule -- CLAUDE.md "Symmetry" is explicit that this is per-
    # point-group and must never be assumed from a different molecule. The
    # 0-based index is the position in ORCA's own "Number of irreps" listing
    # (IRREP_LIST_RE), confirmed against manual 3.13's worked D2h example.
    index_by_label = {label: idx for idx, label in enumerate(IRREP_LIST_RE.findall(txt))}
    rpg = RPG_RE.search(txt)
    res = dict(point_group=pg.group(1) if pg else "C1",
               reduced_point_group=(rpg.group(1) if rpg else
                                    (pg.group(1) if pg else "C1")), orbitals=orbs,
               homo=max(occ, key=lambda o: o["E"])["no"] if occ else None,
               lumo=min(vir, key=lambda o: o["E"])["no"] if vir else None,
               irrep_index_by_label=index_by_label)
    # NormalPrint truncates the listing around the frontier. That is fine for an
    # ordinary active space and NOT fine for a large one, so record the span so a
    # caller can tell whether its window actually fits inside what was printed.
    res["printed_range"] = [orbs[0]["no"], orbs[-1]["no"]]
    json.dump(res, open(f"{probe_dir(mol_id)}/../orbital_irreps.json", "w"), indent=1)
    return res


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mol-id", required=True)
    ap.add_argument("--submit", action="store_true")
    ap.add_argument("--parse", action="store_true")
    ap.add_argument("--fresh", action="store_true",
                     help="probe from a plain SCF guess, no prior .gbw needed "
                          "(a molecule with no CASSCF attempts yet)")
    ap.add_argument("--basis")
    ap.add_argument("--charge", type=int)
    ap.add_argument("--mult", type=int)
    ap.add_argument("--trim-aux", action="store_true",
                    help="add the manual-2.7.10.2 pivoted-Cholesky trim of "
                         "redundant AUXILIARY shells, for probes that die in "
                         "the RI/J metric decomposition with 'SHARK is not "
                         "equipped to deal with this'. Orbital basis untouched.")
    ap.add_argument("--no-usesym", dest="no_usesym", action="store_true",
                    help="S168: drop UseSym from the probe. REQUIRED for a run that was\nitself symmetry-free -- with UseSym, ORCA reports GuessMode=FMatrix and RE-DERIVES the\norbitals from the Fock matrix in the symmetry-adapted basis instead of reading the\nCASSCF ones, so every population and irrep label describes orbitals the run never had.\nWithout UseSym there are no irrep labels, but the Loewdin composition is of the actual\nactive orbitals, which is what rule D needs.")
    ap.add_argument("--populations", action="store_true",
                    help="also print LOEWDIN REDUCED ORBITAL POPULATIONS PER MO, "
                         "so orbital CHARACTER (metal dz2 vs 4s vs ligand sigma) "
                         "can be read, not just the irrep label")
    ap.add_argument("--no-ri", action="store_true",
                    help="drop AutoAux/RIJCOSX. The probe does zero iterations "
                         "and reads orbitals from the .gbw, so it needs no "
                         "auxiliary basis; this removes the failing RI step "
                         "rather than trying to make it converge.")
    a = ap.parse_args()
    if a.submit:
        submit(a.mol_id, fresh=a.fresh, basis=a.basis, charge=a.charge, mult=a.mult,
               trim_aux=a.trim_aux, no_ri=a.no_ri,
               populations=a.populations, no_usesym=a.no_usesym)
    if a.parse:
        r = parse(a.mol_id)
        if not r:
            print(f"{a.mol_id}: no parseable probe output")
            return
        print(f"{a.mol_id}: point group {r['point_group']}, "
              f"{len(r['orbitals'])} orbitals printed "
              f"(MO {r['printed_range'][0]}-{r['printed_range'][1]}), "
              f"HOMO {r['homo']} LUMO {r['lumo']}")
        byirr: dict[str, int] = {}
        for o in r["orbitals"]:
            byirr[o["irrep"]] = byirr.get(o["irrep"], 0) + 1
        print("   printed orbitals by irrep:", byirr)
        print("   irrep index <-> label:", r["irrep_index_by_label"])


if __name__ == "__main__":
    main()
