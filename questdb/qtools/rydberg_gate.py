#!/usr/bin/env python3
"""Rule G's verification gate, applied to every spec with a Rydberg reference.

CLAUDE.md: "A run only produced a Rydberg state if some state's dominant CI
configuration actually occupies one of the added orbitals -- expect this to catch
roughly half of runs that converge cleanly under this rule and produce nothing
anyway." And the gate needs BOTH halves: occupying an added orbital is necessary
but not sufficient, because an extended window can pick up an ordinary valence
orbital purely because the range grew. So the occupied orbital must ALSO be
diffuse.

Diffuseness is measured the way rule G specifies -- smallest Gaussian exponent
per (atom, angular momentum), read from a molden file -- never by basis-function
index, which over-reports badly in an augmented basis.

Two outcomes are distinguished, because they mean different things:

    NO_ACCEPTOR   no active orbital is diffuse -> the state cannot form at all.
                  Measured on ketene__s02 and ketene__s06, both recorded
                  not_computed: window max 0.32-0.33 while the diffuse orbitals
                  sat just outside at 0.82-0.97.
    NOT_OCCUPIED  the space HAS a diffuse orbital but no root populates it, so
                  the window returned valence states instead.

A spec that passes carries a diffuse orbital AND a root that occupies it --
e.g. ketene__s01, whose acceptor is diffuse 0.939 at occupation 0.500.

The molden conversion is cached next to the output, so re-runs are cheap.

Usage:
    python qtools/rydberg_gate.py <mol_id> [...]
    python qtools/rydberg_gate.py --audit [N]
    python qtools/rydberg_gate.py --self-test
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
import diffuseness as DF  # noqa: E402

ORCA_2MKL = ("/home/x-changlee/codes/orca_6_1_0_linux_x86-64_shared_openmpi418/"
             "orca_2mkl")
# A Rydberg orbital in a state label appears INSIDE the character parentheses --
# "(pi,3s)", "(n->3pz)", "(sigma,4s)" -- never as the leading multiplicity digit.
# A bare /3s|3p|4s|4p/ search reads the "4S" of "4Sigma+(pi,pi*)" and the "4P" of
# "4Pi(sigma,pi)" as orbitals, which flagged four ordinary QUARTET valence states
# as Rydberg. Requiring a separator before the digit removes them; requiring the
# match inside parentheses removes the rest.
# `\b` after the shell letter is wrong: "3pz" has a subscript, so the boundary
# never matches and 1B2(n,3pz) reads as non-Rydberg. Allow the subscript.
RYDBERG_LABEL_RE = re.compile(r"[(,\s>_-]\s*[34][spd][a-z0-9]*", re.I)


def label_is_rydberg(label):
    """True when a Rydberg orbital is named in the CHARACTER parentheses."""
    if re.search(r"rydberg", label or "", re.I):
        return True
    m = re.search(r"\(([^)]*)\)", label or "")
    return bool(RYDBERG_LABEL_RE.search("(" + m.group(1) + ")")) if m else False
# An active orbital counts as diffuse at or above this. Rule G reports the two
# classes separating by an order of magnitude -- valence well under 0.1, Rydberg
# 0.8-1.0 -- so anything in between is a genuinely mixed state, not a threshold
# call. 0.50 sits in that empty middle.
DIFFUSE_MIN = 0.50


def _latest_out(mol_id):
    outs = [o for o in sorted(glob.glob(os.path.join(QDBM, "runs", mol_id,
                                                     "attempt_*", "*.out")))
            if "_stale_" not in o]
    return outs[-1] if outs else None


def _molden(out_path):
    """Molden file for this run, converting once and caching."""
    d = os.path.dirname(out_path)
    base = os.path.basename(out_path)[:-4]
    m = os.path.join(d, base + ".molden.input")
    if os.path.exists(m):
        return m
    if not os.path.exists(os.path.join(d, base + ".gbw")):
        return None
    try:
        subprocess.run([ORCA_2MKL, base, "-molden"], cwd=d, capture_output=True,
                       timeout=300)
    except Exception:                                          # noqa: BLE001
        return None
    return m if os.path.exists(m) else None


def active_range(text):
    m = None
    for m in re.finditer(r"Active\s+(\d+)\s+-\s+(\d+)", text):
        pass
    return (int(m.group(1)), int(m.group(2))) if m else (None, None)


def diffuse_map(mol_id):
    """-> (lo, hi, {mo: diffuse_weight}) for the active window, or (None,None,{})."""
    p = _latest_out(mol_id)
    if not p:
        return None, None, {}
    t = open(p, errors="replace").read()
    lo, hi = active_range(t)
    if lo is None:
        return None, None, {}
    m = _molden(p)
    if not m:
        return lo, hi, {}
    out = subprocess.run([sys.executable, os.path.join(QDBM, "qtools",
                                                       "diffuseness.py"), m],
                         capture_output=True, text=True).stdout
    w = {}
    for ln in out.splitlines():
        g = re.match(r"\s*(\d+)\s+\S+\s+([\d.]+)\s+(-?[\d.]+)\s+([\d.]+)", ln)
        if g:
            w[int(g.group(1))] = float(g.group(4))
    return lo, hi, w


def occupied_indices(mol_id):
    """-> active-window POSITIONS occupied in some root's dominant configuration
    but not in the GLOBAL ground's.

    Must span EVERY `CAS-SCF STATES FOR BLOCK` section, not just the last one.
    A Rydberg target routinely sits in a different block from the ground -- an
    irrep or multiplicity block of its own -- so an `rfind` on the last block
    misses it entirely and reports the acceptor as unpopulated. Caught by the
    self-test on ketene__s01, whose acceptor is diffuse 0.939 at occupation
    0.500 and lives in the B1 block while the ground is in A1. The ground
    configuration is likewise the one belonging to the globally LOWEST root,
    not to each block's own root 0.
    """
    p = _latest_out(mol_id)
    if not p:
        return set()
    t = open(p, errors="replace").read()
    per = []
    for m in re.finditer(r"CAS-SCF STATES FOR BLOCK", t):
        nxt = t.find("CAS-SCF STATES FOR BLOCK", m.end())
        seg = t[m.end(): nxt if nxt > 0 else m.end() + 20000]
        cur, e, best = None, None, None
        for ln in seg.splitlines():
            r = re.match(r"\s*ROOT\s+(\d+):\s+E=\s*(-?[\d.]+)", ln)
            if r:
                if cur is not None and best:
                    per.append((e, best[1]))
                cur, e, best = int(r.group(1)), float(r.group(2)), None
                continue
            g = re.match(r"\s*([\d.]+)\s+\[\s*\d+\]:\s*(\d+)", ln)
            if g and cur is not None:
                wt = float(g.group(1))
                if best is None or wt > best[0]:
                    best = (wt, g.group(2))
        if cur is not None and best:
            per.append((e, best[1]))
    if not per:
        return set()
    ground = min(per, key=lambda x: x[0])[1]
    out = set()
    for _e, c in per:
        if len(c) != len(ground):
            continue
        for j, (x, y) in enumerate(zip(c, ground)):
            if int(x) > int(y):
                out.add(j)
    return out


def gate(mol_id):
    """-> (verdict, detail)."""
    lo, hi, w = diffuse_map(mol_id)
    if lo is None:
        return "NO_OUTPUT", ""
    if not w:
        return "NO_MOLDEN", ""
    act = {k: v for k, v in w.items() if lo <= k <= hi}
    if not act:
        return "NO_MOLDEN", ""
    diffuse = {k for k, v in act.items() if v >= DIFFUSE_MIN}
    mx = max(act.values())
    if not diffuse:
        return "NO_ACCEPTOR", "max diffuse weight in window %.3f" % mx
    occ = {lo + j for j in occupied_indices(mol_id)}
    hit = diffuse & occ
    if not hit:
        return "NOT_OCCUPIED", ("diffuse MOs %s present, none populated by any root"
                                % sorted(diffuse))
    return "OK", ("diffuse MOs %s, occupied %s (max weight %.3f)"
                  % (sorted(diffuse), sorted(hit), mx))


def main(argv):
    args = [a for a in argv[1:] if not a.startswith("-")]
    if "--audit" in argv:
        limit = int(args[0]) if args else 10**9
        rows = list(csv.DictReader(open(os.path.join(QDBM, "logs",
                                                     "benchmark_results.csv"))))
        seen, tally = [], {}
        for r in rows:
            lab = r["state_label"] or ""
            if not label_is_rydberg(lab):
                continue
            if not r["residual_vs_questdb"].strip():
                continue
            if r["mol_id"] in [s[0] for s in seen]:
                continue
            v, d = gate(r["mol_id"])
            tally[v] = tally.get(v, 0) + 1
            seen.append((r["mol_id"], v, d, lab))
            print("   %-24s %-14s %s" % (r["mol_id"], v, d[:60]))
            if len(seen) >= limit:
                break
        print("   --- %s" % ", ".join("%s=%d" % kv for kv in sorted(tally.items())))
        return 0
    for mid in args:
        v, d = gate(mid)
        print("   %-24s %-14s %s" % (mid, v, d))
    return 0


def self_test():
    """Known-pass and known-fail, both established by hand earlier in this sweep."""
    fails = 0
    v, d = gate("ketene__s01")          # acceptor diffuse 0.939 at occ 0.500
    if v != "OK":
        print("FAIL ketene__s01 should PASS the gate, got %s (%s)" % (v, d)); fails += 1
    v, d = gate("ketene__s02")          # window all valence, diffuse orbitals outside
    if v != "NO_ACCEPTOR":
        print("FAIL ketene__s02 should be NO_ACCEPTOR, got %s (%s)" % (v, d)); fails += 1
    print("self-test: %s" % ("all checks pass" if not fails else "%d FAILURES" % fails))
    return fails


if __name__ == "__main__":
    sys.exit(self_test() if "--self-test" in sys.argv else main(sys.argv))
