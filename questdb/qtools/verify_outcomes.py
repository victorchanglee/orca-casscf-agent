#!/usr/bin/env python3
"""Does benchmark_results.csv's `outcome` match the grade the spec RECORDED?

The results file and the decision trail are two records of one judgement, and
TASK.md says plainly that they "drifted apart in BOTH directions across the
run". `qtools/decide.py` exists to write `verdict.md` and `logs/decisions.csv`
together, and `qtools/score.py` to write the results row -- but nothing checks
that the grade in the second matches the grade decided in the first.

It does not always. Found 2026-09-06 by pulling on the two largest residuals in
the "fully reproduced" class:

    beh__s01   decisions.csv: "Valence/Mixed (ref '_root1_') 6.3940 vs 5.744
               (+0.6500), reproduced_marginal"      results.csv: reproduced
    bh2__s05   decisions.csv: no outcome recorded at all
                                                    results.csv: reproduced

That matters beyond bookkeeping: `benchmark_report.classify_specs` reads the
results file's grade to decide whether a spec is fully reproduced, so a grade
that drifts upward moves a spec into the headline class and its residual into
the headline MAE.

WHAT IT COMPARES. `decide.py` writes a free-text action, and the convention in
this arm is a line beginning "FINAL OUTCOME:" naming the grade. This reads that
line, not the whole verdict: a verdict's prose legitimately mentions grades it
considered and rejected, so scanning the whole text produces false positives at
a rate that makes it useless (66 hits, mostly spurious, when tried).

THREE VERDICTS, because they need different responses:
  drift        one grade recorded, a different one banked -- fix the CSV
  unrecorded   values banked, no outcome ever recorded -- write the decision
  multi        the outcome line names several grades (a multi-state spec).
               Reported for reading, never auto-compared: deciding which grade
               belongs to which state from one prose line is guesswork.

Usage:  python qtools/verify_outcomes.py [--self-test] [--csv OUT.csv]
"""
from __future__ import annotations

import argparse
import collections
import csv
import os
import re
import sys

QDBM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RESULTS = os.path.join(QDBM, "logs", "benchmark_results.csv")
DECISIONS = os.path.join(QDBM, "logs", "decisions.csv")

GRADES = ("computed_not_reproduced", "reproduced_marginal", "not_reproduced",
          "reproduced", "matched", "not_computed")
# Longest first, so `reproduced_marginal` is never matched as `reproduced`.
#
# THE TRAILING BOUNDARY IS NOT \b. A qualifier may be joined with "|" (the
# results file's own form, `reproduced|symmetry_dropped_S51`) or with "_"
# (`reproduced_symmetry_dropped_S51`, how several decision entries write it).
# `\b` does not fire before "_", so the underscore form matched NOTHING -- and
# the extractor then fell back to an EARLIER, superseded closure. That reported
# benzene__s06/s07 and cyclopropenethione__s01 as banked-reproduced-but-
# recorded-not_reproduced when each had in fact been reopened, re-run by the
# S51 route and scored `reproduced|symmetry_dropped_S51` exactly as banked.
# A grade must therefore end at a boundary OR at a qualifier separator.
GRADE_RE = re.compile(r"\b(%s)(?=$|[^A-Za-z0-9_]|_[a-z])" % "|".join(
    sorted(GRADES, key=len, reverse=True)))
# CUES THAT INTRODUCE A DECISION, enumerated from the trail rather than
# assumed. Requiring the literal "FINAL OUTCOME" -- the form this arm's own
# HANDOFF quotes -- matched only 269 of 403 scored specs and reported the other
# 134 as having recorded nothing; 111 of those had recorded a grade in another
# phrasing ("SCORED AND CLOSED, outcome `reproduced`", "Close not_reproduced at
# 3/8", "status = converged ... outcome `reproduced`"). Counting those as
# unrecorded would have manufactured a bookkeeping crisis out of a narrow regex.
#
# The grade is read from the LAST cue onward, never from the whole cell, so a
# grade named in deliberation ("Considered marking this reproduced_marginal
# but ... no outcome yet") is not mistaken for a decision -- the cue there
# follows the grade rather than preceding it.
OUTCOME_LINE_RE = re.compile(
    r"\b(?:FINAL\s+OUTCOME|OUTCOME|SCORED|CLOSED?|status)\b", re.I)

# Grades that are equivalent for this comparison. `matched` is score.py's
# default -- a value banked with no grade -- so a spec whose trail says
# `reproduced` and whose row says `matched` is an unrecorded grade, not a
# contradiction, and is reported separately from a real disagreement.
SOFT = {"matched", "reproduced"}


def _num(s):
    s = (s or "").strip()
    try:
        return float(s)
    except ValueError:
        return None


def recorded_grades(decision_rows):
    """Grades named on the LAST 'FINAL OUTCOME' line of a spec's trail."""
    hits = []
    for d in decision_rows:
        for field in ("action", "diagnosis"):
            text = d.get(field) or ""
            cues = list(OUTCOME_LINE_RE.finditer(text))
            if not cues:
                continue
            # from the LAST cue onward -- a cell may narrate before deciding
            for cue in cues:
                found = GRADE_RE.findall(text[cue.start():])
                if found:
                    hits.append(found)
                    break
    return hits[-1] if hits else []


def check(results_rows, decisions_rows):
    """-> list of (mol_id, verdict, banked, recorded, detail)."""
    dec = collections.defaultdict(list)
    for d in decisions_rows:
        dec[d["mol_id"]].append(d)

    banked = collections.defaultdict(set)
    worst = {}
    for r in results_rows:
        if _num(r["computed_eV"]) is None:
            continue
        banked[r["mol_id"]].add(r["outcome"].split("|")[0])
        v = _num(r["residual_vs_questdb"])
        if v is not None:
            worst[r["mol_id"]] = max(abs(v), worst.get(r["mol_id"], 0.0))

    out = []
    for mol_id in sorted(banked):
        got = banked[mol_id]
        rec = recorded_grades(dec.get(mol_id, []))
        detail = "max|resid| %.4f" % worst.get(mol_id, 0.0)
        if not rec:
            out.append((mol_id, "unrecorded", sorted(got), [], detail))
        elif len(set(rec)) > 1:
            out.append((mol_id, "multi", sorted(got), rec, detail))
        elif set(rec) != got and not (set(rec) | got) <= SOFT:
            out.append((mol_id, "drift", sorted(got), rec, detail))
    return out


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

    with open(RESULTS) as fh:
        res = list(csv.DictReader(fh))
    with open(DECISIONS) as fh:
        dec = list(csv.DictReader(fh))
    bad = check(res, dec)

    tally = collections.Counter(b[1] for b in bad)
    print("=" * 72)
    print("OUTCOME CHECK -- banked grade vs the grade the spec recorded")
    print("=" * 72)
    print("  scored specs examined  %4d" % len({r["mol_id"] for r in res
                                                if _num(r["computed_eV"]) is not None}))
    for k in ("drift", "unrecorded", "multi"):
        print("  %-12s %4d" % (k, tally[k]))
    for kind, title in (("drift", "GRADE DRIFT -- banked grade differs from the recorded one"),
                        ("unrecorded", "NO OUTCOME RECORDED -- values banked, no decision written"),
                        ("multi", "MULTI-GRADE OUTCOME LINE -- read these, do not auto-compare")):
        hits = [b for b in bad if b[1] == kind]
        if not hits:
            continue
        print("\n%s" % title)
        for m, _k, got, rec, detail in sorted(hits, key=lambda b: -float(
                b[4].split()[-1])):
            print("  %-26s banked %-24s recorded %-24s %s"
                  % (m, ",".join(got), ",".join(rec) or "(none)", detail))
    if a.csv:
        with open(a.csv, "w", newline="") as fh:
            w = csv.writer(fh, lineterminator="\n")
            w.writerow(["mol_id", "verdict", "banked", "recorded", "detail"])
            for m, k, got, rec, detail in bad:
                w.writerow([m, k, ",".join(got), ",".join(rec), detail])
        print("\nwrote %s" % a.csv)
    return 0


# ----------------------------------------------------------------- self-test
def self_test():
    fails = 0

    def ck(cond, msg):
        nonlocal fails
        if not cond:
            print("FAIL: %s" % msg)
            fails += 1

    def res(mol, outcome, resid="0.010", val="5.0"):
        return dict(mol_id=mol, spec="", state_label="A", method="SC-NEVPT2",
                    computed_eV=val, questdb_published_eV="5.0",
                    tbe_eV="", residual_vs_questdb=resid, residual_vs_tbe="",
                    outcome=outcome)

    def dec(mol, action):
        return dict(mol_id=mol, action=action, diagnosis="")

    # --- the grade regex must not read `reproduced_marginal` as `reproduced`.
    # Ordering the alternation shortest-first does exactly that, and it would
    # silently make every marginal spec look consistent.
    ck(GRADE_RE.findall("FINAL OUTCOME: reproduced_marginal.") ==
       ["reproduced_marginal"], "longest-first alternation")
    # ...but a QUALIFIER joined by "_" or "|" is not part of the grade, and
    # missing it made three specs look like drift when they were correct.
    ck(GRADE_RE.findall("outcome `reproduced_symmetry_dropped_S51` on both") ==
       ["reproduced"], "underscore-joined qualifier")
    ck(GRADE_RE.findall("SCORED both rows `reproduced|symmetry_dropped_S51`.") ==
       ["reproduced"], "pipe-joined qualifier")
    ck(GRADE_RE.findall("Scored `reproduced_marginal|pt2_sign_inverted`") ==
       ["reproduced_marginal"], "marginal with a pipe qualifier")

    # --- KNOWN-WRONG 1: the real beh__s01 drift.
    r = [res("beh__s01", "reproduced", resid="0.6500", val="6.3940")]
    d = [dec("beh__s01", "FINAL OUTCOME: both states scored. Rydberg 5.4690 vs "
                         "5.495 (-0.0260), reproduced. Valence 6.3940 vs 5.744 "
                         "(+0.6500), reproduced_marginal.")]
    out = check(r, d)
    ck(out and out[0][1] == "multi", "beh__s01 -> multi (two grades on one line)")

    # single-grade version of the same drift must be caught outright
    d1 = [dec("x__s00", "FINAL OUTCOME: reproduced_marginal. Scored.")]
    out = check([res("x__s00", "reproduced")], d1)
    ck(out and out[0][1] == "drift", "single-grade drift caught")

    # --- KNOWN-WRONG 2: the real bh2__s05 case -- values banked, nothing recorded.
    out = check([res("bh2__s05", "reproduced")],
                [dec("bh2__s05", "Submitted at the published space.")])
    ck(out and out[0][1] == "unrecorded", "unrecorded outcome caught")

    # --- KNOWN-CORRECT: agreement is silent.
    out = check([res("y__s00", "reproduced")],
                [dec("y__s00", "FINAL OUTCOME: reproduced. Scored.")])
    ck(out == [], "matching grade produces no finding")

    # --- KNOWN-CORRECT: `matched` against a recorded `reproduced` is the
    # ungraded default, not a contradiction, and must not be reported as drift.
    out = check([res("z__s00", "matched")],
                [dec("z__s00", "FINAL OUTCOME: reproduced. Scored.")])
    ck(out == [], "matched vs reproduced is not drift")
    # ...but `matched` against a recorded MARGINAL is drift.
    out = check([res("z__s01", "matched")],
                [dec("z__s01", "FINAL OUTCOME: reproduced_marginal.")])
    ck(out and out[0][1] == "drift", "matched vs marginal IS drift")

    # --- KNOWN-CORRECT: only the LAST outcome line counts. A spec that failed
    # and was later reproduced records both, in order.
    out = check([res("w__s00", "reproduced")],
                [dec("w__s00", "FINAL OUTCOME: not_reproduced at attempt 3."),
                 dec("w__s00", "FINAL OUTCOME: reproduced at attempt 6.")])
    ck(out == [], "last outcome line wins")

    # --- KNOWN-CORRECT: prose mentioning a grade OUTSIDE an outcome line is
    # not a record. Scanning whole verdicts this way gave 66 hits, mostly false.
    out = check([res("v__s00", "reproduced")],
                [dec("v__s00", "Considered marking this reproduced_marginal but "
                               "the readbacks pass; no outcome yet.")])
    ck(out and out[0][1] == "unrecorded", "grade in prose is not a record")

    # --- REAL PHRASINGS from logs/decisions.csv. Each was reported as
    # "no outcome recorded" by the first version of this checker, which
    # required the literal "FINAL OUTCOME". Verbatim, so a narrowing of the
    # cue set fails here rather than silently inflating the unrecorded count.
    for mol, action, want in (
            ("a__s00", "SCORED AND CLOSED, outcome `reproduced`. 1B2(n,3s) "
                       "SA-CASSCF 4.8059 vs 4.8", "reproduced"),
            ("b__s00", "SCORED, outcome `reproduced`: SA-CASSCF 5.243 vs "
                       "published (-0.00", "reproduced"),
            ("c__s00", "SCORED both rows `reproduced|symmetry_dropped_S51`. "
                       "status = converged", "reproduced"),
            ("d__s00", "Close not_reproduced at 3/8 on a fired give-up "
                       "condition", "not_reproduced"),
            ("e__s00", "SCORED and CLOSED as `reproduced`, read by the ROOT "
                       "column", "reproduced")):
        got = recorded_grades([dec(mol, action)])
        ck(got and got[0] == want,
           "real phrasing %r -> %s (got %s)" % (action[:34], want, got))

    print("self-test: %s" % ("all checks pass" if not fails else "%d FAILURES" % fails))
    return fails


if __name__ == "__main__":
    sys.exit(main())
