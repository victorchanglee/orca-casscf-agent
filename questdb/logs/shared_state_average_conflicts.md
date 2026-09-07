# Specs that share one calculation and name different states

Found 2026-09-03 with `qtools/sa_conflict.py`, while auditing the c-series
attempt-1 closures.

## What the screen tests

Two specs with the SAME `(molecule, mult, point_group_labels, state_average,
geometry)` **are the same calculation**: same orbitals, same roots, same order.
If between them they name more distinct target states than that calculation has
EXCITED roots, at most some of them can be reproduced at the published size —
the rest are `not_reproduced` findings about the reference, not failures of the
work. TASK.md: *"a published spec that won't produce its state at the size given
is a not_reproduced finding."*

It reads only copied controls plus whether two `state_label` strings are equal.
It does **not** parse a label to infer an irrep — TASK.md's standing warning is
about exactly that, and this arm's Rydberg label classifier was wrong twice in
opposite directions.

## Two false-positive classes the first version had, both caught by its own self-test

1. **Root count ignored.** The first version flagged `pyrazine__s06/s09`, which
   share `SA=(1,0,0,0,3,0,0,0)` — **three** excited roots for two targets. One
   calculation covering several reference states is the normal case, not a
   defect. Fixed by comparing distinct targets against available excited roots.
2. **Encoding.** It flagged `cucl__s00/s06/s07`, whose labels read `1Σ+` and
   `1Sigma+` — the *same state* in two encodings. Exactly CLAUDE.md's
   "normalize punctuation and encoding, not just case". Fixed with a Greek→ASCII
   map that deliberately PRESERVES case, since `Sigma` and `sigma` are different
   things. Geometry was also added to the key, so a `[F]`/`_fluorescence` row —
   a different structure — no longer groups with its ground-geometry sibling.

## The 9 surviving groups

Each has **1 excited root** and **2 distinct targets**:

    benzoquinone     SA (2,0,0,0,0,0,0,0)   s00 1Ag(pi,pi-pi*,pi*)  |  s03 1Ag(pi-pi*)
    nitrosomethane   SA (2,0)               s01 1A'(n2_pi*2)_double |  s02 1A'(n2,pi*2)
    pyrazine         SA (1,0,0,1,0,...)     s05 1B1g(n_pi*)         |  s07 1B1g(pi_3s)
    pyrazine         SA (2,0,0,0,0,...)     s04 1Ag(n_3s)           |  s11 1Ag(pi_pi*)
    pyridazine       SA (1,0,1,0)           s04 1B2(n,3s)           |  s06 1B2(pi,pi*)
    pyridine         SA (2,0,0,0)           s03 1A1(pi_pi*)         |  s04 1A1(n_3s)_rydberg
    thiophene        SA (1,0,0,1)           s02 1A2(pi,3s)          |  s04 1A2(pi_3py)
    vinyl            SA (1,1)               s00 12A''(pi_n)         |  s08 12A"(pi,3s)
    znh              SA (2,0,0,0)           s03 ..._alt1            |  s04 ..._alt2

## Independent corroboration from outcomes already on record

In three of the nine, one spec of the pair **converged** and its partner is
unstarted or exhausted at attempt 8 — the pattern the screen predicts:

    nitrosomethane__s01  converged  |  nitrosomethane__s02  never started
    thiophene__s02       converged  |  thiophene__s04       not_reproduced at 8/8
    vinyl__s00           converged  |  vinyl__s08           not_reproduced at 8/8

And `znh__s03/s04` are labelled `_alt1`/`_alt2` in the reference itself, i.e.
whoever built the CSV already recognised them as two readings of one calculation.

## What this does NOT settle

Which spec of a pair is the reachable one. The shared calculation returns its
block's LOWEST excited root; deciding which published label that root carries
needs the run's own output — CI configuration, degeneracy, the reference's own
`V_R`/`pct_T1_CC3`/`f_osc` — not the tuple. Nor is an unflagged spec thereby
reachable: a target can sit above its block's requested root count without any
sibling sharing the tuple (that is the `ch__s00`/`ch__s01` case, which this
screen cannot see because their tuples differ, and which was settled by direct
measurement instead).

So: a flag is a reason to check a spec's own output before spending more budget
on it, and a candidate give-up condition once checked. It is not a verdict.
