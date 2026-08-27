#!/usr/bin/env python3
"""Published CASSCF / SC-NEVPT2 for one spec, correct on multi-alternative rows.

`logs/reference_table.csv` carries one row per DOCX ROW. That is the wrong shape
for the ~21 rows that offer several alternative active spaces at once, because
such a row corresponds to SEVERAL specs -- build_spec_index already splits it --
and it publishes several values per cell, one per alternative, in the same order:

    znh row 0   space   (3,1,1,0)a  (5,2,2,1)b  (7,3,3,2)c
                CASSCF  2.657       2.682       2.713

So the table can name only one of the specs and exposes only the first value.
Scoring znh__s01 (space b, norb 10) against 2.657 instead of its own 2.682 would
inject 25 meV of error from the bookkeeping alone, on a run that may well be
exact.

This resolver reads the raw docx row and selects the alternative by the spec's
OWN norb -- the same structural key `submit_spec.published_nel` uses to pick the
right footnote. It is deliberately a separate function rather than a rewrite of
the table builder: the builder is working and heavily checked, and restructuring
its main loop to emit N rows per docx row risks the 300+ rows already scored
correctly through it.

Returns (values, note) where values maps method name -> float, and note records
which alternative was used so a reader can check the choice.

Usage:
    python qtools/published_values.py znh__s01 scs__s01 ...
    python qtools/published_values.py --self-test
"""
from __future__ import annotations

import csv
import json
import os
import re
import sys

QDBM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(QDBM, "qtools"))

METHODS = ["CASSCF", "CASPT2 NOIPEA", "CASPT2 IPEA", "SC-NEVPT2",
           "PC-NEVPT2", "CASPT3 NOIPEA", "CASPT3 IPEA"]


def _num(tok):
    m = re.match(r"^(-?\d*\.?\d+)", re.sub(r"\s+", "", str(tok)))
    return float(m.group(1)) if m else None


def spec_row(mol_id):
    for r in csv.DictReader(open(os.path.join(QDBM, "logs", "spec_index.csv"))):
        if r["mol_id"] == mol_id:
            return r
    return None


def _norm_cell(s):
    return re.sub(r"[^0-9,]", "", s or "")


def _from_supplement(sp):
    """Published values for a spec on a docx table other than table 0."""
    path = os.path.join(QDBM, "logs", "published_docx_supplement.csv")
    if not os.path.exists(path):
        return {}, ""
    want_space = _norm_cell(sp.get("active_space", ""))
    want_sa = _norm_cell(sp.get("state_average", ""))
    # MULTIPLICITY IS PART OF THE KEY. cuh's table 1 carries a singlet and a
    # triplet row for the SAME state character at the SAME space and the SAME
    # state-average -- e.g. `1Sigma+(dz2,4s)` at 2.652 and `3Sigma+(dz2,4s)` at
    # 2.101, both (7,3,3,2) / (2,0,0,0). Without this check the mult-3 specs
    # cuh__s14/s15/s16/s17 each picked up the SINGLET value.
    want_mult = str(sp.get("mult", "")).strip()
    import csv as _csv
    for r in _csv.DictReader(open(path)):
        if r["canonical_name"] != sp["canonical_name"]:
            continue
        if str(r["docx_table"]).strip() != str(sp["docx_table"]).strip():
            continue
        m = re.match(r"\s*(\d)", r["state_label"] or "")
        if want_mult and m and m.group(1) != want_mult:
            continue
        # the cell may name several space alternatives; require ours among them
        alts = re.findall(r"\(([^)]*)\)", r["active_space_cell"])
        sas = re.findall(r"\(([^)]*)\)", r["state_average_cell"])
        if not alts or want_space not in [_norm_cell(a) for a in alts]:
            continue
        i = [_norm_cell(a) for a in alts].index(want_space)
        if sas and i < len(sas) and _norm_cell(sas[i]) != want_sa:
            continue
        out = {}
        for k, col in (("CASSCF", "CASSCF"), ("SC-NEVPT2", "SC-NEVPT2")):
            v = (r.get(col) or "").strip()
            if v:
                try: out[k] = float(v)
                except ValueError: pass
        if out:
            return out, ("supplement: %s docx table %s, row %r"
                         % (sp["canonical_name"], r["docx_table"], r["state_label"]))
    return {}, ""


def resolve(mol_id):
    import build_reference_table as B          # reuse canon_method, label_mult
    sp = spec_row(mol_id)
    if not sp:
        return {}, "no spec_index row"
    name = sp["canonical_name"]

    # MULTI-TABLE MOLECULES. cucl and cuh each carry TWO docx tables -- table 0
    # is MRPT/aug-cc-pVTZ, table 1 is CASPT2/aug-cc-pVDZ -- and the json copy
    # holds only table 0. Their rows are otherwise indistinguishable: cuh's
    # 1Pi(dxz/dyz,4s) appears in both at space (7,3,3,2) and state-average
    # (1,1,1,0), differing only in the value (2.784 vs 2.803). So a resolver
    # keyed on (norb, mult, SA) silently returns TABLE 0's number for a spec
    # that belongs to table 1 -- a wrong control, since the two tables use
    # different BASES. logs/published_docx_supplement.csv carries the table-1
    # rows; consult it whenever the spec is not on table 0.
    if str(sp.get("docx_table", "0")).strip() not in ("", "0"):
        got, why = _from_supplement(sp)
        if got:
            return got, why

    path = os.path.join(QDBM, "questdb", "cas_docx", "json", name + "_mrpt.json")
    if not os.path.exists(path):
        return {}, "no docx json"
    d = json.load(open(path))
    tab = d[0] if isinstance(d, list) else d
    hdr = tab.get("headers", [])
    want_sa = re.sub(r"[^0-9,]", "", sp["state_average"])
    want_mult = int(sp["mult"])
    norb = int(sp["norb"])

    for row in tab.get("data", []):
        v = list(row.values())
        state = str(v[0]) if v else ""
        if B.label_mult(state) != want_mult:
            continue
        space_cell = str(v[1]) if len(v) > 1 else ""
        sa_cell = str(v[2]) if len(v) > 2 else ""
        groups = re.findall(r"\(([^)]*)\)", space_cell)
        sagroups = re.findall(r"\(([^)]*)\)", sa_cell)
        if not groups:
            continue
        gsums = [sum(int(x) for x in re.findall(r"\d+", g)) for g in groups]
        if norb not in gsums:
            continue
        alt = gsums.index(norb)
        # norb + state-average + multiplicity do NOT uniquely identify a row.
        # pyridazine has TWO rows at norb 9 with SA (1,0,1,0) and mult 1 --
        # `1B2(n,3s)` on space (2,3,1,3) and `1B2(pi,pi*)` on (0,5,0,4) -- and
        # taking the first returned 5.989 for a spec whose published value is
        # 7.543. Discriminate on the SPACE ITSELF, which spec_index records
        # per spec, before accepting the row.
        want_space = re.sub(r"[^0-9,]", "", sp.get("active_space", ""))
        if want_space:
            got = re.sub(r"[^0-9,]", "", groups[alt])
            if got != want_space:
                continue
        # the state-average must also match this alternative
        sag = sagroups[alt] if alt < len(sagroups) else (sagroups[0] if sagroups else "")
        if re.sub(r"[^0-9,]", "", sag) != want_sa:
            continue
        # Space, state-average and multiplicity STILL do not always identify a
        # row. nitrosomethane has two rows at space (4,2), SA (1,1), mult 1 --
        # `1A''(n,pi*)` at 2.117 and `1A''[F](n,pi*)` at 1.833 -- distinguished
        # only by the [F] marker, which denotes a DIFFERENT GEOMETRY. spec_index
        # resolves them correctly; this resolver was returning the first and so
        # reporting 2.117 for a spec whose published value is 1.833. Fall back to
        # the state label spec_index recorded, comparing only the characters that
        # survive both encodings.
        # The discriminator is the [F] marker itself, which denotes an ALTERNATE
        # GEOMETRY -- spec_index records it in `state_flags` and drops it from
        # `state_labels`, so the label alone cannot separate the two rows.
        want_F = "F" in (sp.get("state_flags") or "")
        row_F = "[F]" in state or "[f]" in state
        if want_F != row_F:
            continue
        out = {}
        for j, h in enumerate(hdr[3:]):
            cm = B.canon_method(h)
            if not cm or cm not in METHODS or cm in out or len(v) <= 3 + j:
                continue
            toks = str(v[3 + j]).split()
            if len(groups) > 1:
                if alt >= len(toks):
                    continue
                val = _num(toks[alt])
            else:
                val = _num(toks[0]) if toks else None
            if val is not None:
                out[cm] = val
        return out, ("alternative %d of %d (norb %d) from space cell %r"
                     % (alt + 1, len(groups), norb, space_cell.strip()))
    return {}, "no row matches norb=%d, mult=%d, SA=%s" % (norb, want_mult, want_sa)


def self_test():
    """Known-correct and known-wrong, per CLAUDE.md's rule for new scorers."""
    fails = 0
    # known-correct 1: a MULTI-alternative row, second alternative
    v, n = resolve("znh__s01")
    if v.get("CASSCF") != 2.682:
        print("FAIL znh__s01: CASSCF %r, expected 2.682 (%s)" % (v.get("CASSCF"), n)); fails += 1
    # known-correct 2: same row, FIRST alternative -- and the value must DIFFER
    v0, _ = resolve("znh__s00")
    if v0.get("CASSCF") != 2.657:
        print("FAIL znh__s00: CASSCF %r, expected 2.657" % v0.get("CASSCF")); fails += 1
    if v0.get("CASSCF") == v.get("CASSCF"):
        print("FAIL: the two alternatives returned the SAME value -- "
              "the resolver is not discriminating"); fails += 1
    # known-correct 3: an ordinary single-space row must be unchanged
    v2, _ = resolve("bo2__s00")
    if v2.get("CASSCF") != 2.604 or v2.get("SC-NEVPT2") != 2.350:
        print("FAIL bo2__s00: %r" % v2); fails += 1
    # known-correct 4: a molecule with NO SC-NEVPT2 column must not invent one
    v3, _ = resolve("cuh__s01")
    if "SC-NEVPT2" in v3:
        print("FAIL cuh__s01: invented an SC-NEVPT2 value %r" % v3["SC-NEVPT2"]); fails += 1
    print("self-test: %s" % ("all checks pass" if not fails else "%d FAILURES" % fails))
    return fails


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        sys.exit(self_test())
    for mid in sys.argv[1:]:
        vals, note = resolve(mid)
        print("%-14s %s" % (mid, note))
        for k in METHODS:
            if k in vals:
                print("    %-16s %s" % (k, vals[k]))
