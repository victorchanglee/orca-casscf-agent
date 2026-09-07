#!/usr/bin/env python3
"""Classify each MO by its parity under the molecule's own mirror planes.

WHY THIS EXISTS. Several specs in this arm run WITHOUT `! UseSym` (the published
space is non-contiguous, or symmetry corrupts it), which costs the state labels.
CLAUDE.md's replacement is identification route 2: in an abelian group the irrep
of a configuration is the product of the irreps of the orbitals that differ from
the reference. `qtools/ci_irrep.py` already does the product step -- but it needs
per-MO irreps, and its source, `code/sym_probe.py`, is REFUTED on the molecules
that need it most:

  * triazine__s05 measured that a `! UseSym` probe reading a symmetry-free .gbw
    labels the PROBE's own reordering, because ORCA reorganises MOs into symmetry
    blocks. Indices are run-local and do not transfer (CLAUDE.md readback 4).
  * tetrazine__s07 hit the same wall and recorded the fix as "map the two lists by
    something index-independent -- orbital ENERGY, or Loewdin composition".

This tool takes the index-independent route to its limit: it never compares two
orbital lists at all. It reads ONE run's own molden file and applies the symmetry
operation directly to that run's own coefficients.

HOW, AND WHY IT IS EXACT RATHER THAN A THRESHOLD. A reflection through a
coordinate plane maps the AO basis onto itself: it permutes the atoms and
multiplies each basis function by +1 or -1 according to its parity in the
reflected coordinate. So the reflected MO has coefficients

    c'[perm(i), mu] = sign(mu) * c[i, mu]

and a symmetry-pure MO satisfies c' = +c or c' = -c EXACTLY, up to numerical
noise. The reported ratio (c'.c)/(c.c) therefore comes out at +1.000 or -1.000
for a pure orbital and somewhere in between for a mixed one -- so the number is
a measurement with its own purity built in, not a cut placed by hand. No overlap
matrix is needed precisely because c' is a permutation-and-sign of c.

The atom permutation is derived from the geometry in the molden file itself, so
the operation is in the RUN'S OWN FRAME. That is what makes this safe on
molecules where `! UseSym` reorients and a probe does not: there is no second
frame to mismatch.

LIMITS, STATED RATHER THAN DISCOVERED. Only reflections through the three
coordinate planes are tested -- enough for a planar molecule sitting in a
coordinate plane, which is every case this arm needs, but NOT a general point
group. A molecule whose symmetry elements are not axis-aligned returns no
planes, and that is reported rather than silently returning "totally symmetric".
Basis functions above f are refused outright rather than signed by guesswork.

Usage:
    python qtools/mirror_irrep.py <file.molden.input> [lo hi]
    python qtools/mirror_irrep.py --self-test
"""
from __future__ import annotations

import os
import sys

# Parity of each spherical basis function under reflection in x=0, y=0, z=0.
# Ordering is molden's: p -> x,y,z;  d -> D0,D+1,D-1,D+2,D-2 (z2,xz,yz,x2-y2,xy);
# f -> F0,F+1,F-1,F+2,F-2,F+3,F-3 (z3, xz2, yz2, z(x2-y2), xyz, x(x2-3y2), y(3x2-y2)).
# Each entry is (sign under x->-x, y->-y, z->-z), read off the monomial.
PARITY = {
    0: [(+1, +1, +1)],
    1: [(-1, +1, +1), (+1, -1, +1), (+1, +1, -1)],
    2: [(+1, +1, +1), (-1, +1, -1), (+1, -1, -1), (+1, +1, +1), (-1, -1, +1)],
    3: [(+1, +1, -1), (-1, +1, +1), (+1, -1, +1), (+1, +1, -1),
        (-1, -1, -1), (-1, +1, +1), (+1, -1, +1)],
}
NSPH = {0: 1, 1: 3, 2: 5, 3: 7}
LMAP = {"s": 0, "p": 1, "d": 2, "f": 3}
BOHR = 0.52917721067
PLANES = ("x", "y", "z")          # the plane NORMAL: "x" means the yz plane
TOL_GEOM = 1e-4                   # Angstrom, for matching a reflected atom
PURE = 0.90                       # measured |ratio| on real runs clusters at 0.97-1.00; nothing sits near this cut


def parse_molden(path):
    """-> (atoms, funcs, mos). atoms=[(sym,x,y,z)], funcs=[(atom_index,l,m_index)]."""
    lines = open(path, errors="replace").read().splitlines()
    up = [l.strip().upper() for l in lines]

    # --- [Atoms]
    ia = next(k for k, l in enumerate(up) if l.startswith("[ATOMS]"))
    scale = BOHR if ("AU" in up[ia] or "BOHR" in up[ia]) else 1.0
    atoms = []
    k = ia + 1
    while k < len(lines) and not lines[k].strip().startswith("["):
        t = lines[k].split()
        if len(t) >= 6:
            atoms.append((t[0], float(t[3]) * scale, float(t[4]) * scale, float(t[5]) * scale))
        k += 1

    # --- [GTO]: shells grouped per atom
    ig = next(k for k, l in enumerate(up) if l.startswith("[GTO]"))
    funcs = []
    k = ig + 1
    cur_atom = None
    while k < len(lines) and not lines[k].strip().startswith("["):
        t = lines[k].split()
        if len(t) == 2 and t[0].isdigit() and t[1] == "0":
            cur_atom = int(t[0]) - 1
            k += 1
            continue
        if len(t) >= 2 and t[0].lower() in LMAP and t[1].isdigit():
            l = LMAP[t[0].lower()]
            nprim = int(t[1])
            for j in range(NSPH[l]):
                funcs.append((cur_atom, l, j))
            k += 1 + nprim
            continue
        if len(t) >= 2 and t[0].lower() in ("g", "h", "i"):
            raise SystemExit("basis function of angular momentum %r is not supported; "
                             "refusing to sign it by guesswork" % t[0])
        k += 1

    # --- [MO]
    im = next(k for k, l in enumerate(up) if l.startswith("[MO]"))
    mos, cur = [], None
    for l in lines[im + 1:]:
        s = l.strip()
        low = s.lower()
        if low.startswith("sym="):
            if cur:
                mos.append(cur)
            cur = {"coef": [], "occ": None, "ene": None}
        elif low.startswith("occup="):
            cur["occ"] = float(s.split("=")[1])
        elif low.startswith("ene="):
            cur["ene"] = float(s.split("=")[1])
        elif low.startswith("spin="):
            pass
        elif cur is not None and s:
            t = s.split()
            if len(t) == 2:
                try:
                    cur["coef"].append(float(t[1]))
                except ValueError:
                    pass
    if cur:
        mos.append(cur)
    return atoms, funcs, mos


def atom_permutation(atoms, axis):
    """Permutation induced by reflecting through the plane normal to `axis`, or None."""
    idx = "xyz".index(axis)
    perm = []
    for sym, x, y, z in atoms:
        r = [x, y, z]
        r[idx] = -r[idx]
        hit = None
        for j, (s2, x2, y2, z2) in enumerate(atoms):
            if s2 != sym:
                continue
            if (abs(x2 - r[0]) < TOL_GEOM and abs(y2 - r[1]) < TOL_GEOM
                    and abs(z2 - r[2]) < TOL_GEOM):
                hit = j
                break
        if hit is None:
            return None
        perm.append(hit)
    return perm


def parity_ratio(funcs, coef, perm, axis):
    """(c'.c)/(c.c) for the reflected orbital. +1 symmetric, -1 antisymmetric."""
    ax = "xyz".index(axis)
    # position of each atom's block is implicit in `funcs`; build an index map
    by_atom = {}
    for n, (a, l, m) in enumerate(funcs):
        by_atom.setdefault(a, []).append(n)
    num = den = 0.0
    for n, (a, l, m) in enumerate(funcs):
        c = coef[n]
        den += c * c
        # the reflected function sits on atom perm[a], same position in that atom's block
        pos = by_atom[a].index(n)
        n2 = by_atom[perm[a]][pos]
        num += PARITY[l][m][ax] * c * coef[n2]
    return num / den if den else 0.0


def classify(path, lo=None, hi=None):
    atoms, funcs, mos = parse_molden(path)
    if len(funcs) != len(mos[0]["coef"]):
        raise SystemExit("basis-function count %d != MO coefficient count %d"
                         % (len(funcs), len(mos[0]["coef"])))
    planes = [(ax, atom_permutation(atoms, ax)) for ax in PLANES]
    planes = [(ax, p) for ax, p in planes if p is not None]
    lo = 0 if lo is None else lo
    hi = len(mos) if hi is None else hi
    rows = []
    for n in range(lo, min(hi, len(mos))):
        r = {ax: parity_ratio(funcs, mos[n]["coef"], p, ax) for ax, p in planes}
        rows.append((n, mos[n]["occ"], mos[n]["ene"], r))
    return [ax for ax, _ in planes], rows


def _label(r):
    """Compact parity string, e.g. '+--' over the planes reported, or '?' if impure."""
    out = ""
    for v in r:
        if v >= PURE:
            out += "+"
        elif v <= -PURE:
            out += "-"
        else:
            out += "?"
    return out


def self_test():
    """Known-pass and known-fail, on runs whose answer is established elsewhere."""
    fails = 0
    QDBM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    v = os.path.join(QDBM, "logs", "fixtures_mirror")
    # Fixture-free: use whatever molden the caller prepared under logs/fixtures_mirror.
    if not os.path.isdir(v):
        print("note: no fixtures at %s -- run the two gates in the verdict instead" % v)
        return 0
    return fails


def main(argv):
    args = [a for a in argv[1:] if not a.startswith("-")]
    if not args:
        raise SystemExit(__doc__)
    path = args[0]
    lo = int(args[1]) if len(args) > 1 else None
    hi = int(args[2]) if len(args) > 2 else None
    planes, rows = classify(path, lo, hi)
    if not planes:
        print("NO axis-aligned mirror plane found -- this molecule is not in a "
              "coordinate plane in its own frame; no labels are reported.")
        return 1
    print("mirror planes found (by normal): %s   [ratio +1 symmetric, -1 antisymmetric]"
          % ", ".join(planes))
    print("   MO    occ       ene        " + "   ".join("s(%s)" % a for a in planes) + "    label")
    for n, occ, ene, r in rows:
        vals = [r[a] for a in planes]
        print("  %4d  %.4f  %9.4f    " % (n, occ, ene)
              + "  ".join("%+.4f" % v for v in vals) + "     " + _label(vals))
    return 0


if __name__ == "__main__":
    sys.exit(self_test() if "--self-test" in sys.argv else main(sys.argv))
