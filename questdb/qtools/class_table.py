#!/usr/bin/env python3
"""Per-class coverage and MAE for this arm, in the cross-arm table's own shape.

The project-root `benchmark/class_table.py` prints Single / Double / Rydberg /
TM tables for the `blind` and `baseline` arms. This produces the same table for
the questdb replication arm so the three can be read side by side.

COMPARABILITY IS THE WHOLE POINT, so the class definition is IMPORTED from
benchmark/score_arms.py rather than restated here:

    TM       molecule in {cucl, scf, sco, scs, zno, zns}   (wins outright)
    Double   type == 'dou'
    Rydberg  V_R == 'R'
    Single   any other stated V_R

and the reference rows come from its `load_reference()`, which takes the
curated `V_R`/`type` columns where they are filled and falls back to parsing
the state label where they are blank. That fallback matters: 53 of the 558
reference rows have no `V_R` (30 `no_quest_row`, 17
`molecule_absent_from_quest_json`, 6 unfilled), and reading only the column
leaves them unclassified -- Single 313 / Double 23 / Rydberg 121 instead of
356 / 30 / 124. TASK.md's rule that the CSV column is authoritative is
preserved exactly, because the column still wins wherever it exists; the
derivation only fills silence.

TWO TABLES, because this arm records something the others do not:

  scored      a state with a computed value. This is the column that lines up
              with the other arms' N_scored, which counts paired rows.
  reproduced  a state whose value the arm GRADED as reproducing the published
              one, with that grade on record (BENCHMARK.md sections 2 and 4a).
              The other arms have no equivalent, so this table is this arm's
              own and is not comparable across arms.

Usage:  python qtools/class_table.py [--self-test] [--csv OUT.csv]
"""
from __future__ import annotations

import argparse
import collections
import csv
import os
import statistics
import sys

QDBM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT_BENCH = os.path.join(os.path.dirname(QDBM), "benchmark")
sys.path.insert(0, ROOT_BENCH)
sys.path.insert(0, os.path.join(QDBM, "qtools"))
import score_arms as SA          # noqa: E402  the shared class definition
import benchmark_report as BR    # noqa: E402  the arm's own grade rule

ORDER = ["Single", "Double", "Rydberg", "TM"]


def _num(s):
    s = (s or "").strip()
    try:
        return float(s)
    except ValueError:
        return None


def build(rows=None, refs=None):
    """-> {'scored': {class: (n_refs, [resid])}, 'reproduced': {...}}"""
    rows = BR.load_rows() if rows is None else rows
    refs = SA.load_reference() if refs is None else refs

    cls_of, nrefs = {}, collections.Counter()
    for r in refs:
        k = SA.state_class(r["molecule"], r["_vr"], r["_type"])
        if not k:
            k = "Single"        # nothing left unclassified; see module docstring
        cls_of[(r["mol_id"], r["state_label"])] = k
        nrefs[k] += 1

    out = {b: {k: (nrefs[k], []) for k in ORDER} for b in ("scored", "reproduced")}
    for r in rows:
        if r["method"] != "SC-NEVPT2":
            continue
        v, c = _num(r["residual_vs_questdb"]), _num(r["computed_eV"])
        if v is None or c is None or abs(c) > BR.MAX_PLAUSIBLE_EXCITATION_EV:
            continue
        k = cls_of.get((r["mol_id"], r["state_label"]))
        if k is None:
            continue
        out["scored"][k][1].append(abs(v))
        if BR.agrees(r["outcome"]):
            out["reproduced"][k][1].append(abs(v))
    return out


def table(block):
    """[(class, n_refs, n, coverage_pct, mae)] with a Total row."""
    tn = tr = 0
    allv = []
    rows = []
    for k in ORDER:
        nr, vals = block[k]
        rows.append((k, nr, len(vals), 100.0 * len(vals) / nr if nr else 0.0,
                     statistics.mean(vals) if vals else None))
        tn += len(vals); tr += nr; allv += vals
    rows.append(("Total", tr, tn, 100.0 * tn / tr if tr else 0.0,
                 statistics.mean(allv) if allv else None))
    return rows


def render(rows, title):
    out = ["", title, "-" * len(title),
           "%-10s %8s %9s %13s %10s" % ("Class", "N_refs", "N_scored",
                                        "Coverage (%)", "MAE (eV)")]
    for k, nr, n, cov, mae in rows:
        out.append("%-10s %8d %9d %13.1f %10s"
                   % (k, nr, n, cov, "%.3f" % mae if mae is not None else "--"))
    return "\n".join(out)


def self_test():
    fails = 0

    def ck(c, m):
        nonlocal fails
        if not c:
            print("FAIL: %s" % m); fails += 1

    # --- the imported definition, at its precedence boundaries. TM wins over
    # everything, which is why a TM double is not counted as a Double.
    ck(SA.state_class("cucl", "R", "dou") == "TM", "TM wins outright")
    ck(SA.state_class("water", "V", "dou") == "Double", "type dou -> Double")
    ck(SA.state_class("water", "R", "npi") == "Rydberg", "V_R R -> Rydberg")
    ck(SA.state_class("water", "V", "npi") == "Single", "V -> Single")
    ck(SA.state_class("water", "", "") == "", "no V_R -> unclassified")

    # --- KNOWN-CORRECT, against the real reference: the curated column wins
    # where filled, the label fills silence, and the totals then match the
    # cross-arm table (Single 356 / Double 30 / Rydberg 124 / TM 48). If this
    # drifts, the arms are no longer being counted the same way.
    b = build(rows=[])
    got = {k: b["scored"][k][0] for k in ORDER}
    want = {"Single": 356, "Double": 30, "Rydberg": 124, "TM": 48}
    ck(got == want, "N_refs %s, want %s" % (got, want))
    ck(sum(got.values()) == 558, "N_refs sums to 558, got %d" % sum(got.values()))

    # --- KNOWN-WRONG: reading ONLY the curated column leaves 53 rows
    # unclassified and undercounts every class. Kept as a live check that the
    # fallback is still doing its job.
    refs = SA.load_reference()
    col_only = collections.Counter(
        SA.state_class(r["molecule"], (r["V_R"] or "").strip(),
                       (r["type"] or "").strip()) or "" for r in refs)
    ck(col_only[""] == 53, "column-only leaves 53 unclassified, got %d" % col_only[""])
    ck(col_only["Single"] == 313 and col_only["Rydberg"] == 121,
       "column-only Single/Rydberg 313/121, got %d/%d"
       % (col_only["Single"], col_only["Rydberg"]))

    # --- KNOWN-CORRECT: a reproduced row counts in both blocks, a graded
    # failure only in `scored`. Getting this backwards would make the two
    # tables identical and the second one pointless.
    hdr = dict(mol_id="acetaldehyde__s00", spec="", state_label="1A''(n->pi*)",
               method="SC-NEVPT2", computed_eV="4.418",
               questdb_published_eV="4.418", tbe_eV="",
               residual_vs_questdb="0.100", residual_vs_tbe="", outcome="reproduced")
    b2 = build(rows=[hdr])
    ck(len(b2["scored"]["Single"][1]) == 1 and len(b2["reproduced"]["Single"][1]) == 1,
       "reproduced row counts in both")
    b3 = build(rows=[dict(hdr, outcome="reproduced_marginal")])
    ck(len(b3["scored"]["Single"][1]) == 1 and len(b3["reproduced"]["Single"][1]) == 0,
       "graded failure counts only in scored")

    print("self-test: %s" % ("all checks pass" if not fails else "%d FAILURES" % fails))
    return fails


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--csv", default=None)
    a = ap.parse_args()
    if a.self_test:
        return 1 if self_test() else 0
    if self_test():
        print("refusing to report: self-test failed")
        return 1

    b = build()
    scored, repro = table(b["scored"]), table(b["reproduced"])
    print(render(scored, "questdb arm -- SCORED (a computed value exists)"))
    print(render(repro, "questdb arm -- REPRODUCED (graded as reproducing, grade on record)")
          .replace("N_scored", "N_repro"))
    print("\nClasses are the cross-arm definition, imported from "
          "benchmark/score_arms.py:\n  TM (by molecule) > Double (type 'dou') "
          "> Rydberg (V_R 'R') > Single.\nThe SCORED table is the one "
          "comparable with the blind and baseline arms.")
    if a.csv:
        with open(a.csv, "w", newline="") as fh:
            w = csv.writer(fh, lineterminator="\n")
            w.writerow(["basis", "class", "n_refs", "n", "coverage_pct", "mae_eV"])
            for name, rws in (("scored", scored), ("reproduced", repro)):
                for k, nr, n, cov, mae in rws:
                    w.writerow([name, k, nr, n, "%.1f" % cov,
                                "" if mae is None else "%.4f" % mae])
        print("\nwrote %s" % a.csv)
    return 0


if __name__ == "__main__":
    sys.exit(main())
