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

    w("COVERAGE (denominator = every reference state in spec_states.csv)\n")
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
    for k in ("GD", "PD", "single", "unclassified (%T1 not reported)"):
        if k not in dbl:
            continue
        d = dbl[k]
        n, v, _ = mae(d["resid"])
        mstr = "SC-NEVPT2 vs published MAE %.3f (n=%d)" % (v, n) if n else ""
        w("  %-32s %3d states scored   %s\n" % (k, len(d["states"]), mstr))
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
