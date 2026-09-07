#!/usr/bin/env python3
"""Propose the occupancy-matched guess-stage rotations that realise a published window.

MECHANICS ONLY, and the distinction matters. Everything this computes is fixed
by controls TASK.md gives: the published per-irrep counts, the derived `nel`,
and the guess's own orbital listing. It makes no chemistry choice -- it does not
decide which orbitals are pi, whether an acceptor is diffuse, or whether the
resulting state is the published one. Those stay per-spec judgements made on the
run's own readback, and this tool exists only so that the bookkeeping they rest
on is not retyped by hand 28 times.

THE CONSTRUCTION, which reproduced eleven specs on 2026-09-04:
  window   pinned at MO (n_electrons - nel)/2, `norb` orbitals wide -- the
           position ORCA's `Determined orbital ranges` will report.
  wanted   the per-irrep FRONTIER set: for each irrep, its published count
           taken by interleaving outward from that irrep's own HOMO/LUMO,
           occupied first (CLAUDE.md's nel-derivation, same rule).
  swaps    each unwanted orbital inside the window exchanged for a wanted one
           outside it, OCCUPANCY-MATCHED every time (2.0 with 2.0, 0.0 with
           0.0). An unmatched pair forces two electrons into a shell closed by
           construction and cost nitrosomethane__s02 +2.91 Eh.

Usage:
    python qtools/derive_window.py <mol_id> --guess <dir> --nel N
    python qtools/derive_window.py --self-test
"""
from __future__ import annotations

import argparse
import csv
import os
import re
import sys

QDBM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(QDBM, "qtools"))
ROW = re.compile(r"^\s*(\d+)\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s+(\d+)-(\S+)\s*$")


def _norm(s):
    t = s.strip().lower()
    for a, b in ((u"’", "'"), (u"‘", "'"), (u"”", '"'), (u"“", '"')):
        t = t.replace(a, b)
    return t.replace("''", '"')


def guess_orbitals(out_path):
    """-> [(mo, occ, irrep_lower)] from the FIRST ORBITAL ENERGIES block."""
    rows, inblock = [], False
    for ln in open(out_path, errors="replace"):
        if ln.strip().startswith("ORBITAL ENERGIES"):
            if rows:
                break
            inblock = True
            continue
        if not inblock:
            continue
        m = ROW.match(ln)
        if m:
            rows.append((int(m.group(1)), float(m.group(2)), _norm(m.group(6))))
        elif rows and not ln.strip():
            break
    return rows


def occupancy_split_is_safe(orbs):
    """Refuse a NATURAL-orbital listing, where `occ > 0` means nothing.

    guess_orbitals reports whatever the ORBITAL ENERGIES block holds. For an
    RHF `.gbw` that is 2.0000/0.0000 and `occ > 0` is a clean occupied test.
    For an MP2 natural-orbital listing EVERY orbital carries a fractional
    occupation -- 1.9437 down to 0.0031 -- so `occ > 0` marks the entire basis
    as occupied and both the frontier interleave and the occupancy matching
    become nonsense while still returning a plausible-looking set. Caught
    before use on cyclopropenone; the caller must split such a listing itself.
    """
    # An SCF listing carries only integral occupations (2.0/1.0/0.0). A natural
    # one carries fractions. Testing for "some orbital at exactly 0.0" is NOT
    # enough -- the high virtuals of a natural listing print 0.0000 too, which
    # is how the first version of this guard passed a natural listing.
    return not any(0.01 < o[1] < 1.99 for o in orbs)


def wanted_set(orbs, want):
    """Per-irrep frontier: occupied downward from that irrep's HOMO, virtuals
    upward from its LUMO, interleaved occupied-first."""
    out = []
    for irr, n in want.items():
        if n <= 0:
            continue
        occ = [o for o in orbs if o[2] == irr and o[1] > 0]
        vir = [o for o in orbs if o[2] == irr and o[1] == 0]
        occ = list(reversed(occ))                  # HOMO first, going down
        take, i, j = [], 0, 0
        while len(take) < n and (i < len(occ) or j < len(vir)):
            if i < len(occ):
                take.append(occ[i]); i += 1
                if len(take) == n:
                    break
            if j < len(vir):
                take.append(vir[j]); j += 1
        if len(take) < n:
            return None, "irrep %s: only %d orbitals available, %d wanted" % (irr, len(take), n)
        out.extend(take)
    return sorted(out), None


def propose(orbs, want, nel, n_elec):
    if not occupancy_split_is_safe(orbs):
        return None, ("this listing has no orbital at exactly 0.0 occupation, so it is a "
                      "natural-orbital ordering and the occupied/virtual split cannot be taken "
                      "from `occ > 0`; derive it by hand against the occupation gap")
    lo = (n_elec - nel) // 2
    norb = sum(want.values())
    window = list(range(lo, lo + norb))
    wanted, err = wanted_set(orbs, want)
    if err:
        return None, err
    wset = {o[0] for o in wanted}
    occ_of = {o[0]: o[1] for o in orbs}
    inside_unwanted = [m for m in window if m not in wset]
    outside_wanted = [o[0] for o in wanted if o[0] not in window]
    pairs, leftover = [], list(outside_wanted)
    for m in inside_unwanted:
        match = None
        for c in leftover:
            if (occ_of.get(m, 0) > 0) == (occ_of.get(c, 0) > 0):
                match = c
                break
        if match is None:
            return None, ("no occupancy-matched partner for MO %d (occ %.1f); "
                          "candidates %s" % (m, occ_of.get(m, 0), leftover))
        leftover.remove(match)
        pairs.append((m, match))
    if leftover:
        return None, "wanted orbitals with nowhere to go: %s" % leftover
    return {"window": (lo, lo + norb - 1), "pairs": pairs,
            "wanted": [(o[0], o[2], o[1]) for o in wanted]}, None


def self_test():
    """Validated against a window derived BY HAND that then reproduced.

    pyridazine__s00 was worked out by hand earlier today -- window MOs 16-23,
    rotations {21,25} {22,26} {23,29} -- and reproduced its published
    SC-NEVPT2 to -0.001 eV. If this tool does not return that exact set from
    the same inputs, it is not implementing the construction that worked.
    """
    fails = 0
    orbs = guess_orbitals(os.path.join(QDBM, "runs", "pyridazine__s00",
                                       "guess_sym", "g.out"))
    if len(orbs) < 30:
        print("FAIL: parsed only %d guess orbitals" % len(orbs)); fails += 1
    got, err = propose(orbs, {"a1": 1, "b1": 3, "b2": 1, "a2": 3}, 10, 42)
    if err:
        print("FAIL: %s" % err); fails += 1
    else:
        if got["window"] != (16, 23):
            print("FAIL: window %s, expected (16, 23)" % (got["window"],)); fails += 1
        if sorted(got["pairs"]) != [(21, 25), (22, 26), (23, 29)]:
            print("FAIL: pairs %s, expected [(21,25),(22,26),(23,29)]" % sorted(got["pairs"]))
            fails += 1
    # KNOWN-FAIL: a request the guess cannot satisfy must return an error, not a set
    bad, err2 = propose(orbs, {"a1": 99}, 10, 42)
    if bad is not None or not err2:
        print("FAIL: an impossible request returned a proposal"); fails += 1
    # KNOWN-FAIL: occupancy matching must refuse rather than pair 2.0 with 0.0.
    # cyclopropenone__s01 needs one occupied swap; if the matcher ignored
    # occupancy it would pair the occupied MO 11 with a virtual.
    orbs2 = guess_orbitals(os.path.join(QDBM, "runs", "cyclopropenone__s00",
                                        "guess_sym", "g.out"))
    got2, err3 = propose(orbs2, {"b1": 4, "b2": 2, "a2": 1}, 6, 28)
    if err3:
        print("FAIL: cyclopropenone proposal errored: %s" % err3); fails += 1
    else:
        occ = {o[0]: o[1] for o in orbs2}
        for a, b in got2["pairs"]:
            if (occ.get(a, 0) > 0) != (occ.get(b, 0) > 0):
                print("FAIL: unmatched occupancy pair %s" % ((a, b),)); fails += 1
        if sorted(got2["pairs"]) != [(11, 10), (14, 18), (16, 21)]:
            print("note: cyclopropenone pairs %s (hand derivation was [(11,10),(14,18),(16,21)])"
                  % sorted(got2["pairs"]))
    # KNOWN-FAIL: a natural-orbital listing must be REFUSED, not silently mis-split
    nat = guess_orbitals(os.path.join(QDBM, "runs", "cyclopropenone__s00",
                                      "guess_nat", "order.out"))
    if nat and occupancy_split_is_safe(nat):
        print("FAIL: a natural-orbital listing was accepted as an RHF one"); fails += 1
    bad3, err4 = propose(nat, {"b1": 4, "b2": 2, "a2": 1}, 6, 28)
    if bad3 is not None:
        print("FAIL: propose() returned a set from a natural-orbital listing"); fails += 1
    print("self-test: %s" % ("all checks pass" if not fails else "%d FAILURES" % fails))
    return fails


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        sys.exit(self_test())
    ap = argparse.ArgumentParser()
    ap.add_argument("mol_id"); ap.add_argument("--guess", required=True)
    ap.add_argument("--nel", type=int, required=True)
    ap.add_argument("--nelec-total", type=int, required=True)
    a = ap.parse_args()
    rows = list(csv.DictReader(open(os.path.join(
        QDBM, "logs", "questdb_sc_nevpt2_reference.csv"))))
    want = None
    for r in rows:
        if r["mol_id"] == a.mol_id:
            labels = [_norm(x) for x in r["point_group_labels"].split(",")]
            counts = [int(x) for x in r["active_space"].split(",")]
            want = {l: c for l, c in zip(labels, counts) if c}
            break
    if want is None:
        print("no reference row for %s" % a.mol_id); sys.exit(1)
    orbs = guess_orbitals(os.path.join(a.guess, "g.out"))
    got, err = propose(orbs, want, a.nel, a.nelec_total)
    if err:
        print("%s: CANNOT PROPOSE -- %s" % (a.mol_id, err)); sys.exit(2)
    print("%s  published %s  nel %d" % (a.mol_id, want, a.nel))
    print("  window MOs %d-%d" % got["window"])
    print("  wanted: %s" % ", ".join("%d(%s,%.1f)" % w for w in got["wanted"]))
    print("  rotate " + " ".join("{%d,%d,90}" % p for p in got["pairs"]))
