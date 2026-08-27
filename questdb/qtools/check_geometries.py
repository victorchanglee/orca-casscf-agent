#!/usr/bin/env python3
"""Screen every QUESTDB geometry for physically impossible bond lengths.

The geometry is a CONTROL in this replication -- it is copied verbatim and
never optimised -- so a corrupt coordinate is invisible to every downstream
check: the SCF converges, the CASSCF converges, the excitation energy comes
out plausible, and the number is simply wrong. Nothing in the escalation
ladder looks at coordinates.

The screen is deliberately crude and threshold-free where it can be. For each
atom it takes the distance to its NEAREST neighbour and compares against
covalent radii (Cordero) for that element pair:

  * nearest neighbour much SHORTER than the covalent sum -> atoms on top of
    each other, or a coordinate with the wrong sign;
  * a hydrogen with no neighbour inside a generous cutoff -> a detached atom.

Both are orders of magnitude away from ordinary bond-length variation, which
is what makes them safe to flag; anything marginal is reported with its
numbers rather than judged.

Validated on two known cases (run --self-test):
  known-good  acetone.xyz  -- all C-H 1.08-1.09, C-C 1.52, C=O 1.21
  known-bad   allyl.xyz    -- carries a C-H of 0.94 A and unequal C-C bonds

Usage:  python qtools/check_geometries.py [--self-test]
"""
from __future__ import annotations

import glob
import math
import os
import sys

QDBM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STRUCT = os.path.join(QDBM, "questdb", "structures")

# Cordero covalent radii (Angstrom), the same source CLAUDE.md's rule-D atom
# check uses.
R = {"H": 0.31, "He": 0.28, "Li": 1.28, "Be": 0.96, "B": 0.84, "C": 0.76,
     "N": 0.71, "O": 0.66, "F": 0.57, "Ne": 0.58, "Na": 1.66, "Mg": 1.41,
     "Al": 1.21, "Si": 1.11, "P": 1.07, "S": 1.05, "Cl": 1.02, "Ar": 1.06,
     "K": 2.03, "Ca": 1.76, "Sc": 1.70, "Ti": 1.60, "V": 1.53, "Cr": 1.39,
     "Mn": 1.39, "Fe": 1.32, "Co": 1.26, "Ni": 1.24, "Cu": 1.32, "Zn": 1.22,
     "Ga": 1.22, "Ge": 1.20, "As": 1.19, "Se": 1.20, "Br": 1.20, "Kr": 1.16}

SHORT = 0.75   # nearest neighbour below this fraction of the covalent sum
FAR = 1.60     # nearest neighbour above this fraction -> atom looks detached


def read_xyz(path):
    lines = open(path, errors="replace").read().splitlines()
    at = []
    for ln in lines[2:]:
        p = ln.split()
        if len(p) >= 4:
            try:
                at.append((p[0].capitalize(), [float(x) for x in p[1:4]]))
            except ValueError:
                pass
    return at


BOHR = 1.8897259886


def nearest(at):
    """(index, element, neighbour index, neighbour element, distance) per atom."""
    out = []
    for i, (ei, xi) in enumerate(at):
        best, bj = None, None
        for j, (ej, xj) in enumerate(at):
            if i == j:
                continue
            d = math.dist(xi, xj)
            if best is None or d < best:
                best, bj = d, j
        out.append((i, ei, bj, at[bj][0], best))
    return out


def screen(path):
    at = read_xyz(path)
    if len(at) < 2:
        return []
    bad = []
    nn = nearest(at)

    # --- (1) every bond uniformly short by ~the Bohr factor -> wrong UNIT.
    # Checked before the per-atom test, because a unit error trips that test on
    # every atom at once and would otherwise be reported as many separate
    # faults rather than one cause.
    ratios = [d / (R.get(ei, 1.0) + R.get(ej, 1.0)) for _, ei, _, ej, d in nn]
    scaled = [d * BOHR / (R.get(ei, 1.0) + R.get(ej, 1.0)) for _, ei, _, ej, d in nn]
    # 0.60, not SHORT: a genuine triple bond between heavier atoms is already
    # short against a single-bond covalent sum (TiN sits at 0.69 and is
    # correct), so the unit hypothesis must be reserved for distances no bond
    # order can explain. The scaled window's lower edge is loose for the same
    # reason -- a metal multiple bond stays well under the covalent sum even
    # after conversion.
    if max(ratios) < 0.60 and all(0.65 <= s <= 1.35 for s in scaled):
        return ["UNIT ERROR: every bond is short by about the Bohr factor, and "
                "multiplying by %.4f puts all of them in the normal covalent "
                "range. This file is in BOHR; ORCA's `* xyzfile` reads "
                "ANGSTROM." % BOHR]

    # --- (2) chemically equivalent bonds that disagree with each other.
    # Threshold-free in the sense that matters: ordinary bond-length variation
    # within one element pair in one molecule is a couple of percent, so a
    # spread of tens of percent is a different kind of object entirely. This is
    # what catches a single flipped coordinate, which leaves every individual
    # bond inside the covalent range while making equivalent bonds unequal.
    by_pair = {}
    for _, ei, _, ej, d in nn:
        by_pair.setdefault(tuple(sorted((ei, ej))), []).append(d)
    for pair, ds in sorted(by_pair.items()):
        if len(ds) > 1 and min(ds) > 0 and max(ds) / min(ds) > 1.15:
            bad.append("%s-%s nearest-neighbour distances disagree: %s A "
                       "(spread %.0f%%) -- equivalent bonds in one molecule "
                       "should not differ this much"
                       % (pair[0], pair[1], ", ".join("%.3f" % x for x in sorted(ds)),
                          100 * (max(ds) / min(ds) - 1)))

    # --- (3) per-atom impossibilities.
    for i, ei, bj, ej, d in nn:
        s = R.get(ei, 1.0) + R.get(ej, 1.0)
        if d < SHORT * s:
            bad.append("atom %d %s-%s(%d) nearest neighbour %.3f A vs covalent %.3f (%.0f%%)"
                       % (i, ei, ej, bj, d, s, 100 * d / s))
        elif d > FAR * s:
            bad.append("atom %d %s isolated: nearest neighbour %s(%d) at %.3f A vs covalent %.3f"
                       % (i, ei, ej, bj, d, s))
    return bad


def self_test():
    fails = 0
    good = screen(os.path.join(STRUCT, "acetone.xyz"))
    if good:
        print("FAIL known-good: acetone flagged ->", good)
        fails += 1
    bad = screen(os.path.join(STRUCT, "allyl.xyz"))
    if not bad:
        print("FAIL known-bad: allyl not flagged")
        fails += 1
    print("self-test:", "pass" if not fails else "%d FAILURES" % fails)
    return fails


def main():
    if "--self-test" in sys.argv:
        sys.exit(self_test())
    files = sorted(glob.glob(os.path.join(STRUCT, "*.xyz")))
    flagged = 0
    for f in files:
        b = screen(f)
        if b:
            flagged += 1
            print("%s" % os.path.basename(f))
            for x in b:
                print("    " + x)
    print("\n%d geometries screened, %d flagged" % (len(files), flagged))


if __name__ == "__main__":
    main()
