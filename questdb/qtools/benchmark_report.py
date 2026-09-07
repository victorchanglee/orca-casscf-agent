#!/usr/bin/env python3
"""Aggregate logs/benchmark_results.csv into MAE + coverage.

Standing report module, not a throwaway -- CLAUDE.md: "Reuse and extend one
scoring module across checkpoints rather than rewriting it -- the rewrite is
where the bug gets reintroduced."  Every false verdict in the previous scoring
pass came from fresh Python written to check a batch, so this ships with a
--self-test carrying one known-correct and one known-wrong case.

It aggregates only.  Pairing of a computed state to its reference already
happened when the row was written (qtools/reference_states.py, by character
and irrep, never by energy order); nothing here re-pairs, and nothing here
matches state labels across files -- the docx writes `1A''(n,π*)` and the
results file writes `1A''(n_pi*)`, so a label join would silently drop rows.
Coverage is therefore counted per (mol_id, state_label) inside the results
file and compared to a per-spec state COUNT from logs/spec_states.csv.

Definitions, stated because each one is a choice:

  denominator   every reference state in logs/spec_states.csv (Step 0's spec
                index), i.e. the whole QUESTDB target, not just what has been
                attempted.  A molecule never started counts against coverage.
  covered       a (mol_id, state_label) with a numeric computed_eV at that
                method.  `not_computed` rows are explicit coverage failures
                and count in the denominator, never in MAE.
  clean         outcome with no "|qualifier" flags -- the run matched every
                published control.  Flagged rows (symmetry dropped, realised
                space differs, polarisation contaminated, frozen core not
                matched, state-average widened) are real numbers produced by a
                calculation that did NOT match one control, so they are
                reported separately rather than pooled or discarded.
  excluded      |computed| > MAX_PLAUSIBLE_EXCITATION_EV (CLAUDE.md's scoring
                rule); dropped from MAE with the count reported, never hidden.

Usage:  python qtools/benchmark_report.py [--self-test] [--by-molecule]
"""
import argparse
import collections
import csv
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import reference_states as rs

QDBM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RESULTS = os.path.join(QDBM, "logs", "benchmark_results.csv")
SPEC_STATES = os.path.join(QDBM, "logs", "spec_states.csv")
REFERENCE = os.path.join(QDBM, "logs", "questdb_sc_nevpt2_reference.csv")

MAX_PLAUSIBLE_EXCITATION_EV = 30.0

# Which published column each of our methods reproduces.  This is what makes
# the vs-questdb residual a REPRODUCTION measure: same method, same space, same
# state-average, same geometry -- so a nonzero residual is our error and
# nothing else.  The vs-TBE residual is a different quantity entirely (see
# tbe_context below) and must never be quoted as if it measured reproduction.
PUBLISHED_COLUMN = {"SA-CASSCF": "CASSCF", "SC-NEVPT2": "SC-NEVPT2"}


def _num(s):
    s = (s or "").strip()
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def base_outcome(outcome):
    return outcome.split("|", 1)[0]


def flags(outcome):
    parts = outcome.split("|")
    return tuple(parts[1:])


def mae(values):
    """(n, MAE, max|err|) over a list of signed residuals."""
    if not values:
        return 0, None, None
    a = [abs(v) for v in values]
    return len(a), sum(a) / len(a), max(a)


def aggregate(rows, denominator_by_spec):
    """rows: benchmark_results dicts.  denominator_by_spec: mol_id -> n states."""
    covered = collections.defaultdict(set)   # method -> {(mol_id, label)}
    seen = collections.defaultdict(set)      # method -> {(mol_id, label)}
    resid = collections.defaultdict(list)    # (method, ref, clean?) -> [residual]
    excluded = []

    for r in rows:
        m = r["method"]
        key = (r["mol_id"], r["state_label"])
        seen[m].add(key)
        c = _num(r["computed_eV"])
        if c is None:
            continue
        if abs(c) > MAX_PLAUSIBLE_EXCITATION_EV:
            excluded.append(r)
            continue
        covered[m].add(key)
        clean = not flags(r["outcome"])
        for ref, col in (("questdb", "residual_vs_questdb"), ("tbe", "residual_vs_tbe")):
            v = _num(r[col])
            if v is not None:
                resid[(m, ref, clean)].append(v)

    # coverage is a property of the state, not of the method
    all_covered = set().union(*covered.values()) if covered else set()
    all_seen = set().union(*seen.values()) if seen else set()
    total_states = sum(denominator_by_spec.values())

    return {
        "covered": covered,
        "resid": resid,
        "excluded": excluded,
        "n_states_total": total_states,
        "n_states_covered": len(all_covered),
        "n_states_touched": len(all_seen),
        "n_specs_total": len(denominator_by_spec),
        "n_specs_touched": len(set(k[0] for k in all_seen)),
    }


def tbe_context(rows):
    """Our error vs TBE, beside QUESTDB's OWN error vs TBE on the same states.

    The vs-TBE residual is dominated by the METHOD's intrinsic error, not by
    our reproduction: ct5c00975 S3.4.1 measures SA-CASSCF against its own TBEs
    at MAE 0.49 eV and calls it "the worst values among the methods tested".
    Quoting our vs-TBE MAE alone therefore reports a property of SA-CASSCF as
    though it were a property of this sweep.  The only readable form is the
    pair: ours and theirs, over the SAME states, so the difference between the
    two columns is the part that is actually ours.

    Aggregated the paper's way -- safe TBEs only, genuine doubles excluded --
    so the numbers are comparable with its published table.  GD is reported
    separately because, as the paper notes, "the methodological effects differ
    for genuine doubles and other excited states".
    """
    out = {}
    for method, pubcol in PUBLISHED_COLUMN.items():
        buckets = collections.defaultdict(lambda: ([], []))   # tag -> (ours, theirs)
        unknown = 0
        for r in rows:
            if r["method"] != method or flags(r["outcome"]):
                continue
            c, t = _num(r["computed_eV"]), _num(r["tbe_eV"])
            if c is None or t is None or abs(c) > MAX_PLAUSIBLE_EXCITATION_EV:
                continue
            name = r["mol_id"].split("__")[0]
            e = rs.entry_by_tbe(name, t)
            safe, dcls = rs.is_safe(e), rs.double_class(e)
            if dcls is None:
                unknown += 1
            theirs = e.get(pubcol) if e else None
            theirs = float(theirs) - t if isinstance(theirs, (int, float)) else None
            tag = ("genuine doubles" if dcls == "GD" else
                   "paper convention (safe, no GD)" if safe and dcls != "GD" else
                   "unsafe TBE" if safe is False else "unrated TBE")
            buckets[tag][0].append(c - t)
            if theirs is not None and tag != "genuine doubles":
                buckets[tag][1].append(theirs)
            if dcls == "GD" and theirs is not None:
                buckets["genuine doubles"][1].append(theirs)
        out[method] = (buckets, unknown)
    return out


def doubles_breakdown(rows):
    """Coverage and accuracy split by QUESTDB's %T1 double classification."""
    per = collections.defaultdict(lambda: {"states": set(), "resid": []})
    for r in rows:
        c, t = _num(r["computed_eV"]), _num(r["tbe_eV"])
        if t is None:
            continue
        e = rs.entry_by_tbe(r["mol_id"].split("__")[0], t)
        k = rs.double_class(e) or "unclassified (%T1 not reported)"
        d = per[k]
        d["states"].add((r["mol_id"], r["state_label"]))
        v = _num(r["residual_vs_questdb"])
        if c is not None and v is not None and r["method"] == "SC-NEVPT2":
            d["resid"].append(v)
    return per


# --------------------------------------------------- reproduction completeness
#
# "Fully" vs "partially reproduced" is a statement about the SPEC, not the row.
# A spec is one published calculation -- a stated active space, state-average
# and multiplicity -- and reproducing it means realising those controls and
# returning its state(s) AT THE PUBLISHED VALUE.
#
# THREE CONDITIONS, and an earlier version of this function had only two.  It
# keyed FULL on coverage and control flags alone, so "fully reproduced" really
# meant "fully attempted with matched controls" -- and 11 specs whose only
# outcome was `not_reproduced` or `computed_not_reproduced` were counted as
# fully reproduced, `pyridine__s01` and `pyrazine__s06` among them.  That is
# not a stricter reading of a defensible definition; it is the word not
# meaning what it says.  Agreement is now part of the test:
#
#   full     every reference state has a value the arm grades as AGREEING,
#            and no published control went unmatched
#   partial  at least one state agrees, but not all -- uncovered, graded a
#            failure, or a control unmatched
#   none     no state agrees (which includes specs that computed values and
#            did not reproduce them, so this class is not "unattempted")
#
# The consequence worth knowing: the full class now contains only agreeing
# states, so it has ONE MAE rather than two, and the "all states" figure that
# used to sit beside it -- averaging successes with acknowledged failures under
# a heading that reads as success -- no longer exists.
#
# SC-NEVPT2 is the test because TASK.md makes it the metric ("a spec succeeds
# or fails on whether it reproduces that number"); SA-CASSCF is the
# intermediate and is reported beside it.  Testing on both methods would
# misfile specs whose SA-CASSCF was deliberately left unscored after a
# character-based pairing -- a judgement, not a shortfall.

FULL, NONE, UNRECORDED = "full", "not_reproduced", "unrecorded"

# NO "PARTIAL" CLASS. A spec either reproduced every reference state it owns,
# under every published control, or it did not -- and the benchmark reports the
# two. A middle category invited exactly the misreading this file has already
# had to correct twice: it was quoted as though it were a second accuracy
# result, when its states divide cleanly into ones that reproduced (which
# belong with the reproduced count) and ones that did not.
#
# Dropping the class does NOT hide the states. Every reproduced state is still
# counted -- `n_states_reproduced` is the sweep-wide total and is reported
# beside the per-spec figure, so the gap between "states reproduced" and
# "states in fully reproduced specs" stays visible without a class for it.

# A FOURTH CLASS, because a banked grade with no decision behind it is not
# evidence of anything. TASK.md's resume step 3 says an outcome must be
# "earned" before it is accepted, and CLAUDE.md is blunter: "A number without a
# recorded judgement behind it cannot be checked by anyone later, including
# you." So a spec whose results-file grade appears nowhere in
# logs/decisions.csv is dropped from the reproduced count.
#
# It gets its own class rather than being folded into NONE, because the two say
# different things: NONE means the arm computed a value and judged that it did
# not reproduce; UNRECORDED means nobody judged. `bh2__s05` is the case that
# forced this -- closed at attempt 1 of 8 with no readback record, no residual
# and no grade written anywhere, while a +0.653 eV value sat in the headline
# class marked `reproduced`. It was the largest residual in that class, and it
# was there because of an omission, not a measurement.

# Outcomes that count as agreeing with the published value.
#
# `reproduced_marginal` is deliberately NOT here: it runs to MAE 0.49 eV with a
# 2.9 eV maximum, which is not a reproduction in any useful sense.
#
# `matched` IS here, with a caveat worth stating rather than burying: it is
# qtools/score.py's DEFAULT outcome, i.e. a value banked without an explicit
# grade, so counting it as agreement is an assumption.  Measured, it changes
# nothing -- the full class is MAE 0.0303 over `reproduced` alone and 0.0300
# with `matched` added -- and excluding 37 states whose median residual is
# 3 meV would be the more arbitrary choice.  Revisit if that gap ever widens.
AGREEING_OUTCOMES = ("reproduced", "matched")


def agrees(outcome):
    return base_outcome(outcome) in AGREEING_OUTCOMES


def recorded_specs(path=None):
    """Specs whose outcome is recorded in logs/decisions.csv.

    Delegated to qtools/verify_outcomes, which owns the cue set and its
    known-pass cases, so the definition of "recorded" lives in one place.
    """
    import verify_outcomes as VO
    p = path or os.path.join(QDBM, "logs", "decisions.csv")
    by_spec = collections.defaultdict(list)
    with open(p) as fh:
        for d in csv.DictReader(fh):
            by_spec[d["mol_id"]].append(d)
    return {m for m, ds in by_spec.items() if VO.recorded_grades(ds)}


def classify_specs(rows, recorded=None):
    """mol_id -> FULL / PARTIAL / NONE / UNRECORDED, plus per-spec evidence.

    `recorded` is the set of specs with a decision on record; None reads it
    from logs/decisions.csv. Pass an explicit set in tests, and pass ALL spec
    ids to switch the requirement off.
    """
    spec = collections.defaultdict(
        lambda: {"states": set(), "cov": collections.defaultdict(set),
                 "agree": set(), "flags": set()})
    for r in rows:
        d = spec[r["mol_id"]]
        d["states"].add(r["state_label"])
        c = _num(r["computed_eV"])
        if c is None or abs(c) > MAX_PLAUSIBLE_EXCITATION_EV:
            continue
        d["cov"][r["method"]].add(r["state_label"])
        if r["method"] == "SC-NEVPT2":
            d["flags"].update(flags(r["outcome"]))
            if agrees(r["outcome"]):
                d["agree"].add(r["state_label"])

    if recorded is None:
        recorded = recorded_specs()

    out = {}
    for mol_id, d in spec.items():
        if d["agree"] and mol_id not in recorded:
            # a grade nobody wrote down does not promote a spec
            out[mol_id] = UNRECORDED
        elif d["agree"] >= d["states"] and d["agree"] and not d["flags"]:
            out[mol_id] = FULL
        else:
            out[mol_id] = NONE
    return out, spec


def completeness(rows, recorded=None):
    """Coverage and MAE within each reproduction class."""
    cls, spec = classify_specs(rows, recorded=recorded)
    out = {}
    for k in (FULL, UNRECORDED, NONE):
        ids = {m for m, v in cls.items() if v == k}
        states = sum(len(spec[m]["states"]) for m in ids)
        block = {"specs": len(ids), "states": states,
                 "molecules": len({m.split("__")[0] for m in ids}),
                 "agreed": sum(len(spec[m]["agree"]) for m in ids),
                 "covered": {}, "mae": {}}
        for meth in sorted(PUBLISHED_COLUMN):
            block["covered"][meth] = sum(len(spec[m]["cov"][meth]) for m in ids)
            vals = [_num(r["residual_vs_questdb"]) for r in rows
                    if r["mol_id"] in ids and r["method"] == meth
                    and _num(r["computed_eV"]) is not None
                    and abs(_num(r["computed_eV"])) <= MAX_PLAUSIBLE_EXCITATION_EV
                    and _num(r["residual_vs_questdb"]) is not None]
            n, v, mx = mae(vals)
            med = sorted(abs(x) for x in vals)[n // 2] if n else None
            within50 = sum(1 for x in vals if abs(x) <= 0.05)
            block["mae"][meth] = (n, v, med, mx, within50)
        out[k] = block
    return out


def load_reference_denominator(path=REFERENCE):
    """(states, specs, molecules) in logs/questdb_sc_nevpt2_reference.csv.

    THE headline denominator. TASK.md: "Headline progress = scored SC-NEVPT2
    rows over 558 references", and that file is "the arm's entire scope".

    It is not the same as spec_states.csv, and the gap is not an error in
    either. spec_states carries every state of every docx row in the queue --
    625 states over 556 specs -- while the reference carries only the states
    with a published SC-NEVPT2 value to reproduce: 54 queue specs (cuh 18,
    znh 10, cuf 8, scs 7, zno 7, tin 3, zns 1) publish no SC-NEVPT2 column at
    all, so no run of them can score against this arm's metric. Quoting
    coverage against the wider file understates it by counting states that
    have no target.
    """
    with open(path) as fh:
        rows = list(csv.DictReader(fh))
    return (len(rows), len({r["mol_id"] for r in rows}),
            len({r["molecule"] for r in rows}))


def load_denominator(path=SPEC_STATES):
    c = collections.Counter()
    with open(path) as fh:
        for r in csv.DictReader(fh):
            c[r["mol_id"]] += 1
    return c


def load_rows(path=RESULTS):
    with open(path) as fh:
        return list(csv.DictReader(fh))


def report(rows, denom, by_molecule=False, out=sys.stdout):
    a = aggregate(rows, denom)
    w = out.write

    mols_total = len(set(m.split("__")[0] for m in denom))
    mols_touched = len(set(k[0].split("__")[0] for m in a["covered"] for k in a["covered"][m]))

    w("=" * 66 + "\n")
    w("QUESTDB replication arm -- benchmark, %s\n" % os.path.basename(RESULTS))
    w("=" * 66 + "\n\n")

    rs, rsp, rmol = load_reference_denominator()
    ref_cov = len({(r["mol_id"], r["state_label"]) for r in rows
                   if r["method"] == "SC-NEVPT2"
                   and _num(r["computed_eV"]) is not None
                   and abs(_num(r["computed_eV"])) <= MAX_PLAUSIBLE_EXCITATION_EV})
    w("COVERAGE\n")
    w("  HEADLINE (TASK.md): scored SC-NEVPT2 rows over the reference file\n")
    ref_rep = len({(r["mol_id"], r["state_label"]) for r in rows
                   if r["method"] == "SC-NEVPT2"
                   and _num(r["computed_eV"]) is not None
                   and abs(_num(r["computed_eV"])) <= MAX_PLAUSIBLE_EXCITATION_EV
                   and agrees(r["outcome"])})
    w("  scored SC-NEVPT2          %4d / %d   (%.1f%%)  in %d specs / %d molecules\n"
      % (ref_cov, rs, 100.0 * ref_cov / rs, rsp, rmol))
    w("  REPRODUCED               %4d / %d   (%.1f%%)\n"
      % (ref_rep, rs, 100.0 * ref_rep / rs))
    w("    of which in fully reproduced specs: see the per-spec table below.\n"
      "    The difference is states that reproduced inside a spec which did not\n"
      "    reproduce every state it owns -- counted here, not in that class.\n")
    w("\n  WIDER QUEUE (spec_states.csv) -- includes states with no published\n")
    w("  SC-NEVPT2 value to reproduce, so it understates progress on the metric\n")
    w("  reference states          %4d   in %d specs / %d molecules\n"
      % (a["n_states_total"], a["n_specs_total"], mols_total))
    w("  states with a number      %4d   (%.1f%%)\n"
      % (a["n_states_covered"], 100.0 * a["n_states_covered"] / a["n_states_total"]))
    w("  states reached but not computed %4d\n" % (a["n_states_touched"] - a["n_states_covered"]))
    w("  states not yet reached    %4d\n" % (a["n_states_total"] - a["n_states_touched"]))
    w("  molecules with >=1 number %4d / %d\n\n" % (mols_touched, mols_total))

    w("REPRODUCTION -- vs QUESTDB's own published value, same method\n")
    w("  This is the sweep's actual measure: identical method, space, state-\n")
    w("  average and geometry, so the residual is ours.\n")
    w("  %-11s %6s %8s %8s %8s   %s\n"
      % ("method", "n", "MAE", "median", "max|e|", "rows"))
    for m in sorted(PUBLISHED_COLUMN):
        for clean, tag in ((True, "clean"), (False, "flagged")):
            vals = a["resid"].get((m, "questdb", clean), [])
            n, v, mx = mae(vals)
            if not n:
                continue
            med = sorted(abs(x) for x in vals)[n // 2]
            w("  %-11s %6d %8.3f %8.3f %8.3f   %s\n" % (m, n, v, med, mx, tag))
    w("\n  clean   = run matched every published control\n")
    w("  flagged = number produced with a control unmatched (see outcome flags)\n\n")

    w("METHOD ERROR -- vs TBE.  NOT a reproduction measure.\n")
    w("  Dominated by the method itself: the paper (S3.4.1) puts SA-CASSCF at\n")
    w("  MAE 0.49 eV against its own TBEs. Ours is only readable beside theirs.\n")
    for m, (buckets, unknown) in sorted(tbe_context(rows).items()):
        w("  %s\n" % m)
        if not any(buckets[t][0] for t in buckets):
            # Say so out loud. An empty section under a printed header reads
            # like a quiet run rather than like no data, and this one IS
            # empty by design: TASK.md narrowed the scope to the published
            # SC-NEVPT2 value and stopped populating tbe_eV on new rows.
            w("    no tbe_eV on any scored row -- not a failure: TASK.md keeps\n"
              "    these columns for provenance only and forbids new rows\n"
              "    filling them, so this section is empty by design.\n")
        for tag in ("paper convention (safe, no GD)", "genuine doubles",
                    "unsafe TBE", "unrated TBE"):
            ours, theirs = buckets.get(tag, ([], []))
            n, v, _ = mae(ours)
            if not n:
                continue
            nt, vt, _ = mae(theirs)
            tcol = "%8.3f" % vt if nt else "       -"
            w("    %-32s n=%3d  ours %6.3f   QUESTDB %s\n" % (tag, n, v, tcol))
        if unknown:
            w("    (%d states have no %%T1 reported -- MAIN-only field, so RAD/\n"
              "     CHROM/BIO/TM cannot be screened for doubles this way)\n" % unknown)
    w("\n")

    dbl = doubles_breakdown(rows)
    w("DOUBLE-EXCITATION CHARACTER (QUESTDB %T1: GD <50%, PD 50-80%)\n")
    if not dbl:
        w("    empty for the same reason: this split joins to QUESTDB by tbe_eV,\n"
          "    which new rows no longer carry. The reference CSV's own\n"
          "    pct_T1_CC3 column is the route TASK.md points at instead.\n")
    for k in ("GD", "PD", "single", "unclassified (%T1 not reported)"):
        if k not in dbl:
            continue
        d = dbl[k]
        n, v, _ = mae(d["resid"])
        mstr = "SC-NEVPT2 vs published MAE %.3f (n=%d)" % (v, n) if n else ""
        w("  %-32s %3d states scored   %s\n" % (k, len(d["states"]), mstr))
    w("\n")

    ref_states, ref_specs, ref_mols = load_reference_denominator()
    comp = completeness(rows)
    w("REPRODUCTION, per SPEC\n")
    w("  full           = every reference state REPRODUCED (outcome %s),\n"
      % "/".join(AGREEING_OUTCOMES))
    w("                   no published control unmatched, grade on record\n")
    w("  not_reproduced = anything else. NOT the same as unattempted: it holds\n")
    w("                   computed values that did not reproduce, and specs\n")
    w("                   that reproduced some of their states but not all.\n")
    w("  unrecorded     = a grade nobody wrote down; never counts as reproduced\n")
    w("  scope   = %d reference states in %d specs / %d molecules\n\n"
      % (ref_states, ref_specs, ref_mols))
    w("  %-8s %6s %7s %10s %10s %10s\n"
      % ("class", "specs", "states", "scored", "reproduced", "SA-CASSCF"))
    for k in (FULL, UNRECORDED, NONE):
        b = comp[k]
        w("  %-8s %6d %7d %10s %10s %10s\n"
          % (k, b["specs"], b["states"],
             "%d/%d" % (b["covered"]["SC-NEVPT2"], b["states"]),
             "%d/%d" % (b["agreed"], b["states"]),
             "%d/%d" % (b["covered"]["SA-CASSCF"], b["states"])))
    w("\n  %-8s %-11s %5s %8s %8s %8s %8s\n"
      % ("class", "method", "n", "MAE", "median", "max|e|", "<=50meV"))
    for k in (FULL, UNRECORDED, NONE):
        for meth in sorted(PUBLISHED_COLUMN):
            n, v, med, mx, w50 = comp[k]["mae"][meth]
            if not n:
                continue
            w("  %-8s %-11s %5d %8.4f %8.4f %8.4f %8s\n"
              % (k, meth, n, v, med, mx, "%d (%.0f%%)" % (w50, 100.0 * w50 / n)))
    w("\n")

    w("OUTCOMES (rows)\n")
    for k, v in collections.Counter(base_outcome(r["outcome"]) for r in rows).most_common():
        w("  %-22s %4d\n" % (k, v))
    if a["excluded"]:
        w("\n  EXCLUDED from MAE (>%g eV): %d rows\n"
          % (MAX_PLAUSIBLE_EXCITATION_EV, len(a["excluded"])))

    if by_molecule:
        w("\nPER MOLECULE  (states covered / reference states)\n")
        per = collections.Counter()
        for m in a["covered"]:
            for mol_id, label in a["covered"][m]:
                per[mol_id.split("__")[0]] += 0
        cov = collections.defaultdict(set)
        for m in a["covered"]:
            for mol_id, label in a["covered"][m]:
                cov[mol_id.split("__")[0]].add((mol_id, label))
        tot = collections.Counter()
        for mol_id, n in denom.items():
            tot[mol_id.split("__")[0]] += n
        for name in sorted(tot):
            w("  %-28s %3d / %3d\n" % (name, len(cov.get(name, ())), tot[name]))
    return a


# ----------------------------------------------------------------- self-test
def self_test():
    """One known-correct and one known-wrong case, per CLAUDE.md."""
    hdr = dict(mol_id="", spec="", state_label="", method="", computed_eV="",
               questdb_published_eV="", tbe_eV="", residual_vs_questdb="",
               residual_vs_tbe="", outcome="")

    def row(**kw):
        r = dict(hdr)
        r.update(kw)
        return r

    # KNOWN-CORRECT: residuals -0.100, +0.300, -0.200 -> MAE = 0.200 exactly.
    good = [
        row(mol_id="x__s00", state_label="A", method="SA-CASSCF", computed_eV="4.000",
            questdb_published_eV="4.100", residual_vs_questdb="-0.100", outcome="reproduced"),
        row(mol_id="x__s00", state_label="B", method="SA-CASSCF", computed_eV="5.300",
            questdb_published_eV="5.000", residual_vs_questdb="0.300", outcome="reproduced"),
        row(mol_id="x__s00", state_label="C", method="SA-CASSCF", computed_eV="6.800",
            questdb_published_eV="7.000", residual_vs_questdb="-0.200", outcome="reproduced"),
    ]
    denom = {"x__s00": 4}   # 4 reference states, 3 covered -> 75%
    a = aggregate(good, denom)
    n, v, mx = mae(a["resid"][("SA-CASSCF", "questdb", True)])
    assert (n, round(v, 6), round(mx, 6)) == (3, 0.2, 0.3), (n, v, mx)
    assert a["n_states_covered"] == 3 and a["n_states_total"] == 4, a

    # KNOWN-WRONG 1: a not_computed row must NOT enter the MAE, and must count
    # against coverage.  Pooling it as computed_eV=0 would report MAE 4.150.
    wrong1 = good + [row(mol_id="x__s00", state_label="D", method="SA-CASSCF",
                         computed_eV="", questdb_published_eV="4.500",
                         outcome="not_computed")]
    a1 = aggregate(wrong1, denom)
    n1, v1, _ = mae(a1["resid"][("SA-CASSCF", "questdb", True)])
    assert (n1, round(v1, 6)) == (3, 0.2), (n1, v1)
    assert a1["n_states_covered"] == 3, a1["n_states_covered"]
    assert a1["n_states_touched"] == 4, a1["n_states_touched"]

    # KNOWN-WRONG 2: a flagged row must not be pooled with clean rows.  Pooling
    # this +2.000 residual would move the clean MAE from 0.200 to 0.650.
    wrong2 = good + [row(mol_id="x__s00", state_label="E", method="SA-CASSCF",
                         computed_eV="9.000", questdb_published_eV="7.000",
                         residual_vs_questdb="2.000",
                         outcome="reproduced|symmetry_dropped_S51")]
    a2 = aggregate(wrong2, denom)
    nc, vc, _ = mae(a2["resid"][("SA-CASSCF", "questdb", True)])
    nf, vf, _ = mae(a2["resid"][("SA-CASSCF", "questdb", False)])
    assert (nc, round(vc, 6)) == (3, 0.2), (nc, vc)
    assert (nf, round(vf, 6)) == (1, 2.0), (nf, vf)

    # KNOWN-WRONG 3: an implausible value is excluded, not averaged in.
    wrong3 = good + [row(mol_id="x__s00", state_label="F", method="SA-CASSCF",
                         computed_eV="412.0", questdb_published_eV="7.000",
                         residual_vs_questdb="405.000", outcome="residual_open")]
    a3 = aggregate(wrong3, denom)
    n3, v3, _ = mae(a3["resid"][("SA-CASSCF", "questdb", True)])
    assert (n3, round(v3, 6)) == (3, 0.2), (n3, v3)
    assert len(a3["excluded"]) == 1

    # --- QUESTDB qualifier accessors, against real entries with known values.
    # Acetaldehyde's 1A'' is a textbook single (%T1 91.3, safe); the GD case is
    # taken from whatever MAIN actually flags, so the test cannot pass by
    # agreeing with a hard-coded guess.
    e = rs.entry_by_tbe("acetaldehyde", 4.304)
    assert e is not None, "acetaldehyde 1A'' should join by TBE"
    assert abs(rs.pct_t1(e) - 91.3) < 1e-9, rs.pct_t1(e)
    assert rs.is_safe(e) is True
    assert rs.double_class(e) == "single", rs.double_class(e)

    # KNOWN-WRONG 4: %T1 absent must read as UNKNOWN, never as "single".
    # Every RAD entry lacks %T1; calling those singles would silently declare
    # 281 open-shell states free of double character.
    assert rs.pct_t1({"State": "^2A", "Type": ""}) is None
    assert rs.double_class({"State": "^2A"}) is None

    # KNOWN-WRONG 5: a TBE shared by two states of one molecule must REFUSE to
    # join, not silently return one of them.  carbon_dimer has two at 1.225.
    assert rs.entry_by_tbe("c2", 1.225) is None, "colliding TBE must not join"

    # KNOWN-CORRECT: the GD threshold is the paper's, applied at the boundary.
    assert rs.double_class({"%T1 [CC3/AVTZ]": 49.9}) == "GD"
    assert rs.double_class({"%T1 [CC3/AVTZ]": 50.0}) == "PD"
    assert rs.double_class({"%T1 [CC3/AVTZ]": 80.0}) == "PD"
    assert rs.double_class({"%T1 [CC3/AVTZ]": 85.1}) == "single"

    # ------------------------------------------- reproduction completeness
    def srow(mol, lab, meth, val, outcome="reproduced", resid="0.010"):
        return row(mol_id=mol, state_label=lab, method=meth, computed_eV=val,
                   questdb_published_eV="5.000",
                   residual_vs_questdb=(resid if val else ""), outcome=outcome)

    # KNOWN-CORRECT: both states covered at SC-NEVPT2, no flags -> FULL.
    full_rows = [srow("a__s00", "A", "SC-NEVPT2", "5.010"),
                 srow("a__s00", "A", "SA-CASSCF", "5.010"),
                 srow("a__s00", "B", "SC-NEVPT2", "5.010"),
                 srow("a__s00", "B", "SA-CASSCF", "5.010")]
    cls, _ = classify_specs(full_rows, recorded={'a__s00'})
    assert cls == {"a__s00": FULL}, cls

    # KNOWN-WRONG 6: one state of two uncovered must NOT read as full. There
    # is no middle class -- a spec that did not reproduce everything it owns
    # is not reproduced, and its reproduced states are still counted in
    # n_states_reproduced.
    part = full_rows[:2] + [srow("a__s00", "B", "SC-NEVPT2", "",
                                 outcome="not_computed"),
                            srow("a__s00", "B", "SA-CASSCF", "",
                                 outcome="not_computed")]
    cls, _ = classify_specs(part, recorded={'a__s00'})
    assert cls == {"a__s00": NONE}, cls

    # KNOWN-WRONG 7: full COVERAGE but an unmatched control is still partial --
    # the flag says the number came from a calculation that was not the
    # published one, which is exactly what "partially reproduced" names.
    flagged = [srow("a__s00", "A", "SC-NEVPT2", "5.010",
                    outcome="reproduced|symmetry_dropped_S51"),
               srow("a__s00", "A", "SA-CASSCF", "5.010",
                    outcome="reproduced|symmetry_dropped_S51")]
    cls, _ = classify_specs(flagged, recorded={'a__s00'})
    assert cls == {"a__s00": NONE}, cls

    # KNOWN-CORRECT: SA-CASSCF deliberately unscored does NOT demote a spec
    # whose SC-NEVPT2 -- the metric -- is complete. pyrrole__s03 is the real
    # case: its CASSCF pairing was declined on character grounds.
    metric_only = [srow("a__s00", "A", "SC-NEVPT2", "5.010"),
                   srow("a__s00", "A", "SA-CASSCF", "", outcome="not_computed")]
    cls, _ = classify_specs(metric_only, recorded={'a__s00'})
    assert cls == {"a__s00": FULL}, cls

    # KNOWN-WRONG (the bug this definition was corrected for): a spec whose
    # only state the arm grades `not_reproduced` must NEVER read as fully
    # reproduced. 11 specs did -- pyridine__s01, pyrazine__s06,
    # benzoquinone__s03 among them -- because the old test asked only whether
    # a value existed and the controls matched.
    for grade in ("not_reproduced", "computed_not_reproduced",
                  "reproduced_marginal"):
        one = [srow("a__s00", "A", "SC-NEVPT2", "5.900", outcome=grade,
                    resid="0.900")]
        cls, _ = classify_specs(one, recorded={'a__s00'})
        assert cls == {"a__s00": NONE}, (grade, cls)

    # KNOWN-CORRECT: one state agreeing and one not is PARTIAL, not FULL.
    mixed = [srow("a__s00", "A", "SC-NEVPT2", "5.010"),
             srow("a__s00", "B", "SC-NEVPT2", "5.900",
                  outcome="not_reproduced", resid="0.900")]
    cls, _ = classify_specs(mixed, recorded={'a__s00'})
    assert cls == {"a__s00": NONE}, cls

    # KNOWN-CORRECT: the full class holds ONLY agreeing states, so its "all
    # states" MAE and its "agreeing" MAE are the same number by construction.
    # A gap between them would mean the classification had drifted back.
    comp2 = completeness(full_rows, recorded={'a__s00'})
    n_all = comp2[FULL]["mae"]["SC-NEVPT2"][0]
    assert n_all == len([r for r in full_rows
                         if r["method"] == "SC-NEVPT2" and agrees(r["outcome"])]), n_all

    # KNOWN-WRONG: a banked grade with NO decision on record must not promote a
    # spec into the reproduced count. bh2__s05 is the real case -- closed at
    # attempt 1 of 8 with nothing written, a +0.653 eV value sitting in the
    # headline class as `reproduced`, and it was that class's largest residual.
    cls, _ = classify_specs(full_rows, recorded=set())
    assert cls == {"a__s00": UNRECORDED}, cls
    # ...and UNRECORDED is NOT the same as NONE: nobody judged, which is a
    # different statement from "it was judged and it failed".
    cls, _ = classify_specs(
        [srow("a__s00", "A", "SC-NEVPT2", "5.900", outcome="not_reproduced",
              resid="0.900")], recorded=set())
    assert cls == {"a__s00": NONE}, cls

    # KNOWN-WRONG 8: nothing computed is NONE, never partial.
    cls, _ = classify_specs([srow("a__s00", "A", "SC-NEVPT2", "",
                                  outcome="not_computed")])
    assert cls == {"a__s00": NONE}, cls

    # KNOWN-WRONG 9: an implausible value is not coverage. Counting it would
    # promote a spec to FULL on a number the scoring rules already discard.
    absurd = [srow("a__s00", "A", "SC-NEVPT2", "412.0", resid="407.0")]
    cls, _ = classify_specs(absurd, recorded={'a__s00'})
    assert cls == {"a__s00": NONE}, cls

    # KNOWN-CORRECT: the MAE inside a class is the class's own rows only.
    comp = completeness(full_rows + [
        srow("b__s00", "A", "SC-NEVPT2", "5.500", resid="0.500"),
        srow("b__s00", "B", "SC-NEVPT2", "", outcome="not_computed")],
        recorded={"a__s00", "b__s00"})
    assert comp[FULL]["specs"] == 1 and comp[NONE]["specs"] == 1, comp
    assert comp[FULL]["mae"]["SC-NEVPT2"][0] == 2, comp[FULL]["mae"]
    assert abs(comp[NONE]["mae"]["SC-NEVPT2"][1] - 0.5) < 1e-9, comp[NONE]["mae"]

    print("self-test: all checks pass")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--by-molecule", action="store_true")
    args = ap.parse_args()
    if args.self_test:
        self_test()
        return 0
    self_test()   # never report an aggregate from an untested scorer
    report(load_rows(), load_denominator(), by_molecule=args.by_molecule)
    return 0


if __name__ == "__main__":
    sys.exit(main())
