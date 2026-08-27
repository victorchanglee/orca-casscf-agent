#!/usr/bin/env python3
"""Flag active orbitals built from POLARISATION functions rather than valence.

WHY. S49 established that feeding `.mp2nat` natural orbitals into a `! UseSym`
CASSCF can corrupt the orbital assignment. Its LOUD form -- a ground 6.8-9.9 Eh
above HF -- is caught by readback 1. Its QUIET form is not: ScS converges 0.12-0.15
Eh BELOW HF, realises its published per-irrep counts exactly, converges cleanly,
and has four of fourteen active orbitals sitting at 62-90% SULFUR d character
(S dz2 71.2, S dx2y2 90.4, S dyz 61.8, S dxz 61.8) in a space the reference
describes as "4s3d". Every energy- and count-based check passes.

Sulfur d functions in aug-cc-pVTZ are POLARISATION functions. They exist to
describe correlation, not to hold valence electrons, and a correlated density
gives them appreciable natural occupation -- which is exactly why MP2 natural
orbitals promote them into the frontier window.

THE TEST. For each active orbital, sum the Loewdin weight carried by angular
momenta ABOVE the valence shell of the atom it sits on:

    H, He                 -> valence s        ; p, d, f are polarisation
    main group Li..Ar     -> valence s, p     ; d, f are polarisation
    transition metals     -> valence s, p, d  ; f is polarisation

An orbital whose LARGEST SINGLE polarisation contributor exceeds
POLARISATION_DOMINANT_PCT of its total weight is flagged. The sum is the wrong
statistic: ethylene's valence pi* carries C d 10.9 (x2) and H p 5.7 (x4),
summing to 52% with no single contributor above 11%, while ScS's mis-selected
orbitals are a single S d function at 62-91%. See the sensitivity figures at
the constant -- this is a threshold with a measured floor, not a clean
separation, so its output is a hypothesis to check, not a verdict.

This deliberately does NOT flag transition-metal d (that IS valence for them, and
is usually the whole point of the space), nor small polarisation admixture, which
every real orbital has.

Usage:
    python qtools/check_polarisation.py <mol_id> [attempt]
    python qtools/check_polarisation.py --all          # every scored spec
    python qtools/check_polarisation.py --self-test
"""
from __future__ import annotations

import csv
import glob
import os
import re
import sys

QDBM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# Largest SINGLE polarisation contributor as a share of an orbital's total
# Loewdin weight.
#
# MEASURED SENSITIVITY across the 202 scored specs (specs flagged):
#     20% -> 62      30% -> 11      40% -> 9      55% -> 7
# So the verdict is stable from 30 to 55 and NOT below it: at 20% the test
# starts picking up the ordinary polarisation admixture every valence orbital
# carries in an augmented basis. 40 sits in the stable band, but this is a
# threshold with a floor rather than a separation by orders of magnitude --
# so flagged orbitals are reported WITH their numbers and are a hypothesis to
# check, never a verdict to quote on their own.
POLARISATION_DOMINANT_PCT = 40.0

TM = set("Sc Ti V Cr Mn Fe Co Ni Cu Zn Y Zr Nb Mo Tc Ru Rh Pd Ag Cd".split())
H_LIKE = {"H", "He"}


def valence_shells(sym):
    if sym in H_LIKE:
        return {"s"}
    if sym in TM:
        return {"s", "p", "d"}
    return {"s", "p"}


def parse_active_block(path):
    """-> (mo_indices, occupations, {mo: {(atom,sym,shell): pct}}) from the
    LOEWDIN REDUCED ACTIVE MOs table. Returns the table's own MO labels, which
    include two CONTEXT rows either side of the active window -- callers must
    intersect with the Determined orbital ranges rather than assume."""
    t = open(path, errors="replace").read()
    i = t.rfind("LOEWDIN REDUCED ACTIVE MOs")
    if i < 0:
        return [], [], {}
    seg = t[i:i + 20000]
    mos, occs, comp = [], [], {}
    cur = []
    for ln in seg.splitlines()[2:]:
        h = re.match(r"^\s+(\d+(?:\s+\d+)*)\s*$", ln)
        if h:
            cur = h.group(1).split()
            mos += cur
            continue
        o = re.match(r"^\s+(\d\.\d{5}(?:\s+\d\.\d{5})*)\s*$", ln)
        if o and cur and len(o.group(1).split()) == len(cur):
            vals = o.group(1).split()
            # the SECOND all-float row under a header is the occupations
            # (the first is orbital energies, which can be negative)
            if len(occs) < len(mos):
                occs += vals
            continue
        # The AO label must allow + and -: ORCA writes f functions as `f+1`,
        # `f-1`, `f+2` ... and a bare \w+ stops at the `f`, leaving "+1" to be
        # parsed as the first NUMBER. That misaligns every column on the row and
        # injects a spurious weight of 1.0 into whichever MO comes first --
        # measured as ethylene__s00 reporting 52% "polarisation" on a valence
        # pi orbital whose top contributors are carbon p.
        m = re.match(r"^\s*(\d+)\s+(\w+)\s+([a-zA-Z][\w+-]*)\s+(.+)$", ln)
        if m and cur:
            atom, sym, ao = m.group(1), m.group(2), m.group(3)
            nums = m.group(4).split()
            shell = ao[0].lower()
            for k, v in zip(cur, nums):
                try:
                    comp.setdefault(k, {})[(atom, sym, shell)] = \
                        comp.get(k, {}).get((atom, sym, shell), 0.0) + float(v)
                except ValueError:
                    pass
    return mos, occs, comp


def active_range(path):
    t = open(path, errors="replace").read()
    m = None
    for m in re.finditer(r"Active\s+(\d+)\s+-\s+(\d+)", t):
        pass
    return (int(m.group(1)), int(m.group(2))) if m else (None, None)


def check(path):
    """-> list of (mo, occ, pol_pct, description) for flagged active orbitals."""
    lo, hi = active_range(path)
    mos, occs, comp = parse_active_block(path)
    out = []
    for k, occ in zip(mos, occs):
        if lo is not None and not (lo <= int(k) <= hi):
            continue                      # a context row, not an active orbital
        c = comp.get(k, {})
        tot = sum(c.values())
        if tot <= 0:
            continue
        # The LARGEST SINGLE polarisation contributor, not their sum.
        #
        # Summing conflates two different things. An ordinary valence orbital in
        # an augmented triple-zeta basis carries small polarisation admixture on
        # every centre -- ethylene's pi* is C d 10.9 (x2) plus H p 5.7 (x4),
        # summing to 52% while no single contributor exceeds 11%. A genuinely
        # mis-selected orbital is dominated by ONE polarisation function: ScS's
        # are S d at 62-91%.
        #
        # So the sum is a threshold call (ethylene at 52 vs ScS at 66 leaves no
        # room), while the largest single contributor separates the two classes
        # by an order of magnitude -- 11% against 91% -- which is what makes the
        # cut safe rather than tuned. CLAUDE.md's rule: a derived classifier
        # needs a sensitivity check before its verdicts are quoted.
        pols = [(v, (a, sym, sh)) for (a, sym, sh), v in c.items()
                if sh not in valence_shells(sym)]
        pol = max(pols)[0] if pols else 0.0
        pct = 100.0 * pol / tot
        if pct >= POLARISATION_DOMINANT_PCT:
            top = sorted(c.items(), key=lambda kv: -kv[1])[:3]
            desc = ", ".join("%s %s%s %.1f" % (s, a, sh, v) for (a, s, sh), v in top)
            out.append((int(k), float(occ), pct, desc))
    return out


def self_test():
    """Known-bad ScS, known-good CON, per CLAUDE.md's rule for new checkers."""
    fails = 0
    bad = glob.glob(os.path.join(QDBM, "runs/scs__s01/attempt_02/*.out"))
    if bad:
        f = check(bad[0])
        if not f:
            print("FAIL: ScS's S-d-polarisation orbitals were not flagged"); fails += 1
        elif len(f) < 3:
            print("FAIL: ScS should flag ~4 orbitals, flagged %d" % len(f)); fails += 1
    else:
        print("note: ScS reference output not found, skipping known-bad case")
    good = glob.glob(os.path.join(QDBM, "runs/con__s00/attempt_01/*.out"))
    if good:
        f = check(good[0])
        if f:
            print("FAIL: CON (reproduces its published value exactly) was flagged: %r" % f)
            fails += 1
    else:
        print("note: CON reference output not found, skipping known-good case")
    # known-good with f FUNCTIONS present: a valence pi orbital on carbon must
    # not be called polarisation. This is the case the \w+ AO pattern got wrong.
    eth = glob.glob(os.path.join(QDBM, "runs/ethylene__s00/attempt_*/*.out"))
    if eth:
        f = check(sorted(eth)[-1])
        if f:
            print("FAIL: ethylene (plain valence pi space) flagged: %r" % f); fails += 1
    print("self-test: %s" % ("all checks pass" if not fails else "%d FAILURES" % fails))
    return fails


def main(argv):
    if "--all" in argv:
        scored = sorted({r["mol_id"] for r in
                         csv.DictReader(open(os.path.join(QDBM, "logs", "benchmark_results.csv")))})
        nbad = 0
        for mid in scored:
            outs = sorted(glob.glob(os.path.join(QDBM, "runs", mid, "attempt_*", "*.out")))
            if not outs:
                continue
            f = check(outs[-1])
            if f:
                nbad += 1
                print("%s  (%d active orbitals dominated by polarisation functions)" % (mid, len(f)))
                for mo, occ, pct, desc in f:
                    print("    MO %-4d occ %.4f  %.0f%% polarisation   %s" % (mo, occ, pct, desc))
        print("\n%d scored specs screened, %d flagged" % (len(scored), nbad))
        return 0
    for mid in argv[1:]:
        outs = sorted(glob.glob(os.path.join(QDBM, "runs", mid, "attempt_*", "*.out")))
        if not outs:
            print("%s: no output" % mid); continue
        f = check(outs[-1])
        print("%s: %s" % (mid, "clean" if not f else "%d flagged" % len(f)))
        for mo, occ, pct, desc in f:
            print("    MO %-4d occ %.4f  %.0f%% polarisation   %s" % (mo, occ, pct, desc))
    return 0


if __name__ == "__main__":
    sys.exit(self_test() if "--self-test" in sys.argv else main(sys.argv))
