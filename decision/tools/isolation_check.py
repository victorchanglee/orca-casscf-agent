"""Scan every artefact this arm WRITES for anything traceable to the reference benchmark.

Two isolation guards already exist and neither does this job:
  * `propose_safe.py` guards the INPUT side -- it refuses literature.csv rows whose DOI
    traces to the benchmark.
  * `health.py` guards JOB OWNERSHIP -- it labels squeue rows belonging to other arms.

Nothing checked the OUTPUT side: that no benchmark-derived path, filename or field has
crept into the sidecars, verdicts, logs or tooling this arm produces.

WHY THIS IS A TOOL AND NOT A GREP. It was a hand-typed grep for many cycles, and the
path list drifted: it covered `molecules/*.json logs/*.csv runs/*/state.json` and had
silently stopped covering `logs/*.md`, `tools/*.py` and `runs/*/verdict.md`. The result
was reported as "isolation clean" every cycle, which was true of what it scanned and
narrower than what it claimed. TASK.md's own warning is exact: never treat an empty
grep as an answer without confirming the search path. A fixed path list in a file
cannot drift the way a retyped command can.

The scan is DELIBERATELY NOT self-clearing. Known-benign hits are printed in full every
run rather than filtered out, because a filter is where a real leak would hide. What is
checked is that the per-file hit COUNT matches the recorded baseline: a new hit in an
already-explained file still changes the count and still flags.

  python tools/isolation_check.py
  python tools/isolation_check.py --self-test
"""
from __future__ import annotations

import os
import re
import subprocess
import sys

BASE = "/anvil/projects/x-phy250069/Claude/decision"

# Every path this arm writes to. Extend deliberately; never narrow.
SCAN = ["molecules/", "logs/", "tools/", "runs/*/state.json", "runs/*/verdict.md"]

# Names of the out-of-bounds sources, per TASK.md's Isolation section.
PATTERNS = ["cas_docx", "quest_json", "questdb_replication", "reference_table",
            "TBE_AVTZ", "baseline/benchmark", "energies/sc_nevpt2", "scored_states",
            "blind_scored", "decision_scored", "questdb/molecules", "questdb/runs"]

# Files with hits that have been individually READ and explained, and how many hits each
# holds. A count that GROWS means something new landed in an explained file -- still a flag.
# Compiled bytecode mirrors its .py and is not an artefact anyone reads.
SKIP_DIRS = ("__pycache__", ".ipynb_checkpoints")

BASELINE = {
    # cyanogen_1's documented REFUSAL of literature row [W7128057212-ao], whose own fields
    # say its active spaces come "from the benchmark tables". The refusal names the source
    # in order to justify rejecting it; that is isolation working, not a leak.
    "molecules/cyanogen_1.json": 1,
    "runs/cyanogen_1/verdict.md": 1,
    "logs/decisions.csv": 1,
    # This checker's own prose, and the audit note describing a previous isolation scan.
    "logs/results_label_ambiguity.md": 1,
    # A SECOND documented refusal, identical in shape: literature row [W7128057212-e] is an
    # exact name+formula match for cyclopropene whose active_space_protocol says its spaces come
    # "FROM THE BENCHMARK TABLES". Refused, and the refusal names the source to justify itself.
    "molecules/cyclopropene.json": 1,
    "runs/cyclopropene/verdict.md": 1,
    # The denylist propose_safe.py reads. Its entire job is to NAME benchmark-traceable rows so
    # they can be refused; the hit is a header comment explaining that purpose.
    "logs/benchmark_traceable_entry_ids.txt": 1,
    # health.py's ownership guard must NAME a foreign path to test that it rejects one --
    # `questdb/runs/ch2n__s07` is its known-FOREIGN self-test fixture. Reading the workdir
    # STRING from squeue is not reading anything inside those directories.
    "tools/health.py": 5,
    "tools/isolation_check.py": None,      # None = self-reference, not counted
}


def hits(base=BASE, scan=SCAN, patterns=PATTERNS):
    """-> {relpath: [(lineno, pattern, line)]} for every match under the scan roots."""
    pat = re.compile("|".join(re.escape(p) for p in patterns))
    found = {}
    files = []
    for entry in scan:
        if entry.endswith("/"):
            for root, dirs, names in os.walk(os.path.join(base, entry)):
                dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
                files += [os.path.join(root, n) for n in names]
        else:
            files += subprocess.run(["bash", "-lc", f"ls {base}/{entry} 2>/dev/null"],
                                    capture_output=True, text=True).stdout.split()
    for f in files:
        try:
            with open(f, errors="replace") as fh:
                for i, line in enumerate(fh, 1):
                    m = pat.search(line)
                    if m:
                        found.setdefault(os.path.relpath(f, base), []).append(
                            (i, m.group(0), line.strip()[:110]))
        except (IsADirectoryError, PermissionError, OSError):
            continue
    return found


def verdict(found, baseline=BASELINE):
    """-> (unexplained, grown) file lists. Pure, so it can be self-tested."""
    unexplained, grown = [], []
    for f, hs in sorted(found.items()):
        if f not in baseline:
            unexplained.append(f)
        elif baseline[f] is not None and len(hs) > baseline[f]:
            grown.append((f, len(hs), baseline[f]))
    return unexplained, grown


def _self_test():
    ok = True
    fake = {"molecules/cyanogen_1.json": [(1, "cas_docx", "x")],
            "logs/brand_new_leak.md": [(9, "TBE_AVTZ", "y")]}
    u, g = verdict(fake)
    c = (u == ["logs/brand_new_leak.md"] and not g)
    ok &= c
    print(f"  {'ok  ' if c else 'FAIL'} known-FAIL: a hit in an UNLISTED file is unexplained")
    grown_case = {"molecules/cyanogen_1.json": [(1, "cas_docx", "x"), (2, "TBE_AVTZ", "z")]}
    u, g = verdict(grown_case)
    c = (not u and g and g[0][1] == 2)
    ok &= c
    print(f"  {'ok  ' if c else 'FAIL'} known-FAIL: an EXTRA hit in an explained file still flags")
    u, g = verdict({"molecules/cyanogen_1.json": [(1, "cas_docx", "x")]})
    c = (not u and not g)
    ok &= c
    print(f"  {'ok  ' if c else 'FAIL'} known-PASS: the explained record alone is clean")
    u, g = verdict({"tools/isolation_check.py": [(i, "cas_docx", "x") for i in range(40)]})
    c = (not u and not g)
    ok &= c
    print(f"  {'ok  ' if c else 'FAIL'} known-PASS: this file's own prose never flags")
    print("SELF-TEST PASSED" if ok else "SELF-TEST FAILED")
    return ok


if __name__ == "__main__":
    if sys.argv[1:2] == ["--self-test"]:
        sys.exit(0 if _self_test() else 1)
    found = hits()
    n = sum(len(v) for v in found.values())
    print(f"isolation scan: {len(found)} file(s), {n} hit(s), over {len(SCAN)} roots")
    for f, hs in sorted(found.items()):
        tag = "explained" if f in BASELINE else "*** UNEXPLAINED ***"
        print(f"  {f}  [{len(hs)} hit(s), {tag}]")
        for i, p, line in hs[:3]:
            print(f"      {i}: {p} -- {line}")
    u, g = verdict(found)
    print(f"\n  unexplained files : {len(u)} {u}")
    print(f"  grown beyond baseline: {len(g)} {g}")
    sys.exit(1 if (u or g) else 0)
