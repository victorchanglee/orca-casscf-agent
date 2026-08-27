#!/usr/bin/env python3
"""Compare a realised per-irrep space against a published one labelled in a
DIFFERENT point group.

S144. Readback 3 compares the per-irrep active-space counts ORCA prints against
the published breakdown. That comparison is only meaningful when both sides name
the SAME group, and three specs in this sweep do not: the QUESTDB table labels
diazomethane, ketene and cyanoacetylene in Cs (a'/a") while ORCA detects and uses
C2v. Comparing the label strings across two groups reported distances of 8 and 9
orbitals -- the worst in the whole never-started set -- on runs that were in fact
realising the published space exactly.

CLAUDE.md readback 3 already states the general form of this trap ("normalize
punctuation and encoding, not just case, before comparing any structural label
from two sources"); a whole point-group relabelling is the same error one level
up, and it fails in the same direction: silently, as a deviation.

THE CORRELATION IS FIXED BY GEOMETRY, NEVER BY WHICH MAPPING MAKES THE COUNTS
AGREE. Choosing among candidate mappings by which one reproduces the published
numbers is precisely the overfitting CLAUDE.md's "Two stopping rules" forbids --
with only two candidate mappings and one target, a match would carry almost no
information. So the molecular plane is read from ORCA's own symmetry-perfected
Cartesians, and the character table decides the rest:

    plane yz  ->  sigma(yz): a1 +1, b2 +1, a2 -1, b1 -1   =>  a' = a1+b2, a" = a2+b1
    plane xz  ->  sigma(xz): a1 +1, b1 +1, a2 -1, b2 -1   =>  a' = a1+b1, a" = a2+b2

Ketene and diazomethane both come back with every atom at x = 0, i.e. the yz
plane, which gives a' = 4+2 = 6 and a" = 3 -- the published (6,3). Under the
other plane the same counts give (7,2), so the geometry is doing real work here
and a wrong plane would NOT quietly agree.

LINEAR MOLECULES are a separate case, handled explicitly rather than by the table
above. With every atom on z there is no unique molecular plane: b1 and b2 are the
two components of a pi manifold and either may be called in-plane. That is only
harmless when it cannot change the answer, so the assignment is tried BOTH ways
and refused unless both give the same counts (they do when b1 and b2 carry equal
counts, which is what a properly balanced pi space looks like).

Usage:  python qtools/group_correlation.py --self-test
"""
from __future__ import annotations

import re
import sys

TOL = 1e-6

# sign under sigma(xz) and sigma(yz) for the C2v irreps, standard convention
# (b1 symmetric under xz, b2 symmetric under yz).
C2V_SIGMA = {"a1": (+1, +1), "a2": (-1, -1), "b1": (+1, -1), "b2": (-1, +1)}


def reduced_group(text):
    m = re.search(r"Reduced point group\s*\.+\s*(\S+)", text)
    return m.group(1).strip() if m else None


def perfected_coords(text):
    """[(el, x, y, z)] from the first 'Symmetry-perfected Cartesians' block."""
    i = text.find("Symmetry-perfected Cartesians")
    if i < 0:
        return []
    out = []
    for line in text[i:].splitlines()[1:]:
        m = re.match(r"\s*\d+\s+([A-Za-z]{1,2})\s+(-?[\d.]+)\s+(-?[\d.]+)\s+(-?[\d.]+)\s*$", line)
        if m:
            out.append((m.group(1), float(m.group(2)), float(m.group(3)), float(m.group(4))))
        elif out:
            break
    return out


def molecular_plane(text):
    """'xz' | 'yz' | 'linear' | None -- from the coordinates ORCA actually used.

    'linear' is returned when every atom lies on z, because then BOTH candidate
    planes are mirror planes and neither is 'the' molecular plane.
    """
    xyz = perfected_coords(text)
    if not xyz:
        return None
    ax = max(abs(a[1]) for a in xyz)
    ay = max(abs(a[2]) for a in xyz)
    if ax < TOL and ay < TOL:
        return "linear"
    if ax < TOL:
        return "yz"
    if ay < TOL:
        return "xz"
    return None                      # not planar in a Cartesian plane


def c2v_to_cs(counts, plane):
    """-> ({a': n, a": m}, note) or (None, why)."""
    c = {k.lower(): v for k, v in counts.items()}
    unknown = [k for k in c if k not in C2V_SIGMA]
    if unknown:
        return None, "not C2v labels: %s" % unknown
    if plane in ("xz", "yz"):
        idx = 0 if plane == "xz" else 1
        ap = sum(v for k, v in c.items() if C2V_SIGMA[k][idx] > 0)
        app = sum(v for k, v in c.items() if C2V_SIGMA[k][idx] < 0)
        return {"a'": ap, 'a"': app}, "molecular plane %s" % plane
    if plane == "linear":
        # b1/b2 are the two pi components; try both assignments and refuse if
        # they disagree, rather than silently picking one.
        opts = set()
        for idx in (0, 1):
            ap = sum(v for k, v in c.items() if C2V_SIGMA[k][idx] > 0)
            app = sum(v for k, v in c.items() if C2V_SIGMA[k][idx] < 0)
            opts.add((ap, app))
        if len(opts) != 1:
            return None, ("linear molecule: a'/a\" assignment of the two pi "
                          "components is arbitrary and the two choices disagree "
                          "(%s) -- cannot correlate" % sorted(opts))
        ap, app = opts.pop()
        return {"a'": ap, 'a"': app}, "linear: pi components split a'/a\" (forced)"
    return None, "molecular plane not determined from the coordinates"


def correlate(counts, from_group, to_group, text):
    """Realised counts expressed in the PUBLISHED group, or (None, why)."""
    f = (from_group or "").lower().replace(" ", "")
    t = (to_group or "").lower().replace(" ", "")
    if f == t:
        return dict(counts), "same group, no correlation needed"
    if f == "c2v" and t == "cs":
        return c2v_to_cs(counts, molecular_plane(text))
    return None, "no correlation implemented for %s -> %s" % (from_group, to_group)


def self_test():
    fails = 0
    K = {"a1": 4, "b1": 3, "b2": 2}

    # KNOWN-PASS: ketene, all atoms at x=0 -> yz -> (6,3), the published space.
    got, why = c2v_to_cs(K, "yz")
    if got != {"a'": 6, 'a"': 3}:
        print("FAIL ketene yz gave %s, expected a':6 a\":3 (%s)" % (got, why)); fails += 1

    # KNOWN-FAIL: the SAME counts under the other plane must NOT give the
    # published answer. Without this the function could ignore `plane` entirely
    # and still pass the test above -- i.e. this is the test that proves the
    # geometry is doing the work, rather than the mapping being fitted.
    got2, _ = c2v_to_cs(K, "xz")
    if got2 == {"a'": 6, 'a"': 3}:
        print("FAIL plane is being ignored: xz gave the yz answer"); fails += 1
    if got2 != {"a'": 7, 'a"': 2}:
        print("FAIL ketene xz gave %s, expected a':7 a\":2" % got2); fails += 1

    # KNOWN-PASS: linear cyanoacetylene, balanced pi -> forced, both ways agree.
    got3, why3 = c2v_to_cs({"b1": 4, "b2": 4}, "linear")
    if got3 != {"a'": 4, 'a"': 4}:
        print("FAIL linear balanced pi gave %s (%s)" % (got3, why3)); fails += 1

    # KNOWN-FAIL: an UNBALANCED pi space on a linear molecule is genuinely
    # ambiguous and must be refused, not guessed.
    got4, why4 = c2v_to_cs({"b1": 3, "b2": 4}, "linear")
    if got4 is not None:
        print("FAIL unbalanced linear pi silently resolved to %s" % got4); fails += 1

    # KNOWN-FAIL: an undetermined plane must refuse rather than default.
    got5, _ = c2v_to_cs(K, None)
    if got5 is not None:
        print("FAIL undetermined plane resolved to %s" % got5); fails += 1

    # Same-group passthrough must not alter counts.
    got6, _ = correlate({"a1": 2}, "C2v", "C2v", "")
    if got6 != {"a1": 2}:
        print("FAIL same-group passthrough altered counts: %s" % got6); fails += 1

    # And an unimplemented correlation must say so rather than return something.
    got7, why7 = correlate({"ag": 2}, "D2h", "C2v", "")
    if got7 is not None:
        print("FAIL D2h->C2v silently produced %s" % got7); fails += 1

    # END-TO-END on the real files: the plane must be read from ORCA's own
    # output, not passed in by hand. A unit test on a hand-written plane cannot
    # catch a broken coordinate parser.
    import glob, os
    QDBM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for mol, want_plane in (("ketene__s00", "yz"), ("diazomethane__s00", "yz"),
                            ("cyanoacetylene__s00", "linear")):
        f = glob.glob(os.path.join(QDBM, "runs", mol, "attempt_01", "%s.out" % mol))
        if not f:
            print("NOTE %s output missing -- end-to-end untested" % mol); continue
        t = open(f[0], errors="replace").read()
        p = molecular_plane(t)
        if p != want_plane:
            print("FAIL %s: plane read as %r, expected %r" % (mol, p, want_plane)); fails += 1
        if reduced_group(t) != "C2v":
            print("FAIL %s: reduced group %r, expected C2v" % (mol, reduced_group(t))); fails += 1
    print("self-test: %s" % ("all checks pass" if not fails else "%d FAILURES" % fails))
    return fails


if __name__ == "__main__":
    sys.exit(self_test() if "--self-test" in sys.argv else 0)
