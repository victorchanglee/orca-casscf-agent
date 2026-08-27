#!/usr/bin/env python3
"""Read back the orbital ordering ORCA actually finds in a guess file.

WHY THIS EXISTS. `window_pattern.py` originally took the ordering from the
`Natural Orbital Occupation Numbers` block that `%mp2 natorbs true` prints.
That is NOT reliably the order written into the `.mp2nat`. Measured on alch2
(open-shell doublet), the two agree through MO 12 and then diverge:

    printed NOON block : A1 B1 A1 B2 A1 B2 A1 B1 B1 A1  -> A1 5, B1 3, B2 2
    what ORCA READ     : A1 B1 A1 B2 A1 B2 A1 B2 B1 B2  -> A1 4, B1 2, B2 4

The natural occupations there are near-degenerate (0.0193, 0.0174, 0.0150,
0.0149, 0.0133, 0.0094), so the print order and the file order break ties
differently. The published space is A1 5, B1 3, B2 2, so the printed block
predicted a MATCH where the real ordering gives a mismatch -- a false
positive that cost seven submitted specs.

The fix is to stop inferring and measure: read the guess with `! moread
noiter`, which runs ZERO iterations and so cannot move what it is labelling,
and take the irreps from the `ORBITAL ENERGIES` listing ORCA prints. That is
the same ordering the CASSCF will window.

`! LargePrint` is required -- NormalPrint truncates the orbital listing, and a
truncated listing silently drops part of the window.

Usage:
    python qtools/order_probe.py <mol_id> <guess_tag> <charge> <mult> [basis]
"""
from __future__ import annotations

import os
import subprocess
import sys

QDBM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ORCA = "/home/x-changlee/codes/orca_6_1_0_linux_x86-64_shared_openmpi418/orca"

INP = """! {hf} {basis} AutoAux RIJCOSX UseSym LargePrint NoIter MOREAD
%moinp "{moinp}"
# NoIter: zero SCF iterations, so this cannot change the orbitals it exists to
# label. The ORBITAL ENERGIES listing below is the ordering the CASSCF will
# take its positional active-space window from.
#
# The {hf} keyword makes the input well-formed, but it does NOT buy an energy
# check, and an earlier version of this comment claimed it did. Measured: with
# `NoIter` ORCA reports `Total Energy calculation .... 0.000 sec` and
# `FINAL SINGLE POINT ENERGY 0.000000000000` whether or not a method keyword is
# present -- zero iterations means no energy is evaluated at all.
#
# So this probe has no empirical self-check, and cannot have one while NoIter is
# what guarantees it does not move the orbitals. What it has instead is a
# STRUCTURAL guarantee: zero iterations means the ORBITAL ENERGIES listing is of
# the orbitals actually in the file, not of anything re-optimised. That is a
# stronger argument than an energy comparison would be, but it is an argument
# rather than a measurement, and it is worth stating plainly rather than
# implying a check exists.
%PAL NPROCS 4 END
%maxcore 3000
* xyzfile {charge} {mult} {geom}
"""

SB = """#!/bin/bash
#SBATCH --account=phy250069
#SBATCH -p shared
#SBATCH --time=00:20:00
#SBATCH --nodes=1 --ntasks-per-node=4 --mem=16G
#SBATCH --job-name=ord_{name}
#SBATCH --output=job.o%j --error=job.e%j
cd "$SLURM_SUBMIT_DIR"
module purge
export PATH=$HOME/codes/openmpi416/ompi416/bin:$PATH
export LD_LIBRARY_PATH=$HOME/codes/openmpi416/ompi416/lib:$LD_LIBRARY_PATH
{orca} order.inp > order.out
echo "$SLURM_JOB_ID $? $(date -Is)" > ORDER_FINISHED
"""


def submit(mol_id, tag, charge, mult, basis="aug-cc-pVTZ"):
    d = os.path.join(QDBM, "runs", mol_id, "guess_" + tag)
    if not os.path.isdir(d):
        raise SystemExit("no such guess dir: %s" % d)
    moinp = None
    for cand in ("g.mp2nat", "g.gbw"):
        if os.path.exists(os.path.join(d, cand)):
            moinp = cand
            break
    if moinp is None:
        raise SystemExit("%s: no g.mp2nat or g.gbw to probe" % d)
    geom = mol_id + ".xyz"
    if not os.path.exists(os.path.join(d, geom)):
        raise SystemExit("%s: geometry %s missing" % (d, geom))
    open(os.path.join(d, "order.inp"), "w").write(
        INP.format(hf=("RHF" if int(mult) == 1 else "UHF"), basis=basis, moinp=moinp, charge=charge, mult=mult, geom=geom))
    open(os.path.join(d, "order.sbatch"), "w").write(
        SB.format(name="%s_%s" % (mol_id, tag), orca=ORCA))
    p = subprocess.run(["sbatch", "order.sbatch"], cwd=d, capture_output=True, text=True)
    print("%s/%s: %s" % (mol_id, tag, (p.stdout or p.stderr).strip()))


if __name__ == "__main__":
    if len(sys.argv) < 5:
        raise SystemExit(__doc__)
    submit(sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4]),
           sys.argv[5] if len(sys.argv) > 5 else "aug-cc-pVTZ")
