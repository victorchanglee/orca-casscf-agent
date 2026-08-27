#!/usr/bin/env python3
"""Validate the docx parse behind logs/spec_index.csv.

CLAUDE.md: never trust a fresh scoring/comparison script without running
it against at least one known-correct and one known-wrong case.  Both are
here:

  known-correct -- cas/json is an independent conversion of the same
    tables (it loses typography, but not the numbers), so every value in
    every aug-cc-pVTZ table must agree with it, including the split of a
    multi-space row into one number per active space;
  known-wrong -- the same comparison is re-run with one value corrupted
    and one row dropped, and must report exactly those.

Plus fixed-input checks on the three parsers that carry the typography
(state labels, per-irrep tuples, value cells).

Exit non-zero on any failure.
"""
import collections
import csv
import glob
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build_spec_index as B
import docx_tables as D

QDBM = B.QDBM
LOGS = B.LOGS
NUM_RE = re.compile(r"-|–|\d+\.\d{3}")


def json_value_multiset(mol):
    """Value rows as cas/json has them, one per (row, active space)."""
    path = os.path.join(QDBM, "questdb", "cas", "json", mol + "_mrpt.json")
    d = json.load(open(path))
    hdr = [k for k in d["headers"]
           if k != "State" and not k.startswith("Active space") and not k.startswith("State-average")]
    acol = next(k for k in d["headers"] if k.startswith("Active space"))
    out = collections.Counter()
    for r in d["data"]:
        nsp = max(1, len(B.TUPLE_RE.findall(r.get(acol, ""))))
        cols = {k: ["" if t in ("-", "–") else t for t in NUM_RE.findall(r.get(k, "") or "")]
                for k in hdr}
        for k in range(nsp):
            out[tuple(cols[h][k] if k < len(cols[h]) else "" for h in hdr)] += 1
    return hdr, out


def mine_value_multiset(rows, hdr):
    out = collections.Counter()
    for r in rows:
        v = json.loads(r["values_json"])
        key = []
        for h in hdr:
            hh = h.replace(" ", "")
            c = [x for x in v if x.replace(" ", "") == hh]
            key.append(v[c[0]]["value"] if c else "?")
        out[tuple(key)] += 1
    return out


def compare(mol, rows):
    hdr, jset = json_value_multiset(mol)
    mset = mine_value_multiset(rows, hdr)
    missing, extra = jset - mset, mset - jset
    return missing, extra


def main():
    fails = []
    rows = list(csv.DictReader(open(os.path.join(LOGS, "spec_states.csv"))))
    by_mol = collections.defaultdict(list)
    for r in rows:
        if r["table_basis"].lower() == "aug-cc-pvtz":
            by_mol[r["canonical_name"]].append(r)

    mols = sorted({os.path.basename(p)[: -len("_mrpt.json")]
                   for p in glob.glob(os.path.join(QDBM, "questdb", "cas", "json", "*_mrpt.json"))})
    mols = [m for m in mols if m != "docx2json"]

    # --- known-correct: every molecule agrees with the independent copy ---
    diff = 0
    for m in mols:
        missing, extra = compare(m, by_mol.get(m, []))
        if missing or extra:
            diff += 1
            fails.append("value mismatch %s: %d only-in-json, %d only-in-docx; e.g. %s / %s"
                         % (m, sum(missing.values()), sum(extra.values()),
                            list(missing)[:1], list(extra)[:1]))
    print("known-correct: %d/%d molecules match cas/json exactly" % (len(mols) - diff, len(mols)))

    # --- known-wrong: the same comparison must catch a planted error ---
    probe = "pyrazine"
    hurt = [dict(r) for r in by_mol[probe]]
    v = json.loads(hurt[0]["values_json"])
    k = next(x for x in v if x.startswith("SC-NEVPT2"))
    v[k]["value"] = "9.999"
    hurt[0]["values_json"] = json.dumps(v, ensure_ascii=False)
    dropped = by_mol[probe][:-1]   # clean rows minus one, not the corrupted set
    m1, e1 = compare(probe, hurt)
    m2, e2 = compare(probe, dropped)
    if not (m1 and e1):
        fails.append("known-wrong: corrupted value NOT detected")
    if sum(m2.values()) != 1 or e2:
        fails.append("known-wrong: dropped row NOT detected as exactly one missing")
    print("known-wrong:  corrupted value detected=%s, dropped row detected=%s"
          % (bool(m1 and e1), sum(m2.values()) == 1 and not e2))

    # --- fixed-input parser checks ---
    cases = [
        # (fn, input, expected)
        ("state", "^{1}Σ^{+}_{g}(π,π-σ*,σ*)",
         {"ordinal": None, "mult": 1, "term": "Σ+g", "character": "π,π-σ*,σ*", "flag": "", "footnote": ""}),
        ("state", "1^{2}A_{1}(σ,π)",
         {"ordinal": 1, "mult": 2, "term": "A1", "character": "σ,π", "flag": "", "footnote": ""}),
        ("state", "2^{2}B_{2}(π,π*)^{b,e}",
         {"ordinal": 2, "mult": 2, "term": "B2", "character": "π,π*", "flag": "", "footnote": "b,e"}),
        ("state", '^{1}A"[F](π,π*)',
         {"ordinal": None, "mult": 1, "term": 'A"', "character": "π,π*", "flag": "F", "footnote": ""}),
        ("tuples", "(0,4,4,0)", ([(0, 4, 4, 0)], None)),
        ("tuples", "(a':4,a\":4)", ([(4, 4)], ["a'", 'a"'])),
        ("tuples", "(3,1,1,0)^{a}(5,2,2,1)^{b}(7,3,3,2)^{c}",
         ([(3, 1, 1, 0), (5, 2, 2, 1), (7, 3, 3, 2)], None)),
        ("values", ("7.909^{b}8.454^{d}", 2), [("7.909", "b"), ("8.454", "d")]),
        ("values", ("7.7467.528", 2), [("7.746", ""), ("7.528", "")]),
        ("values", ("2.8002.833-", 3), [("2.800", ""), ("2.833", ""), ("", "")]),
        ("values", ("---", 3), [("", ""), ("", ""), ("", "")]),
        ("values", ("8.288^{a,}^{f}", 1), [("8.288", "a")]),
        ("foot", "^{a} Using reference (10e,8o) active space including valence π orbitals.",
         {"a": {"nel": 10, "norb": 8}}),
    ]
    ok = 0
    for kind, inp, want in cases:
        if kind == "state":
            got = B.parse_state(inp)
            good = got is not None and all(got[k] == v for k, v in want.items())
        elif kind == "tuples":
            got = B.parse_tuples(inp)
            good = got == want
        elif kind == "values":
            got = B.parse_values(*inp)
            good = got == want
        else:
            got = B.parse_footnotes(inp)
            good = all(got.get(k, {}).get("nel") == v["nel"] and got.get(k, {}).get("norb") == v["norb"]
                       for k, v in want.items())
        if good:
            ok += 1
        else:
            fails.append("parser %s(%r) -> %r, wanted %r" % (kind, inp, got, want))
    print("parsers:      %d/%d fixed-input cases pass" % (ok, len(cases)))

    # --- Symbol-font recovery must actually have happened ---
    lat = [r for r in rows if re.search(r"\\u f?[0-9a-f]{4}", r["state_label"])]
    if lat:
        fails.append("unmapped Symbol code points survive in %d state labels" % len(lat))
    greek = sum(1 for r in rows if re.search(r"[ΣΠΔΦπσ]", r["state_label"]))
    print("typography:   %d state rows carry recovered Greek glyphs" % greek)

    if fails:
        print("\nFAILURES (%d):" % len(fails))
        for f in fails:
            print("  " + f)
        return 1
    print("\nall checks pass")
    return 0


if __name__ == "__main__":
    sys.exit(main())
