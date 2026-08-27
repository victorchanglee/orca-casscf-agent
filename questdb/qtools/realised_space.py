#!/usr/bin/env python3
"""Per-irrep realised active space of a SYMMETRY-FREE run, from the orbital probe.

CLAUDE.md readback 3 says that with `! UseSym` off "ORCA prints no per-irrep
counts and the space cannot be read back at all", and lists that as a real cost
of dropping symmetry. `code/sym_probe.py` removes the *unreadable* part: it
re-reads the converged `.gbw` under `! moread noiter UseSym` and labels every MO
by irrep, so counting labels across the active window recovers the readback.

S106: the first three S51 specs measured this way ALL disagreed with their
published space, two of them by acquiring a totally-symmetric orbital that the
published space explicitly excludes -- which is the very reason those specs were
put on the symmetry-free route. The mechanism is not subtle: without symmetry
there is no way to *request* a per-irrep distribution, so ORCA takes a
contiguous window and the optimiser decides what lands in it.

VALIDATED against a case where the answer is independently known: `cuf__s00` ran
WITH symmetry, so ORCA printed its own `Irrep ... #(active)=` counts, and the
probe reproduces them exactly (A1:7, A2:2, B1:3, B2:3) with occupations matching
the CASSCF `N(occ)` line to four decimals.

A mismatch reported here does NOT by itself invalidate a scored value: readbacks
1 and 2 and any character-based identification are untouched. It says a control
believed to hold does not, which belongs on the row.

Usage:  python qtools/realised_space.py [mol_id ...]     (default: all S51-scored)
        python qtools/realised_space.py --self-test
"""
from __future__ import annotations

import csv
import glob
import json
import os
import re
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import readback as RB  # noqa: E402
import probe_freshness as PF  # noqa: E402

QDBM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def latest_out(mol_id):
    c = [p for p in sorted(glob.glob(os.path.join(
        QDBM, "runs", mol_id, "attempt_*", "%s.out" % mol_id)))
        if re.match(r"^attempt_\d+$", os.path.basename(os.path.dirname(p)))]
    return c[-1] if c else None



def orbital_irreps(probe):
    """{MO index: irrep}, refusing when an open-shell probe's spin sets disagree.

    An open-shell probe (UHF/ROHF) prints TWO orbital sets, so the JSON holds
    each MO index twice -- 64 entries over 31 indices for pyridine__s09. Building
    the map with a plain dict comprehension silently keeps whichever came LAST,
    i.e. the beta set, without anyone deciding that was acceptable.

    Measured on the three open-shell probes in this sweep (pyridine__s09,
    cyclopentadiene__s06, cyclopropenethione__s07), alpha and beta agree on the
    irrep of every MO, so either set is usable. That is a fact about these
    molecules, not a guarantee: alpha and beta orbitals are optimised separately
    and can order differently. So the agreement is CHECKED here and a
    disagreement refuses rather than picking a side.
    """
    out, bad = {}, []
    for o in probe.get("orbitals", []):
        n = int(o["no"])
        if n in out and out[n] != o["irrep"]:
            bad.append((n, out[n], o["irrep"]))
        out.setdefault(n, o["irrep"])
    if bad:
        return None, ("open-shell probe: alpha and beta sets disagree on the irrep "
                      "of MOs %s -- cannot label this run's orbitals unambiguously"
                      % bad[:4])
    return out, ""

def measure(mol_id):
    """-> (realised, published, note) with realised None when unmeasurable."""
    pj = os.path.join(QDBM, "runs", mol_id, "orbital_irreps.json")
    if not os.path.exists(pj):
        return None, None, "no probe (run code/sym_probe.py --mol-id %s --submit)" % mol_id
    out = latest_out(mol_id)
    if not out:
        return None, None, "no output"

    # PROVENANCE, as in ci_irrep: the probe must have read THIS run's converged
    # .gbw. sym_probe falls back to `last_gbw`, which is the GUESS the run
    # started from -- routinely a sibling spec's guess_nat/g.mp2nat.
    import hashlib

    def md5(p):
        h = hashlib.md5()
        with open(p, "rb") as fh:
            for c in iter(lambda: fh.read(1 << 20), b""):
                h.update(c)
        return h.hexdigest()

    ref = os.path.join(QDBM, "runs", mol_id, "sym", "ref.gbw")
    own = os.path.splitext(out)[0] + ".gbw"
    if os.path.exists(ref) and os.path.exists(own) and md5(ref) != md5(own):
        return None, None, "probe read a DIFFERENT .gbw than this run's converged one"

    probe = json.load(open(pj))
    by, why = orbital_irreps(probe)
    if by is None:
        return None, None, why
    txt = open(out, errors="replace").read()
    m = re.search(r"Active\s+(\d+)\s*-\s*(\d+)", txt)
    if not m:
        return None, None, "no 'Determined orbital ranges' block"
    lo, hi = int(m.group(1)), int(m.group(2))
    missing = [k for k in range(lo, hi + 1) if k not in by]
    if missing:
        return None, None, "probe does not label active MOs %s" % missing[:4]
    realised = dict(Counter(by[k] for k in range(lo, hi + 1)))
    return realised, RB.published_space(mol_id), ""


def self_test():
    fails = 0
    # KNOWN-PASS: cuf__s00 ran WITH symmetry, so ORCA printed the answer itself.
    r, p, note = measure("cuf__s00")
    want = {"A1": 7, "A2": 2, "B1": 3, "B2": 3}
    if r is None:
        print("FAIL cuf__s00 unmeasurable: %s" % note); fails += 1
    elif r != want:
        print("FAIL cuf__s00 probe gives %s, ORCA printed %s" % (r, want)); fails += 1
    # ... and it must agree with the published space too, since readback 3 on
    # that run said MATCH. A method that disagreed here would be the broken one.
    elif p and r != p:
        print("FAIL cuf__s00 probe %s disagrees with published %s on a spec whose "
              "own symmetric readback said MATCH" % (r, p)); fails += 1

    # KNOWN-FAIL: cyclopropenone__s03, whose probe occupations reproduce its
    # CASSCF NOONs exactly (so the labelling is aligned) and whose realised space
    # carries an A1 the published space excludes.
    r2, p2, note2 = measure("cyclopropenone__s03")
    if r2 is None:
        print("NOTE cyclopropenone__s03 unmeasurable (%s) -- known-fail untested" % note2)
    elif p2 and r2 == p2:
        print("FAIL cyclopropenone__s03 reported as MATCH; expected a mismatch"); fails += 1
    elif r2.get("A1", 0) == 0:
        print("FAIL cyclopropenone__s03 realised no A1; the finding was that it "
              "acquired one: %s" % r2); fails += 1
    print("self-test: %s" % ("all checks pass" if not fails else "%d FAILURES" % fails))
    return fails


def main(argv):
    ids = [a for a in argv[1:] if not a.startswith("-")]
    if not ids:
        ids = sorted({r["mol_id"] for r in csv.DictReader(
            open(os.path.join(QDBM, "logs", "benchmark_results.csv")))
            if "symmetry_dropped_S51" in r["outcome"]})
    match = mismatch = unknown = 0
    for mol in ids:
        r, p, note = measure(mol)
        if r is None:
            unknown += 1
            print("   %-28s -- %s" % (mol, note))
            continue
        if not p:
            unknown += 1
            print("   %-28s realised %-34s published UNKNOWN" % (mol, r))
            continue
        ok = r == p
        match += ok
        mismatch += (not ok)
        print("   %-28s realised %-34s published %-34s %s"
              % (mol, r, p, "MATCH" if ok else "MISMATCH"))
    print("   --- %d match, %d MISMATCH, %d unmeasurable, of %d"
          % (match, mismatch, unknown, len(ids)))
    return 0


if __name__ == "__main__":
    sys.exit(self_test() if "--self-test" in sys.argv else main(sys.argv))
