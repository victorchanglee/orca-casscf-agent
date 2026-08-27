#!/usr/bin/env python3
"""Screen every stored HF reference energy for a collapsed SCF.

WHY. Under `! UseSym`, ORCA's `SymRelaxSCF` defaults to **False** (manual 2.19,
Table 2.67: "Indicates whether orbital occupation numbers of each irreducible
representation are allowed to change during SCF"). The per-irrep occupations are
therefore frozen at whatever the initial guess assigned, and if the guess picks
the wrong distribution the SCF converges -- with a clean `SCF CONVERGED AFTER n
CYCLES` banner -- to a completely different electronic state.

Measured on allyl (C3H5, 23 electrons):

    default (SymRelaxSCF False) :  -59.727 Eh   "SCF CONVERGED AFTER 56 CYCLES"
    SymRelaxSCF true            : -116.513 Eh

A **56.8 Eh** error reported as success. Nothing in the run says so: the
electron count is right, the basis dimension is right, the point group is right,
the geometry read-back is exact. This is the failure CLAUDE.md's "never accept a
calculation on a sanity check that cannot fail" rule describes -- counts are
fixed by the basis and the formula, not by the solution.

An HF gate is the FIRST readback and everything else is judged against it, so a
collapsed gate silently poisons every CASSCF verdict for that molecule: a sound
run looks corrupt, and a corrupt run can look sound.

THE SCREEN. A molecule's HF energy must lie below the sum of its atoms'
spin-restricted HF energies (it is bound) but within a chemically sensible
binding window of it. Atomic HF limits are tabulated below; they are textbook
numbers, not fitted, and the screen only has to separate "a few eV of binding"
from "tens of hartrees adrift", which is three orders of magnitude of margin.

Bands, per molecule, on `E_HF - sum(atomic HF)`:
    below -2.0 Eh per heavy atom : implausibly overbound  -> flag
    above +1.0 Eh                : unbound, i.e. collapsed -> flag
Anything in between is normal and is not reported. The +1.0 Eh cut (not 0) is
explained at the test itself: bare atoms, cations and weakly-bound species sit
0.002-0.395 Eh above the neutral free-atom sum for reasons that are not
collapses, while the failure being screened for is 56.8 Eh.

Screened across all 70 stored references: allyl was the ONLY collapse.

Usage:
    python qtools/check_hf_sanity.py [--self-test]
"""
from __future__ import annotations

import csv
import os
import sys

QDBM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Spin-restricted atomic HF energies near the basis-set limit (Eh), textbook
# values. Only the magnitude matters here -- the screen's margin is enormous.
ATOM = {
    "H": -0.5000, "He": -2.8617, "Li": -7.4327, "Be": -14.5730, "B": -24.5291,
    "C": -37.6886, "N": -54.4009, "O": -74.8094, "F": -99.4093, "Ne": -128.5471,
    "Na": -161.8589, "Mg": -199.6146, "Al": -241.8767, "Si": -288.8544,
    "P": -340.7188, "S": -397.5049, "Cl": -459.4821, "Ar": -526.8175,
    "K": -599.1646, "Ca": -676.7582, "Sc": -759.7357, "Ti": -848.4060,
    "V": -942.8843, "Cr": -1043.3563, "Mn": -1149.8662, "Fe": -1262.4437,
    "Co": -1381.4146, "Ni": -1506.8709, "Cu": -1638.9637, "Zn": -1777.8481,
}


def atoms_of(path):
    out = []
    for ln in open(path, errors="replace").read().splitlines()[2:]:
        p = ln.split()
        if len(p) >= 4:
            out.append(p[0].capitalize())
    return out


def geom_for(name):
    """The structure file backing an hf_reference row.

    Rows are keyed on the molecule OR, for molecules spanning two structures
    (the `[F]` rows), on the geometry stem itself -- `cyanogen_2`. Try the stem
    against questdb/structures/ first, so those rows are screened rather than
    silently reported as "no geometry found" and skipped: an unscreened gate is
    exactly the thing this file exists to catch.
    """
    direct = os.path.join(QDBM, "questdb", "structures", name + ".xyz")
    if os.path.exists(direct):
        return direct
    for r in csv.DictReader(open(os.path.join(QDBM, "logs", "spec_index.csv"))):
        if r["canonical_name"] == name:
            return os.path.join(QDBM, r["geometry"])
    return None


def judge(e_hf, syms):
    """-> (verdict, sum_atomic, binding). verdict is '' when fine."""
    if any(s not in ATOM for s in syms):
        return "unknown element %s" % [s for s in syms if s not in ATOM], None, None
    tot = sum(ATOM[s] for s in syms)
    binding = e_hf - tot
    heavy = max(1, sum(1 for s in syms if s != "H"))
    # The cut is at +1.0 Eh, not at 0. Three effects put a SOUND run slightly
    # above the free-atom sum and none of them is a collapse:
    #   * a bare ATOM binds by exactly 0 (beryllium);
    #   * a CATION is compared against neutral atomic limits (co+, n2+ sit
    #     0.2-0.4 Eh high for that reason alone);
    #   * the molecule is computed in a finite basis while the atomic table is
    #     near the basis-set limit, and weakly-bound species (ZnO, ZnS, ClO2)
    #     land 0.002-0.06 Eh high.
    # Measured, those five span 0.002-0.395 Eh. The failure this screen exists
    # for is allyl at +56.8 Eh. Two orders of magnitude separate them, so the
    # threshold is not a tuned parameter -- anywhere in 1-10 Eh gives the same
    # verdicts.
    if binding > 1.0:
        return ("COLLAPSED SCF: %.3f Eh ABOVE the sum of its free atoms -- a bound "
                "molecule cannot be" % binding), tot, binding
    if binding < -2.0 * heavy:
        return ("implausibly overbound: %.3f Eh below free atoms (%.2f per heavy "
                "atom)" % (binding, binding / heavy)), tot, binding
    return "", tot, binding


def main(argv):
    rows = list(csv.DictReader(open(os.path.join(QDBM, "logs", "hf_reference.csv"))))
    bad = 0
    for r in rows:
        g = geom_for(r["molecule"])
        if not g or not os.path.exists(g):
            print("%-24s no geometry found" % r["molecule"])
            continue
        syms = atoms_of(g)
        v, tot, b = judge(float(r["hf_energy_eh"]), syms)
        if v:
            bad += 1
            print("%-24s E=%14.5f  free atoms=%14.5f" % (r["molecule"], float(r["hf_energy_eh"]), tot))
            print("      %s" % v)
            print("      source: %s" % r["source"])
    print("\n%d HF references screened, %d flagged" % (len(rows), bad))
    return 1 if bad else 0


def self_test():
    """One known-collapsed and one known-good, per CLAUDE.md's rule."""
    fails = 0
    allyl = ["C", "C", "C", "H", "H", "H", "H", "H"]
    v, _, _ = judge(-59.727, allyl)          # the measured collapsed value
    if "COLLAPSED" not in v:
        print("FAIL: the measured allyl collapse (-59.727) was not flagged"); fails += 1
    v, _, b = judge(-116.5125, allyl)        # the measured correct value
    if v:
        print("FAIL: the correct allyl energy (-116.5125) was flagged: %s" % v); fails += 1
    # a real molecule from the sweep must pass
    v, _, _ = judge(-15.152651, ["Be", "H"])
    if v:
        print("FAIL: BeH -15.1527 flagged: %s" % v); fails += 1
    # known-GOOD, and the discriminating ones: a bare atom, a cation and a
    # weakly-bound diatomic must all PASS despite sitting above the neutral
    # free-atom sum. These are what a zero threshold got wrong.
    for e, sy, why in ((-14.57288, ["Be"], "a bare atom binds by 0"),
                       (-112.30315, ["C", "O"], "a cation vs neutral atomic limits"),
                       (-1852.59307, ["Zn", "O"], "weakly bound in a finite basis")):
        v, _, _ = judge(e, sy)
        if v:
            print("FAIL (%s): %s" % (why, v)); fails += 1
    # and something absurdly overbound must fail
    v, _, _ = judge(-500.0, allyl)
    if not v:
        print("FAIL: an absurdly overbound value was not flagged"); fails += 1
    print("self-test: %s" % ("all checks pass" if not fails else "%d FAILURES" % fails))
    return fails


if __name__ == "__main__":
    sys.exit(self_test() if "--self-test" in sys.argv else main(sys.argv))
