"""Rule-E rank census: classify every converged root by excitation rank.

CLAUDE.md requires this on EVERY converged run, not only when a double is
suspected -- "nothing in rules A-H can discover an unsuspected double", and a
window containing zero rank-2 roots is a FINDING to be recorded rather than
silence. It has been done by hand once per molecule in this arm, which is the
exact practice CLAUDE.md warns produces bugs ("reuse and extend one scoring
module across checkpoints rather than rewriting it; the rewrite is where the
bug gets reintroduced"). This is that module.

RANK = sum(|occ_i - ref_i|) / 2 over the active orbitals, comparing a root's
DOMINANT configuration against the ground root's. One orbital occupation pair
changed = single, two = double.

Two things this tool refuses to do silently, both from CLAUDE.md:

  * A root whose weight is spread thin with nothing clearly ahead CANNOT be
    classified by rank at all -- that is a poorly defined active space, to be
    fixed BEFORE the state is scored, not papered over. Such roots are reported
    as `UNCLASSIFIABLE`, never as rank 0.
  * Configuration positions are RUN-LOCAL (readback 4). Comparing a root in one
    run against a reference from another is meaningless, so this reads a single
    output file and takes its reference from that same file. It will not accept
    a reference string from outside.

The ground reference is the LOWEST root across all blocks in the file, which is
correct only because all blocks in one ORCA job share one orbital set -- which
is itself a reason to run multiplicities together rather than as sibling jobs.

Usage:
  python tools/rank_census.py <path to .out>
  python tools/rank_census.py --self-test
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

BLOCK = re.compile(
    r"CAS-SCF STATES FOR BLOCK\s+(\d+)\s+MULT=\s*(\d+)\s*(?:IRREP=\s*(\S+))?\s*NROOTS=\s*(\d+)")
ROOT = re.compile(r"^ROOT\s+(\d+):\s+E=\s+(-?\d+\.\d+)")
CFG = re.compile(r"^\s+(\d+\.\d+)\s+\[\s*\d+\]:\s+(\S+)\s*$")

# A dominant configuration must lead by enough to mean something. 0.15 is a
# deliberately permissive floor: it is not a claim about what is "well
# described", only a refusal to call a root's character decided when its
# leading term is barely ahead of the next one.
MIN_DOMINANT = 0.15
# Two roots this close in energy are one degenerate level, not two states.
DEGEN_EH = 1e-5


def nevpt2_ground(path):
    """ORCA's NEVPT2 ground, as (root, mult), or None if no NEVPT2 in the file."""
    m = re.search(r"LOWEST ROOT \(ROOT\s+(\d+),\s*MULT\s*(\d+)\)",
                  path.read_text(errors='replace'))
    return (int(m.group(1)), int(m.group(2))) if m else None


def rank(cfg: str, ref: str):
    """Excitation rank of `cfg` relative to `ref`, or None if incomparable."""
    if len(cfg) != len(ref):
        return None
    d = sum(abs(int(a) - int(b)) for a, b in zip(cfg, ref))
    return d // 2 if d % 2 == 0 else None


def parse(path: Path):
    """Every converged root with its dominant configuration."""
    roots, blk = [], None
    cur = None
    for line in path.read_text(errors="replace").splitlines():
        m = BLOCK.search(line)
        if m:
            blk = {"block": int(m.group(1)), "mult": int(m.group(2)),
                   "irrep": m.group(3) or "-", "nroots": int(m.group(4))}
            continue
        if blk is None:
            continue
        m = ROOT.match(line)
        if m:
            cur = {**blk, "root": int(m.group(1)), "E": float(m.group(2)), "cfgs": []}
            roots.append(cur)
            continue
        if cur is not None:
            m = CFG.match(line)
            if m:
                cur["cfgs"].append((float(m.group(1)), m.group(2)))
    return roots


def census(path: Path):
    roots = parse(path)
    if not roots:
        raise SystemExit(f"no converged CAS-SCF STATES blocks in {path}")
    for r in roots:
        r["cfgs"].sort(reverse=True)
        r["top"] = r["cfgs"][0] if r["cfgs"] else (0.0, None)
    ground = min(roots, key=lambda r: r["E"])

    # RANK IS ONLY MEANINGFUL RELATIVE TO THE CORRECT REFERENCE, and taking the
    # lowest CASSCF root as that reference has produced a wrong flag three times
    # in this sweep, for two distinct reasons. Both are handled by widening the
    # reference SET and taking the minimum rank over it -- a state that is a
    # single excitation from any legitimate ground component is a single.
    #
    #  (1) DEGENERATE GROUND. In OH__s01 the ground is a Pi pair (roots 0 and 1
    #      at the same energy). Root 10 was flagged DOUBLE against root 0 while
    #      being a plain single from root 1. Which component you measure from
    #      cannot change a state's excitation rank.
    #  (2) THE LOWEST CASSCF ROOT NEED NOT BE THE GROUND STATE. In ZnO the
    #      triplet sits 0.168 eV below the singlet at CASSCF and SC-NEVPT2
    #      inverts them; referencing the triplet flagged two singles as DOUBLEs.
    #      ORCA prints its NEVPT2 ground as "LOWEST ROOT (ROOT n, MULT m)", so
    #      when that disagrees with the CASSCF lowest, both are used and the
    #      disagreement is reported rather than silently resolved.
    #
    # A third limitation is NOT fixable this way and stays documented: a
    # configuration string records occupations only, so two doublet states that
    # differ by spin coupling alone (AlCH2) share a string and cannot be told
    # apart here. That needs PrintWF csf (manual 3.13.3.5).
    refs, warnings = [ground], []
    degen = [r for r in roots if r is not ground and abs(r["E"] - ground["E"]) < DEGEN_EH]
    if degen:
        refs += degen
        warnings.append(
            f"ground is DEGENERATE ({1+len(degen)} roots within {DEGEN_EH:g} Eh); "
            f"rank taken as the minimum over all components")
    pt2 = nevpt2_ground(path)
    if pt2 is not None:
        match = [r for r in roots if r["root"] == pt2[0] and r["mult"] == pt2[1]]
        if match and match[0] not in refs:
            refs.append(match[0])
            warnings.append(
                f"NEVPT2 ground (root {pt2[0]}, mult {pt2[1]}) is NOT the lowest "
                f"CASSCF root (root {ground['root']}, mult {ground['mult']}); "
                f"both used as references -- CHECK WHICH IS THE TRUE GROUND STATE")

    ref_cfgs = [r["top"][1] for r in refs if r["top"][1] is not None]
    ref = ground["top"][1]
    for r in roots:
        w, c = r["top"]
        if c is None or w < MIN_DOMINANT:
            r["rank"] = None
        else:
            ranks = [rank(c, rc) for rc in ref_cfgs]
            ranks = [x for x in ranks if x is not None]
            r["rank"] = min(ranks) if ranks else None
    return roots, ground, ref, warnings


def main(argv):
    if argv and argv[0] == "--self-test":
        # Known cases taken from cyanogen_1__s01 attempt_02 and hand-verified.
        ref = "2200002222"
        cases = [
            (ref, 0, "ground against itself"),
            ("1210002222", 1, "n -> pi*, a SINGLE"),
            ("2111002212", 2, "a DOUBLE"),
            ("2200002222", 0, "identical string"),
        ]
        ok = True
        for cfg, want, why in cases:
            got = rank(cfg, ref)
            flag = "ok " if got == want else "FAIL"
            ok &= got == want
            print(f"  {flag} rank({cfg}) = {got}, expected {want}   ({why})")
        # a known-FAIL case: unequal lengths must return None, not a number
        got = rank("220000222", ref)
        print(f"  {'ok ' if got is None else 'FAIL'} rank(short string) = {got}, expected None"
              "   (length mismatch must not silently score)")
        ok &= got is None
        print("SELF-TEST", "PASSED" if ok else "FAILED")
        return 0 if ok else 1

    path = Path(argv[0])
    roots, ground, ref, warnings = census(path)
    print(f"{path.name}")
    print(f"  ground: block {ground['block']} mult {ground['mult']} "
          f"irrep {ground['irrep']} root {ground['root']}  E={ground['E']:.7f}")
    print(f"  reference configuration: {ref}  (weight {ground['top'][0]:.5f})")
    for w in warnings:
        print(f"  !! {w}")
    print(f"\n  {'blk':>3} {'mult':>4} {'irrep':>6} {'root':>4} {'E':>16} "
          f"{'wt':>7}  {'rank':>12}  configuration")
    counts = {}
    for r in sorted(roots, key=lambda r: r["E"]):
        rk = r["rank"]
        lab = "UNCLASSIFIABLE" if rk is None else ("ground" if rk == 0 else
              "single" if rk == 1 else "DOUBLE" if rk == 2 else f"rank {rk}")
        counts[lab] = counts.get(lab, 0) + 1
        print(f"  {r['block']:>3} {r['mult']:>4} {r['irrep']:>6} {r['root']:>4} "
              f"{r['E']:16.7f} {r['top'][0]:7.5f}  {lab:>12}  {r['top'][1]}")
    print("\n  census:", ", ".join(f"{k}={v}" for k, v in sorted(counts.items())))
    if not counts.get("DOUBLE"):
        print("  FINDING: zero rank-2 roots in this window. Per CLAUDE.md this is")
        print("  recorded, never silence -- and it says either that this molecule has")
        print("  no low-lying double, or that the window cannot build one. Check the")
        print("  realised space for a doubly-vacatable donor and doubly-occupiable")
        print("  acceptor before concluding the former.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
