#!/usr/bin/env python3
"""Does logs/questdb_sc_nevpt2_reference.csv agree with the published tables?

Everything downstream is measured against that file: it carries the target
(`published_sc_nevpt2_eV`), the intermediate (`published_sa_casscf_eV`) and the
controls (`active_space`, `state_average`, `mult`).  A wrong value there is
invisible to every other check in the arm -- qtools/check_results.py verifies
that `residual == computed - published`, which stays true when `published` is
the wrong number, and qtools/verify_banked.py checks the computed side only.
So this is the one check on the reference itself.

Source of truth: questdb/cas/docx/<molecule>_mrpt.docx, which cas/README.md
names as the curated source -- the cas/json copies are a cross-check only, and
they are not equivalent.  Two differences bite here.  The json loses `<w:sym>`
and Symbol-font runs, so every linear molecule's term symbol arrives as a bare
multiplicity digit ('1' for 1-Sigma+).  And where a molecule carries SEVERAL
docx tables the json holds only the first: cucl and cuh publish a second table
at a different basis, and all 12 cucl reference rows come from it.  Checking
against the json alone reported those 12 sound rows as unverifiable.

Two levels, deliberately separate because they fail differently:

  pair     the (CASSCF, SC-NEVPT2) pair in the reference row appears together
           on SOME row of that molecule's own table, at the right multiplicity.
           Catches a value taken from another molecule, a transposed column,
           and a value that exists nowhere.  Does not check WHICH row.
  row      for specs carrying exactly ONE reference state, the value equals
           the value on the row qtools/published_values.resolve picks (it
           discriminates the ~21 multi-alternative rows by norb and the space
           cell).  This is the stronger claim: it checks the spec-to-row
           assignment, not just membership.

           SCOPED TO SINGLE-STATE SPECS DELIBERATELY.  resolve() returns ONE
           row per spec, so on a spec carrying several reference states it can
           agree with at most one of them by construction.  Run unscoped it
           reported 104 problems, every one of them on a multi-state spec and
           every one an artefact of that mismatch rather than a defect in the
           reference.  A check that cannot pass is not a check.

`published_values.resolve` reads the table columns by HEADER, never by
position -- the tables do not share a column set (cuh/cuf publish no SC-NEVPT2
at all), and a positional read invents numbers for methods a molecule never
reported.

Usage:  python qtools/verify_reference.py [--self-test] [--csv OUT.csv]
"""
from __future__ import annotations

import argparse
import collections
import csv
import json
import os
import re
import sys

QDBM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(QDBM, "qtools"))
import build_reference_table as B   # noqa: E402  canon_method, label_mult
import docx_tables as D            # noqa: E402  the curated source
import published_values as PV       # noqa: E402

REF = os.path.join(QDBM, "logs", "questdb_sc_nevpt2_reference.csv")
JSON_DIR = os.path.join(QDBM, "questdb", "cas", "json")
DOCX_DIR = os.path.join(QDBM, "questdb", "cas", "docx")

# The published tables print 3 decimals; the reference CSV carries them
# unchanged.  Anything above half a unit in the last place is a real
# disagreement, not a rounding.
TOL = 0.0006


def _num(tok):
    m = re.match(r"^(-?\d*\.?\d+)", re.sub(r"\s+", "", str(tok)))
    return float(m.group(1)) if m else None


# A method cell may hold ONE value per active-space alternative. In the json
# they stay whitespace-separated ('3.810 3.636 3.597'); the docx reader
# collapses whitespace, so the same cell arrives as '3.8103.6363.597' and has
# to be split on the 3-decimal shape these tables print. A missing value is a
# dash, which must be KEPT as a slot -- dropping it shifts every later
# alternative onto the wrong column ('- - 0.519 -' is alternative THREE).
DASH = "\u2013"
_DOCX_TOKEN = re.compile(r"\d+\.\d{3}|[%s-]" % DASH)


def _slots_json(cell):
    return str(cell).split()


def _slots_docx(cell):
    return _DOCX_TOKEN.findall(str(cell))


def _alternatives(row, cols, slots):
    """[{method: value}] -- one dict per active-space alternative."""
    per = {}
    n = 1
    for i, m in cols:
        if i >= len(row):
            continue
        toks = slots(row[i])
        # FIRST column wins where two headers canonicalise to one method.
        # scf/sch/sco publish SC-NEVPT2 at two frozen-core settings, and
        # build_reference_table.canon_method documents keeping the first (the
        # larger core, which ORCA's default reproduces). Assigning instead of
        # setdefault here silently switched all three molecules to the second
        # column and reported 19 sound rows as unverifiable.
        if m in per:
            continue
        per[m] = toks
        n = max(n, len(toks))
    out = []
    for a in range(n):
        d = {}
        for m, toks in per.items():
            tok = toks[a] if a < len(toks) else (toks[0] if len(toks) == 1 else None)
            v = _num(tok) if tok is not None else None
            if v is not None:
                d.setdefault(m, v)
        out.append(d)
    return out


def _rows_from_docx(molecule):
    """[(mult, [{method: value} per alternative], state)] over EVERY docx table."""
    path = os.path.join(DOCX_DIR, molecule + "_mrpt.docx")
    if not os.path.exists(path):
        return None
    out = []
    for tab in D.read_tables(path):
        if not tab:
            continue
        cols = [(i, B.canon_method(h)) for i, h in enumerate(tab[0])]
        cols = [(i, m) for i, m in cols if m]
        for row in tab[1:]:
            state = row[0] if row else ""
            out.append((B.label_mult(state), _alternatives(row, cols, _slots_docx),
                        state))
    return out


def _rows_from_json(molecule):
    path = os.path.join(JSON_DIR, molecule + "_mrpt.json")
    if not os.path.exists(path):
        return None
    d = json.load(open(path))
    tab = d[0] if isinstance(d, list) else d
    hdr = tab.get("headers", [])
    cols = [(i, B.canon_method(h)) for i, h in enumerate(hdr)]
    cols = [(i, m) for i, m in cols if m]
    out = []
    for row in tab.get("data", []):
        v = list(row.values())
        state = str(v[0]) if v else ""
        out.append((B.label_mult(state), _alternatives(v, cols, _slots_json), state))
    return out


def table_rows(molecule):
    """Published rows for one molecule: docx first, json as a fallback.

    Both are consulted rather than only the winner, because the json carries
    one molecule the docx set does not (87 json files, 86 docx).
    """
    dx = _rows_from_docx(molecule)
    js = _rows_from_json(molecule)
    if dx is None and js is None:
        return None
    return (dx or []) + (js or [])


def check(rows, tables_by_mol, resolve=PV.resolve):
    """-> list of (mol_id, state_label, level, message) problems."""
    bad = []
    n_states = collections.Counter(r["mol_id"] for r in rows)
    for r in rows:
        mol = r["molecule"]
        tabs = tables_by_mol.get(mol)
        if tabs is None:
            bad.append((r["mol_id"], r["state_label"], "pair",
                        "no published table %s_mrpt.json" % mol))
            continue
        want_cas = _num(r["published_sa_casscf_eV"])
        want_pt2 = _num(r["published_sc_nevpt2_eV"])
        try:
            want_mult = int(r["mult"])
        except (TypeError, ValueError):
            want_mult = None

        # --- level 1: the pair exists on one row, at ONE alternative.
        # Requiring the same alternative index is what makes this a check on
        # the pair rather than on two independent memberships: a multi-
        # alternative row publishes several values per method, and taking one
        # method's value from alternative 1 and the other's from alternative 3
        # would describe a calculation nobody ran.
        hit = False
        for mult, alts, _state in tabs:
            if want_mult is not None and mult is not None and mult != want_mult:
                continue
            for vals in alts:
                ok_cas = want_cas is None or (
                    "CASSCF" in vals and abs(vals["CASSCF"] - want_cas) <= TOL)
                ok_pt2 = want_pt2 is None or (
                    "SC-NEVPT2" in vals and abs(vals["SC-NEVPT2"] - want_pt2) <= TOL)
                if ok_cas and ok_pt2:
                    hit = True
                    break
            if hit:
                break
        if not hit:
            bad.append((r["mol_id"], r["state_label"], "pair",
                        "CASSCF %s / SC-NEVPT2 %s on no mult-%s row of %s"
                        % (want_cas, want_pt2, want_mult, mol)))
            continue

        # --- level 2: the spec resolves to a row, and it is THAT row's value.
        # Only meaningful where the spec has a single reference state (see the
        # module docstring); resolve() cannot address one state of several.
        if n_states.get(r["mol_id"], 1) > 1:
            continue
        try:
            vals, _note = resolve(r["mol_id"])
        except Exception as exc:                       # noqa: BLE001
            bad.append((r["mol_id"], r["state_label"], "row",
                        "resolve raised %s" % exc))
            continue
        if not vals:
            continue                                   # unresolvable, level 1 stands
        for meth, want in (("CASSCF", want_cas), ("SC-NEVPT2", want_pt2)):
            if want is None or meth not in vals:
                continue
            if abs(vals[meth] - want) > TOL:
                bad.append((r["mol_id"], r["state_label"], "row",
                            "%s: reference %s, resolved row %s"
                            % (meth, want, vals[meth])))
    return bad


def load():
    with open(REF) as fh:
        rows = list(csv.DictReader(fh))
    mols = {r["molecule"] for r in rows}
    return rows, {m: table_rows(m) for m in mols}


def self_test():
    """Known-correct and known-wrong, against real published numbers."""
    fails = 0
    # acetaldehyde's two rows are a textbook case: same space (3,2), same
    # state-average (1,1), differing only in multiplicity.
    tabs = table_rows("acetaldehyde")
    assert tabs is not None, "acetaldehyde table missing"
    got = {m: (a[0].get("CASSCF"), a[0].get("SC-NEVPT2")) for m, a, _s in tabs}
    if got.get(1) != (4.616, 4.418) or got.get(3) != (4.280, 4.028):
        print("FAIL: acetaldehyde table read as %s" % got); fails += 1

    def fake_resolve(_mol_id):
        return {}, "not resolved"

    good = [dict(mol_id="acetaldehyde__s01", molecule="acetaldehyde",
                 state_label="3A''(n_pi*)", mult="3",
                 published_sa_casscf_eV="4.280", published_sc_nevpt2_eV="4.028")]
    if check(good, {"acetaldehyde": tabs}, resolve=fake_resolve):
        print("FAIL: known-good rejected"); fails += 1

    cases = {
        # the singlet's numbers filed under the triplet -- both are real values
        # from this very table, so only the multiplicity key separates them
        "right molecule, wrong multiplicity row":
            dict(good[0], published_sa_casscf_eV="4.616",
                 published_sc_nevpt2_eV="4.418"),
        # a transposition: CASSCF and SC-NEVPT2 swapped
        "columns transposed":
            dict(good[0], published_sa_casscf_eV="4.028",
                 published_sc_nevpt2_eV="4.280"),
        # half a row from one state, half from another
        "pair split across two rows":
            dict(good[0], published_sa_casscf_eV="4.280",
                 published_sc_nevpt2_eV="4.418"),
        "value in no row at all":
            dict(good[0], published_sc_nevpt2_eV="9.999"),
    }
    for name, row in cases.items():
        if not check([row], {"acetaldehyde": tabs}, resolve=fake_resolve):
            print("FAIL known-wrong (%s): accepted" % name); fails += 1

    # level 2 must fire when the resolved row disagrees, even though level 1 passes
    def wrong_resolve(_mol_id):
        return {"CASSCF": 4.616, "SC-NEVPT2": 4.418}, "singlet row"
    if not [b for b in check(good, {"acetaldehyde": tabs}, resolve=wrong_resolve)
            if b[2] == "row"]:
        print("FAIL known-wrong (resolved row disagrees): accepted"); fails += 1

    # --- the docx-only path. cucl's reference values live on docx TABLE 1,
    # which the json copy does not contain at all; reading the json alone
    # reported all 12 cucl rows as unverifiable. A known-pass here is what
    # stops that regression from coming back silently.
    cu = table_rows("cucl")
    if cu is None:
        print("FAIL: cucl table missing"); fails += 1
    else:
        pairs = {(v.get("CASSCF"), v.get("SC-NEVPT2"))
                 for _m, a, _s in cu for v in a}
        if (2.677, 3.323) not in pairs:          # table 1, 1-Sigma+
            print("FAIL: cucl docx table 1 not read (%d rows)" % len(cu)); fails += 1
        if (2.668, 3.047) not in pairs:          # table 0, same state
            print("FAIL: cucl docx table 0 not read"); fails += 1
        row = [dict(mol_id="cucl__s07", molecule="cucl", state_label="1Sigma+",
                    mult="1", published_sa_casscf_eV="2.677",
                    published_sc_nevpt2_eV="3.323")]
        if check(row, {"cucl": cu}, resolve=fake_resolve):
            print("FAIL: cucl table-1 row rejected"); fails += 1

    # --- multi-alternative rows. zno publishes one value per active-space
    # alternative in every method cell; the third alternative of 21-Sigma+ is
    # CASSCF 3.597 / SC-NEVPT2 3.792. Reading only the first value reported
    # nine sound zno rows as unverifiable.
    zn = table_rows("zno")
    if zn is None:
        print("FAIL: zno table missing"); fails += 1
    else:
        row = [dict(mol_id="zno__s06", molecule="zno", state_label="21Sigma+",
                    mult="1", published_sa_casscf_eV="3.597",
                    published_sc_nevpt2_eV="3.792")]
        if check(row, {"zno": zn}, resolve=fake_resolve):
            print("FAIL: zno alternative 3 rejected"); fails += 1
        # KNOWN-WRONG: CASSCF from alternative 1 with SC-NEVPT2 from
        # alternative 3 is not a calculation anyone ran, and must be refused.
        mixed = [dict(row[0], published_sa_casscf_eV="3.810",
                      published_sc_nevpt2_eV="3.792")]
        if not check(mixed, {"zno": zn}, resolve=fake_resolve):
            print("FAIL: cross-alternative pair accepted"); fails += 1
        # KNOWN-CORRECT: a dash must hold its slot. 11-Pi publishes SC-NEVPT2
        # only at alternative 3 ("- - 0.519 -"), paired with CASSCF 0.432.
        dash = [dict(mol_id="zno__s02", molecule="zno", state_label="11Pi",
                     mult="1", published_sa_casscf_eV="0.432",
                     published_sc_nevpt2_eV="0.519")]
        if check(dash, {"zno": zn}, resolve=fake_resolve):
            print("FAIL: dash-padded alternative rejected"); fails += 1

    # --- REGRESSION GUARD. scf/sch/sco publish SC-NEVPT2 at TWO frozen-core
    # settings, and canon_method keeps the FIRST (larger core). Assigning
    # rather than setdefault when two headers canonicalise to one method
    # switched all three molecules to the second column and reported 19 sound
    # rows as unverifiable -- with the self-test still passing, because
    # nothing here exercised a duplicated method column.
    sf = table_rows("scf")
    if sf is None:
        print("FAIL: scf table missing"); fails += 1
    else:
        row = [dict(mol_id="scf__s05", molecule="scf", state_label="3Pi(ScF)",
                    mult="3", published_sa_casscf_eV="0.840",
                    published_sc_nevpt2_eV="0.928")]
        if check(row, {"scf": sf}, resolve=fake_resolve):
            print("FAIL: scf first-core-column row rejected"); fails += 1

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
    rows, tabs = load()
    bad = check(rows, tabs)
    by_level = collections.Counter(b[2] for b in bad)
    print("\n%d reference rows over %d molecules" % (len(rows), len(tabs)))
    print("  problems: %d  (%s)" % (len(bad), dict(by_level) or "none"))
    for b in bad[:60]:
        print("  %-22s %-26s [%s] %s" % (b[0], b[1][:26], b[2], b[3]))
    if len(bad) > 60:
        print("  ... %d more" % (len(bad) - 60))
    if a.csv:
        with open(a.csv, "w", newline="") as fh:
            w = csv.writer(fh, lineterminator="\n")
            w.writerow(["mol_id", "state_label", "level", "problem"])
            w.writerows(bad)
        print("wrote %s" % a.csv)
    return 0


if __name__ == "__main__":
    sys.exit(main())
