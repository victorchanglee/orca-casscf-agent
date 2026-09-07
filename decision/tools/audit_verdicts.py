"""Audit that every molecule with a decisions.csv row on DAY also has a
verdict.md entry stamped that DAY.

TASK.md asks for this audit; it was impossible until log_decision.py began
stamping verdict.md as well as the CSV (both now carry the same `ts`). So the
audit is only meaningful for entries written AFTER that fix -- earlier entries
have no stamp and are covered instead by the helper's structural guarantee
(verdict.md is written first, or the CSV row is never reached).

Validated against one known-pass and one known-fail case before use, per
CLAUDE.md -- the rule an earlier ad-hoc version of this check ignored, and it
reported 49 false gaps as a result.
"""
import csv, os, sys
from collections import defaultdict

STAMP = "_logged "

def has_entry(verdict_path, day):
    if not os.path.exists(verdict_path):
        return False
    with open(verdict_path, errors="replace") as f:
        return any(l.startswith(STAMP) and day in l for l in f)

def first_stamp(base):
    """Earliest `_logged` stamp anywhere -- i.e. when log_decision.py began writing them.

    DERIVED, never hardcoded: a literal cutoff date would silently go stale and start
    excusing real gaps. Before this instant the stamp does not exist, so the audit
    CANNOT check those molecules; reporting them as "lacking an entry" is a false
    alarm, and 44 standing false alarms train you to ignore the one real one. They are
    covered instead by the helper's structural guarantee (verdict.md is written first,
    or the CSV row is never reached).
    """
    best = None
    for d in sorted(os.listdir(os.path.join(base, "runs"))):
        p = os.path.join(base, "runs", d, "verdict.md")
        if not os.path.exists(p):
            continue
        with open(p, errors="replace") as f:
            for l in f:
                if l.startswith(STAMP):
                    ts = l[len(STAMP):].split(" ")[0].strip()
                    if best is None or ts < best:
                        best = ts
    return best

def audit(base, day):
    rows, latest = defaultdict(int), {}
    with open(os.path.join(base, "logs/decisions.csv")) as f:
        for r in csv.DictReader(f):
            ts = r.get("timestamp") or ""
            if ts.startswith(day):
                rows[r["mol_id"]] += 1
                latest[r["mol_id"]] = max(latest.get(r["mol_id"], ""), ts)
    cutoff = first_stamp(base)
    missing, unverifiable = [], []
    for m in sorted(rows):
        # `__process` is a deliberate NON-MOLECULE key (documented in logs/README.md):
        # decisions.csv carries it for decisions about the process itself -- a tool
        # defect, an audit -- which by definition have no runs/<mol_id>/verdict.md to
        # be stamped in. Flagging it makes this audit emit one standing false alarm on
        # every cycle that logs process work, and this arm's own recorded lesson is
        # that standing false alarms are how a real one gets ignored. Excluded by name
        # rather than by "does the directory exist", because the latter would ALSO
        # excuse a genuine typo'd mol_id, which is exactly the thing worth catching.
        if m == "__process":
            continue
        if has_entry(os.path.join(base, "runs", m, "verdict.md"), day):
            continue
        # Judged on the molecule's LATEST row: if it decided again after stamping
        # began and still has no stamp, that is a genuine gap, not a legacy one.
        (unverifiable if cutoff and latest[m] < cutoff else missing).append(m)
    return rows, missing, unverifiable, cutoff

if __name__ == "__main__":
    if sys.argv[1:2] == ["--self-test"]:
        import tempfile
        d = tempfile.mkdtemp()
        ok_p = os.path.join(d, "pass.md"); bad_p = os.path.join(d, "fail.md")
        open(ok_p, "w").write("\n_logged 2026-08-30T14:52:27-04:00 · attempt 0_\n\n# Attempt 00\n")
        open(bad_p, "w").write("\n# Attempt 00 — no stamp at all\n")
        c1 = has_entry(ok_p, "2026-08-30") is True
        c2 = has_entry(bad_p, "2026-08-30") is False
        c3 = has_entry(ok_p, "2026-08-29") is False   # right stamp, wrong day
        c4 = has_entry(os.path.join(d, "nope.md"), "2026-08-30") is False
        for n, c in [("known-PASS: stamped entry found", c1),
                     ("known-FAIL: unstamped entry flagged", c2),
                     ("known-FAIL: stamped but wrong day flagged", c3),
                     ("known-FAIL: missing file flagged", c4)]:
            print(f"  {'ok  ' if c else 'FAIL'} {n}")
        # --- the legacy/genuine SPLIT, which is what the output now turns on ---
        # Three molecules, one of each kind, in a throwaway tree:
        #   old  : decided BEFORE stamping began, unstamped -> unverifiable, NOT a gap
        #   new  : decided AFTER  stamping began, unstamped -> GENUINE GAP
        #   good : decided after, stamped                   -> clean
        b = tempfile.mkdtemp()
        os.makedirs(os.path.join(b, "logs"))
        for m in ("old", "new", "good"):
            os.makedirs(os.path.join(b, "runs", m))
        open(os.path.join(b, "runs/old/verdict.md"), "w").write("# decided before stamping\n")
        open(os.path.join(b, "runs/new/verdict.md"), "w").write("# decided after, never stamped\n")
        open(os.path.join(b, "runs/good/verdict.md"), "w").write(
            "\n_logged 2026-08-30T15:00:00-04:00 · attempt 1_\n\n# ok\n")
        with open(os.path.join(b, "logs/decisions.csv"), "w") as f:
            f.write("timestamp,mol_id,attempt,diagnosis,action,reasoning\n"
                    "2026-08-30T02:10:00-04:00,old,1,d,a,r\n"
                    "2026-08-30T16:00:00-04:00,new,1,d,a,r\n"
                    "2026-08-30T15:00:00-04:00,good,1,d,a,r\n")
        _rows, miss, unver, cut = audit(b, "2026-08-30")
        c5 = cut == "2026-08-30T15:00:00-04:00"
        c6 = miss == ["new"]        # known-FAIL: post-cutoff and unstamped
        c7 = unver == ["old"]       # known-PASS-ish: pre-cutoff, excused not flagged
        c8 = "good" not in miss and "good" not in unver
        for n, c in [("cutoff derived from the earliest stamp, not hardcoded", c5),
                     ("known-FAIL: post-cutoff unstamped molecule IS a genuine gap", c6),
                     ("known-LEGACY: pre-cutoff molecule excused, not flagged", c7),
                     ("known-PASS: stamped molecule appears in neither list", c8)]:
            print(f"  {'ok  ' if c else 'FAIL'} {n}")
        allc = [c1, c2, c3, c4, c5, c6, c7, c8]
        print("SELF-TEST", "PASSED" if all(allc) else "FAILED")
        sys.exit(0 if all(allc) else 1)
    base, day = sys.argv[1], sys.argv[2]
    rows, missing, unverifiable, cutoff = audit(base, day)
    print(f"molecules with a {day} decisions.csv row: {len(rows)}")
    print(f"  stamping began at: {cutoff or 'NEVER -- no stamps found at all'}")
    print(f"  GENUINE GAPS (decided after stamping began, no stamped entry): {len(missing)}")
    for m in missing: print("    !!", m)
    print(f"  unverifiable (last decided before stamping began): {len(unverifiable)}")
    sys.exit(1 if missing else 0)
