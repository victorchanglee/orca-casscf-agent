#!/usr/bin/env python3
"""Do two specs of one molecule request the SAME state-average and name DIFFERENT states?

If so, at most one of them can be reproduced: an identical (multiplicity,
point group, state-average) tuple IS the same calculation, returning the same
roots in the same order. Two such specs naming different target states means the
reference has attached two labels to one computable root, and the spec whose
target is not the one the block returns cannot produce it at the published size.
TASK.md: "a published spec that won't produce its state at the size given is a
not_reproduced finding."

WHY THIS IS ARITHMETIC AND NOT A CLASSIFIER. It reads only the state-average
tuple, the multiplicity and the point-group labels -- all copied controls -- plus
whether two `state_label` strings are equal. It does NOT parse a state label to
infer an irrep. TASK.md's standing warning is about exactly that kind of
inference: a Rydberg classifier built from state-label regexes was wrong twice in
opposite directions. Nothing here depends on knowing that Sigma- maps to A2.

WHAT IT DOES NOT PROVE. A flag says the two specs share a calculation, not which
of them is the unreachable one -- that needs the run's own output (CI
configuration, degeneracy). And an unflagged spec is not thereby reachable: a
target can sit above its block's requested root count without any sibling sharing
the tuple. So this is a screen that finds a specific, checkable defect, not a
verdict.

Validated before use, per TASK.md, on one known-conflict and one known-clean pair:
    ch__s00 / ch__s01        SA (1,1,1,1) vs (0,1,1,1) -- one A2 root each,
                             different targets. Confirmed by measurement: s01's A2
                             root and s00's A2 root share dominant configuration
                             01112, weights 0.98525/0.98656, energies 0.9 mEh
                             apart. MUST FLAG (they share the A2 block's one root).
    benzene__s06 / s07       SA (1,0,1,0,...) vs (1,1,1,0,...) -- different tuples,
                             both REPRODUCED this session. MUST NOT FLAG.

Usage:
    python qtools/sa_conflict.py [mol_id ...]     # default: whole reference
    python qtools/sa_conflict.py --self-test
"""
from __future__ import annotations

import collections
import csv
import os
import sys

QDBM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REFERENCE_CSV = os.path.join(QDBM, "logs", "questdb_sc_nevpt2_reference.csv")


# CLAUDE.md: "Normalize punctuation and encoding, not just case, before comparing
# any structural label from two sources. A label from a reference and the same
# label as ORCA prints it can differ only in typographic vs ASCII punctuation --
# invisible on inspection, untouched by lowercasing." Measured here: the first
# run of this screen reported cucl__s00/s06/s07 as a conflict because their
# labels read `1S+` (Greek Sigma) and `1Sigma+` -- the SAME state in two
# encodings. Case is deliberately preserved: Sigma and sigma are different
# things, so lowercasing would merge a term symbol with an orbital label.
_GREEK = {
    "\u03a3": "Sigma", "\u03c3": "sigma", "\u03a0": "Pi", "\u03c0": "pi",
    "\u0394": "Delta", "\u03b4": "delta", "\u03a6": "Phi", "\u03c6": "phi",
    "\u0393": "Gamma", "\u03b3": "gamma",
}


def norm_label(s):
    for g, a in _GREEK.items():
        s = s.replace(g, a)
    s = s.replace("\u2019", "'").replace("\u2018", "'")
    s = s.replace('\u201c', '"').replace('\u201d', '"')
    s = s.replace("_", "|").replace(",", "|").replace(" ", "")
    return s


def _rows():
    return list(csv.DictReader(open(REFERENCE_CSV)))


def _excited_roots(mult, molecule, sa):
    """How many of this tuple's roots are EXCITED states.

    Sharing a tuple is only a defect when the shared calculation cannot supply
    every target claimed against it. A three-root block legitimately supplies two
    reference states; a one-excited-root tuple cannot supply two. So the count
    matters, not merely the sharing -- the first version of this screen omitted
    it and reported pyrazine__s06/s09 (3 excited roots, 2 targets) as a conflict,
    which is simply the normal case of one calculation covering several states.

    If the spec's multiplicity equals the molecule's ground multiplicity, one of
    the requested roots IS the ground state and does not count. Otherwise every
    requested root of that multiplicity is excited.
    """
    total = sum(int(x) for x in sa.split(",") if x.strip())
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import submit_nosym
        gm = submit_nosym.ground_mult(molecule)
    except Exception:
        gm = None
    if gm is not None and int(mult) == int(gm):
        return max(total - 1, 0)
    return total


def conflicts(rows=None):
    """-> {key: (specs, n_excited)} where specs share a calculation that cannot
    supply every target claimed against it."""
    rows = rows if rows is not None else _rows()
    groups = collections.defaultdict(lambda: collections.defaultdict(set))
    for r in rows:
        # geometry is part of the key: a `[F]`/_fluorescence row is a DIFFERENT
        # structure, and grouping it with the ground-geometry spec would compare
        # two calculations that were never the same one.
        key = (r["molecule"], r["mult"], r["point_group_labels"], r["state_average"],
               r["geometry"])
        groups[key][r["mol_id"]].add(r["state_label"])
    out = {}
    for key, specs in groups.items():
        if len(specs) < 2:
            continue
        labels = set()
        for s in specs.values():
            labels |= set(norm_label(x) for x in s)
        n_ex = _excited_roots(key[1], key[0], key[3])
        if len(labels) > max(n_ex, 0):
            out[key] = (dict(specs), n_ex)
    return out


def self_test():
    c = conflicts()
    flagged = set()
    for specs, _ in c.values():
        flagged |= set(specs)
    ok = True
    cases = [
        (False, {"cucl__s00", "cucl__s06"},
         "labels `1S+` vs `1Sigma+` -- one state, two encodings"),
        (True,  {"znh__s03", "znh__s04"},
         "one excited root, two targets the arm itself labelled _alt1/_alt2"),
        (False, {"pyrazine__s06", "pyrazine__s09"},
         "3 excited roots, 2 targets -- one calculation legitimately covering both"),
        (False, {"benzene__s06", "benzene__s07"},
         "different tuples; both REPRODUCED this session"),
    ]
    for want, specs, why in cases:
        got = specs <= flagged
        verdict = "PASS" if got == want else "FAIL"
        if got != want:
            ok = False
        print("%s %-9s %-34s %s" % (verdict, "flag" if want else "no-flag",
                                    "/".join(sorted(specs)), why))
    return 0 if ok else 1


def main(argv):
    if "--self-test" in argv:
        return self_test()
    wanted = set(a for a in argv if not a.startswith("-"))
    c = conflicts()
    n = 0
    for key in sorted(c):
        specs, n_ex = c[key]
        if wanted and not (set(specs) & wanted):
            continue
        n += 1
        print("CONFLICT  %s  mult=%s  SA=(%s)  -> %d excited root(s) for %d distinct targets"
              % (key[0], key[1], key[3], n_ex,
                 len(set().union(*specs.values()))))
        for mid in sorted(specs):
            for lab in sorted(specs[mid]):
                print("    %-24s %s" % (mid, lab))
    print("\n%d conflicting state-average group(s)%s" % (n, " matching filter" if wanted else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
