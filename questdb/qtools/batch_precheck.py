#!/usr/bin/env python3
"""For every spec of a molecule, report which guess orderings can realise it.

Costs nothing: ORCA's active space is the positional window
`n_closed .. n_closed+norb-1` of the guess ordering (sweep_notes S7c), so the
per-irrep counts a spec will realise are readable off a candidate guess before
any CASSCF is submitted.

Matching is by IRREP LABEL, never by position. The docx header lists the
labels in MOLPRO's order (C2v: a1,b1,b2,a2) and ORCA lists them in its own
(A1,A2,B1,B2), so a tuple position is not an ORCA index -- but the label
attached to each published count is unambiguous, and that is what gets
compared.

CAVEAT this tool cannot check, and which has to be settled per molecule:
whether a given LABEL denotes the same physical orbital in both codes. That
depends on the frame each code chose, is read off ORCA's symmetry-perfected
Cartesians, and is verified against the footnote chemistry (sweep_notes S7b).
For acetone the labels coincide; that is a measurement, not a rule.

Usage:  python qtools/batch_precheck.py <canonical_name> [...]
"""
from __future__ import annotations

import csv
import os
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import window_pattern as W  # noqa: E402

QDBM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GUESSES = ("sym", "nat", "rlx")


def norm(lab: str) -> str:
    """Compare labels ignoring case and typographic vs ASCII punctuation.

    CLAUDE.md's rule: a reference label and the same label as ORCA prints it
    can differ only in punctuation -- invisible on inspection, untouched by
    lowercasing -- which would make a correct space read as a deviation across
    every affected molecule at once.
    """
    s = lab.strip().lower()
    for a, b in ((u"’", "'"), (u"‘", "'"), (u"”", '"'),
                 (u"“", '"'), (u"′′", '"'), (u"′", "'")):
        s = s.replace(a, b)
    return s.replace("''", '"')


def specs_for(name):
    return [r for r in csv.DictReader(open(os.path.join(QDBM, "logs", "spec_index.csv")))
            if r["canonical_name"] == name and r["table_basis"] == "aug-cc-pVTZ"]


def report(name):
    rows = specs_for(name)
    if not rows:
        print("%s: no in-scope specs" % name)
        return
    guess_id = rows[0]["mol_id"]
    seqs, provenance = {}, {}
    for t in GUESSES:
        d = os.path.join(QDBM, "runs", guess_id, "guess_%s" % t)
        # order.out (a `! moread noiter` read-back) is AUTHORITATIVE and g.out
        # is not: for a `%mp2 natorbs` run the printed occupation block can
        # order near-degenerate orbitals differently from the .mp2nat file
        # itself. Measured on alch2, where that discrepancy turned a mismatch
        # into a predicted match. See qtools/order_probe.py.
        for fn, kind in (("order.out", "read-back"), ("g.out", "PRINTED-ONLY")):
            p = os.path.join(d, fn)
            if os.path.exists(p):
                s = W.irrep_sequence(open(p, errors="replace").read())
                if s:
                    seqs[t] = {i: norm(l) for i, l in s.items()}
                    provenance[t] = kind
                    break
    if not seqs:
        print("%s: no guess outputs yet" % name)
        return

    print("=== %s (%d specs)" % (name, len(rows)))
    for t in sorted(seqs):
        note = "" if provenance[t] == "read-back" else \
               "   <-- NOT AUTHORITATIVE: run qtools/order_probe.py before trusting a MATCH"
        print("    guess %-4s ordering from %s%s" % (t, provenance[t], note))
    for r in rows:
        labs = [norm(l) for l in r["point_group_labels"].split(",")]
        counts = [int(x) for x in r["active_space"].split(",")]
        want = Counter({l: c for l, c in zip(labs, counts) if c})
        nelec = int(r["n_electrons"])
        norb = int(r["norb"])
        nels = sorted({int(x) for x in r["ref_nel"].split(";") if x})
        if not nels:
            print("  %-6s norb %-2d  want %-28s  nel NOT PUBLISHED - derive first"
                  % (r["spec"], norb, dict(want)))
            continue
        nel = nels[0]
        hits = []
        for t, seq in seqs.items():
            got, _, complete = W.predict(seq, nelec, nel, norb)
            if got == want and complete:
                hits.append(t)
        lo, hi = W.window(nelec, nel, norb)
        detail = "  ".join(
            "%s:%s" % (t, ",".join("%s%d" % (k, v) for k, v in sorted(
                W.predict(seq, nelec, nel, norb)[0].items())))
            for t, seq in seqs.items())
        print("  %-6s (%d,%d) MO %d-%d  want %-22s %s"
              % (r["spec"], nel, norb, lo, hi,
                 ",".join("%s%d" % (k, v) for k, v in sorted(want.items())),
                 ("MATCH: " + "/".join(hits)) if hits else "none  [" + detail + "]"))


if __name__ == "__main__":
    for n in sys.argv[1:]:
        report(n)
