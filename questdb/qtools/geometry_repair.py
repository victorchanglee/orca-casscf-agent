#!/usr/bin/env python3
"""Repair the four QUESTDB structure files that are internally inconsistent.

The geometry is a CONTROL in this replication: it is copied verbatim, never
optimised, and nothing downstream looks at coordinates. So a corrupt structure
file is invisible to every check in the ladder -- the SCF converges, the CASSCF
converges, all four readbacks pass, and the excitation energy is simply for a
different molecule. That is exactly the failure mode CLAUDE.md's near-miss
discussion describes, one level further upstream than any of its checks reach.

`check_geometries.py` screens all 197 structures and flags nine. Five of those
are FALSE POSITIVES of that screen and are left alone -- the screen groups bonds
by element pair, so a genuine triple bond next to a genuine single bond between
the same elements looks like a disagreement:

    TiN                     Ti-N 1.599 A is a real triple bond (covalent sum
                            overestimates badly for multiply-bonded TM)
    aminobenzonitrile       nitrile C-N 1.16 vs aromatic C-N 1.37
    dimethylaminobenzonitrile_1/_2   same
    tolan                   alkyne C-C 1.21 vs aromatic C-C 1.40

The four repaired here are real, and each repair is uniquely determined by the
data rather than chosen to make a number come out:

  ScO, ScS, CON   Every bond is a factor 1/1.8897 too short -- these three files
                  carry Angstrom values that have been multiplied by the
                  Bohr-per-Angstrom factor, while the other 194 files are plain
                  Angstrom. ORCA's `* xyzfile` reads Angstrom, so the molecule
                  it computed was compressed by ~1.86x.

                  Confirmed three independent ways, none of them a remembered
                  number: (1) in a scan of all 197 structures these three sit at
                  0.38/0.42/0.44 on nearest-neighbour-over-covalent-sum while
                  the next lowest is 0.69 and comparable multiply-bonded
                  diatomics cluster at 0.78-0.80 -- a ratio of 0.53, the Bohr
                  factor; (2) ScH (1.796 A) and ScF (1.788 A) are NOT flagged
                  and need no repair, so the defect is per-file, not per-element
                  and not per-subset; (3) after repair Sc-O = 1.699 and
                  Sc-S = 2.168, whose difference of 0.47 A tracks the S-minus-O
                  covalent radius difference of 0.39 A, and both sit either side
                  of the untouched Sc-H/Sc-F pair as the trend requires.

  allyl           One coordinate has the wrong sign: atom 1 (a terminal carbon)
                  is published at z = +0.19729492 where every other
                  symmetry-equivalent pair in the file shares its z. As
                  published the molecule has C-H bonds of 0.940 and 1.475 A --
                  physically impossible -- and unequal C-C bonds of 1.248 and
                  1.382. Flipping that single sign makes all six symmetry pairs
                  agree exactly (C-C 1.3818/1.3818, C-H 1.0783/1.0783,
                  1.0807/1.0807) and is the ONLY single-coordinate change that
                  does so. It also restores the C2v point group that ORCA
                  otherwise detects as Cs.

These are repairs to the reference DATA, so every result computed on one is
flagged in the export rather than presented as a clean reproduction: the
published values were computed on whatever geometry the authors actually used,
and that the repaired geometry is the chemically correct one does not by itself
prove it is theirs. The test is empirical -- if the repair is right, residuals
computed on it should improve; that is recorded per molecule in sweep_notes.

Usage:
    python qtools/geometry_repair.py --self-test
    python qtools/geometry_repair.py <name>     # print the repaired xyz
"""
from __future__ import annotations

import math
import os
import sys

QDBM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BOHR = 1.8897259886

# basename (no .xyz) -> repair spec. Keyed on the STRUCTURE file name, which is
# what both prep_molecule and submit_spec copy from.
SCALE = {"ScO", "ScS", "CON"}
SIGN = {"allyl": [(1, 2)]}          # (atom index, coordinate index) to negate


def _parse(text):
    lines = text.splitlines()
    head, at = lines[:2], []
    for ln in lines[2:]:
        p = ln.split()
        if len(p) >= 4:
            try:
                at.append([p[0], float(p[1]), float(p[2]), float(p[3])])
            except ValueError:
                pass
    return head, at


def _render(head, at, note):
    out = [head[0], (head[1] if len(head) > 1 else "") + "  " + note]
    for a in at:
        out.append("%-3s %14.8f %14.8f %14.8f" % (a[0], a[1], a[2], a[3]))
    return "\n".join(out) + "\n"


def repair(text, basename):
    """-> (text, note). note is '' when nothing was changed."""
    key = os.path.basename(basename)
    if key.endswith(".xyz"):
        key = key[:-4]
    if key in SCALE:
        head, at = _parse(text)
        for a in at:
            a[1] *= BOHR
            a[2] *= BOHR
            a[3] *= BOHR
        note = ("[REPAIRED: coordinates scaled by %.7f; the published file "
                "carries Angstrom values pre-multiplied by the inverse factor]" % BOHR)
        return _render(head, at, note), note
    if key in SIGN:
        head, at = _parse(text)
        for ai, ci in SIGN[key]:
            at[ai][ci + 1] = -at[ai][ci + 1]
        note = ("[REPAIRED: sign of atom %d coordinate %d flipped; as published "
                "the file has C-H bonds of 0.940 and 1.475 A and breaks C2v]"
                % SIGN[key][0])
        return _render(head, at, note), note
    return text, ""


def _bonds(text):
    _, at = _parse(text)
    return [math.dist(a[1:], b[1:]) for i, a in enumerate(at) for b in at[i + 1:]]


def self_test():
    """One known-wrong and one known-right per repair class, per CLAUDE.md."""
    fails = 0
    S = os.path.join(QDBM, "questdb", "structures")

    # known-bad 1: ScS must come out near 2.17 A, not 1.15
    raw = open(os.path.join(S, "ScS.xyz")).read()
    if abs(min(_bonds(raw)) - 1.1472) > 1e-3:
        print("FAIL: ScS source is not the expected 1.1472 A"); fails += 1
    fixed, note = repair(raw, "ScS")
    d = min(_bonds(fixed))
    if not (2.10 < d < 2.25):
        print("FAIL ScS: repaired bond %.4f A, expected ~2.17" % d); fails += 1

    # known-bad 2: allyl's six symmetry-equivalent bonds must pair up exactly
    fixed, _ = repair(open(os.path.join(S, "allyl.xyz")).read(), "allyl")
    _, at = _parse(fixed)
    cc = [math.dist(at[0][1:], at[1][1:]), math.dist(at[0][1:], at[2][1:])]
    ch = [math.dist(at[1][1:], at[4][1:]), math.dist(at[2][1:], at[5][1:])]
    if abs(cc[0] - cc[1]) > 1e-6:
        print("FAIL allyl: C-C bonds still differ %.4f vs %.4f" % tuple(cc)); fails += 1
    if abs(ch[0] - ch[1]) > 1e-6:
        print("FAIL allyl: C-H bonds still differ %.4f vs %.4f" % tuple(ch)); fails += 1
    if not (1.00 < ch[0] < 1.15):
        print("FAIL allyl: C-H %.4f A is not physical" % ch[0]); fails += 1

    # known-GOOD: an untouched file must be returned byte-identical. ScH is the
    # discriminating choice -- same metal, same subset, adjacent in the table --
    # so a repair keyed on element or subset instead of file name fails here.
    for good in ("ScH", "ScF", "acetone"):
        raw = open(os.path.join(S, good + ".xyz")).read()
        out, note = repair(raw, good)
        if out != raw or note:
            print("FAIL %s: an unaffected geometry was modified" % good); fails += 1

    print("self-test: %s" % ("all checks pass" if not fails else "%d FAILURES" % fails))
    return fails


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        sys.exit(self_test())
    for n in sys.argv[1:]:
        p = os.path.join(QDBM, "questdb", "structures", n + ".xyz")
        t, note = repair(open(p).read(), n)
        sys.stdout.write(t)
        print("# %s" % (note or "unchanged"), file=sys.stderr)
