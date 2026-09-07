#!/usr/bin/env python3
"""Check every banked results row's excitation rank against a re-census of its own run.

Companion to `rank_census.py`, which classifies the roots of ONE output.  This
maps each row of `logs/results.csv` back to the root it came from and compares
the rank recorded in `ci_character` against the census.  Written as a file
because the three things it has to get right were each wrong on the first try,
and an inline script loses the fixes the next time it is retyped:

  1. WHICH ATTEMPT a row came from.  `best_converged_gbw` goes stale across a
     resize (isobutene points at attempt 01 while every banked energy comes
     from attempt 02).  The run whose NEVPT2 table REPRODUCES the banked
     energies is the run they came from -- the numbers say where they are from.
  2. DEGENERATE ROOTS.  Demanding a unique energy match rejects every
     degenerate pair (TiN lost 10 of 10 rows).  Accept several candidates and
     require them to AGREE on rank; report a genuine split as ambiguous.
  3. READING THE LABEL OFF PROSE.  `"double" in text` matches `doublet`, and
     `UNCLASSIF` misses `NOT classifiable by rank`.  Both spellings are matched
     explicitly below and both were found by printing real strings, not by
     reasoning about the regex.

Two known, correct limits: a spec that draws rows from two attempts (rule E's
"narrowest window containing it") cannot be audited one-attempt-at-a-time, and
degenerate roots of differing rank stay ambiguous.  Both are reported, not
hidden.

Usage:  rank_audit.py [base_dir]        # default: $CASSCF_AGENT_BASE_DIR or cwd
        rank_audit.py --selftest
"""
from __future__ import annotations

import collections
import contextlib
import csv
import glob
import io
import json
import os
import re
import sys

EV_TOL = 0.0015          # NEVPT2 table is printed to 3 decimals
ROOT_RE = re.compile(
    r"\s*(\d+)\s+(\d+)\s+(\S+)\s+(\d+)\s+(-?\d+\.\d+)\s+(\d\.\d+)\s+(\S+)")


def has_rank2(text: str) -> bool:
    """True if the prose claims a rank-2 / doubly-excited state.

    NOT `"double" in text` -- that matches `doublet` and produced 34 false
    positives at a stroke the first time it was used here.
    """
    return bool(re.search(r"rank\s*2\b", text)) or "DOUBLE" in text


def is_unclassified(text: str) -> bool:
    """True if the prose declines to assign a rank, in any spelling used here."""
    up = text.upper()
    return "UNCLASSIF" in up or "NOT CLEANLY CLASSIFIABLE" in up or "NOT CLASSIFIABLE" in up


def census_map(out_path, rc):
    """(mult, irrep, root) -> (label, leading weight) for one output file."""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc.main([out_path])
    d = {}
    for line in buf.getvalue().splitlines():
        m = ROOT_RE.match(line)
        if m:
            _blk, mult, irr, root, _E, wt, lab = m.groups()
            d[(int(mult), None if irr == "-" else irr, int(root))] = (lab, float(wt))
    return d


def best_attempt(run_dir, evs, parse, Path):
    """The attempt whose transition table explains the most banked energies."""
    best = None
    for a in sorted(glob.glob(run_dir + "/attempt_*")):
        for f in sorted(glob.glob(a + "/*.out")):
            try:
                res = parse(Path(f))
            except Exception:
                continue
            nb = res.nevpt2_roots_by_block or res.roots_by_block
            if not nb:
                continue
            hit = sum(1 for ev in evs if any(abs(v - ev) < EV_TOL for v in nb.values()))
            if best is None or hit > best[0]:
                best = (hit, f, nb)
    return best


def audit(base):
    sys.path.insert(0, os.path.join(base, "tools"))
    sys.path.insert(0, os.path.join(base, "code"))
    import rank_census as rc
    from pathlib import Path
    from casscf_agent.parsing import parse_orca_output

    rows = collections.defaultdict(list)
    with open(os.path.join(base, "logs", "results.csv")) as fh:
        for r in csv.DictReader(fh):
            rows[r["mol_id"]].append(r)

    stat = collections.Counter()
    flagged, unmatched = [], collections.Counter()
    for p in sorted(glob.glob(os.path.join(base, "runs", "*", "state.json"))):
        s = json.load(open(p))
        mol = os.path.basename(os.path.dirname(p))
        if s.get("status") != "converged" or mol not in rows:
            continue
        rd = os.path.dirname(p)
        evs = []
        for r in rows[mol]:
            try:
                evs.append(float(r["computed_eV"]))
            except (TypeError, ValueError):
                pass
        best = best_attempt(rd, evs, parse_orca_output, Path)
        if best is None:
            stat["spec_no_table"] += 1
            continue
        _hit, out_path, nb = best
        stat["specs"] += 1
        cm = census_map(out_path, rc)
        for r in rows[mol]:
            try:
                ev = float(r["computed_eV"])
            except (TypeError, ValueError):
                stat["row_bad_ev"] += 1
                continue
            cands = [k for k, v in nb.items() if abs(v - ev) < EV_TOL]
            if not cands:
                stat["row_unmatched"] += 1
                unmatched[mol] += 1
                continue
            labs = {cm.get(k, (None, None))[0] for k in cands}
            if None in labs:
                stat["row_no_census"] += 1
                unmatched[mol] += 1
                continue
            if len(labs) > 1:
                stat["row_ambiguous"] += 1
                flagged.append((mol, r["state_label"], ev,
                                "AMBIG " + "/".join(sorted(labs)), None, ""))
                continue
            lab = labs.pop()
            wt = max(cm[k][1] for k in cands)
            ch = r["ci_character"] or ""
            if has_rank2(ch) == (lab == "DOUBLE") and \
               is_unclassified(ch) == (lab == "UNCLASSIFIABLE"):
                stat["row_agree"] += 1
            else:
                stat["row_FLAGGED"] += 1
                flagged.append((mol, r["state_label"], ev, lab, round(wt, 3), ch[:50]))
    return stat, flagged, unmatched


def _selftest():
    assert has_rank2("singlet DOUBLE (rank 2)")
    assert has_rank2("double (rank 2)")
    assert not has_rank2("doublet single (rank 1)"), "the doublet trap"
    assert not has_rank2("quartet single (rank 1)")
    assert is_unclassified("singlet UNCLASSIFIABLE - no dominant configuration")
    assert is_unclassified("singlet, NOT classifiable by rank: leading weight 0.130")
    assert is_unclassified("singlet, NOT cleanly classifiable by rank: leading 1210")
    assert not is_unclassified("triplet single (rank 1)")
    print("selftest ok")


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        _selftest()
        sys.exit(0)
    b = sys.argv[1] if len(sys.argv) > 1 else (
        os.environ.get("CASSCF_AGENT_BASE_DIR") or os.getcwd())
    st, fl, un = audit(b)
    print(dict(st))
    if un:
        print("unmatched by spec:", dict(sorted(un.items(), key=lambda x: -x[1])))
    print("--- flagged:", len(fl))
    for f in fl:
        print("  ", f)
