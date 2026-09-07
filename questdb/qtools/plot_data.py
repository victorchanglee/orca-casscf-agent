#!/usr/bin/env python3
"""Scored rows joined to their reference labels, ready for plotting.

MECHANICS ONLY -- this classifies rows, it does not decide anything. Every
label comes from `logs/questdb_sc_nevpt2_reference.csv`; nothing is inferred
from a state name or from ORCA output, which TASK.md forbids ("a Rydberg
classifier built from state-label regexes was wrong TWICE in opposite
directions ... don't build one at all: the reference CSV gives V_R directly").

The one gate that matters: **`quest_join` decides whether the label columns may
be read at all.** 486 of 551 rows are `sc_nevpt2_value`; the rest carry blank
`V_R`/`pct_T1_CC3`/`f_osc` that "must not be read as data". Those rows are
returned as `unlabelled` rather than silently defaulting to `single`, because
"we do not know what this state is" and "this state is a single excitation" are
different claims and only one of them is supported.

Class precedence, and why:
  TM         molecule contains a d-block element (from spec_index `elements`).
             Molecule-level and independent of the reference labels, so it is
             applied first -- a TM Rydberg state is still a TM point, which is
             how the published figures group them.
  double     `pct_T1_CC3` < 50. TASK.md: "Genuine double = < 50, partial 50-80".
  partial    50 <= pct_T1_CC3 <= 80, kept separate rather than merged into
             either neighbour.
  rydberg    `V_R` == R
  mixed      `V_R` == M -- a real class in this reference (7 scored rows); not
             folded into single, which would assert valence character the
             reference explicitly declines to assign.
  single     `V_R` == V
  unlabelled `quest_join` untrustworthy.

Usage:
    from plot_data import load, self_test
    df = load()                      # pandas DataFrame, one row per scored value
    load(method="SA-CASSCF")         # the intermediate instead of the target
    python qtools/plot_data.py --self-test
"""
from __future__ import annotations

import csv
import os
import sys

QDBM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# d-block through the 5th row; the arm's TM molecules are 3d/4d.
TM_ELEMENTS = set(
    "Sc Ti V Cr Mn Fe Co Ni Cu Zn Y Zr Nb Mo Tc Ru Rh Pd Ag Cd".split()
)

CLASS_ORDER = ["single", "double", "partial", "rydberg", "mixed", "tm", "unlabelled"]

# Colours chosen so the four classes of the published figure keep their usual
# reading: blue singles, light blue doubles, green Rydberg, grey TM.
CLASS_STYLE = {
    "single":     dict(color="#3b4cc0", label="Single"),
    "double":     dict(color="#2eaadc", label="Double"),
    "partial":    dict(color="#8ecae6", label="Partial double"),
    "rydberg":    dict(color="#2a9d8f", label="Rydberg"),
    "mixed":      dict(color="#e9c46a", label="Mixed V/R"),
    "tm":         dict(color="#5f6b76", label="TM"),
    "unlabelled": dict(color="#b0b0b0", label="Unlabelled"),
}


def _rows(name):
    with open(os.path.join(QDBM, "logs", name)) as f:
        return list(csv.DictReader(f))


def _elements_of(spec_index):
    out = {}
    for r in spec_index:
        out[r["mol_id"]] = {
            e.strip() for e in r.get("elements", "").replace(";", ",").split(",") if e.strip()
        }
    return out


def classify(ref_row, elements):
    """-> one of CLASS_ORDER. `ref_row` is the reference CSV row; `elements` a set."""
    if elements & TM_ELEMENTS:
        return "tm"
    if (ref_row.get("quest_join") or "").strip() != "sc_nevpt2_value":
        return "unlabelled"
    pct = (ref_row.get("pct_T1_CC3") or "").strip()
    if pct:
        try:
            v = float(pct)
        except ValueError:
            v = None
        if v is not None:
            if v < 50:
                return "double"
            if v <= 80:
                return "partial"
    vr = (ref_row.get("V_R") or "").strip().upper()
    if vr == "R":
        return "rydberg"
    if vr == "M":
        return "mixed"
    if vr == "V":
        return "single"
    return "unlabelled"


def load(method="SC-NEVPT2", path=None):
    """Scored rows for one method, joined to reference labels. -> DataFrame."""
    import pandas as pd

    ref = {r["mol_id"]: r for r in _rows("questdb_sc_nevpt2_reference.csv")}
    els = _elements_of(_rows("spec_index.csv"))
    recs = []
    for x in _rows(os.path.basename(path) if path else "benchmark_results.csv"):
        if x.get("method") != method:
            continue
        if not (x.get("computed_eV") or "").strip():
            continue
        r = ref.get(x["mol_id"])
        if r is None:
            continue          # not in this arm's scope
        recs.append(dict(
            mol_id=x["mol_id"],
            molecule=r.get("molecule", ""),
            state_label=x.get("state_label", ""),
            computed=float(x["computed_eV"]),
            reference=float(x["questdb_published_eV"]),
            residual=float(x["computed_eV"]) - float(x["questdb_published_eV"]),
            cls=classify(r, els.get(x["mol_id"], set())),
        ))
    return pd.DataFrame.from_records(recs)


def self_test():
    """Known-correct and known-wrong cases, per TASK.md's rule for any fresh
    comparison code: 'every false verdict traced to a bug in throwaway Python
    ... each would have been caught by one known-pass and one known-fail case'."""
    fails = 0
    df = load()

    # KNOWN VALUE: con__s03 was scored this session at 2.7712 vs a published 2.765.
    row = df[df.mol_id == "con__s03"]
    if row.empty or abs(row.computed.iloc[0] - 2.7712) > 1e-6 \
       or abs(row.reference.iloc[0] - 2.765) > 1e-6:
        print("FAIL: con__s03 SC-NEVPT2 should be 2.7712 vs 2.765, got %s" % row.to_dict("records"))
        fails += 1

    # KNOWN ABSENT: cno__s08 is not_reproduced -- its rows carry no computed value,
    # so it must not appear. This is the guard that a blank is never read as 0.0.
    if not df[df.mol_id == "cno__s08"].empty:
        print("FAIL: cno__s08 has no computed value and must not be plotted")
        fails += 1

    # KNOWN CLASS: cucl is a transition metal, so its rows classify tm, NOT by V_R.
    cu = df[df.molecule == "cucl"]
    if cu.empty or set(cu.cls) != {"tm"}:
        print("FAIL: cucl rows should classify tm, got %s" % sorted(set(cu.cls)))
        fails += 1

    # KNOWN GATE: a row whose quest_join is untrustworthy must be `unlabelled`,
    # never `single`. Assert the gate fires on at least one real row.
    ref = {r["mol_id"]: r for r in _rows("questdb_sc_nevpt2_reference.csv")}
    bad = [m for m in df.mol_id
           if (ref[m].get("quest_join") or "") != "sc_nevpt2_value"
           and not (_elements_of(_rows("spec_index.csv")).get(m, set()) & TM_ELEMENTS)]
    if bad:
        got = set(df[df.mol_id.isin(bad)].cls)
        if got - {"unlabelled"}:
            print("FAIL: untrustworthy quest_join rows classified as %s" % sorted(got))
            fails += 1
    else:
        print("NOTE: no untrustworthy-label rows scored yet; that gate is untested")

    # RESIDUAL SIGN: computed - reference, checked against a row with a known sign.
    if not row.empty and abs(row.residual.iloc[0] - (2.7712 - 2.765)) > 1e-9:
        print("FAIL: residual is not computed - reference")
        fails += 1

    print("self-test: %s (%d rows, classes %s)"
          % ("all checks pass" if not fails else "%d FAILURES" % fails,
             len(df), dict(df.cls.value_counts())))
    return fails


if __name__ == "__main__":
    sys.exit(self_test() if "--self-test" in sys.argv else print(load().head().to_string()))
