#!/usr/bin/env python3
"""Seed logs/benchmark_results.csv with one empty row per reference VALUE.

MECHANICS ONLY, and deliberately dumb: every field it writes is copied from
logs/questdb_sc_nevpt2_reference.csv, which TASK.md names as "the only data file
you need". Nothing here decides anything, and nothing here computes a residual --
qtools/score.py owns that, and owns it alone.

Why this file has to exist: score.py REFUSES to invent a row ("no row for
<mol_id>/<state>/<method> -- refusing to invent one"), which is the guard that
stops a computed value from landing on a state nobody published. So the
reference states have to be laid down first, as empty rows, before any of them
can be scored.

Two rows per reference state, because TASK.md scores two methods:

    SC-NEVPT2   published_sc_nevpt2_eV   THE TARGET
    SA-CASSCF   published_sa_casscf_eV   the intermediate, recorded not chased

`tbe_eV` and `residual_vs_tbe` are written EMPTY and stay empty. TASK.md: the
TBE columns "are kept for provenance only ... are not a target, are not to be
filled in for new rows, and progress is never quoted from them."

Existing rows are never touched -- a computed value already scored survives a
re-run, and a re-run only appends reference states that are missing.

Usage:
    python qtools/seed_benchmark.py [--dry-run]
"""
from __future__ import annotations

import csv
import os
import sys

QDBM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REF = os.path.join(QDBM, "logs", "questdb_sc_nevpt2_reference.csv")
OUT = os.path.join(QDBM, "logs", "benchmark_results.csv")

# The header score.py's own self-test fixture uses, in that order.
COLS = ["mol_id", "spec", "state_label", "method", "computed_eV",
        "questdb_published_eV", "tbe_eV", "residual_vs_questdb",
        "residual_vs_tbe", "outcome"]

METHODS = [("SC-NEVPT2", "published_sc_nevpt2_eV"),
           ("SA-CASSCF", "published_sa_casscf_eV")]


def main(argv):
    dry = "--dry-run" in argv
    with open(REF) as f:
        refs = list(csv.DictReader(f))

    rows, have = [], set()
    if os.path.exists(OUT):
        with open(OUT) as f:
            rdr = csv.DictReader(f)
            if rdr.fieldnames != COLS:
                raise SystemExit("existing %s has header %s, expected %s"
                                 % (OUT, rdr.fieldnames, COLS))
            rows = list(rdr)
        have = {(r["mol_id"], r["state_label"], r["method"]) for r in rows}

    added = 0
    for r in refs:
        for method, col in METHODS:
            pub = (r.get(col) or "").strip()
            if not pub:
                continue          # nothing published for this method on this row
            key = (r["mol_id"], r["state_label"], method)
            if key in have:
                continue
            have.add(key)
            rows.append(dict(mol_id=r["mol_id"], spec=r["spec"],
                             state_label=r["state_label"], method=method,
                             computed_eV="", questdb_published_eV=pub,
                             tbe_eV="", residual_vs_questdb="",
                             residual_vs_tbe="", outcome="not_computed"))
            added += 1

    # A reference state appearing twice in the CSV under one (mol_id, label)
    # would give score.py two matching rows and make it refuse as "ambiguous".
    dupes = {}
    for r in rows:
        dupes.setdefault((r["mol_id"], r["state_label"], r["method"]), 0)
        dupes[(r["mol_id"], r["state_label"], r["method"])] += 1
    bad = [k for k, n in dupes.items() if n > 1]
    if bad:
        raise SystemExit("refusing to write: %d duplicate (mol_id, state_label, "
                         "method) keys, e.g. %s" % (len(bad), bad[:3]))

    print("%d reference rows -> %d benchmark rows (%d new)"
          % (len(refs), len(rows), added))
    if dry:
        print("--dry-run: nothing written")
        return 0
    rows.sort(key=lambda r: (r["mol_id"], r["state_label"], r["method"]))
    with open(OUT, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    print("wrote %s" % os.path.relpath(OUT, QDBM))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
