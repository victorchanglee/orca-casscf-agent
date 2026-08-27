#!/usr/bin/env python3
"""Derive `nel` for a published per-irrep active space.

Most QUESTDB tables give the active space as per-irrep ORBITAL counts and never
state the electron count. There are TWO routes to it and they do not always
agree, so this tool computes both and says which one to believe.

ROUTE 1 -- FULL VALENCE, and the one that decides it. Many QUESTDB rows carry a
footnote of the form "using reference (Ne,No) full valence active space", and
even where the footnote is absent the claim is CHECKABLE FOR FREE: count the
valence orbitals of the molecule from its atoms (H 1, second row 4, third row 4,
3d metals 6) and compare with the PUBLISHED norb. If they are equal the space is
full valence, and then

    nel = N_total - 2 * n_core_orbitals

with no reference to any orbital listing at all. Measured on the three cases
this sweep has CONFIRMED by exact reproduction -- ch2o+ (11), cn (9), bo2 (15) --
the published norb equals the valence orbital count in all three and the valence
electron count reproduces the confirmed nel in all three.

ROUTE 2 -- the frontier interleave, which is what CLAUDE.md specifies and is
correct only when the space IS the frontier set in each irrep:

    Interleave around EACH IRREP'S OWN frontier, occupied first -- take that
    irrep's occupied orbitals downward from its HOMO and its virtuals upward
    from its LUMO, alternating (HOMO, LUMO, HOMO-1, LUMO+1, ...) until the
    irrep's n_i orbitals are filled. `nel` is the summed occupation taken,
    2 per doubly-occupied orbital and 1 per singly-occupied one.

Two traps the rule calls out, both implemented here:

  * "occupied" means occupation > 0, NOT occ > 1.0. The difference is exactly
    a SOMO, which the strict form drops into the virtual list and thereby
    corrupts the occupied stack and the electron count for every irrep holding
    the open shell. Half this sweep is doublets, so this is the common case,
    not an edge case.
  * It is NOT "the n orbitals closest to the HOMO-LUMO midpoint by energy".
    Virtuals cluster tightly above the LUMO while occupieds spread far below,
    so ranking by |E - midpoint| over-selects virtuals and can return ZERO
    occupied orbitals in an irrep that should contribute a pair. That failure
    always UNDER-counts, so a suspiciously small `nel` is its symptom. The
    self-test below checks the two methods actually disagree, so a passing
    run is evidence about the rule and not a tautology.

UHF is handled explicitly because `prep_molecule.py` uses UHF for every
open-shell molecule (sweep_notes S12). ORCA prints separate SPIN UP / SPIN DOWN
listings, so a spatial orbital's occupation is recovered per irrep as
    n_double_i = min(n_alpha_i, n_beta_i)      n_single_i = n_alpha_i - n_beta_i
and the singly-occupied ones are the HIGHEST occupied alphas of that irrep --
which is what makes them SOMOs rather than an arbitrary choice.

WHERE THE TWO ROUTES DISAGREE, TRUST FULL VALENCE -- when norb says the space is
full valence. That is not a preference; it is measured. On `cn` the interleave
returns 7 and the confirmed answer is 9, because CN's a1 valence set reaches down
to 3-sigma (3 occupied + 1 virtual) while interleaving takes HOMO, LUMO, HOMO-1,
LUMO+1 (2 occupied + 2 virtual). That is exactly the limitation CLAUDE.md
attaches to the rule -- "broken by a space deliberately reaching down to a lower
sigma orbital" -- and a full-valence space in an irrep with an unbalanced
occupied/virtual split is that case, routinely. The failure UNDER-counts, so a
derived nel smaller than the valence count is the symptom to look for.

NOT covered by either route: a space reaching UP to a diffuse acceptor. Subtract
any diffuse orbital from its irrep's count before interleaving, and note that
such a space is not full valence either, so neither route applies unaided.

Usage:
    python qtools/derive_nel.py --atoms C,O,H,H --charge 1 --norb 10 \
        [--out runs/<id>/guess_sym/g.out --want "a1:5,b1:2,b2:3"]
    python qtools/derive_nel.py --self-test
"""
from __future__ import annotations

import argparse
import re
import sys
from collections import defaultdict

ROW = re.compile(
    r"^\s*(\d+)\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s+(\d+)-(\S+)\s*$")


def _norm(label: str) -> str:
    t = label.strip().lower()
    for a, b in ((u"’", "'"), (u"‘", "'"),
                 (u"”", '"'), (u"“", '"')):
        t = t.replace(a, b)
    return t.replace("''", '"')


def parse_orbitals(text: str):
    """-> (spin -> [(mo, occ, energy, irrep)]).  spin 'a' always present."""
    out = {"a": [], "b": []}
    spin, inblock = "a", False
    for ln in text.splitlines():
        s = ln.strip()
        if s.startswith("ORBITAL ENERGIES"):
            inblock, spin = True, "a"
            continue
        if not inblock:
            continue
        if "SPIN UP" in s:
            spin = "a"
            continue
        if "SPIN DOWN" in s:
            spin = "b"
            continue
        m = ROW.match(ln)
        if m:
            out[spin].append((int(m.group(1)), float(m.group(2)),
                              float(m.group(3)), _norm(m.group(6))))
        elif out["a"] and s and not s[0].isdigit() and "NO" not in s:
            if s.startswith("-") or s.startswith("*"):
                continue
            inblock = False
    return out


def occupations(orbs):
    """Spatial orbital -> occupation, per irrep, handling RHF and UHF.

    Returns irrep -> (occupied, virtual) where each is a list of
    (energy, occupation) with `occupied` sorted HOMO-first (energy descending)
    and `virtual` sorted LUMO-first (energy ascending).
    """
    a, b = orbs["a"], orbs["b"]
    per = defaultdict(lambda: {"occ": [], "vir": []})
    if not b:                                     # RHF/ROHF: one listing
        for _, occ, e, ir in a:
            # occupation > 0 is the rule -- a ROHF SOMO at 1.0 is OCCUPIED
            (per[ir]["occ"] if occ > 0 else per[ir]["vir"]).append((e, occ))
    else:                                         # UHF: recombine the spins
        na = defaultdict(list)
        nb = defaultdict(int)
        for _, occ, e, ir in a:
            if occ > 0:
                na[ir].append(e)
        for _, occ, e, ir in b:
            if occ > 0:
                nb[ir] += 1
        for _, occ, e, ir in a:
            if occ > 0:
                continue
            per[ir]["vir"].append((e, 0.0))
        for ir, es in na.items():
            es = sorted(es)                       # low to high
            nsingle = len(es) - nb.get(ir, 0)
            for k, e in enumerate(es):
                # the highest occupied alphas of this irrep are the SOMOs
                per[ir]["occ"].append((e, 1.0 if k >= len(es) - nsingle else 2.0))
    for ir in per:
        per[ir]["occ"].sort(key=lambda t: -t[0])  # HOMO first
        per[ir]["vir"].sort(key=lambda t: t[0])   # LUMO first
    return per


def derive(per, want):
    """Interleave occupied-first in each irrep; return (nel, detail, problems)."""
    nel, detail, problems = 0, [], []
    for ir, n in sorted(want.items()):
        if n == 0:
            continue
        o, v = list(per.get(ir, {}).get("occ", [])), list(per.get(ir, {}).get("vir", []))
        taken_o, io, iv = [], 0, 0
        for k in range(n):
            if k % 2 == 0 and io < len(o):
                taken_o.append(o[io]); io += 1
            elif iv < len(v):
                iv += 1
            elif io < len(o):
                taken_o.append(o[io]); io += 1
            else:
                problems.append("irrep %s: only %d orbitals available, %d wanted"
                                % (ir, len(o) + len(v), n))
                break
        e = sum(occ for _, occ in taken_o)
        nel += e
        detail.append("%-5s want %d -> %d occ (%g e) + %d virt"
                      % (ir, n, io, e, iv))
    return int(round(nel)), detail, problems


def naive_midpoint(per, want):
    """The WRONG method CLAUDE.md names, kept only so the self-test can show
    the two disagree. Never call this to produce a number."""
    nel = 0
    for ir, n in want.items():
        if n == 0:
            continue
        o = per.get(ir, {}).get("occ", [])
        v = per.get(ir, {}).get("vir", [])
        if not o or not v:
            continue
        mid = (o[0][0] + v[0][0]) / 2.0
        allo = sorted(o + v, key=lambda t: abs(t[0] - mid))[:n]
        nel += sum(occ for _, occ in allo)
    return int(round(nel))


def parse_want(s):
    c = {}
    for part in s.split(","):
        k, v = part.split(":")
        c[_norm(k)] = int(v)
    return c


# (Z, core orbitals, valence orbitals) -- minimal-basis valence, the definition
# a "full valence active space" footnote means. Third-row main group keeps 3s3p
# as valence (4 orbitals) with 1s2s2p as core (5); 3d metals take 3d+4s (6
# orbitals) with everything through 3p as core (9).
ATOM = {
    "H": (1, 0, 1), "He": (2, 0, 1),
    "Li": (3, 1, 4), "Be": (4, 1, 4), "B": (5, 1, 4), "C": (6, 1, 4),
    "N": (7, 1, 4), "O": (8, 1, 4), "F": (9, 1, 4), "Ne": (10, 1, 4),
    "Na": (11, 5, 4), "Mg": (12, 5, 4), "Al": (13, 5, 4), "Si": (14, 5, 4),
    "P": (15, 5, 4), "S": (16, 5, 4), "Cl": (17, 5, 4), "Ar": (18, 5, 4),
    "K": (19, 9, 4), "Ca": (20, 9, 4),
    "Sc": (21, 9, 6), "Ti": (22, 9, 6), "V": (23, 9, 6), "Cr": (24, 9, 6),
    "Mn": (25, 9, 6), "Fe": (26, 9, 6), "Co": (27, 9, 6), "Ni": (28, 9, 6),
    "Cu": (29, 9, 6), "Zn": (30, 9, 6),
}


def full_valence(atoms, charge):
    """-> (n_electrons_total, n_core_orbitals, n_valence_orbitals, n_valence_e).

    Needs only the atom list and the charge -- no orbital listing, no run.
    """
    unknown = [a for a in atoms if a.capitalize() not in ATOM]
    if unknown:
        raise SystemExit("no valence definition for %s -- add it to ATOM "
                         "rather than guessing" % sorted(set(unknown)))
    z = sum(ATOM[a.capitalize()][0] for a in atoms)
    nc = sum(ATOM[a.capitalize()][1] for a in atoms)
    nv = sum(ATOM[a.capitalize()][2] for a in atoms)
    ntot = z - charge
    return ntot, nc, nv, ntot - 2 * nc


def atoms_from_xyz(path):
    lines = open(path).read().splitlines()
    n = int(lines[0].split()[0])
    return [ln.split()[0] for ln in lines[2:2 + n] if ln.split()]


def run(path, want):
    per = occupations(parse_orbitals(open(path, errors="replace").read()))
    if not per:
        raise SystemExit("no ORBITAL ENERGIES listing in %s" % path)
    return derive(per, want) + (per,)


def self_test():
    """Three known-correct cases, each CONFIRMED by an exact reproduction.

    These are not self-consistency checks: for every one of them the derived
    nel was submitted and the resulting CASSCF/NEVPT2 energies matched the
    published values to the printed digits, which a wrong electron count
    cannot do (it shifts the window by an orbital or two and the energy moves
    by eV). So agreeing with them is real evidence.

    The test is also DISCRIMINATING in two directions, which is the point:
    the known-wrong midpoint ranking must disagree, and the frontier
    interleave must be seen to disagree on cn specifically -- if a later edit
    ever made the interleave silently "agree" everywhere, that would mean the
    valence route had stopped being consulted and the tool had regressed to
    the rule that gets cn wrong.
    """
    cases = [
        # name    atoms                    charge  published norb  confirmed nel
        ("ch2o+", ["C", "O", "H", "H"], 1, 10, 11,
         "runs/ch2o+__s00/guess_sym/g.out", "a1:5,b1:2,b2:3"),
        ("cn",    ["C", "N"],           0,  8,  9,
         "runs/cn__s00/guess_sym/g.out", "a1:4,b1:2,b2:2"),
        ("bo2",   ["B", "O", "O"],      0, 12, 15,
         "runs/bo2__s00/guess_sym/g.out",
         "ag:3,b3u:2,b2u:2,b1g:0,b1u:3,b2g:1,b3g:1,au:0"),
    ]
    import os
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    fails = 0
    midpoint_disagreed = interleave_disagreed = 0
    for name, atoms, charge, norb, expect, rel, want_s in cases:
        ntot, nc, nv, nve = full_valence(atoms, charge)
        is_fv = (nv == norb)
        ok = is_fv and nve == expect
        print("%-6s valence: N=%2d core=%d -> %2d valence orbitals vs published "
              "norb %2d %s ; nel = %2d (confirmed %2d)  %s"
              % (name, ntot, nc, nv, norb,
                 "MATCH -> full valence" if is_fv else "DIFFER -> not full valence",
                 nve, expect, "ok" if ok else "FAIL"))
        fails += 0 if ok else 1

        p = os.path.join(here, rel)
        if os.path.exists(p):
            want = parse_want(want_s)
            nel_i, _, problems, per = run(p, want)
            if nel_i != expect:
                interleave_disagreed += 1
            print("       frontier interleave gives %d %s"
                  % (nel_i, "(agrees)" if nel_i == expect else
                     "(DISAGREES -- valence route is the one to trust here)"))
            if naive_midpoint(per, want) != nel_i:
                midpoint_disagreed += 1
        else:
            print("       (no guess output on disk; interleave not cross-checked)")

    if midpoint_disagreed == 0:
        print("FAIL: the known-wrong midpoint method agreed everywhere -- "
              "this test cannot distinguish the rule from the bug")
        fails += 1
    if interleave_disagreed == 0:
        print("FAIL: the frontier interleave agreed on every case, including cn "
              "where it is known to return 7 -- the valence route is not being "
              "exercised and the test has gone tautological")
        fails += 1
    else:
        print("known-wrong checks: midpoint disagreed on %d cases, frontier "
              "interleave disagreed on %d (cn expected) -- both discriminating"
              % (midpoint_disagreed, interleave_disagreed))
    print("self-test: %s" % ("all checks pass" if not fails else "%d FAILURES" % fails))
    return fails


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--atoms", help="comma-separated, e.g. C,O,H,H")
    ap.add_argument("--xyz", help="read the atom list from this .xyz instead")
    ap.add_argument("--charge", type=int, default=0)
    ap.add_argument("--norb", type=int, help="the PUBLISHED orbital count")
    ap.add_argument("--out", help="a symmetry SCF output, for the interleave")
    ap.add_argument("--want")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        sys.exit(self_test())

    atoms = None
    if a.xyz:
        atoms = atoms_from_xyz(a.xyz)
    elif a.atoms:
        atoms = [x.strip() for x in a.atoms.split(",") if x.strip()]

    verdict = None
    if atoms:
        ntot, nc, nv, nve = full_valence(atoms, a.charge)
        print("valence counting (needs no run):")
        print("  %d electrons, %d core orbitals -> %d valence orbitals, "
              "%d valence electrons" % (ntot, nc, nv, nve))
        if a.norb is not None:
            if nv == a.norb:
                verdict = nve
                print("  published norb %d == valence orbitals -> FULL VALENCE, "
                      "so nel = %d" % (a.norb, nve))
            else:
                print("  published norb %d != valence orbitals %d -> NOT full "
                      "valence; the interleave below applies instead"
                      % (a.norb, nv))
        else:
            print("  pass --norb to test the full-valence claim")

    if a.out and a.want:
        want = parse_want(a.want)
        nel, detail, problems, _ = run(a.out, want)
        print("frontier interleave (%s):" % a.out)
        for d in detail:
            print("  " + d)
        for p in problems:
            print("  WARNING: " + p)
        print("  interleaved nel = %d" % nel)
        if verdict is not None and nel != verdict:
            print("  NOTE the two routes DISAGREE (%d vs %d). Trust the valence "
                  "count: the interleave under-counts whenever an irrep's "
                  "valence set is not its balanced frontier set, which is what "
                  "it does on cn (7 vs the confirmed 9)." % (nel, verdict))
        elif verdict is None:
            verdict = nel
            print("  (frontier assumption: valid only if the space is the "
                  "frontier set in each irrep -- subtract any diffuse orbital "
                  "from its irrep's count first)")

    if verdict is None:
        ap.error("give --atoms/--xyz with --norb, or --out with --want")
    print("nel = %d" % verdict)


if __name__ == "__main__":
    main()
