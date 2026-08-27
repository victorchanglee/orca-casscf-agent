#!/usr/bin/env python3
"""Mechanics only: stage a molecule's geometry and submit its candidate guesses.

This decides NOTHING about chemistry. It copies the geometry named by
logs/spec_index.csv and submits the three cheap jobs every molecule needs
before any spec of it can be judged:

  sym    ROHF/RHF + ! UseSym   -- the HF total-energy gate (readback 1), the
                                 auto-detected point group, and the irrep
                                 index<->label convention.  A CASSCF job runs
                                 no SCF of its own, so this is the only place
                                 the gate value comes from (sweep_notes S1).
  nat    MP2 natural orbitals, unrelaxed density (manual 3.13's own guess
         recommendation)
  rlx    MP2 natural orbitals, relaxed density (manual 3.9) -- a genuinely
         different ordering, not a re-run; it is the one that matched
         acetone__s03 where the unrelaxed set did not.

The active space that each spec realises is fixed by the guess's irrep
sequence at the window positions (sweep_notes S7c), so having several
orderings on disk lets qtools/window_pattern.py pick the right one for free,
before any CASSCF attempt is spent.

Ground multiplicity is taken as the LOWEST multiplicity appearing among the
molecule's own specs.  That is not a guess about the chemistry: QUESTDB
includes the ground state in every state-average (cas/README.md), so the
ground multiplicity necessarily appears in the table.  It is still checked
against electron-count parity, and the run refuses rather than submitting an
impossible combination.

Usage:  python qtools/prep_molecule.py <canonical_name> [...]
"""
from __future__ import annotations

import csv
import os
import subprocess
import sys

QDBM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(QDBM, "qtools"))
import geometry_repair  # noqa: E402  (four reference files are corrupt)
ORCA = "/home/x-changlee/codes/orca_6_1_0_linux_x86-64_shared_openmpi418/orca"

SBATCH = """#!/bin/bash
#SBATCH --account=phy250069
#SBATCH -p shared
#SBATCH --time={time}
#SBATCH --nodes=1 --ntasks-per-node=16 --mem=64G
#SBATCH --job-name={name}
#SBATCH --output=job.o%j --error=job.e%j
cd "$SLURM_SUBMIT_DIR"
module purge
export PATH=$HOME/codes/openmpi416/ompi416/bin:$PATH
export LD_LIBRARY_PATH=$HOME/codes/openmpi416/ompi416/lib:$LD_LIBRARY_PATH
{orca} {inp} > {out}
echo "$SLURM_JOB_ID $? $(date -Is)" > JOB_FINISHED
"""

# SlowConv + a raised MaxIter are rule B's first step, applied up front rather
# than after a failure: the open-shell members of this set (alch2, bef, ...)
# do not converge in ORCA's default 125 SCF cycles, and the abort surfaces as
# "error termination in LEANSCF", which reads like a module fault rather than
# the ordinary SCF convergence failure it is.
SYM = """! {hf} {basis} AutoAux RIJCOSX UseSym LargePrint TightSCF SlowConv
%PAL NPROCS 16 END
%maxcore 3000
%scf
  MaxIter 500
end
* xyzfile {charge} {mult} {geom}
"""

NAT = """! {basis} {basis}/C RI-MP2 UseSym LargePrint TightSCF
%mp2
  density {density}
  natorbs true
end
%PAL NPROCS 16 END
%maxcore 3000
* xyzfile {charge} {mult} {geom}
"""


def specs_for(name):
    rows = [r for r in csv.DictReader(open(os.path.join(QDBM, "logs", "spec_index.csv")))
            if r["canonical_name"] == name and r["table_basis"] == "aug-cc-pVTZ"]
    if not rows:
        raise SystemExit("no in-scope specs for %s" % name)
    return rows


def prep(name, basis="aug-cc-pVTZ", submit=True):
    rows = specs_for(name)
    r0 = rows[0]
    nelec, charge = int(r0["n_electrons"]), int(r0["charge"])
    mult = min(int(r["mult"]) for r in rows)

    # parity is a hard constraint, checked before anything is submitted
    if (mult % 2 == 1) != (nelec % 2 == 0):
        raise SystemExit("%s: ground mult %d contradicts %d electrons" % (name, mult, nelec))

    src = os.path.join(QDBM, r0["geometry"])
    if not os.path.exists(src):
        raise SystemExit("%s: geometry %s missing" % (name, src))

    # one geometry per spec, so the existing tooling finds molecules/<mol_id>.xyz
    for r in rows:
        dst = os.path.join(QDBM, "molecules", r["mol_id"] + ".xyz")
        if not os.path.exists(dst):
            txt, note = geometry_repair.repair(open(src).read(), src)
            if note:
                print("    GEOMETRY %s" % note)
            open(dst, "w").write(txt)

    guess_id = r0["mol_id"]
    geom = guess_id + ".xyz"
    # UHF, not ROHF, for open shell. ROHF + aug-cc-pVTZ + UseSym fails on this
    # set: alch2 hit SCF NOT CONVERGED after 499 cycles even with SlowConv, and
    # bef "converged" twice to nonsense (-56.70 Eh, then +13.05 Eh -- POSITIVE
    # for a bound molecule). The UHF reference inside the RI-MP2 guess jobs
    # converged both without trouble (bef in 12 cycles at -114.162 Eh, the
    # physically expected value).
    #
    # Consequence for readback 1, which must be stated wherever a UHF gate is
    # used: UHF lies at or below ROHF variationally and carries spin
    # contamination, so "CASSCF below UHF" is a STRICTER test than the gate
    # CLAUDE.md describes. A spin-adapted CASSCF sitting slightly above UHF is
    # not automatically corrupt -- it has to be judged against ROHF before that
    # conclusion, not treated as a failure.
    hf = "RHF" if mult == 1 else "UHF"
    jobs = [
        ("sym", SYM.format(hf=hf, basis=basis, charge=charge, mult=mult, geom=geom), "01:00:00"),
        ("nat", NAT.format(basis=basis, density="unrelaxed", charge=charge, mult=mult, geom=geom), "04:00:00"),
        ("rlx", NAT.format(basis=basis, density="relaxed", charge=charge, mult=mult, geom=geom), "04:00:00"),
    ]
    out = []
    for tag, inp, wall in jobs:
        d = os.path.join(QDBM, "runs", guess_id, "guess_" + tag)
        os.makedirs(d, exist_ok=True)
        open(os.path.join(d, geom), "w").write(geometry_repair.repair(open(src).read(), src)[0])
        open(os.path.join(d, "g.inp"), "w").write(inp)
        open(os.path.join(d, "g.sbatch"), "w").write(SBATCH.format(
            time=wall, name="%s_%s" % (tag, name), orca=ORCA, inp="g.inp", out="g.out"))
        if submit:
            p = subprocess.run(["sbatch", "g.sbatch"], cwd=d, capture_output=True, text=True)
            out.append("%s/%s: %s" % (name, tag, (p.stdout or p.stderr).strip()))
    print("%-16s %2d specs  %d elec  charge %d  ground mult %d  (%s)"
          % (name, len(rows), nelec, charge, mult, hf))
    for o in out:
        print("   ", o)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    for n in sys.argv[1:]:
        prep(n)
