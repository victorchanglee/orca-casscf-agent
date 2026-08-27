#!/usr/bin/env python3
"""Predict the per-irrep active-space counts a guess will produce, for free.

ORCA's active space is POSITIONAL (logs/sweep_notes.md S7c): with `nel`
active electrons in a molecule of `N`, it takes

    n_closed = (N - nel) // 2
    active   = MOs n_closed .. n_closed + norb - 1

of the GUESS's own orbital ordering, whatever those orbitals happen to be.
So the realised per-irrep distribution is fully determined by the guess's
irrep sequence, and can be read off a candidate guess's output before any
CASSCF is submitted.

That matters because under `! UseSym` the guess is the ONLY in-policy lever on
the distribution: a within-irrep rotation changes which orbital sits at a
position but not that position's irrep, and a cross-irrep swap is the
documented silent corruption (CLAUDE.md, and it converges with the counts
looking right).

**A MATCH IS A HYPOTHESIS, NOT A FACT.** A printed listing is not necessarily
the ordering stored in the .gbw/.mp2nat that a later run will read. Measured
both ways on this sweep: alch2's printed NOON block disagreed with its
.mp2nat, and acetone stage C's printed ORBITAL ENERGIES disagreed with its own
.gbw when the next run read it. The only ground truth is the
`Symmetries of active orbitals` block of the run that ACTUALLY READS the file
(CLAUDE.md readback 4: indices are run-local and do not transfer between two
runs of the same molecule).

Use this tool to ELIMINATE candidates cheaply -- a MISMATCH is reliable, since
it means no window of that listing carries the pattern -- and treat a MATCH as
worth one submission whose setup block then confirms or refutes it.

Reads either of the two orderings ORCA prints:
  * `ORBITAL ENERGIES` -- the `N-LABEL` tag at the end of each line
    (SCF/DFT orbitals, and any `.gbw` re-read with NoIter);
  * `Natural Orbital Occupation Numbers` -- `N[ i]( LABEL) = occ`
    (MP2 natural orbitals from `%mp2 natorbs true`).

Usage:
    python qtools/window_pattern.py --out <orca.out> --nel 6 --norb 6 \
        --nelec-total 32 [--want "A1:2,B1:3,B2:1"]
    python qtools/window_pattern.py --self-test
"""
from __future__ import annotations

import argparse
import re
import sys
from collections import Counter

# "  15   2.0000      -0.211387        -5.7521    5-B2"  -> label B2
ORBEN_RE = re.compile(
    r"^\s*(\d+)\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s+(\d+)-(\S+)\s*$")
# "N[ 15]( B1) =   1.93134763"
NATOCC_RE = re.compile(r"^\s*N\[\s*(\d+)\]\(\s*(\S+?)\s*\)\s*=\s*([-\d.]+)\s*$")


def irrep_sequence(text: str) -> dict[int, str]:
    """MO index -> irrep label, from whichever listing the file carries.

    Natural-orbital occupations are preferred when present: a file that has
    both is an MP2-natorbs run, whose SCF `ORBITAL ENERGIES` block describes
    the *SCF* ordering, not the natural-orbital ordering that gets written to
    the .mp2nat and handed to CASSCF.
    """
    nat = {int(m.group(1)): m.group(2) for m in
           (NATOCC_RE.match(ln) for ln in text.splitlines()) if m}
    if nat:
        return nat
    seq: dict[int, str] = {}
    inblock = False
    for ln in text.splitlines():
        if ln.strip().startswith("ORBITAL ENERGIES"):
            inblock = True
            continue
        if inblock:
            m = ORBEN_RE.match(ln)
            if m:
                seq[int(m.group(1))] = m.group(6)
            elif seq and ln.strip() and not ln.strip()[0].isdigit() \
                    and "-" not in ln:
                inblock = False
    return seq


def window(nelec_total: int, nel: int, norb: int) -> tuple[int, int]:
    n_closed = (nelec_total - nel) // 2
    return n_closed, n_closed + norb - 1


def predict(seq: dict[int, str], nelec_total: int, nel: int,
            norb: int) -> tuple[Counter, list[str], bool]:
    lo, hi = window(nelec_total, nel, norb)
    missing = [i for i in range(lo, hi + 1) if i not in seq]
    labels = [_norm(seq[i]) for i in range(lo, hi + 1) if i in seq]
    return Counter(labels), labels, not missing


def _norm(label: str) -> str:
    """Case- and punctuation-insensitive irrep label.

    ORCA prints `A1`/`B2g`; the docx and hand-written --want strings use
    `a1`/`b2g`. A case-sensitive comparison reports MISMATCH on four
    molecules whose patterns actually agree exactly (c2, cn, bo2, ch2o+),
    which is the throwaway-scorer bug CLAUDE.md warns about: the tool is
    confident and wrong, and the failure looks like chemistry.
    """
    t = label.strip().lower()
    for a, b in ((u"\u2019", "'"), (u"\u2018", "'"), (u"\u201d", '"'), (u"\u201c", '"')):
        t = t.replace(a, b)
    return t.replace("''", '"')


def parse_want(s: str) -> Counter:
    c: Counter = Counter()
    for part in s.split(","):
        k, v = part.split(":")
        c[_norm(k)] = int(v)
    return c


def scan(seq: dict[int, str], norb: int, want: Counter) -> list[int]:
    """Every start position whose norb-long window carries `want`.

    Reported so a mismatch is a statement about the ordering rather than
    about one window: if no start anywhere matches, this guess cannot give
    the published pattern at any `nel`, and a different guess is needed
    rather than a different electron count.
    """
    hits = []
    idx = sorted(seq)
    for lo in idx:
        if lo + norb - 1 > idx[-1]:
            break
        if all(i in seq for i in range(lo, lo + norb)):
            if Counter(_norm(seq[i]) for i in range(lo, lo + norb)) == want:
                hits.append(lo)
    return hits


def self_test() -> int:
    """Known-correct and known-wrong, per CLAUDE.md's rule for new scorers.

    Both cases are real runs of acetone__s00 whose realised counts are already
    known from ORCA's own `Irrep ... #(active)=` readback, and the two guesses
    give DIFFERENT right answers -- so agreeing with both is discriminating,
    not a tautology.
    """
    fails = 0

    # --- known-correct 1: MP2 natural orbitals -> realised A1 2, B1 2, B2 2
    nat = "\n".join(
        "N[%3d](%4s) = 1.0" % (i, l) for i, l in enumerate(
            "A1 B2 A1 A1 A1 A1 B2 A1 B2 A1 B1 A2 B2 A1 B2 B1 B1 B2 A1 A1 "
            "A2 B1 B2 A1".split()))
    got, _, ok = predict(irrep_sequence(nat), 32, 6, 6)
    want = Counter({_norm(k): v for k, v in {"A1": 2, "B1": 2, "B2": 2}.items()})
    if not ok or got != want:
        print("FAIL known-correct(mp2nat): got %s want %s" % (dict(got), dict(want)))
        fails += 1

    # --- known-correct 2: SCF ordering -> realised A1 1, B1 2, B2 3
    scf_rows = {8: "B2", 9: "A1", 10: "B1", 11: "A1", 12: "A2", 13: "B2",
                14: "B1", 15: "B2", 16: "A1", 17: "B2", 18: "B1", 19: "A1",
                20: "A2"}
    scf = "ORBITAL ENERGIES\n" + "\n".join(
        "  %2d   2.0000      -0.400000       -10.0000    1-%s" % (i, l)
        for i, l in sorted(scf_rows.items()))
    got2, _, ok2 = predict(irrep_sequence(scf), 32, 6, 6)
    want2 = Counter({_norm(k): v for k, v in {"A1": 1, "B1": 2, "B2": 3}.items()})
    if not ok2 or got2 != want2:
        print("FAIL known-correct(scf): got %s want %s" % (dict(got2), dict(want2)))
        fails += 1

    # --- discriminating: the two guesses must NOT give the same answer
    if got == got2:
        print("FAIL: both guesses predicted identically -- test is not discriminating")
        fails += 1

    # --- known-wrong: the published pattern (A1 2, B1 3, B2 1) must be
    # reported as NOT matching either guess.  Both attempts were in fact
    # rejected on readback 3, so a tool claiming a match here would be wrong.
    published = Counter({_norm(k): v for k, v in {"A1": 2, "B1": 3, "B2": 1}.items()})
    for name, g in (("mp2nat", got), ("scf", got2)):
        if g == published:
            print("FAIL known-wrong(%s): claimed a match with the published pattern" % name)
            fails += 1

    # --- known-wrong: a deliberately corrupted sequence must change the answer
    bad = nat.replace("N[ 17](  B2)", "N[ 17](  B1)")
    gotb, _, _ = predict(irrep_sequence(bad), 32, 6, 6)
    if gotb == got:
        print("FAIL known-wrong(corrupted): one flipped label did not change the prediction")
        fails += 1

    # --- missing-orbital case must be reported, not silently truncated
    _, _, ok3 = predict({13: "A1", 14: "B2"}, 32, 6, 6)
    if ok3:
        print("FAIL: a window with missing MOs was reported complete")
        fails += 1

    print("self-test: %s" % ("all checks pass" if not fails else "%d FAILURES" % fails))
    return fails


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out")
    ap.add_argument("--nel", type=int)
    ap.add_argument("--norb", type=int)
    ap.add_argument("--nelec-total", type=int)
    ap.add_argument("--want", help='e.g. "A1:2,B1:3,B2:1"')
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()

    if a.self_test:
        sys.exit(self_test())

    if not (a.out and a.nel and a.norb and a.nelec_total):
        ap.error("--out, --nel, --norb and --nelec-total are required")

    seq = irrep_sequence(open(a.out, errors="replace").read())
    if not seq:
        sys.exit("no orbital listing found in %s" % a.out)
    lo, hi = window(a.nelec_total, a.nel, a.norb)
    got, labels, complete = predict(seq, a.nelec_total, a.nel, a.norb)
    print("guess: %s  (%d orbitals listed, MO %d-%d)"
          % (a.out, len(seq), min(seq), max(seq)))
    print("window: MO %d-%d  ->  %s" % (lo, hi, " ".join(labels)))
    print("predicted per-irrep: %s"
          % ", ".join("%s %d" % (k, got[k]) for k in sorted(got)))
    if not complete:
        print("WARNING: the listing does not cover the whole window -- "
              "rerun the guess with ! LargePrint before trusting this")
    if a.want:
        want = parse_want(a.want)
        print("published:           %s"
              % ", ".join("%s %d" % (k, want[k]) for k in sorted(want)))
        print("MATCH" if got == want else "MISMATCH -- do not submit this guess")
        if got != want:
            hits = scan(seq, a.norb, want)
            print("windows anywhere in this ordering matching the published "
                  "pattern: %s" % (hits if hits else
                                   "NONE (this guess cannot give it at any nel)"))


if __name__ == "__main__":
    main()
