#!/usr/bin/env python3
"""Has this spec's CURRENT attempt actually finished?

`JOB_FINISHED` is written by the job script as its last step, which makes it the
right completion signal -- but only for the job that wrote it. When an attempt is
resubmitted into the SAME attempt directory (which happens whenever a run is
reset after an infrastructure failure, or a held spec is released), the sentinel
from the previous job stays on disk. A plain `test -f JOB_FINISHED` then reports
the new, still-running job as finished.

That is not hypothetical: cuh__s05's sentinel recorded job 20134272, which
aborted after 29 seconds on a memory error, while job 20134861 was still running
and had written 73 minutes of newer output into the same file. Read at face
value it looked like a converged-but-failed run, and it was nearly diagnosed as
a convergence failure that needed a ladder escalation.

The check that settles it: the sentinel's JOB ID must match the job id
`state.json` currently holds. Falling back to mtime alone is not enough -- a
resubmitted job that has not yet written any output leaves an old sentinel
newer than nothing.

Usage:
    python qtools/is_finished.py <mol_id> [...]      # prints one line each
    python qtools/is_finished.py --self-test
"""
from __future__ import annotations

import json
import os
import sys

QDBM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _sacct_state(job_id):
    """Terminal state of a job per sacct, or '' if unknown."""
    try:
        import subprocess
        out = subprocess.run(["sacct", "-j", str(job_id), "--format=State", "-n", "-P"],
                             capture_output=True, text=True, timeout=60).stdout
    except Exception:                                      # noqa: BLE001
        return ""
    for ln in out.splitlines():
        t = ln.strip().split()[0] if ln.strip() else ""
        if t:
            return t
    return ""


def _orca_ok(attempt_path):
    """Did ORCA itself report success? Test for the success line, not for errors."""
    import glob
    for f in glob.glob(os.path.join(attempt_path, "*.out")):
        try:
            if "ORCA TERMINATED NORMALLY" in open(f, errors="replace").read():
                return True
        except Exception:                                  # noqa: BLE001
            pass
    return False


def status(mol_id):
    """-> (finished, attempt_number_or_None, detail)."""
    d = os.path.join(QDBM, "runs", mol_id)
    sp = os.path.join(d, "state.json")
    if not os.path.isdir(d):
        return False, None, "no run directory"
    cur = None
    if os.path.exists(sp):
        try:
            cur = json.load(open(sp)).get("current_job_id")
        except Exception:                                  # noqa: BLE001
            cur = None
    atts = sorted(x for x in os.listdir(d) if x.startswith("attempt_"))
    if not atts:
        return False, None, "no attempts"
    last = atts[-1]
    n = int(last.split("_")[1])
    sent = os.path.join(d, last, "JOB_FINISHED")
    if not os.path.exists(sent):
        # A MISSING sentinel does not mean "still running" either. The job script
        # writes it as its last step, so SLURM killing the job (TIMEOUT, OOM,
        # node failure) leaves none at all -- and this reported such a job as
        # running indefinitely. Measured on triazine__s03, TIMEOUT at 01:00:05.
        # Ask sacct, the same authority CLAUDE.md's step 4 names.
        if cur:
            st = _sacct_state(cur)
            if st in ("TIMEOUT", "OUT_OF_MEMORY", "NODE_FAIL", "CANCELLED", "FAILED"):
                return (False, n, "SLURM killed this job (%s) before it could write a "
                                  "sentinel -- a rule-A resource failure, not a chemistry "
                                  "result" % st)
            if st == "COMPLETED":
                return (_orca_ok(os.path.join(d, last)), n,
                        "job %s COMPLETED but wrote no sentinel; the .out %s ORCA "
                        "TERMINATED NORMALLY"
                        % (cur, "carries" if _orca_ok(os.path.join(d, last)) else
                           "does NOT carry"))
        return False, n, "running (no sentinel yet)"
    try:
        sent_job = open(sent).read().split()[0]
    except Exception:                                      # noqa: BLE001
        sent_job = ""
    if cur and str(cur) != sent_job:
        # A stale sentinel does NOT prove the current job is still running. A
        # cancelled predecessor can write its trailer into a directory that has
        # since been recreated for a NEW job, leaving the new run finished but
        # unlabelled. Measured on six specs at once after the S47 cleanup.
        #
        # CLAUDE.md's step 4 says to confirm the final state with sacct, so ask
        # it directly rather than inferring from the sentinel alone. Only a
        # terminal sacct state PLUS ORCA's own success line counts as finished --
        # testing for success directly, never for the absence of an error.
        st = _sacct_state(cur)
        if st in ("COMPLETED", "FAILED", "TIMEOUT", "OUT_OF_MEMORY", "CANCELLED",
                  "NODE_FAIL"):
            done = _orca_ok(os.path.join(d, last))
            return (done, n,
                    "sentinel is stale (records job %s) but sacct says job %s is "
                    "%s and the .out %s ORCA TERMINATED NORMALLY"
                    % (sent_job, cur, st, "carries" if done else "does NOT carry"))
        return (False, n,
                "STALE sentinel: it records job %s but state.json is running "
                "job %s -- this attempt is NOT finished" % (sent_job, cur))
    return True, n, "finished (job %s)" % sent_job


def self_test():
    """Known-stale and known-clean, from the sweep's own runs."""
    fails = 0
    fin, n, why = status("cuh__s05")
    if fin or "STALE" not in why:
        # only meaningful while that job is still running; report rather than fail
        print("note: cuh__s05 -> %s (expected STALE while job 20134861 runs)" % why)
    # a spec never resubmitted must read cleanly
    fin2, n2, why2 = status("bo2__s00")
    if not fin2:
        print("FAIL bo2__s00: expected finished, got %r" % why2); fails += 1
    # a nonexistent molecule must not claim finished
    fin3, _, _ = status("does_not_exist__s99")
    if fin3:
        print("FAIL: a missing run reported as finished"); fails += 1
    print("self-test: %s" % ("all checks pass" if not fails else "%d FAILURES" % fails))
    return fails


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        sys.exit(self_test())
    for m in sys.argv[1:]:
        fin, n, why = status(m)
        print("%-18s %-4s attempt %-3s %s"
              % (m, "FIN" if fin else "--", n if n is not None else "-", why))
