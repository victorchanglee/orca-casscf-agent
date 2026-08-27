#!/usr/bin/env python3
"""Flag active orbitals that do no work, and rank specs by how much it costs them.

WHY. An active orbital pinned at the edge of its range -- NOON >= 1.99 (a
doubly-occupied passenger) or <= 0.01 (an empty one) -- occupies a slot in the
published space while contributing nothing. The space is then realised in COUNT
and not in substance: a nominal (8,8) doing the work of an (8,7).

**None of the four readbacks sees this.** Measured on `zno__s11`, which
CONVERGED, sat 0.133 Eh BELOW HF (readback 1), had a healthy ground CI weight of
0.85 (readback 2), and read back its per-irrep space as MATCH (readback 3) --
while returning 6.7173 eV against a published 4.816, with active MO 22 at
occupation **1.9996**. Its norb-7 and norb-13 siblings give 4.4668 and 4.5902.

The same defect blocked `zno__s05` for six attempts across four convergers, with
the orbital gradient pinned at 8.64e-04 on the inactive/active pair the optimiser
kept trying to swap. A within-irrep rotation of that pair converged it and moved
the answer from 3.737 (unconverged, +0.10 off) to 3.6355 against a published
3.636.

MEASURED ASSOCIATION over every scored spec in this sweep, using residuals the
classifier never sees:

    neither side inert                        n=184   median |residual| 0.0010 eV
    only a near-empty orbital  (<= 0.01)      n= 39   median |residual| 0.0850 eV
    only an over-occupied one  (>= 1.99)      n=177   median |residual| 0.0350 eV
    both                                      n= 28   median |residual| 0.0825 eV

So either side costs roughly 35-85x the residual of a clean space, and the
near-empty side is the worse of the two. This is an ASSOCIATION, not a proof of
causation -- some near-empty orbitals are legitimate (a rule-G diffuse acceptor
is empty by construction until a state occupies it, and a deliberately large
space will have quiet edges). Treat a flag as a hypothesis with a specific
remedy, not a verdict.

REMEDY, when the flag fires on a converged-but-wrong spec: rotate the inert
orbital out for a same-irrep orbital from just outside the window (rule D). That
changes WHICH orbital fills a slot and leaves `nel`/`norb` untouched, so a
published space size stays a control.

Usage:
    python qtools/check_inert.py <mol_id> [...]
    python qtools/check_inert.py --all        # every scored spec, ranked
    python qtools/check_inert.py --self-test
"""
from __future__ import annotations

import csv
import glob
import os
import re
import statistics
import sys

QDBM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVER_OCCUPIED_NOON = 1.99
NEAR_EMPTY_NOON = 0.01


def occupations(mol_id):
    """Active-space NOONs from the spec's latest non-stale attempt, or []."""
    outs = [o for o in sorted(glob.glob(os.path.join(QDBM, "runs", mol_id, "attempt_*", "*.out")))
            if "_stale_" not in o]
    if not outs:
        return []
    t = open(outs[-1], errors="replace").read()
    m = re.findall(r"N\(occ\)=\s*([0-9.\s]+)", t)
    return [float(x) for x in m[-1].split()] if m else []


def check(mol_id):
    """-> (over_occupied, near_empty, noons)."""
    occ = occupations(mol_id)
    hi = [x for x in occ if x >= OVER_OCCUPIED_NOON]
    lo = [x for x in occ if x <= NEAR_EMPTY_NOON]
    return hi, lo, occ


def residuals():
    out = {}
    for r in csv.DictReader(open(os.path.join(QDBM, "logs", "benchmark_results.csv"))):
        if r["residual_vs_questdb"].strip():
            out.setdefault(r["mol_id"], []).append(abs(float(r["residual_vs_questdb"])))
    return out


def main(argv):
    if "--all" in argv:
        res = residuals()
        rows = []
        for m in sorted({r["mol_id"] for r in
                         csv.DictReader(open(os.path.join(QDBM, "logs", "benchmark_results.csv")))}):
            hi, lo, occ = check(m)
            if not occ or not (hi or lo):
                continue
            mean = sum(res.get(m, [0])) / max(1, len(res.get(m, [])))
            rows.append((mean, m, len(hi), len(lo), max(occ), min(occ)))
        rows.sort(reverse=True)
        print("%-30s %6s %6s %8s %8s %10s" % ("spec", "#>=1.99", "#<=.01", "max", "min", "mean|res|"))
        for mean, m, nh, nl, mx, mn in rows[:25]:
            print("   %-28s %5d %6d %8.4f %8.4f %9.3f" % (m, nh, nl, mx, mn, mean))
        print("\n%d scored specs carry an inert active orbital" % len(rows))
        return 0
    for m in argv[1:]:
        hi, lo, occ = check(m)
        if not occ:
            print("%s: no N(occ) line found" % m); continue
        print("%s: %s" % (m, "clean" if not (hi or lo) else
                          "%d over-occupied, %d near-empty" % (len(hi), len(lo))))
        print("    occupations: %s" % " ".join("%.4f" % x for x in occ))
    return 0


def self_test():
    """Known-bad zno__s11 (MO at 1.9996, answer off by +1.9 eV) and a known-clean
    spec, plus the association that motivates the tool."""
    fails = 0
    hi, lo, occ = check("zno__s11")
    if occ and not hi:
        print("FAIL zno__s11: its 1.9996 orbital was not flagged (%r)" % occ); fails += 1
    # cyanoacetylene__s00 reproduced EXACTLY and must not be flagged
    hi2, lo2, occ2 = check("cyanoacetylene__s00")
    if occ2 and (hi2 or lo2):
        print("FAIL cyanoacetylene__s00 (exact reproduction) flagged: %r" % occ2); fails += 1
    # the association must still hold on current data, else the tool's premise moved
    res = residuals()
    A, B = [], []
    for m, vs in res.items():
        h, l, o = check(m)
        if not o:
            continue
        (A if (h or l) else B).extend(vs)
    if A and B and statistics.median(A) <= statistics.median(B):
        print("FAIL: flagged specs no longer have worse residuals (%.4f vs %.4f)"
              % (statistics.median(A), statistics.median(B))); fails += 1
    print("self-test: %s" % ("all checks pass" if not fails else "%d FAILURES" % fails))
    return fails


if __name__ == "__main__":
    sys.exit(self_test() if "--self-test" in sys.argv else main(sys.argv))
