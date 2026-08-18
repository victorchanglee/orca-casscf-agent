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

INP = """! {basis} AutoAux RIJCOSX NormalPrint TightSCF UseSym NoIter MOREAD
%moinp "ref.gbw"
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


def submit(mol_id: str) -> None:
    st = state_mod.load_state(mol_id)
    d = probe_dir(mol_id)
    os.makedirs(d, exist_ok=True)
    gbw = st.last_converged_gbw or st.last_gbw
    if not gbw or not os.path.exists(gbw):
        cand = sorted(glob.glob(str(config.RUNS_DIR / mol_id / "attempt_*" / f"{mol_id}.gbw")))
        gbw = cand[-1] if cand else None
    if not gbw:
        print(f"{mol_id}: no converged .gbw to probe")
        return
    subprocess.run(["cp", gbw, f"{d}/ref.gbw"], check=True)
    subprocess.run(["cp", str(config.MOLECULES_DIR / f"{mol_id}.xyz"), d], check=True)
    open(f"{d}/s.inp", "w").write(INP.format(
        basis=st.basis or "aug-cc-pVTZ", charge=st.charge, mult=st.mult_ground, mol=mol_id))
    from casscf_agent import site_config
    cfg = site_config.load()
    open(f"{d}/s.sbatch", "w").write(SB.format(
        mol=mol_id, partition=cfg.get("default_partition", "shared"),
        orca=cfg.get("orca_path", "orca")))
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
            orbs.append(dict(no=int(m.group(1)), occ=float(m.group(2)),
                             E=float(m.group(3)), irrep=m.group(6)))
    if not orbs:
        return None
    occ = [o for o in orbs if o["occ"] > 1.0]
    vir = [o for o in orbs if o["occ"] <= 1.0]
    res = dict(point_group=pg.group(1) if pg else "C1", orbitals=orbs,
               homo=max(occ, key=lambda o: o["E"])["no"] if occ else None,
               lumo=min(vir, key=lambda o: o["E"])["no"] if vir else None)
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
    a = ap.parse_args()
    if a.submit:
        submit(a.mol_id)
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


if __name__ == "__main__":
    main()
