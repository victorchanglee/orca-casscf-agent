#!/usr/bin/env python3
"""Read back the realised per-irrep space of RUNNING jobs, before they finish.

WHY THIS EXISTS. An infrastructure retry (OOM, timeout, node failure) is meant
to be "the same calculation with more resources", but `submit_attempt` clears
`moinp_override` after rendering, so a resubmission silently starts from ORCA's
default guess. A different ordering gives a different positional window and
therefore a different per-irrep distribution, which the manual freezes on entry
to CASSCF -- so the run cannot recover, however long it goes (S87, S68).

ORCA prints the distribution during SETUP, so this needs no completed
calculation. The fault has been caught at three scopes so far: one spec (S87),
nine (S87a) and three more (S87d), the last group having quietly carried the
NEVPT2-memory ladder of S72c on wrong spaces.

THE PENDING TRAP, which this tool exists to avoid repeating (S87e). A spec that
has just been resubmitted has a NEW attempt directory with no output yet. Taking
"the newest output" then reads the CANCELLED attempt and reports a MISMATCH that
was already fixed. Three specs were flagged that way. So the rule is: compare
against the CURRENT attempt only, and report anything else as PENDING.

Usage:
    python qtools/check_live_space.py            # every queued job
    python qtools/check_live_space.py <mol_id>...
    python qtools/check_live_space.py --self-test
"""
from __future__ import annotations

import csv
import glob
import os
import re
import subprocess
import sys

QDBM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(QDBM, "qtools"))
from sibling_seeds import want_of  # noqa: E402

IRREP_RE = re.compile(r"Irrep\s+(\S+)\s+has.*?#\(active\)=\s*(\d+)")


def current_attempt(mol_id):
    """Newest attempt directory, which is the one the live job is writing."""
    ds = sorted(d for d in glob.glob(os.path.join(QDBM, "runs", mol_id, "attempt_*"))
                if "_stale_" not in d)
    return ds[-1] if ds else None


def realised(mol_id):
    """-> (dict|None, note). None with a note when there is nothing live to read."""
    d = current_attempt(mol_id)
    if not d:
        return None, "no attempt directory"
    out = os.path.join(d, mol_id + ".out")
    if not os.path.exists(out):
        # The defining PENDING case: resubmitted, not yet started. Falling back
        # to an older attempt here is what produced three false MISMATCHes.
        return None, "PENDING (%s has no output yet)" % os.path.basename(d)
    hits = IRREP_RE.findall(open(out, errors="replace").read())
    if not hits:
        return None, "setup not reached yet in %s" % os.path.basename(d)
    return {k.strip().lower(): int(v) for k, v in hits if int(v)}, os.path.basename(d)


def queued():
    user = os.environ.get("USER", "")
    try:
        r = subprocess.run(["squeue", "-u", user, "-h", "-o", "%j"],
                           capture_output=True, text=True, timeout=60)
    except Exception:                                          # noqa: BLE001
        return []
    return sorted(set(r.stdout.split()))


def main(argv):
    spec = {r["mol_id"]: r for r in
            csv.DictReader(open(os.path.join(QDBM, "logs", "spec_index.csv")))}
    ids = [a for a in argv[1:] if not a.startswith("-")] or queued()
    ok = bad = pend = 0
    for m in ids:
        if m not in spec:
            continue
        got, note = realised(m)
        if got is None:
            pend += 1
            print("   %-16s -- %s" % (m, note))
            continue
        want = want_of(spec[m])
        if got == want:
            ok += 1
            print("   %-16s MATCH     (%s)" % (m, note))
        else:
            bad += 1
            print("   %-16s MISMATCH  (%s)" % (m, note))
            print("   %-16s   got  %s" % ("", got))
            print("   %-16s   want %s" % ("", want))
    print("   --- MATCH=%d MISMATCH=%d pending=%d" % (ok, bad, pend))
    return 1 if bad else 0


def self_test():
    """The PENDING case must NOT fall back to an older attempt (S87e)."""
    fails = 0
    # any spec whose newest attempt lacks an .out should report PENDING, never a verdict
    checked = 0
    for d in sorted(glob.glob(os.path.join(QDBM, "runs", "*"))):
        m = os.path.basename(d)
        cur = current_attempt(m)
        if not cur or os.path.exists(os.path.join(cur, m + ".out")):
            continue
        checked += 1
        got, note = realised(m)
        if got is not None or "PENDING" not in note:
            print("FAIL %s: newest attempt has no output but got %r / %r" % (m, got, note))
            fails += 1
    print("   (checked %d spec(s) with an unstarted newest attempt)" % checked)
    print("self-test: %s" % ("all checks pass" if not fails else "%d FAILURES" % fails))
    return fails


if __name__ == "__main__":
    sys.exit(self_test() if "--self-test" in sys.argv else main(sys.argv))
