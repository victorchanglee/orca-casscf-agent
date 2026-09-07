#!/usr/bin/env python3
"""True reachability per unattempted spec: prepared guesses AND converged siblings.

Supersedes the reachability half of `batch_precheck`, which under-reported badly
for two separate reasons:

  * it takes `nel` from `ref_nel[0]`, the FIRST of a semicolon-list, which is
    the wrong value wherever a molecule publishes several spaces -- six triazine
    specs get nel 6 where the published nel for norb 9 is 12, so the window
    tested is not the published one and the verdict is meaningless;
  * where `ref_nel` is EMPTY -- 188 specs -- it prints "nel NOT PUBLISHED" and
    skips. Those skips are absences of a test, not failures of one, and counting
    them as "no guess realises the space" is what produced the earlier figure of
    145 unreachable.

Both are resolved by using the same `published_nel()` the submitter uses.

Candidate orderings tested per spec: the three prepared guesses (sym/nat/rlx)
and every converged run of the same molecule (S70). A MATCH remains a
HYPOTHESIS -- a printed listing need not be the ordering stored in the file, and
cucl__s06 is the measured counter-example: its seed PRINTS the published
distribution and the run seeded from it realised a different one. Only the
submitted run's own `Symmetries of active orbitals` block settles it.

Usage:  python qtools/reachable.py [--verbose] [canonical_name ...]
        python qtools/reachable.py --self-test
"""
from __future__ import annotations

import csv
import glob
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import window_pattern as W  # noqa: E402
from sibling_seeds import want_of, realised, published_nel_of  # noqa: E402

QDBM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


import group_correlation as GC


def GC_group_of(want):
    """Point group named by a published label set, or None if unrecognised."""
    s = {k.strip().lower() for k in want}
    if s <= {"a'", 'a"', 'ap', 'app'}:                       return "Cs"
    if s <= {'a1', 'a2', 'b1', 'b2'}:                        return "C2v"
    if s <= {'ag', 'au', 'bg', 'bu'}:                        return "C2h"
    if s <= {'ag', 'b1g', 'b2g', 'b3g', 'au', 'b1u', 'b2u', 'b3u'}: return "D2h"
    return None


def _geometry_of(mol_id):
    for r in csv.DictReader(open(os.path.join(QDBM, "logs", "spec_index.csv"))):
        if r["mol_id"] == mol_id:
            return r["geometry"]
    return None


def orderings(name, geometry=None):
    """(label, path) for every candidate ordering of this molecule.

    S149: restricted to specs sharing THIS spec's geometry. Five molecules in
    this set -- ketene, cyanoacetylene, diazomethane, cyanogen, nitrosomethane --
    carry both a ground-state structure (`*_1.xyz`) and an excited-state one
    (`*_2.xyz`, the [F] fluorescence rows), and the two are different molecules
    as far as orbital ordering is concerned: ketene_1 is C2v while ketene_2 is
    Cs. Globbing `runs/<name>__s*/guess_*` across every spec of the molecule
    therefore mixed orderings from two structures, and the resulting per-irrep
    "distance" compared a Cs published space against a C2v window -- reporting
    ketene__s07 and cyanoacetylene__s04 as 8-9 orbitals adrift when both realise
    their published space exactly on their own geometry.

    CLAUDE.md already gives the rule this violates, for the neighbouring case of
    a missing `moinp`: "verify the geometry file is byte-identical to the one in
    the run directory before submitting". An ordering is a claim about a
    structure, and it does not transfer between two of them.

    `geometry=None` keeps the old behaviour for callers that do not know it.
    """
    out = []
    ok = set()
    for r in csv.DictReader(open(os.path.join(QDBM, "logs", "spec_index.csv"))):
        if r["canonical_name"] == name and (geometry is None
                                            or r["geometry"] == geometry):
            ok.add(r["mol_id"])

    def _same_geom(path):
        m = re.search(r"[/\\]runs[/\\]([^/\\]+)[/\\]", path)
        return (m is None) or (m.group(1) in ok) if geometry else True

    for g in ("sym", "nat", "rlx"):
        for p in sorted(glob.glob(os.path.join(QDBM, "runs", name + "__s*",
                                               "guess_" + g, "g.out"))):
            if not _same_geom(p):
                continue
            out.append(("guess_" + g, p))
            break
    for p in sorted(glob.glob(os.path.join(QDBM, "runs", name + "__s*",
                                           "attempt_*", "*.out"))):
        if "_stale_" in p or not _same_geom(p):
            continue
        try:
            if "ORCA TERMINATED NORMALLY" not in open(p, errors="replace").read():
                continue
        except OSError:
            continue
        out.append(("sibling", p))
    return out


def check(r):
    """-> (status, label, path). status in {MATCH, none, no-nel, no-want}."""
    want = want_of(r)
    if not want:
        return "no-want", None, None
    nel = published_nel_of(r)
    if not nel:
        return "no-nel", None, None
    n_closed = (int(r["n_electrons"]) - nel) // 2
    norb = int(r["norb"])
    for label, p in orderings(r["canonical_name"], r.get("geometry")):
        text = open(p, errors="replace").read()
        seq = W.irrep_sequence(text)
        if not seq:
            continue
        got = realised(seq, n_closed, norb)
        if got == want:
            return "MATCH", label, os.path.relpath(p, QDBM)
        # S144: the published labels may name a DIFFERENT point group than the
        # one ORCA used -- QUESTDB labels diazomethane, ketene and
        # cyanoacetylene in Cs while ORCA detects and works in C2v. Comparing
        # the label strings across two groups reported those specs as the
        # WORST in the whole never-started set (8-9 orbitals adrift) when they
        # were realising the published space exactly. The correlation is fixed
        # by the molecular plane read from ORCA's own coordinates, never by
        # which mapping makes the counts agree; see group_correlation.py.
        pub_g = GC_group_of(want)
        orca_g = GC.reduced_group(text)
        if pub_g and orca_g and pub_g.lower() != orca_g.lower():
            conv, _why = GC.correlate(got, orca_g, pub_g, text)
            if conv and {k.lower(): v for k, v in conv.items()} == \
                        {k.lower(): v for k, v in want.items()}:
                return "MATCH", label + " (via %s->%s)" % (orca_g, pub_g), \
                       os.path.relpath(p, QDBM)
    return "none", None, None


def main(argv):
    names = [a for a in argv[1:] if not a.startswith("-")]
    verbose = "--verbose" in argv
    rows = list(csv.DictReader(open(os.path.join(QDBM, "logs", "spec_index.csv"))))
    # benchmark_results.csv is SEEDED with one empty row per reference state, so a
    # bare mol_id set here matches every in-scope spec and hides the entire backlog.
    # Only a row carrying a computed value counts as scored.
    scored = {x["mol_id"] for x in
              csv.DictReader(open(os.path.join(QDBM, "logs", "benchmark_results.csv")))
              if x["computed_eV"].strip()}
    # spec_index.csv is 556 specs; the arm's scope is the reference CSV's 495.
    in_scope = {x["mol_id"] for x in csv.DictReader(
        open(os.path.join(QDBM, "logs", "questdb_sc_nevpt2_reference.csv")))}
    todo = [r for r in rows if r["mol_id"] not in scored
            and r["mol_id"] in in_scope
            and not os.path.exists(os.path.join(QDBM, "runs", r["mol_id"], "state.json"))
            and (not names or r["canonical_name"] in names)]
    tally = {}
    for r in todo:
        st, label, p = check(r)
        tally[st] = tally.get(st, 0) + 1
        if verbose and st == "MATCH":
            print("   %-26s %-12s %s" % (r["mol_id"], label, p))
        elif verbose and st != "MATCH":
            print("   %-26s %s" % (r["mol_id"], st))
    print("   unattempted specs: %d" % len(todo))
    for k in ("MATCH", "none", "no-nel", "no-want"):
        if tally.get(k):
            print("      %-8s %d" % (k, tally[k]))
    return 0


def self_test():
    """Known-pass and known-fail, per CLAUDE.md's rule for a fresh classifier."""
    rows = list(csv.DictReader(open(os.path.join(QDBM, "logs", "spec_index.csv"))))
    by = {r["mol_id"]: r for r in rows}
    fails = 0
    # KNOWN-PASS: ketene__s05 converged with its space reading back as MATCH.
    st, _, _ = check(by["ketene__s05"])
    if st != "MATCH":
        print("FAIL: ketene__s05 (space MATCHed in its own run) -> %s" % st); fails += 1
    # KNOWN-FAIL: beh__s02 -- all eight BeH orderings give a1:4, published wants a1:5.
    st, _, _ = check(by["beh__s02"])
    if st == "MATCH":
        print("FAIL: beh__s02 should be unreachable (measured over 8 orderings)"); fails += 1
    # The triazine rows that expose batch_precheck's ref_nel[0] bug must resolve nel.
    if not published_nel_of(by["triazine__s02"]):
        print("FAIL: triazine__s02 nel unresolved"); fails += 1
    # S149 GEOMETRY FILTER. ketene__s07 uses the excited-state structure
    # (ketene_2.xyz, Cs) while ketene__s00 uses the ground-state one
    # (ketene_1.xyz, C2v). An ordering from one says nothing about the other, so
    # s07's candidate list must NOT contain any s00 path. Without this assertion
    # the filter could be reverted and every other check here would still pass.
    s07 = by["ketene__s07"]
    paths = [p for _lab, p in orderings("ketene", s07["geometry"])]
    if any("ketene__s00" in p for p in paths):
        print("FAIL: ketene__s07 offered an ordering from ketene__s00, a "
              "DIFFERENT geometry: %s" % [p for p in paths if "ketene__s00" in p])
        fails += 1
    # ...and the unfiltered call must still see them, or the test above would
    # pass simply because no such run exists.
    if not any("ketene__s00" in p for _lab, p in orderings("ketene")):
        print("FAIL: fixture gone -- no ketene__s00 ordering exists at all, so "
              "the geometry filter is untested"); fails += 1
    print("self-test: %s" % ("all checks pass" if not fails else "%d FAILURES" % fails))
    return fails


if __name__ == "__main__":
    sys.exit(self_test() if "--self-test" in sys.argv else main(sys.argv))
