#!/usr/bin/env python3
"""Excitation RANK of every root, from configurations ORCA already printed.

CLAUDE.md requires this on EVERY converged run, not only where a double is
suspected, and gives the reason: nothing else in the ladder can see a missing
double. Rule E's edge tests read boundary NOONs, which a missing double does not
move; rule D evicts on composition, which a double does not offend; and rule H
then signs off on "converged, orbitals sensible, occupations clean".

Measured cost of not running it: nitrous_acid__s01 targets a double, converged
clean on all four readbacks, and its root 3 sat at 8.2025 against a published
8.337 -- a -0.135 residual that reads as an ordinary reproduced_marginal. The
census showed every root in the window differs from the ground by exactly ONE
occupation, so the window held zero rank-2 roots and the target was never
computed (S76).

RANK is the number of orbital occupations that differ between a root's dominant
configuration and the GROUND root's dominant configuration:
    one differing occupation  -> single
    two                       -> double

A root whose weight is spread thin with nothing clearly ahead CANNOT be
classified by rank at all. CLAUDE.md is explicit that this is a poorly defined
active space to be fixed before the state is claimed, so such roots are reported
as `undef` rather than guessed at.

Usage:
    python qtools/rank_census.py <mol_id> [...]
    python qtools/rank_census.py --audit     # every scored spec whose reference is a double
    python qtools/rank_census.py --self-test
"""
from __future__ import annotations

import csv
import glob
import os
import re
import sys
sys.path.insert(0, __import__('os').path.dirname(__import__('os').path.abspath(__file__)))
import is_finished as IF  # noqa: E402

QDBM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# Below this, a root has no dominant configuration and its rank is undefined.
MIN_DOMINANT_WEIGHT = 0.15
# A root counts as carrying DOUBLE character when its summed rank-2 weight
# reaches this. Summing by rank rather than reading the single leading
# configuration is what makes the test survive a strongly mixed state.
#
# MEASURED SEPARATION -- an order of magnitude, not a tuned cut:
#     oxalyl_fluoride__s00 root 1   rank-2 weight 0.930   (double, reproduced to 1 meV)
#     butadiene__s02       root 1   rank-2 weight 0.428   (double, reproduced to 1 meV)
#     nitrous_acid__s01    roots1-3 rank-2 weight 0.039-0.081 (no double; NOT_COMPUTED)
#
# butadiene is why the leading-configuration test alone is not enough: its 2Ag
# state is a genuine double whose LARGEST single term is a rank-1 configuration
# at 0.336, barely ahead of a rank-2 at 0.311. Reading only the leading term
# calls that state a single and would have retracted a correct 0.001 eV
# reproduction.
DOUBLE_CHARACTER_WEIGHT = 0.20


def _latest_out(mol_id):
    outs = [o for o in sorted(glob.glob(os.path.join(QDBM, "runs", mol_id,
                                                     "attempt_*", "*.out")))
            if "_stale_" not in o]
    return outs[-1] if outs else None


def roots(path):
    """-> [(block, root, energy, weight, config)] over every CAS-SCF STATES block.

    Restricted to `CAS-SCF STATES FOR BLOCK` sections: CLAUDE.md warns that
    `ROOT ... E=` lines also appear in the orbital-optimisation log, and pooling
    those puts iterates into the spectrum.
    """
    t = open(path, errors="replace").read()
    out = []
    for bi, m in enumerate(re.finditer(r"CAS-SCF STATES FOR BLOCK", t)):
        nxt = t.find("CAS-SCF STATES FOR BLOCK", m.end())
        seg = t[m.end(): nxt if nxt > 0 else m.end() + 20000]
        cur = None
        best = None
        for ln in seg.splitlines():
            r = re.match(r"\s*ROOT\s+(\d+):\s+E=\s*(-?[\d.]+)", ln)
            if r:
                if cur is not None and best:
                    out.append((bi, cur, energy, best[0], best[1]))
                cur, energy, best = int(r.group(1)), float(r.group(2)), None
                continue
            g = re.match(r"\s*([\d.]+)\s+\[\s*\d+\]:\s*(\d+)", ln)
            if g and cur is not None:
                w = float(g.group(1))
                if best is None or w > best[0]:
                    best = (w, g.group(2))
        if cur is not None and best:
            out.append((bi, cur, energy, best[0], best[1]))
    return out


def rank_of(cfg, ground):
    """ELECTRONS moved relative to the ground configuration, or None.

    Counting POSITIONS that differ is wrong and fails in the direction that
    manufactures doubles: a single excitation i->a changes TWO entries (donor
    2->1, acceptor 0->1), so a position count labels every single a "double".
    The self-test caught exactly that -- nitrous_acid__s01, whose window is all
    singles, came back as [2,2,2].

    Electrons moved is sum(|occ_i - occ_ground_i|) / 2:
        single  -> 1        double -> 2
    which is what CLAUDE.md's "one = single, two = double" counts.
    """
    if not cfg or not ground or len(cfg) != len(ground):
        return None
    try:
        d = sum(abs(int(a) - int(b)) for a, b in zip(cfg, ground))
    except ValueError:
        return None
    return d // 2


def rank_weights(mol_id):
    """-> {(block, root): {rank: summed weight}} across EVERY CAS-SCF block.

    Two things this must not do, both caught by measurement:

      * read only the LAST block (`rfind`). c2__s02 requests several blocks and
        its doubly-excited target is not in the final one, so a last-block read
        reported "no rank-2 root" for a state whose own block clearly has one.
      * take the ground configuration from the local block's root 0. dE and rank
        are both defined against the GLOBAL ground, i.e. the lowest root over
        all blocks, exactly as the readback measures dE.
    """
    p = _latest_out(mol_id)
    if not p:
        return {}
    rs = roots(p)
    if not rs:
        return {}
    ground = min(rs, key=lambda x: x[2])[4]
    t = open(p, errors="replace").read()
    acc = {}
    for bi, m in enumerate(re.finditer(r"CAS-SCF STATES FOR BLOCK", t)):
        nxt = t.find("CAS-SCF STATES FOR BLOCK", m.end())
        seg = t[m.end(): nxt if nxt > 0 else m.end() + 20000]
        cur = None
        for ln in seg.splitlines():
            r = re.match(r"\s*ROOT\s+(\d+):\s+E=", ln)
            if r:
                cur = (bi, int(r.group(1)))
                acc.setdefault(cur, {})
                continue
            g = re.match(r"\s*([\d.]+)\s+\[\s*\d+\]:\s*(\d+)", ln)
            if g and cur is not None:
                rk = rank_of(g.group(2), ground)
                if rk is not None:
                    acc[cur][rk] = acc[cur].get(rk, 0.0) + float(g.group(1))
    return acc


def census(mol_id):
    """-> (ground_cfg, [(block, root, dE_or_None, weight, cfg, rank)])."""
    p = _latest_out(mol_id)
    if not p:
        return None, []
    rs = roots(p)
    if not rs:
        return None, []
    lo = min(rs, key=lambda x: x[2])
    ground = lo[4]
    out = []
    for bi, ri, e, w, cfg in rs:
        rk = None if w < MIN_DOMINANT_WEIGHT else rank_of(cfg, ground)
        out.append((bi, ri, (e - lo[2]) * 27.2114, w, cfg, rk))
    return ground, out


DOUBLE_HINTS = ("2,", "2_", "double", "dou")


def reference_is_double(label):
    """Does the reference label describe a doubly-excited state?

    Keyed on the label's own notation -- '(n,n-pi*,pi*)', '(pi2,pi*2)',
    '(n2,pi*2)' -- i.e. two donors and two acceptors named, or squared
    occupations. Not inferred from anything computed.
    """
    s = (label or "").lower()
    if "double" in s:
        return True
    m = re.search(r"\(([^)]*)\)", s)
    if not m:
        return False
    inner = m.group(1)
    # S173: strip d/f ORBITAL NAMES before looking for squared occupations. The
    # squared-occupation test keys on a letter followed by "2" ("pi2", "n2"), and
    # `dx2-y2` matches it twice over -- the "y2_" fragment plus two "2"s -- so
    # every transition-metal Delta label like `1Delta(dxy/dx2-y2,4s)` was read as
    # a doubly-excited reference. It is not: those are the two COMPONENTS of a
    # degenerate Delta state, each a single d -> 4s excitation, which the sibling
    # label `1Delta(dxy_dx2y2_4s)_A2component` states outright. The false positive
    # then reported "NO rank-2 root in window" for cuf__s02 -- a coverage alarm on
    # a state that was never a double.
    for name in ("dx2-y2", "dx2y2", "dx2_y2", "x2-y2", "fz3", "fx3", "fy3"):
        inner = inner.replace(name, "d")
    if re.search(r"[a-z*]\s*2\s*[,_]", inner) and inner.count("2") >= 2:
        return True
    # Separator counting must accept BOTH notations: spec_index writes
    # "(n,n->pi*,pi*)" with commas while benchmark_results writes the same label
    # with underscores, and the census audits the latter. Counting only commas
    # silently under-detects doubles on every scored row.
    sep = inner.replace("_", ",")
    return sep.count(",") >= 3 or ("-" in sep and sep.count(",") >= 2)


def main(argv):
    if "--audit" in argv:
        rows = list(csv.DictReader(open(os.path.join(QDBM, "logs",
                                                     "benchmark_results.csv"))))
        idx = {r["mol_id"]: r for r in
               csv.DictReader(open(os.path.join(QDBM, "logs", "spec_index.csv")))}
        flagged = 0
        seen = set()
        n_double = 0
        for r in rows:
            mid = r["mol_id"]
            if mid in seen or not r["residual_vs_questdb"].strip():
                continue
            seen.add(mid)
            lab = r["state_label"] or idx.get(mid, {}).get("state_labels", "")
            if not reference_is_double(lab):
                continue
            n_double += 1
            # S174: never parse a half-written .out. `census` reads the LATEST
            # attempt, and if that attempt's job is still in the queue the file is
            # being appended to right now -- cuh__s02/s07/s16 reported "(no
            # configurations parsed)" for exactly that reason while their
            # memory-fix jobs ran. Reading an in-flight output has already
            # produced one wrong verdict in this sweep (a mid-optimisation
            # "Orthogonalization failed" line taken as a final failure), so the
            # guard is a skip, not a best-effort parse.
            fin, _n, why = IF.status(mid)
            if not fin:
                print("   %-26s %-34s SKIPPED: %s" % (mid, lab[:34], why))
                continue
            ground, cs = census(mid)
            if not cs:
                print("   %-26s %-34s (no configurations parsed)" % (mid, lab[:34]))
                continue
            w2 = rank_weights(mid)
            ranks = [c[5] for c in cs if c[5] is not None and c[5] > 0]
            n2 = sum(1 for k, d in w2.items()
                     if d.get(0, 0.0) < 0.5 and d.get(2, 0.0) >= DOUBLE_CHARACTER_WEIGHT)
            mark = "" if n2 else "   <-- NO rank-2 root in window"
            if not n2:
                flagged += 1
            top = max((d.get(2, 0.0) for k, d in w2.items()
                       if d.get(0, 0.0) < 0.5), default=0.0)
            print("   %-26s %-30s max rank-2 weight %.3f%s"
                  % (mid, lab[:30], top, mark))
        # `seen` is populated BEFORE the reference_is_double filter, so counting
        # it reported every scored spec (329) as having a doubly-excited
        # reference. Count the ones that actually passed the filter.
        print("   %d scored specs examined, %d with a doubly-excited reference; "
              "%d have NO rank-2 root" % (len(seen), n_double, flagged))
        return 0
    for mid in [a for a in argv[1:] if not a.startswith("-")]:
        ground, cs = census(mid)
        print("%s   ground cfg %s" % (mid, ground))
        for bi, ri, de, w, cfg, rk in cs:
            print("   blk %d root %-2d dE %7.4f eV  w=%.5f  %s  rank=%s"
                  % (bi, ri, de, w, cfg, rk if rk is not None else "undef"))
    return 0


def self_test():
    """Known-fail (nitrous_acid__s01: all singles) and known-pass
    (oxalyl_fluoride__s00: reproduced a double to 1 meV)."""
    fails = 0
    def top2(mid):
        w = rank_weights(mid)
        return max((d.get(2, 0.0) for k, d in w.items()
                    if d.get(0, 0.0) < 0.5), default=0.0)
    # KNOWN-FAIL: no double in the window.
    v = top2("nitrous_acid__s01")
    if v and v >= DOUBLE_CHARACTER_WEIGHT:
        print("FAIL: nitrous_acid__s01 has no double; rank-2 weight %.3f" % v); fails += 1
    # KNOWN-PASS: reproduced a double to 1 meV.
    v = top2("oxalyl_fluoride__s00")
    if v and v < DOUBLE_CHARACTER_WEIGHT:
        print("FAIL: oxalyl_fluoride__s00 reproduced a DOUBLE; rank-2 weight %.3f" % v)
        fails += 1
    # KNOWN-PASS, STRONGLY MIXED: butadiene's 2Ag leads with a rank-1 term and
    # is still a genuine double. This is the case the leading-term test failed.
    v = top2("butadiene__s02")
    if v and v < DOUBLE_CHARACTER_WEIGHT:
        print("FAIL: butadiene__s02 2Ag is a mixed DOUBLE; rank-2 weight %.3f" % v)
        fails += 1
    print("self-test: %s" % ("all checks pass" if not fails else "%d FAILURES" % fails))
    return fails


if __name__ == "__main__":
    sys.exit(self_test() if "--self-test" in sys.argv else main(sys.argv))
