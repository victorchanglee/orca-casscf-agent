#!/usr/bin/env python3
"""Irrep of a CI configuration, as the product of the singly-occupied orbitals' irreps.

In an abelian group the irrep of a determinant is the product of the irreps of
the orbitals it occupies; doubly-occupied orbitals contribute the totally
symmetric irrep, so only the orbitals whose occupation DIFFERS from the closed-
shell reference matter. That makes a root's symmetry computable from its CI
string alone -- which is what a symmetry-free run needs, since ORCA prints no
IRREP= there.

VALIDATED ON A REAL SYMMETRIC RUN, not on an invented case. benzene__s00
attempt_07 is D6h reduced to D2h, converged, and ORCA labels its two blocks Ag
and B3u itself. Its active MOs 18-23 carry irreps B1u B3g B2g B1u Au B3g, and
the B3u block's root 0 is an equal mixture of TWO configurations -- 221100 and
212010 at 0.40805 each. Both must come out B3u, by different orbital pairs:

    221100 vs 222000 -> singles at positions 2,3 -> B2g x B1u = B3u
    212010 vs 222000 -> singles at positions 1,4 -> B3g x Au  = B3u

Known-fail: permuting one label breaks it (B1g x B1u = Au != B3u), so the
arithmetic discriminates rather than always returning the answer.

Usage:
    python qtools/ci_irrep_product.py --self-test
"""
from __future__ import annotations
import sys

# D2h parity vectors: product is componentwise multiplication.
PAR = {"ag": (1, 1, 1),   "b1g": (-1, -1, 1),  "b2g": (-1, 1, -1), "b3g": (1, -1, -1),
       "au": (-1, -1, -1), "b1u": (1, 1, -1),  "b2u": (1, -1, 1),  "b3u": (-1, 1, 1)}
INV = {v: k for k, v in PAR.items()}

# C2v, keyed on the SAME quantity qtools/mirror_irrep.py reports: the parity pair
# (s(x), s(y)) under the two mirror planes it finds for a planar molecule.
# CALIBRATED, not assumed -- pyrrole__s05 attempt_01 is a converged `! UseSym`
# C2v run in which ORCA prints its own MO irreps, and mirror_irrep on that run's
# own molden gives every active orbital a ratio of exactly +-1.0000:
#
#     MO 15  (+1,-1)  ORCA: B2        MO 18  (-1,+1)  ORCA: B1
#     MO 16  (-1,+1)  ORCA: B1        MO 19  (-1,-1)  ORCA: A2
#     MO 17  (-1,-1)  ORCA: A2
#
# Three of the four irreps are pinned by that observation. A1 = (+1,+1) is the
# only assignment left once the other three are fixed, since the four parity
# combinations map one-to-one onto the four C2v irreps -- it is forced by the
# group rather than observed in this window, and that is stated rather than
# glossed.
PAR_C2V = {"a1": (1, 1), "a2": (-1, -1), "b1": (-1, 1), "b2": (1, -1)}
INV_C2V = {v: k for k, v in PAR_C2V.items()}


def config_irrep(config, ground, irreps, group="d2h"):
    """config/ground: occupation strings. irreps: per-position irrep labels."""
    if not (len(config) == len(ground) == len(irreps)):
        raise ValueError("config %d, ground %d, irreps %d -- must agree"
                         % (len(config), len(ground), len(irreps)))
    tab, inv = (PAR, INV) if group.lower() == "d2h" else (PAR_C2V, INV_C2V)
    p = tuple(1 for _ in next(iter(tab.values())))
    for i, (c, g) in enumerate(zip(config, ground)):
        if c == g:
            continue                       # doubly occupied or equally empty
        q = tab[irreps[i].lower()]
        p = tuple(a * b for a, b in zip(p, q))
    return inv[p]


def self_test():
    fails = 0
    # KNOWN-PASS: benzene__s00 attempt_07, both dominant configurations of the
    # B3u block, against ORCA's own printed label.
    irr = ["b1u", "b3g", "b2g", "b1u", "au", "b3g"]     # MOs 18-23
    for cfg in ("221100", "212010"):
        got = config_irrep(cfg, "222000", irr)
        if got != "b3u":
            print("FAIL benzene known-pass %s -> %s, ORCA says B3u" % (cfg, got)); fails += 1
    # the ground block must come back totally symmetric
    if config_irrep("222000", "222000", irr) != "ag":
        print("FAIL benzene ground is not Ag"); fails += 1
    # KNOWN-FAIL: permute one label and the same config must STOP giving B3u.
    bad = list(irr); bad[2] = "b1g"
    if config_irrep("221100", "222000", bad) == "b3u":
        print("FAIL known-fail: a permuted label still returns B3u"); fails += 1
    # C2v, calibrated on pyrrole__s05 attempt_01 against ORCA's own labels, then
    # applied to that spec's SYMMETRY-FREE attempt_02 whose window is
    # A1 B1 A2 B1 A2 (MOs 15-19) with ground 22200.
    irr5 = ["a1", "b1", "a2", "b1", "a2"]
    if config_irrep("22110", "22200", irr5, "c2v") != "b2":
        print("FAIL C2v: root 0 (22110) should be B2"); fails += 1
    # root 1 is an equal mixture of TWO configurations; both must give the same
    # label by DIFFERENT orbital pairs, which is what makes this a real check.
    for cfg in ("22101", "21210"):
        if config_irrep(cfg, "22200", irr5, "c2v") != "a1":
            print("FAIL C2v: root 1 (%s) should be A1" % cfg); fails += 1
    # the ground must be totally symmetric
    if config_irrep("22200", "22200", irr5, "c2v") != "a1":
        print("FAIL C2v: ground is not A1"); fails += 1
    # KNOWN-FAIL: permute one label and root 0 must stop being B2.
    badc = list(irr5); badc[2] = "b1"
    if config_irrep("22110", "22200", badc, "c2v") == "b2":
        print("FAIL C2v known-fail: a permuted label still returns B2"); fails += 1
    print("self-test: %s" % ("all checks pass" if not fails else "%d FAILURES" % fails))
    return fails


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        sys.exit(self_test())
    print(__doc__)
