#!/usr/bin/env python3
"""Does a spec's verdict.md carry an acceptance condition covering attempt N?

WHY THIS EXISTS AS A FILE. The hourly audit's in-flight check was an inline
regex that keyed on the literal string `ACCEPTANCE CONDITION` inside an entry
whose `**attempt:**` field equalled the attempt in question. That is one
writer's house style. The ascending agent writes `ACCEPTANCE, COMMITTED BEFORE
THE RESULT.` and puts it in the entry for the PREVIOUS attempt -- forward
looking, which is the practice the audit actually wants -- so every one of
their in-flight specs read as MISSING. Two did, on 2026-09-04. Earlier audits
reported MISSING 0 only because none of their specs happened to be in flight.

That is TASK.md's named failure mode in its exact form: a classifier validated
on self-invented cases, blind to real strings written by someone else. It is
recorded here as a file with its fixtures so the next person to touch it has to
keep both writers passing.

THREE SHAPES, all legitimate:
  (a) the ACCEPTANCE block sits in the entry labelled with that attempt;
  (b) the block names the attempt explicitly ("ACCEPTANCE CONDITION FOR ATTEMPT 5");
  (c) the block sits in the LATEST entry, labelled attempt-1 -- written forward,
      before the next job ran.

Usage:
    python qtools/has_acceptance.py <mol_id> [attempt]      # attempt from state.json if omitted
    python qtools/has_acceptance.py --self-test
"""
from __future__ import annotations
import json, os, re, sys

QDBM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HEAD = re.compile(r"^\s*ACCEPTANCE\b", re.I | re.M)


def _entries(txt):
    parts = re.split(r"\n## (\d{4}-\d{2}-\d{2}T[\d:]+)\n", txt)
    return [(parts[i], parts[i + 1]) for i in range(1, len(parts), 2)]


def has_condition(mol_id, att):
    """-> a string naming which shape matched, or None."""
    p = os.path.join(QDBM, "runs", mol_id, "verdict.md")
    if not os.path.exists(p):
        return None
    txt = open(p, errors="replace").read()
    if re.search(r"ACCEPTANCE[^\n]{0,60}\bATTEMPT %d\b" % att, txt, re.I):
        return "(b) names attempt %d" % att
    es = _entries(txt)
    for _ts, b in es:
        am = re.search(r"\*\*attempt:\*\* *(\d+)", b)
        if am and int(am.group(1)) == att and HEAD.search(b):
            return "(a) in the attempt-%d entry" % att
    if es:
        _ts, b = es[-1]
        am = re.search(r"\*\*attempt:\*\* *(\d+)", b)
        if HEAD.search(b) and am and int(am.group(1)) == att - 1:
            return "(c) forward, in the attempt-%d entry" % (att - 1)
    return None


def self_test():
    """Fixtures from BOTH writers. A change that breaks either is a regression."""
    cases = [("pyrrole__s02", 5, True, "mine: 'ACCEPTANCE CONDITION FOR ATTEMPT 5'"),
             ("tetrazine__s03", 2, True, "mine"),
             ("isobutene__s02", 2, True, "ascending agent: forward, attempt-1 entry"),
             ("ketene__s06", 2, True, "ascending agent: forward"),
             ("pyrrole__s02", 9, False, "known-fail: attempt that does not exist"),
             ("tetrazine__s03", 7, False, "known-fail")]
    fails = 0
    for mol, att, exp, why in cases:
        if not os.path.exists(os.path.join(QDBM, "runs", mol, "verdict.md")):
            print("  SKIP %s (verdict gone; fixture stale)" % mol)
            continue
        got = has_condition(mol, att) is not None
        if got != exp:
            print("  FAIL %-16s att %-2d expected %s got %s -- %s" % (mol, att, exp, got, why))
            fails += 1
    print("has_acceptance self-test: %s" % ("all checks pass" if not fails else "%d FAILURES" % fails))
    return fails


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        sys.exit(self_test())
    a = [x for x in sys.argv[1:] if not x.startswith("-")]
    for mol in a[:1] or []:
        att = int(a[1]) if len(a) > 1 else json.load(
            open(os.path.join(QDBM, "runs", mol, "state.json"))).get("attempt")
        r = has_condition(mol, att)
        print("%-22s attempt %-3s %s" % (mol, att, r or "NO ACCEPTANCE CONDITION"))
