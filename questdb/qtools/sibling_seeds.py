#!/usr/bin/env python3
"""For specs no GUESS can realise, test every CONVERGED SIBLING run as a seed.

WHY THIS IS A DISTINCT LEVER. S68 measured that a CASSCF reseeded from its OWN
.gbw is a fixed point -- ORCA's manual 3.13 says the per-irrep distribution is
"frozen to what they are upon entering", so a run that reads the ordering it
wrote cannot change it. That result is often mis-read as "the distribution is
unreachable". It is not. In the same experiment, seeding beh__s02 from
beh__s01 -- a DIFFERENT calculation -- produced a DIFFERENT distribution.

So the lever is which calculation the seed comes from, and this sweep has
accumulated hundreds of converged runs whose orderings were never tried as
seeds for their siblings. `batch_precheck` only ever tested the three prepared
guesses (sym/nat/rlx), which is why 145 unattempted specs currently read as
"no guess realises the space".

Costs nothing: the ordering is read off outputs already on disk, exactly as
window_pattern does for a guess.

A MATCH here is a HYPOTHESIS, on the same footing batch_precheck states: the
printed listing need not be the ordering stored in the .gbw, and only the
submitted run's own `Symmetries of active orbitals` block settles it
(CLAUDE.md readback 4 -- indices are run-local).

Usage:  python qtools/sibling_seeds.py [canonical_name ...]   (default: all)
"""
from __future__ import annotations

import csv
import glob
import os
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import window_pattern as W  # noqa: E402
from batch_precheck import norm  # noqa: E402
import submit_spec as SS  # noqa: E402


def published_nel_of(r):
    """Published nel for this spec, or 0. Same resolver the submitter uses."""
    try:
        nel, _why = SS.published_nel(r)
        return int(nel) if nel else 0
    except Exception:                                          # noqa: BLE001
        return 0

QDBM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def want_of(r):
    labs = [norm(x) for x in r["point_group_labels"].split(",")]
    cnts = [int(x) for x in r["active_space"].split(",")]
    return {l: c for l, c in zip(labs, cnts) if c}


def candidate_outputs(name, exclude):
    """Converged run outputs of this molecule, other than `exclude`."""
    out = []
    for p in sorted(glob.glob(os.path.join(QDBM, "runs", name + "__s*",
                                           "attempt_*", "*.out"))):
        if "_stale_" in p or os.path.basename(os.path.dirname(os.path.dirname(p))) == exclude:
            continue
        try:
            t = open(p, errors="replace").read()
        except OSError:
            continue
        if "ORCA TERMINATED NORMALLY" not in t:
            continue
        out.append(p)
    return out


def realised(seq, n_closed, norb):
    c = Counter(seq[k] for k in range(n_closed, n_closed + norb) if k in seq)
    return {norm(k): v for k, v in c.items()}


def self_test():
    """A KNOWN-PASS case, because a bug here reports a confident zero.

    The first version of this tool read nel from `published_nel_for_norb`,
    which is empty on most rows, so it skipped every spec and printed
    "0 of 181 realisable" -- a false negative indistinguishable from a real
    one. ketene__s05 converged with its space reading back as MATCH, so its
    OWN output must realise its own published counts.
    """
    rows = list(csv.DictReader(open(os.path.join(QDBM, "logs", "spec_index.csv"))))
    r = [x for x in rows if x["mol_id"] == "ketene__s05"][0]
    nel = published_nel_of(r)
    fails = 0
    if not nel:
        print("FAIL: published_nel_of returned %r for ketene__s05" % nel); fails += 1
    else:
        n_closed = (int(r["n_electrons"]) - nel) // 2
        p = [x for x in sorted(glob.glob(os.path.join(
            QDBM, "runs", "ketene__s05", "attempt_*", "*.out"))) if "_stale_" not in x]
        seq = W.irrep_sequence(open(p[-1], errors="replace").read())
        got = realised(seq, n_closed, int(r["norb"]))
        if got != want_of(r):
            print("FAIL: ketene__s05 own run gives %s, published %s (n_closed=%d)"
                  % (got, want_of(r), n_closed)); fails += 1
    print("self-test: %s" % ("all checks pass" if not fails else "%d FAILURES" % fails))
    return fails


def main(argv):
    names = [a for a in argv[1:] if not a.startswith("-")]
    rows = list(csv.DictReader(open(os.path.join(QDBM, "logs", "spec_index.csv"))))
    scored = {r["mol_id"] for r in
              csv.DictReader(open(os.path.join(QDBM, "logs", "benchmark_results.csv")))}
    todo = [r for r in rows if r["mol_id"] not in scored
            and not os.path.exists(os.path.join(QDBM, "runs", r["mol_id"], "state.json"))
            and (not names or r["canonical_name"] in names)]
    hits = 0
    for r in todo:
        want = want_of(r)
        if not want:
            continue
        # `published_nel_for_norb` is EMPTY on most rows, so reading nel from it
        # made this tool `continue` past every spec and report a confident
        # "0 of 181 realisable" without ever testing one. Use the same resolver
        # the submitter uses. (CLAUDE.md: a null result and a wrong lookup are
        # indistinguishable in the output, and the wrong lookup is silent.)
        nel = published_nel_of(r)
        if not nel:
            continue
        n_closed = (int(r["n_electrons"]) - nel) // 2
        norb = int(r["norb"])
        for p in candidate_outputs(r["canonical_name"], r["mol_id"]):
            seq = W.irrep_sequence(open(p, errors="replace").read())
            if not seq:
                continue
            if realised(seq, n_closed, norb) == want:
                rel = os.path.relpath(p, QDBM)
                print("   %-26s want %-22s SEED %s" % (r["mol_id"], want, rel))
                hits += 1
                break
    print("   %d of %d unattempted specs are realisable from a converged sibling"
          % (hits, len(todo)))
    return 0


if __name__ == "__main__":
    sys.exit(self_test() if "--self-test" in sys.argv else main(sys.argv))
