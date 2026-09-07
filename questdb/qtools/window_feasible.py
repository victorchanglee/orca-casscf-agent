#!/usr/bin/env python3
"""Can a CONTIGUOUS active window realise this spec's published per-irrep counts?

Under `! UseSym` with a MOREAD guess, ORCA cuts the active window from the
guess orbitals: GuessMode=FMatrix builds an effective one-electron operator
from their ENERGIES and rediagonalises (manual 2.20.2). The window is therefore
a contiguous run of `norb` orbitals in the guess's energy ordering. If no such
run carries the published per-irrep counts, then NO guess swap, weighting,
converger or rotation can realise that window -- rotation cannot change a
per-irrep count at all, and the other levers only move which contiguous cut is
taken.

That is worth knowing BEFORE spending an eight-attempt budget. acrolein__s00
and acrolein__s03 each spent seven and eight attempts on a published (1,5)
window whose five A" orbitals sit at MOs 12, 14, 19, 20 and 23 of the guess --
twelve positions, with seven A' orbitals interleaved. No six-orbital contiguous
window can hold five of them.

**MEASURED FALSE-VETO RATE: 3 of 12 (2026-09-03).** Sampled against specs that
REPRODUCED their published SC-NEVPT2 value, `cyanogen__s00`, `ketene__s00` and
`pyrimidine__s03` all come back "NOT reachable" -- and they demonstrably were.
So a NOT-reachable verdict is a HINT, never a veto, and must not be used to
steer budget away from a spec.

The premise is too strong. `GuessMode=FMatrix` rediagonalises rather than
merely truncating, so it can reorder WITHIN an irrep: allyl__s03 realises B1:2
from a guess whose two B1 orbitals sit at MOs 10 and 17, seven positions apart.
A per-irrep count is therefore not a straight contiguous read of the guess
listing. The tool is sound in the REACHABLE direction (it found no
false-reachable among the sample) and unreliable in the other.

This reports a NECESSARY condition, not a sufficient one: a feasible window can
still fail to be realised (the cut ORCA actually takes may be a different
feasible one), and a run realising the right counts can still be built from the
wrong orbitals (CLAUDE.md: a matching count is not a matching space). Read it as
"is this even reachable", never as "this will work".

Usage:
    python qtools/window_feasible.py <mol_id> [--guess DIR]
    python qtools/window_feasible.py --self-test
"""
from __future__ import annotations
import csv, os, re, sys

QDBM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(QDBM, "qtools"))
import readback as RB  # noqa: E402

# "  19   0.0000       1.713044        46.6143    3-A""  ->  (19, occ, E, irrep)
ORB_RE = re.compile(r"^\s*(\d+)\s+(-?\d+\.\d+)\s+(-?\d+\.\d+)\s+(-?\d+\.\d+)\s+\d+-(\S+)\s*$")


def guess_orbitals(out_path):
    """-> [(mo_index, occ, E_eh, irrep)] from an energy-ordered listing.

    Only accepts a listing that carries irrep labels; without them the question
    cannot be asked and returning [] is the honest answer.
    """
    try:
        txt = open(out_path, errors="replace").read()
    except OSError:
        return []
    i = txt.find("ORBITAL ENERGIES")
    if i < 0:
        return []
    rows = []
    for ln in txt[i:].splitlines()[1:]:
        m = ORB_RE.match(ln)
        if m:
            rows.append((int(m.group(1)), float(m.group(2)),
                         float(m.group(3)), m.group(5)))
        elif rows and not ln.strip():
            break
    return rows


def feasible(mol_id, guess_out=None):
    """-> (want, best_match, best_window, n_orb, note)."""
    want, mol = RB.published_space(mol_id), None
    for r in csv.DictReader(open(os.path.join(QDBM, "logs",
                                              "questdb_sc_nevpt2_reference.csv"))):
        if r["mol_id"] == mol_id:
            mol = r["molecule"]
            break
    if not want or mol is None:
        return None, 0, None, 0, "no published window"
    norb = sum(want.values())
    # Check EVERY available ordering, not the first one found. A window
    # unreachable in one guess can be reachable in another -- that is precisely
    # what a guess swap is for -- so a verdict from a single listing would be a
    # statement about that listing, not about the spec.
    cands = [guess_out] if guess_out else []
    if not cands:
        for spec in sorted(os.listdir(os.path.join(QDBM, "runs"))):
            if not spec.startswith(mol + "__"):
                continue
            for g in ("guess_nat", "guess_sym", "guess_rlx", "guess_natrelax"):
                pth = os.path.join(QDBM, "runs", spec, g, "g.out")
                if os.path.exists(pth) and guess_orbitals(pth):
                    cands.append(pth)
    if not cands:
        return want, 0, None, norb, "no guess listing with irrep labels found"

    # The window POSITION is not free. A contiguous run with the right irrep
    # counts sitting deep in the virtual space is not a window any spec can
    # take: the active window straddles the frontier. Without this the check
    # reported acetone__s04 REACHABLE on MOs 56-59, all occ 0.0000 -- a spec
    # whose published window is genuinely non-contiguous at the frontier and
    # which closed not_reproduced at attempt 8.
    #
    # Requiring the window's occupations to SUM to `nel` was tried and is wrong:
    # a doublet has odd nel while HF-like guess occupations are 2.0 or 0.0, so
    # no window can sum to it and every open-shell spec reported infeasible.
    # con__s02, whose window this sweep HAS realised, is the case that caught
    # it. The correct constraint is weaker and exact: the window must contain
    # at least one occupied and at least one virtual orbital.
    nel = None
    try:
        import json
        nel = json.load(open(os.path.join(QDBM, "runs", mol_id,
                                          "state.json")))["active_space"]["nel"]
    except Exception:                                          # noqa: BLE001
        pass
    best, best_win, best_src = -1, None, None
    for src in cands:
      orbs = guess_orbitals(src)
      nel_total = int(round(sum(o for _i, o, _e, _r in orbs))) if orbs else None
      for s in range(0, len(orbs) - norb + 1):
        win = orbs[s:s + norb]
        # The window START is fixed, not merely constrained to straddle the
        # frontier: manual 3.13's index rule puts the first active orbital at
        # (nel_total - nel_active)/2. Requiring only "contains an occupied and a
        # virtual" was still too weak -- it reported beh__s02 REACHABLE on a
        # window at MOs 0-6 while nel=3 pins ORCA's window at 1-7, which is the
        # {A1:4, B1:2, B2:1} that spec has returned on all five attempts.
        occs = [o for _i, o, _e, _r in win]
        if not (max(occs) > 0.5 and min(occs) < 0.5):
            continue
        counts = {}
        for _i, _o, _e, irr in win:
            counts[irr] = counts.get(irr, 0) + 1
        matched = sum(1 for k, v in want.items() if counts.get(k) == v)
        if matched > best:
            best, best_win, best_src = matched, (win[0][0], win[-1][0], counts), src
    # ADVISORY, not a filter. Manual 3.13's index rule puts the first active
    # orbital at (nel_total - nel_active)/2, so a feasible contiguous window at
    # a DIFFERENT start is one ORCA will not select. Tried as a hard filter and
    # reverted: it correctly caught beh__s02 (only match at MOs 0-6, nel pins
    # 1-7) but wrongly rejected con__s02, whose window this sweep HAS realised,
    # so the formula does not hold for every spec here. Reported so the
    # discrepancy is visible without a verdict resting on it.
    pin = ""
    if nel is not None and best_src:
        orbs = guess_orbitals(best_src)
        # Take the electron count from ORCA's own line, NOT by summing the
        # listing's occupations: an open-shell listing is spin-resolved (rows
        # read 1.0, not 2.0), so the sum is the alpha count. On beh__s00 that
        # gave 3 against a true NEL of 5 and silenced this advisory entirely.
        mm = re.search(r"Number of Electrons\s+NEL\s+\.+\s*(\d+)",
                       open(best_src, errors="replace").read())
        tot = int(mm.group(1)) if mm else None
        st = int(round((tot - nel) / 2.0)) if tot is not None else None
        if st is not None and 0 <= st <= len(orbs) - norb:
            pw = orbs[st:st + norb]
            pc = {}
            for _i, _o, _e, irr in pw:
                pc[irr] = pc.get(irr, 0) + 1
            if best_win and st != best_win[0] and \
                    any(pc.get(k) != v for k, v in want.items()):
                pin = ("; NOTE nel=%d pins the window at MOs %d-%d -> %s, which "
                       "is NOT the matching cut" % (nel, pw[0][0], pw[-1][0], pc))
    note = "%d ordering(s); best in %s%s" % (
        len(cands), os.path.relpath(best_src, QDBM) if best_src else "none", pin)
    return want, best, best_win, norb, note


def self_test():
    fails = 0
    # KNOWN-FAIL: acrolein's published (1,5) is not contiguously realisable.
    want, best, win, norb, note = feasible("acrolein__s03")
    if want != {"A'": 1, 'A"': 5}:
        print("FAIL acrolein__s03 window parsed as %r" % want); fails += 1
    if best == len(want):
        print("FAIL acrolein__s03 reported FEASIBLE; it is the known-fail case "
              "(best window %r)" % (win,)); fails += 1
    # KNOWN-FAIL for the window-POSITION bug: acetone__s04's only contiguous
    # match sits at MOs 56-59 in the virtual space, with nel 4 it is unreachable,
    # and the spec closed not_reproduced at attempt 8 on exactly that ground.
    w2, b2, wi2, n2, _nt = feasible("acetone__s04")
    if w2 and b2 == len(w2):
        print("FAIL acetone__s04 reported REACHABLE on window %r; the electron "
              "count cannot place a window there" % (wi2,)); fails += 1
    # KNOWN-FAIL for the window-START rule: beh__s02's only contiguous match is
    # at MOs 0-6, but nel=3 with 5 electrons pins the window at MOs 1-7. All
    # five of its attempts returned the MOs 1-7 counts {A1:4, B1:2, B2:1}.
    w6, b6, wi6, _n6, t6 = feasible("beh__s02")
    if w6 and b6 == len(w6) and "NOT the matching cut" not in t6:
        print("FAIL beh__s02 reported REACHABLE with no advisory that nel pins "
              "the window elsewhere (note=%r)" % t6); fails += 1
    # KNOWN-PASS: specs whose published window this sweep HAS realised must not
    # be reported infeasible, or the check would veto real work.
    for m in ("c3__s02", "con__s02"):
        w, b, wi, n, nt = feasible(m)
        if w and b < len(w):
            print("FAIL %s reported infeasible (best %d/%d, %r) but the sweep "
                  "has realised its window" % (m, b, len(w), wi)); fails += 1
    # FALSE-VETO cases, kept so the limitation cannot be forgotten: these specs
    # REPRODUCED and the tool calls them unreachable. They are asserted to keep
    # reporting NOT reachable -- if that ever changes, the docstring's measured
    # false-veto rate is stale and must be re-measured before the verdict is
    # quoted anywhere.
    for m in ("cyanogen__s00", "ketene__s00", "pyrimidine__s03"):
        w, b, _wi, _n, _t = feasible(m)
        if w and b == len(w):
            print("NOTE %s now reports REACHABLE; the documented false-veto "
                  "rate is stale, re-measure it" % m)
    print("window_feasible self-test: %s"
          % ("all checks pass" if not fails else "%d FAILURES" % fails))
    return fails


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        sys.exit(self_test())
    a = [x for x in sys.argv[1:] if not x.startswith("--")]
    g = sys.argv[sys.argv.index("--guess") + 1] if "--guess" in sys.argv else None
    want, best, win, norb, note = feasible(a[0], g)
    if want is None:
        print("%s: %s" % (a[0], note)); sys.exit(1)
    print("%s published window %s (%d orbitals)" % (a[0], want, norb))
    print("  best contiguous window in %s: %s" % (note, win))
    print("  matches %d of %d irrep counts -> %s"
          % (best, len(want),
             "REACHABLE by some contiguous cut" if best == len(want)
             else "NOT reachable by any contiguous cut (HINT ONLY -- measured "
                  "false-veto 3/12 on reproduced specs; never use as a veto)"))
