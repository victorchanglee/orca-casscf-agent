#!/usr/bin/env python3
"""Which attempt-8 failures carry a lever their verdict never tried?

CLAUDE.md's stopping rule is the attempt counter in BOTH directions: a spec at
attempt 8 stays closed unless someone can NAME an untried lever. This screen
looks for exactly two nameable ones, both of which were established or
re-confirmed by measurement on 2026-09-04 and both of which are mechanical to
check, so a hit is a fact about the run rather than an impression:

  CENSUS   the last attempt's realised per-irrep #(active) counts differ from
           the published active_space tuple. That is readback 3 failing while
           1 and 2 may well pass, and the repair -- occupancy-matched
           guess-stage rotation to assemble the published window -- reproduced
           eleven specs today. A spec whose verdict never mentions `rotate`
           has not tried it.

  S51      the published space has NO totally-symmetric orbital (a1/ag = 0)
           and no attempt pinned `orbstep TRAH`. Measured twice by deliberate
           test today: pyrazine__s06 and pyridazine__s02 each dropped TRAH on
           an a1-free space and came back 9.56 Eh and 12.14 Eh ABOVE their HF
           gates with their censuses reading perfectly.

It reports; it does not reopen. Whether a hit is worth an attempt is a
judgement, and a spec whose verdict already lists the lever is NOT a hit --
that is what `--why` prints so the caller can check rather than trust.

Usage:
    python qtools/reopen_screen.py            # screen every attempt-8 failure
    python qtools/reopen_screen.py --why MOL  # show one spec's evidence
    python qtools/reopen_screen.py --self-test
"""
from __future__ import annotations

import csv
import glob
import json
import os
import re
import sys

QDBM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ACTIVE = re.compile(r"Irrep\s+(\S+)\s+has\s+\d+\s+SALCs.*#\(active\)=\s*(\d+)")


def _norm_label(s):
    """Lowercase and normalise punctuation -- NEVER strip the quote itself.

    Cs irreps are literally `a'` and `a"`, so a `.strip('"')` collapses A" onto
    A and every Cs spec then reads as a census mismatch. That is CLAUDE.md's
    own warning about normalising punctuation rather than only case, and it
    manufactured false CENSUS hits on all three imidazole rows before it was
    caught. Typographic quotes are folded to ASCII because a reference label and
    an ORCA label can differ by nothing else.
    """
    t = s.strip().lower()
    for a, b in ((u"\u2019", "'"), (u"\u2018", "'"), (u"\u201d", '"'), (u"\u201c", '"')):
        t = t.replace(a, b)
    return t.replace("''", '"')


def published_space(mol_id, rows=None):
    """-> {irrep_label_lower: count} from the reference CSV, or None."""
    if rows is None:
        rows = list(csv.DictReader(
            open(os.path.join(QDBM, "logs", "questdb_sc_nevpt2_reference.csv"))))
    for r in rows:
        if r["mol_id"] == mol_id:
            labels = [_norm_label(x) for x in r["point_group_labels"].split(",")]
            counts = [int(x) for x in r["active_space"].split(",")]
            if len(labels) != len(counts):
                return None
            return {l: c for l, c in zip(labels, counts)}
    return None


def realised_space(out_path):
    """-> {irrep_lower: count} from the LAST #(active) block in an ORCA output."""
    try:
        text = open(out_path, errors="replace").read()
    except OSError:
        return None
    hits = ACTIVE.findall(text)
    if not hits:
        return None
    # the per-irrep block repeats; take the final complete pass
    out, seen = {}, set()
    for label, n in reversed(hits):
        key = label.lower()
        if key in seen:
            break
        seen.add(key)
        out[key] = int(n)
    return out


def last_attempt_out(mol_id):
    dirs = sorted(glob.glob(os.path.join(QDBM, "runs", mol_id, "attempt_[0-9][0-9]")),
                  key=lambda d: int(d.rsplit("_", 1)[1]))
    for d in reversed(dirs):
        outs = glob.glob(os.path.join(d, "*.out"))
        if outs:
            return outs[0]
    return None


def verdict_text(mol_id):
    p = os.path.join(QDBM, "runs", mol_id, "verdict.md")
    try:
        return open(p, errors="replace").read().lower()
    except OSError:
        return ""


def screen_one(mol_id, rows=None):
    """-> dict of findings for one spec."""
    pub = published_space(mol_id, rows)
    out = last_attempt_out(mol_id)
    real = realised_space(out) if out else None
    v = verdict_text(mol_id)
    res = {"mol_id": mol_id, "published": pub, "realised": real,
           "out": os.path.relpath(out, QDBM) if out else None, "levers": []}
    if pub and real:
        # compare only irreps either side names, treating absent as zero
        keys = set(pub) | set(real)
        diff = {k: (pub.get(k, 0), real.get(k, 0)) for k in sorted(keys)
                if pub.get(k, 0) != real.get(k, 0)}
        res["census_diff"] = diff
        if diff and "rotate" not in v:
            res["levers"].append("CENSUS: realised != published and no `rotate` in verdict")
        elif diff:
            res["levers"].append("census differs but verdict mentions `rotate` -- check it, not a clean hit")
    if pub is not None:
        sym = pub.get("a1", pub.get("ag"))
        if sym == 0:
            if "trah" not in v:
                res["levers"].append("S51: a1/ag-free space and no `TRAH` in verdict")
            else:
                res["a1_free_trah_tried"] = True
    return res


def self_test():
    """One case that MUST flag and one that MUST NOT, both from this sweep."""
    fails = 0
    rows = list(csv.DictReader(
        open(os.path.join(QDBM, "logs", "questdb_sc_nevpt2_reference.csv"))))
    # KNOWN-FAIL (must flag): cyclopropenone__s01 attempt_05 realised A1:1 B1:3
    # against a published a1:0 b1:4. Pinned to that attempt so it cannot drift
    # as the spec advances.
    pub = published_space("cyclopropenone__s01", rows)
    if not pub or pub.get("a1") != 0 or pub.get("b1") != 4:
        print("FAIL: published space for the known-fail case is not the expected (0,4,2,1): %r" % pub)
        fails += 1
    real = realised_space(os.path.join(
        QDBM, "runs", "cyclopropenone__s01", "attempt_05", "cyclopropenone__s01.out"))
    if not real or real.get("a1") != 1 or real.get("b1") != 3:
        print("FAIL: known-fail fixture no longer reads A1:1 B1:3: %r" % real)
        fails += 1
    elif pub:
        diff = {k: (pub.get(k, 0), real.get(k, 0)) for k in set(pub) | set(real)
                if pub.get(k, 0) != real.get(k, 0)}
        if not diff:
            print("FAIL: known-fail case produced NO census difference"); fails += 1
    # KNOWN-PASS (must not flag): pyridazine__s00 reproduced with the census exact
    pub2 = published_space("pyridazine__s00", rows)
    real2 = realised_space(last_attempt_out("pyridazine__s00"))
    if pub2 and real2:
        diff2 = {k: (pub2.get(k, 0), real2.get(k, 0)) for k in set(pub2) | set(real2)
                 if pub2.get(k, 0) != real2.get(k, 0)}
        if diff2:
            print("FAIL: known-pass pyridazine__s00 reported a census difference: %r" % diff2)
            fails += 1
    else:
        print("FAIL: could not read the known-pass case"); fails += 1
    # KNOWN-PASS for the Cs quoting trap: imidazole's labels are literally
    # a' and a", and a `.strip('"')` collapses them onto one key.
    pubcs = published_space("imidazole__s00", rows)
    if pubcs != {"a'": 2, 'a"': 5}:
        print("FAIL: Cs labels parsed as %r, expected {a\':2, a\":5}" % pubcs); fails += 1
    # the parser must not silently return an empty dict for a missing file
    if realised_space(os.path.join(QDBM, "runs", "does_not_exist", "x.out")) is not None:
        print("FAIL: a missing output returned a value instead of None"); fails += 1
    print("self-test: %s" % ("all checks pass" if not fails else "%d FAILURES" % fails))
    return fails


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        sys.exit(self_test())
    rows = list(csv.DictReader(
        open(os.path.join(QDBM, "logs", "questdb_sc_nevpt2_reference.csv"))))
    if "--why" in sys.argv:
        r = screen_one(sys.argv[sys.argv.index("--why") + 1], rows)
        print(json.dumps(r, indent=2))
        sys.exit(0)
    scored = {x["mol_id"] for x in csv.DictReader(
        open(os.path.join(QDBM, "logs", "benchmark_results.csv")))
        if x.get("method") == "SC-NEVPT2" and x.get("computed_eV")}
    hits = 0
    for m in sorted({r["mol_id"] for r in rows}):
        if m in scored:
            continue
        sp = os.path.join(QDBM, "runs", m, "state.json")
        if not os.path.exists(sp):
            continue
        try:
            if (json.load(open(sp)).get("attempt") or 0) < 8:
                continue
        except Exception:                                   # noqa: BLE001
            continue
        r = screen_one(m, rows)
        if r["levers"]:
            hits += 1
            print("%-26s %s" % (m, "; ".join(r["levers"])))
            if r.get("census_diff"):
                print("      published/realised: %s" % r["census_diff"])
    print("\n%d attempt-8 failures carry a nameable untried lever" % hits)
