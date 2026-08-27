#!/usr/bin/env python3
"""Did this attempt converge to a WORSE solution than an earlier one?

S99: `h2bo__s06` attempt_05 printed TRAH's `CASSCF CONVERGED AFTER 461 CYCLES`
banner with the realised per-irrep space still matching the published one and an
unremarkable CI weight -- and a ground energy 0.71 Eh ABOVE the four earlier,
non-converged attempts. TRAH had not failed to converge; it had converged to a
different and far worse minimum. Only the total-energy readback could see it.

Six more TRAH escalations were in flight when that landed, so this is scripted
rather than eyeballed.

COMPARABILITY IS THE WHOLE DIFFICULTY. CLAUDE.md: compare ground energies only
across attempts with an unchanged setup -- same `nel`, same `norb`, AND same
`nroots`. A resize is lower by the variational principle regardless of solution
quality, and widening `nroots` changes what the orbitals compromise across, so
the ground can drift upward benignly. Comparing across either makes a healthy
rule-E sequence look like divergence. So attempts are grouped by
(nel, norb, nroots, mults, irreps) read from each attempt's OWN input file, and
only within a group is a rise reported.

The block structure is read from the input rather than from state.json because
state.json holds the CURRENT setup, not the one each historical attempt ran.

Usage:  python qtools/energy_regression.py <mol_id> [...]
        python qtools/energy_regression.py --all
        python qtools/energy_regression.py --self-test
"""
from __future__ import annotations

import glob
import os
import re
import sys

QDBM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# A rise smaller than this is numerical noise between converger settings, not a
# different solution. S99's regression was 0.71 Eh; genuine different-minimum
# cases elsewhere in this sweep ran to tens of mEh.
RISE_EH = 0.005


def setup_of(inp_path):
    """(nel, norb, mults, nroots, irreps) as the attempt actually ran."""
    try:
        t = open(inp_path, errors="replace").read()
    except OSError:
        return None
    def g(pat):
        m = re.search(pat, t, re.I | re.M)
        return m.group(1).strip() if m else ""
    return (g(r"^\s*nel\s+(\d+)"), g(r"^\s*norb\s+(\d+)"),
            g(r"^\s*mult\s+([\d,\s]+)$"), g(r"^\s*nroots\s+([\d,\s]+)$"),
            g(r"^\s*irrep\s+([\d,\s]+)$"))


def ground_energy(out_path):
    """{(mult, irrep): lowest ROOT energy} per CAS-SCF block, or None.

    PER BLOCK, not the global minimum. Comparing only the lowest root across all
    blocks hides a real regression whenever the blocks SWAP: vinyl__s08
    attempt_03 pushed its A' block (which must hold the 2A' ground) UP by
    0.061 Eh while pulling A" down past it, inverting the state ordering. The
    global minimum improved, so a global comparison called that an improvement.
    A per-block comparison sees it, and the block identity (mult, irrep) is what
    CLAUDE.md's "unchanged setup" rule is really about.

    Restricted to CAS-SCF STATES sections because `ROOT ... E=` also appears in
    the orbital-optimisation log, and pooling iterates puts a partially
    optimised energy into the comparison.
    """
    try:
        t = open(out_path, errors="replace").read()
    except OSError:
        return None
    out = {}
    for m in re.finditer(r"CAS-SCF STATES FOR BLOCK\s+\d+\s+MULT=\s*(\d+)"
                         r"(?:\s+IRREP=\s*(\S+))?.*?(?=CAS-SCF STATES FOR BLOCK|\Z)",
                         t, re.S):
        key = (m.group(1), (m.group(2) or "-").strip())
        for r in re.finditer(r"^\s*ROOT\s+\d+:\s+E=\s*(-?[\d.]+)", m.group(0), re.M):
            e = float(r.group(1))
            if key not in out or e < out[key]:
                out[key] = e
    return out or None


def converged(out_path):
    try:
        t = open(out_path, errors="replace").read()
    except OSError:
        return False
    return bool(re.search(r"THE CAS-SCF (ENERGY|GRADIENT)\s+HAS CONVERGED"
                          r"|THE CASSCF CALCULATION HAS CONVERGED"
                          r"|CASSCF CONVERGED AFTER\s+\d+\s+CYCLES", t))


def realised_space(out_path):
    """Per-irrep active counts ORCA printed, or None with symmetry off."""
    try:
        t = open(out_path, errors="replace").read()
    except OSError:
        return None
    d = {}
    for m in re.finditer(r"Irrep\s+(\S+)\s+has\s+\d+\s+SALCs.*?#\(active\)=\s*(\d+)", t):
        if int(m.group(2)):
            d[m.group(1).strip()] = int(m.group(2))
    return d or None


def attempts(mol_id):
    out = []
    for d in sorted(glob.glob(os.path.join(QDBM, "runs", mol_id, "attempt_*"))):
        if not re.match(r"^attempt_\d+$", os.path.basename(d)):
            continue                      # skip attempt_NN_stale_* (S89)
        n = int(os.path.basename(d).split("_")[1])
        o = os.path.join(d, "%s.out" % mol_id)
        i = os.path.join(d, "%s.inp" % mol_id)
        if not os.path.exists(o):
            continue
        out.append((n, setup_of(i), ground_energy(o), converged(o), realised_space(o)))
    return out


def check(mol_id):
    """-> [(attempt, energy, best_earlier, best_energy, best_was_converged), ...]"""
    rows = attempts(mol_id)
    hits = []
    # A LOWER earlier energy is not automatically a better result. CLAUDE.md's
    # near-miss bias is measured and one-directional: the WRONG active space
    # produces the better-looking number. Two of the eleven scored specs flagged
    # by the first version of this tool were exactly that -- acetone__s00
    # attempt_05 and ch3__s03 attempt_06 realise the PUBLISHED per-irrep space
    # while the lower-energy earlier attempts realised a different one, so the
    # higher energy is the correct result and "fixing" it would have swapped a
    # right space for a wrong one.
    #
    # So the realised space of both attempts is carried through, and a pair is
    # only called a regression when they realised the SAME space. Where symmetry
    # is off the space cannot be read at all (readback 3's stated cost) and the
    # pair is reported as UNVERIFIABLE rather than as a regression.
    for n, setup, e, conv, sp in rows:
        if not e or not conv:
            continue
        # The partner's CONVERGENCE is reported, not assumed. CLAUDE.md: only
        # converged attempts carry strictly comparable energies, since a
        # non-converged CASSCF number can be a partial read from an iteration
        # that never settled. A converged-vs-converged rise is a hard finding;
        # a converged-vs-unconverged rise is still informative -- any CASSCF
        # energy is an expectation value over a normalised wavefunction, so
        # landing far ABOVE an unconverged iterate means the converged solution
        # really is worse -- but it deserves a weaker word, so the caller can
        # tell them apart instead of the tool silently merging them.
        earlier = [(m, e2, c2, sp2) for m, s2, e2, c2, sp2 in rows
                   if m < n and e2 and s2 == setup]
        if not earlier:
            continue
        # Worst per-block rise against the BEST earlier value for that same
        # block. A block present in one attempt and absent in the other is not
        # compared at all.
        worst = None
        for blk, ev in e.items():
            cands = [(m, e2[blk], c2, sp2) for m, e2, c2, sp2 in earlier if blk in e2]
            if not cands:
                continue
            bm, be, bc, bsp = min(cands, key=lambda x: x[1])
            rise = ev - be
            if rise > RISE_EH and (worst is None or rise > worst[0]):
                worst = (rise, blk, ev, bm, be, bc, bsp)
        if worst:
            rise, blk, ev, bm, be, bc, bsp = worst
            if sp is None or bsp is None:
                verdict = "UNVERIFIABLE (symmetry off: space cannot be read back)"
            elif sp != bsp:
                verdict = "NOT a regression (different space realised: %s vs %s)" % (sp, bsp)
            else:
                verdict = "REGRESSION (same realised space, block mult=%s irrep=%s)" % blk
            hits.append((n, ev, bm, be, bc, verdict))
    return hits


def self_test():
    fails = 0
    # KNOWN-FAIL: h2bo__s06 attempt_05 is 0.71 Eh above attempt_01 at identical
    # setup, and it printed TRAH's convergence banner.
    h = check("h2bo__s06")
    if not any(h and n == 5 for n, _e, _bm, _be, _bc, _v in h):
        print("FAIL h2bo__s06 attempt_05 regression NOT detected: %s" % h); fails += 1
    # KNOWN-FAIL 2: vinyl__s08 attempt_03, which a GLOBAL-minimum comparison
    # calls an improvement. TRAH pushed its A' block (holding the 2A' ground) up
    # 0.061 Eh while pulling A" down past it, inverting the ordering -- so the
    # lowest root overall got better while the block that matters got worse.
    # This case is why the comparison is per-block; without it the guard could
    # be reverted to a global minimum with no test failing.
    v = check("vinyl__s08")
    if not any(n == 3 for n, _e, _bm, _be, _bc, _vd in v):
        print("FAIL vinyl__s08 attempt_03 block-inversion NOT detected: %s" % v); fails += 1
    elif not any("irrep=A'" in vd for _n, _e, _bm, _be, _bc, vd in v):
        print("FAIL vinyl__s08 regression not attributed to the A' block: %s" % v); fails += 1

    # KNOWN-PASS: a spec whose attempts improved or held. cyanoacetylene__s01b is
    # a single clean attempt, so it can produce no regression by construction --
    # too weak on its own, so also require that a genuinely healthy multi-attempt
    # spec stays silent.
    for mol in ("cyanoacetylene__s01b", "pyrrole__s04", "cyclopentadienone__s02"):
        if check(mol):
            print("FAIL %s reported a regression: %s" % (mol, check(mol))); fails += 1
    # The comparability rule must actually BITE, and that needs a spec whose
    # attempts genuinely ran different setups -- otherwise the guard is never
    # exercised and could be deleted without any test failing.
    #
    # benzene__s00 has 5 attempts across 3 distinct setups. Assert two things:
    # the setups really are distinct (so the fixture is what it claims), and no
    # pair drawn from DIFFERENT setups is ever compared -- verified by checking
    # that every reported regression has a partner sharing its setup tuple.
    rows = attempts("benzene__s00")
    setups = {s for _n, s, _e, _c, _sp in rows if s}
    if len(setups) < 2:
        print("FAIL benzene__s00 no longer has multiple setups -- comparability "
              "guard is untested"); fails += 1
    by_att = {n: s for n, s, _e, _c, _sp in rows}
    for att, _e, bm, _be, _bc, _v in check("benzene__s00"):
        if by_att.get(att) != by_att.get(bm):
            print("FAIL compared attempt_%02d against attempt_%02d across DIFFERENT "
                  "setups (%r vs %r)" % (att, bm, by_att.get(att), by_att.get(bm)))
            fails += 1
    print("self-test: %s" % ("all checks pass" if not fails else "%d FAILURES" % fails))
    return fails


def main(argv):
    only_real = "--regressions-only" in argv
    ids = [a for a in argv[1:] if not a.startswith("-")]
    if "--all" in argv or not ids:
        ids = sorted(os.path.basename(os.path.dirname(p))
                     for p in glob.glob(os.path.join(QDBM, "runs", "*", "state.json")))
    n = 0
    for mol in ids:
        for att, e, bm, be, bc, verdict in check(mol):
            if only_real and not verdict.startswith("REGRESSION"):
                continue
            n += 1
            print("   %-26s att%02d %.6f vs att%02d (%s) %.6f  worse %.4f Eh  -- %s"
                  % (mol, att, e, bm, "conv" if bc else "NOT conv", be, e - be, verdict))
    print("   --- %d regression(s) over %d spec(s)" % (n, len(ids)))
    return 0


if __name__ == "__main__":
    sys.exit(self_test() if "--self-test" in sys.argv else main(sys.argv))
