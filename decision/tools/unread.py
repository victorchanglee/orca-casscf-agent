"""List finished runs whose result has NOT yet been read into verdict.md.

Replaces the hand-typed `find -newermt "<date>"` this sweep had been using every
cycle. That form has a silent failure mode identical to the one audit_verdicts.py
was fixed for: the cutoff is a literal date, so it goes stale the moment a cycle
passes, and it then reports molecules that were read days ago as "unread". On
2026-08-31 it returned five such molecules, all five already fully recorded in
results.csv -- a false backlog, which is the expensive direction: TASK.md's resume
rule caps unread results at four, so a false positive can stall real work.

DERIVED, never hardcoded: a result is unread iff its JOB_FINISHED sentinel is
NEWER than the molecule's verdict.md. Reading a result always appends to
verdict.md (log_decision.py writes it before the CSV row), so verdict.md's mtime
is the time of the last read. No date is typed anywhere.

Known limitation, stated rather than papered over: this detects "was anything
written after this job landed", not "was THIS job's result the thing written". A
molecule with two attempts finishing between two reads would show only the newer
as unread. That is why the attempt list is printed per molecule -- so the case is
visible rather than assumed away.

Usage:
  python tools/unread.py            # runs + probes
  python tools/unread.py --self-test
"""
from __future__ import annotations

import os
import sys

BASE = "/anvil/projects/x-phy250069/Claude/decision"


def verdict_mtime(base, mol_id):
    """mtime of the molecule's verdict.md, or None if it has never been written.

    None means 'never read' -- every finished attempt is then unread, which is the
    correct and conservative reading for a molecule that has run but never been
    judged.
    """
    p = os.path.join(base, "runs", mol_id, "verdict.md")
    return os.path.getmtime(p) if os.path.exists(p) else None


def unread_runs(base):
    out = []
    rd = os.path.join(base, "runs")
    if not os.path.isdir(rd):
        return out
    for mol in sorted(os.listdir(rd)):
        vt = verdict_mtime(base, mol)
        late = []
        md = os.path.join(rd, mol)
        if not os.path.isdir(md):
            continue
        for att in sorted(os.listdir(md)):
            s = os.path.join(md, att, "JOB_FINISHED")
            if os.path.exists(s) and (vt is None or os.path.getmtime(s) > vt):
                late.append(att)
        if late:
            out.append((mol, late))
    return out


def unread_probes(base, kinds=("mcrpa", "hf_ref", "mp2nat")):
    """A probe belongs to a molecule, but probe dir names and spec dir names are
    decorated at BOTH ends, so neither is a prefix of the other:

        mcrpa/oxalyl_fluoride_rpa_unreadable   <- probe, disposition suffix
        mcrpa/ScF_m3 (hf_ref)                  <- probe, multiplicity suffix
        runs/oxalyl_fluoride__s01              <- spec,  variant suffix

    Matching the probe name against specs directly reported all sixteen decorated
    probes as permanently unread. They are not: a retired probe's disposition is
    recorded in its owner's verdict.md, which is exactly what makes it read.

    So strip one trailing `_token` at a time until the remainder names a spec (or a
    spec's bare stem), longest prefix winning. Stopping at the FIRST match is what
    keeps over-stripping from attaching a probe to some shorter unrelated molecule.
    """
    out = []
    rd = os.path.join(base, "runs")
    specs = sorted(os.listdir(rd)) if os.path.isdir(rd) else []

    def owners_of(name):
        stem = name
        while stem:
            own = [m for m in specs if m == stem or m.startswith(stem + "__")]
            if own:
                return own
            if "_" not in stem:
                return []
            stem = stem.rsplit("_", 1)[0]
        return []

    for kind in kinds:
        kd = os.path.join(base, kind)
        if not os.path.isdir(kd):
            continue
        for mol in sorted(os.listdir(kd)):
            s = os.path.join(kd, mol, "JOB_FINISHED")
            if not os.path.exists(s):
                continue
            st = os.path.getmtime(s)
            mts = [t for t in (verdict_mtime(base, m) for m in owners_of(mol)) if t is not None]
            if not mts or max(mts) < st:
                out.append((kind, mol))
    return out


def main():
    runs, probes = unread_runs(BASE), unread_probes(BASE)
    print(f"unread run results: {len(runs)}")
    for mol, atts in runs:
        print(f"  !! {mol}: {', '.join(atts)}")
    print(f"unread probes: {len(probes)}")
    for kind, mol in probes:
        print(f"  !! {kind}/{mol}")
    if len(runs) > 4:
        print(f"\nRESUME RULE BREACH: {len(runs)} molecules hold an unread result (cap is 4).")
    return 1 if (runs or probes) else 0


def _self_test():
    import tempfile
    import time
    b = tempfile.mkdtemp()

    def touch(p, t):
        os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, "w").write("x")
        os.utime(p, (t, t))

    now = time.time()
    # known-READ: job landed, verdict written afterwards
    touch(f"{b}/runs/read_mol/attempt_01/JOB_FINISHED", now - 100)
    touch(f"{b}/runs/read_mol/verdict.md", now - 50)
    # known-UNREAD: job landed after the last verdict entry
    touch(f"{b}/runs/new_mol/attempt_02/JOB_FINISHED", now - 10)
    touch(f"{b}/runs/new_mol/verdict.md", now - 900)
    # known-UNREAD: has run, never judged at all (no verdict.md)
    touch(f"{b}/runs/never_mol/attempt_01/JOB_FINISHED", now - 10)
    # known-RUNNING: no sentinel -> must not appear
    os.makedirs(f"{b}/runs/running_mol/attempt_01", exist_ok=True)
    touch(f"{b}/runs/running_mol/verdict.md", now - 900)

    got = dict(unread_runs(b))
    checks = [
        ("known-READ: verdict newer than sentinel -> not listed", "read_mol" not in got),
        ("known-UNREAD: sentinel newer than verdict -> listed", got.get("new_mol") == ["attempt_02"]),
        ("known-UNREAD: no verdict.md at all -> listed", got.get("never_mol") == ["attempt_01"]),
        ("known-RUNNING: no sentinel -> not listed", "running_mol" not in got),
    ]

    # probes: suffix ownership is the trap this tool exists to avoid
    touch(f"{b}/mcrpa/oxalyl_fluoride/JOB_FINISHED", now - 100)
    touch(f"{b}/runs/oxalyl_fluoride__s01/verdict.md", now - 50)
    touch(f"{b}/mcrpa/ScS/JOB_FINISHED", now - 10)
    touch(f"{b}/runs/ScS/verdict.md", now - 900)
    # decorated probe dirs -- the sixteen false alarms this matcher was rewritten for
    touch(f"{b}/mcrpa/oxalyl_fluoride_rpa_unreadable/JOB_FINISHED", now - 100)
    touch(f"{b}/hf_ref/ScF_m3/JOB_FINISHED", now - 100)
    touch(f"{b}/runs/ScF/verdict.md", now - 50)
    # over-stripping guard: must NOT be adopted by the shorter, unrelated `ScF`
    touch(f"{b}/mcrpa/ScF_dimer_probe/JOB_FINISHED", now - 10)
    touch(f"{b}/runs/ScF_dimer/verdict.md", now - 900)
    p = unread_probes(b)
    checks += [
        ("known-READ: suffixed spec's verdict counts for a bare probe dir",
         ("mcrpa", "oxalyl_fluoride") not in p),
        ("known-UNREAD: probe newer than its spec's verdict -> listed",
         ("mcrpa", "ScS") in p),
        ("known-READ: disposition-suffixed probe resolves to its owner",
         ("mcrpa", "oxalyl_fluoride_rpa_unreadable") not in p),
        ("known-READ: multiplicity-suffixed hf_ref resolves to its owner",
         ("hf_ref", "ScF_m3") not in p),
        ("known-UNREAD: longest-prefix wins, not the shorter unrelated spec",
         ("mcrpa", "ScF_dimer_probe") in p),
    ]
    for n, c in checks:
        print(f"  {'ok  ' if c else 'FAIL'} {n}")
    ok = all(c for _, c in checks)
    print("SELF-TEST", "PASSED" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(_self_test() if sys.argv[1:2] == ["--self-test"] else main())
