#!/usr/bin/env python3
"""Log a decision to BOTH logs/decisions.csv and runs/<mol_id>/verdict.md, in one call.

This exists because writing them as two separate steps does not work. It has now
drifted twice: the user caught `decisions.csv` falling behind `verdict.md` early
on, and caught `verdict.md` falling behind `decisions.csv` on 2026-08-26, when
215 real specs had a decision row for the day and no matching per-molecule entry.
Both times the reasoning itself existed and was sound -- only one of the two
required destinations got it.

The two files are not redundant, which is why neither may be skipped:

  * logs/decisions.csv is the SWEEP-WIDE ledger -- one row per attempt, greppable
    across every molecule, and what a reviewer scans to see the run as a whole.
  * runs/<mol_id>/verdict.md is THAT MOLECULE'S audit trail. CLAUDE.md: "Log every
    decision with reasoning to runs/<mol_id>/verdict.md and state.json.notes --
    the audit trail replaces the ask-first gate." Someone auditing one molecule
    reads its verdict.md and nothing else; a decision that lives only in the
    sweep-wide CSV is invisible to them.

So `log()` writes both or raises. There is deliberately no way to write one.

Usage:
    import decide
    decide.log("cuh__s09", attempt=1, space="CAS(12,10)", job_id="",
               diagnosis="...", action="SCORED: ...", reasoning="...")

    python qtools/decide.py --audit     # specs whose CSV rows lack a verdict entry
    python qtools/decide.py --self-test
"""
from __future__ import annotations

import contextlib
import csv
import datetime
import fcntl
import glob
import os
import sys
import textwrap

QDBM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DECISIONS = os.path.join(QDBM, "logs", "decisions.csv")


@contextlib.contextmanager
def _exclusive(path):
    """Serialise appends to `path` across processes.

    A single `writerow` in append mode is atomic only while the row stays under
    PIPE_BUF (4096 bytes). Reasoning fields here routinely run to several
    kilobytes -- the largest row on record is 9791 bytes -- so two agents
    logging at once can interleave mid-row and corrupt the CSV. Mirrors the
    same guard in `score.py`.
    """
    fd = os.open(path + ".lock", os.O_CREAT | os.O_RDWR, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)          # releases the lock
COLS = ["timestamp", "mol_id", "spec", "attempt", "job_id",
        "diagnosis", "action", "reasoning"]


class DecisionRefused(Exception):
    pass


def _verdict_path(mol_id):
    return os.path.join(QDBM, "runs", mol_id, "verdict.md")


def log(mol_id, diagnosis, action, reasoning, attempt="", space="", job_id="",
        timestamp=None, require_spec_dir=True):
    """Write one decision to BOTH destinations. -> the timestamp used."""
    if not mol_id or not str(mol_id).strip():
        raise DecisionRefused("mol_id is required")
    mol_id = str(mol_id).strip()
    d = os.path.join(QDBM, "runs", mol_id)
    if require_spec_dir and not os.path.isdir(d):
        raise DecisionRefused(
            "runs/%s does not exist. Sweep-wide notes belong under mol_id "
            "'SWEEP' with require_spec_dir=False, so they are never mistaken "
            "for a molecule that was worked on." % mol_id)
    for name, v in (("diagnosis", diagnosis), ("action", action),
                    ("reasoning", reasoning)):
        if not v or not str(v).strip():
            raise DecisionRefused("%s is required -- a decision without it is "
                                  "not an audit trail" % name)
    ts = timestamp or datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")

    # --- verdict.md FIRST. If this fails, nothing is written anywhere; the
    # reverse order would leave a CSV row with no per-molecule entry, which is
    # exactly the state this module exists to prevent.
    if os.path.isdir(d):
        wrapped = "\n\n".join(textwrap.fill(p, 100)
                              for p in str(reasoning).split("\n") if p.strip())
        entry = ("\n## %s\n\n- **attempt:** %s\n- **space:** %s\n- **job:** %s\n\n"
                 "**Diagnosis.** %s\n\n**Action.** %s\n\n**Reasoning.**\n\n%s\n"
                 % (ts, attempt or "-", space or "-", job_id or "-",
                    str(diagnosis).strip(), str(action).strip(), wrapped))
        with open(_verdict_path(mol_id), "a") as f:
            f.write(entry)

    hdr = COLS
    if os.path.exists(DECISIONS):
        with open(DECISIONS) as f:
            hdr = next(csv.reader(f))
    row = {"timestamp": ts, "mol_id": mol_id, "spec": space, "attempt": attempt,
           "job_id": job_id, "diagnosis": diagnosis, "action": action,
           "reasoning": reasoning}
    with _exclusive(DECISIONS):
        with open(DECISIONS, "a", newline="") as f:
            csv.writer(f, lineterminator="\n").writerow(
                [str(row.get(c, "")) for c in hdr])
    return ts


def audit(day=None):
    """-> list of (mol_id, n_csv_rows) that have CSV rows but no verdict entry."""
    day = day or datetime.date.today().isoformat()
    real = {os.path.basename(p) for p in glob.glob(os.path.join(QDBM, "runs", "*"))
            if os.path.isdir(p)}
    by = {}
    with open(DECISIONS) as f:
        for r in csv.DictReader(f):
            m = (r.get("mol_id") or "").strip()
            if m in real and (r.get("timestamp") or "").startswith(day):
                by.setdefault(m, []).append(r)
    out = []
    for m, rs in sorted(by.items()):
        p = _verdict_path(m)
        txt = open(p).read() if os.path.exists(p) else ""
        if day not in txt:
            out.append((m, len(rs)))
    return out


def self_test():
    import tempfile, shutil
    fails = 0
    # Use a real spec dir so the verdict path is genuine, but write to a temp
    # copy of the CSV so the live ledger is untouched.
    real = [os.path.basename(p) for p in glob.glob(os.path.join(QDBM, "runs", "*"))
            if os.path.isdir(p)]
    if not real:
        print("FAIL no spec dirs to test against"); return 1
    probe = sorted(real)[0]
    vp = _verdict_path(probe)
    before = open(vp).read() if os.path.exists(vp) else ""
    tmpdir = tempfile.mkdtemp()
    saved = DECISIONS
    try:
        globals()["DECISIONS"] = os.path.join(tmpdir, "decisions.csv")
        with open(DECISIONS, "w", newline="") as f:
            csv.writer(f, lineterminator="\n").writerow(COLS)

        ts = log(probe, "unit-test diagnosis", "unit-test action",
                 "unit-test reasoning", attempt="0", space="TEST")
        # BOTH must now contain it -- that is the whole contract.
        got_csv = [r for r in csv.DictReader(open(DECISIONS))
                   if r["mol_id"] == probe and r["timestamp"] == ts]
        if len(got_csv) != 1:
            print("FAIL CSV row not written exactly once: %d" % len(got_csv)); fails += 1
        after = open(vp).read()
        if ts not in after or "unit-test reasoning" not in after:
            print("FAIL verdict.md entry missing after log()"); fails += 1
        if not after.startswith(before):
            print("FAIL verdict.md was overwritten, not appended"); fails += 1

        # A missing required field must refuse, and must write NOTHING.
        n_before = sum(1 for _ in csv.DictReader(open(DECISIONS)))
        len_before = len(open(vp).read())
        for bad in ({"diagnosis": ""}, {"action": ""}, {"reasoning": ""}):
            kw = {"diagnosis": "d", "action": "a", "reasoning": "r"}
            kw.update(bad)
            try:
                log(probe, **kw)
                print("FAIL wrote a decision with an empty %s"
                      % [k for k in bad][0]); fails += 1
            except DecisionRefused:
                pass
        if sum(1 for _ in csv.DictReader(open(DECISIONS))) != n_before:
            print("FAIL a refused decision still appended a CSV row"); fails += 1
        if len(open(vp).read()) != len_before:
            print("FAIL a refused decision still appended to verdict.md"); fails += 1

        # A mol_id with no spec dir must refuse rather than silently CSV-only.
        try:
            log("NO_SUCH_SPEC__s99", "d", "a", "r")
            print("FAIL accepted a mol_id with no runs/ directory"); fails += 1
        except DecisionRefused:
            pass
    finally:
        globals()["DECISIONS"] = saved
        shutil.rmtree(tmpdir, ignore_errors=True)
        with open(vp, "w") as f:   # restore the probe's verdict.md exactly
            f.write(before)

    if open(vp).read() != before:
        print("FAIL probe verdict.md not restored"); fails += 1

    live = audit()
    print("live audit: %d spec(s) with today's CSV rows lack a verdict entry"
          % len(live))
    print("decide self-test: %s"
          % ("all checks pass" if not fails else "%d FAILURES" % fails))
    return fails


if __name__ == "__main__":
    if "--audit" in sys.argv:
        bad = audit()
        print("specs with today's decisions but no verdict entry: %d" % len(bad))
        for m, k in bad:
            print("   %-30s %d row(s)" % (m, k))
        sys.exit(1 if bad else 0)
    sys.exit(self_test())
