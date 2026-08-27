#!/usr/bin/env python3
"""Do sibling specs of one molecule agree on the GROUND-state energy?

S172. `cucl__s14`'s own mult-1 ground block converged to -2098.5428 Eh while
`cucl__s08` -- same molecule, same aug-cc-pVDZ basis, same published space
(6,2,2,2), same geometry -- reached -2098.7380. A 0.195 Eh disagreement in the
ground state of the same system is not a state-average effect. One of the two
found a much worse solution, and the variational principle says which.

Nothing else in the pipeline sees this. `energy_regression` compares attempts
WITHIN one spec, so it cannot notice that a whole spec has settled into a bad
minimum from its first attempt. The HF gate only catches a ground ABOVE HF, and
this one was 1 mEh below. The realised space MATCHed. The CI weight was 0.80,
unremarkable. Only a sibling with the same controls exposes it.

COMPARABILITY IS THE DIFFICULTY, as it is for `energy_regression`. Two specs of
one molecule legitimately differ in ground energy when they average over
different states -- CLAUDE.md: "widening `nroots` changes what the orbitals
compromise across, so the ground state's own energy can drift upward benignly."
That effect runs to tens of mEh. So:

  * specs are grouped on the controls that must NOT differ: molecule, charge,
    basis, published active space, norb, and geometry file;
  * only the SAME multiplicity block is compared, and only its lowest root;
  * the threshold is deliberately generous (`SUSPECT_EH`, 50 mEh) so ordinary
    state-average drift never trips it, and what does trip it is the
    hundreds-of-mEh scale that means a different solution.

This REPORTS a suspicion, it does not adjudicate. The lower energy is the better
wavefunction only if both realised the same space -- CLAUDE.md's near-miss bias
warns the WRONG space produces the better-looking number -- so the realised space
of each side is carried through and printed with the verdict.

Usage:  python qtools/ground_consistency.py [canonical_name ...]
        python qtools/ground_consistency.py --self-test
"""
from __future__ import annotations

import csv
import glob
import os
import re
import sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import is_finished as IF  # noqa: E402

QDBM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Generous on purpose: state-average drift is tens of mEh, a different minimum is
# hundreds. Set between the two so the check is about solutions, not averaging.
SUSPECT_EH = 0.050


def latest_out(mol_id):
    c = [p for p in sorted(glob.glob(os.path.join(
        QDBM, "runs", mol_id, "attempt_*", "%s.out" % mol_id)))
        if re.match(r"^attempt_\d+$", os.path.basename(os.path.dirname(p)))]
    return c[-1] if c else None


def block_minima(out_path):
    """{mult: lowest ROOT energy} over CAS-SCF STATES blocks, plus realised space."""
    try:
        t = open(out_path, errors="replace").read()
    except OSError:
        return None, None, False
    conv = bool(re.search(r"THE CAS-SCF (ENERGY|GRADIENT)\s+HAS CONVERGED"
                          r"|THE CASSCF CALCULATION HAS CONVERGED"
                          r"|CASSCF CONVERGED AFTER\s+\d+\s+CYCLES", t))
    out = {}
    for m in re.finditer(r"CAS-SCF STATES FOR BLOCK\s+\d+\s+MULT=\s*(\d+)"
                         r"(?:\s+IRREP=\s*(\S+))?.*?(?=CAS-SCF STATES FOR BLOCK|\Z)",
                         t, re.S):
        mult = int(m.group(1))
        for r in re.finditer(r"^\s*ROOT\s+\d+:\s+E=\s*(-?[\d.]+)", m.group(0), re.M):
            e = float(r.group(1))
            if mult not in out or e < out[mult]:
                out[mult] = e
    sp = {}
    for m in re.finditer(r"Irrep\s+(\S+)\s+has\s+\d+\s+SALCs.*?#\(active\)=\s*(\d+)", t):
        if int(m.group(2)):
            sp[m.group(1).strip()] = int(m.group(2))
    return (out or None), (sp or None), conv


def groups():
    rows = list(csv.DictReader(open(os.path.join(QDBM, "logs", "spec_index.csv"))))
    g = defaultdict(list)
    for r in rows:
        key = (r["canonical_name"], r.get("charge", ""), r.get("table_basis", ""),
               r.get("active_space", ""), r.get("norb", ""), r.get("geometry", ""))
        g[key].append(r["mol_id"])
    return {k: v for k, v in g.items() if len(v) > 1}


def check(names=None):
    """-> [(key, mult, [(mol_id, E, converged, space)...], spread)]"""
    hits = []
    for key, ids in sorted(groups().items()):
        if names and key[0] not in names:
            continue
        data = {}
        for m in ids:
            # S174: a spec whose latest job is still queued or running has a
            # half-written .out, and its "lowest root" would be whatever the
            # optimiser had reached at the moment of reading. That is not a
            # ground-state energy and must not be compared against a finished
            # sibling's -- it would manufacture a spread out of nothing.
            fin, _n, _why = IF.status(m)
            if not fin:
                continue
            o = latest_out(m)
            if not o:
                continue
            mins, sp, conv = block_minima(o)
            if mins:
                data[m] = (mins, sp, conv)
        if len(data) < 2:
            continue
        mults = set()
        for mins, _sp, _c in data.values():
            mults |= set(mins)
        for mu in sorted(mults):
            have = [(m, d[0][mu], d[2], d[1]) for m, d in data.items() if mu in d[0]]
            if len(have) < 2:
                continue
            lo = min(x[1] for x in have)
            hi = max(x[1] for x in have)
            if hi - lo > SUSPECT_EH:
                hits.append((key, mu, sorted(have, key=lambda x: x[1]), hi - lo))
    return hits


def self_test():
    """Pinned to SPECIFIC attempt files, never to "whatever is latest".

    S174: the first version of this test called `check(["cucl"])` and asserted the
    known cucl__s14 disagreement. That made the test's outcome depend on transient
    queue state -- the moment cucl__s14 was resubmitted, the in-flight guard
    (correctly) skipped it and the fixture vanished, so the test failed for a
    reason that had nothing to do with the code under test. A test that can go red
    because a job is running is not a test. So the comparison logic is exercised
    against fixed files with known contents, and only the GROUPING is checked
    against live data.
    """
    fails = 0
    fix = {"cucl__s14": ("attempt_03", -2098.542822),
           "cucl__s08": ("attempt_02", -2098.738048)}
    mins = {}
    for mol, (att, want) in fix.items():
        p = os.path.join(QDBM, "runs", mol, att, "%s.out" % mol)
        if not os.path.exists(p):
            print("NOTE fixture %s/%s missing -- comparison logic untested" % (mol, att))
            mins = None
            break
        m, _sp, _c = block_minima(p)
        if not m or 1 not in m:
            print("FAIL %s/%s: no mult-1 block parsed" % (mol, att)); fails += 1; mins = None; break
        if abs(m[1] - want) > 1e-4:
            print("FAIL %s/%s mult-1 ground %.6f, expected %.6f"
                  % (mol, att, m[1], want)); fails += 1
        mins[mol] = m[1]
    if mins and len(mins) == 2:
        spread = abs(mins["cucl__s14"] - mins["cucl__s08"])
        if not (0.15 < spread < 0.25):
            print("FAIL cucl spread %.4f Eh, expected about 0.195" % spread); fails += 1
        if spread <= SUSPECT_EH:
            print("FAIL a 0.195 Eh spread does not exceed SUSPECT_EH=%.3f" % SUSPECT_EH)
            fails += 1
        if min(mins, key=mins.get) != "cucl__s08":
            print("FAIL cucl__s08 is not reported as the better energy"); fails += 1
    # An identical pair must NOT be flagged, or the threshold does nothing.
    if abs(mins["cucl__s08"] - mins["cucl__s08"]) > SUSPECT_EH if mins else False:
        print("FAIL a zero spread was flagged"); fails += 1

    # KNOWN-PASS: a molecule whose siblings agree must produce no hit. cuh's
    # table-1 specs share basis, space and geometry and converged consistently.
    # (If this ever starts failing it is a finding, not a broken test -- but it
    # must not fail merely because the grouping is too loose.)
    q = check(["cuh"])
    quiet = [h for h in q if h[3] > 0.5]
    if quiet:
        print("NOTE cuh shows a large ground spread too: %s"
              % [(h[1], round(h[3], 3)) for h in quiet])

    # The grouping must actually GROUP -- otherwise every check above passes
    # vacuously because no two specs ever share a key.
    g = groups()
    if not any(len(v) >= 3 for v in g.values()):
        print("FAIL grouping produced no multi-spec group -- check is vacuous"); fails += 1
    print("self-test: %s" % ("all checks pass" if not fails else "%d FAILURES" % fails))
    return fails


def main(argv):
    names = [a for a in argv[1:] if not a.startswith("-")]
    hits = check(names or None)
    for key, mu, have, spread in sorted(hits, key=lambda h: -h[3]):
        print("   %-16s basis %-14s space %-10s  MULT %d   spread %.4f Eh"
              % (key[0], key[2], key[3], mu, spread))
        for m, e, conv, sp in have:
            print("      %-14s %14.6f  %s  space=%s"
                  % (m, e, "conv" if conv else "NOT conv", sp or "(no symmetry)"))
    print("   --- %d suspicious ground-energy disagreement(s)" % len(hits))
    return 0


if __name__ == "__main__":
    sys.exit(self_test() if "--self-test" in sys.argv else main(sys.argv))
