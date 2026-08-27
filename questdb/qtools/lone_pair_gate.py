#!/usr/bin/env python3
"""Is the published DONOR orbital missing from the active window?

S220. thiopropynal__s00 and __s01 both carried a ~+3 eV residual while passing
every readback: realised per-irrep counts MATCHED the published ones, ground
below HF, healthy CI weight. The defect was invisible to all of it -- the
heteroatom lone pair that the published state uses as its DONOR sat just below
the active window, with an ordinary sigma orbital occupying its slot, so the
computed root was an in-plane pi->pi* excitation being scored against a
published n->pi*. A within-irrep rotation moved the lone pair in and both specs
went to within 0.014 eV at both CASSCF and NEVPT2.

This is readback 3's own warning made mechanical: A MATCHING COUNT IS NOT A
MATCHING SPACE. Only orbital composition sees it.

WHAT IS CHECKED, and what deliberately is not:

  * Only specs whose published state label names an n donor (n,pi*), since the
    check is about a DONOR orbital that must be present. A pi->pi* state has no
    lone-pair donor and is silently skipped rather than flagged.
  * The ACTIVE orbitals, not the inactive ones. The first version of this gate
    asked whether a heteroatom in-plane lone pair sits BELOW the window, and its
    own known-negative test refuted it: after the repair that fixed both specs,
    an orbital 45% on sulfur in-plane REMAINS below the window and always will.
    A heteroatom has TWO in-plane lone pairs -- the n, which the state uses, and
    the sigma lone pair, which CLAUDE.md says does not participate in n->pi* and
    belongs outside. So "a lone pair is below the window" is true of correct and
    incorrect spaces alike. What separates them is whether one is INSIDE:
    measured on the two repaired specs, the best active heteroatom in-plane
    weight went from ~33% (donor absent) to ~70% (donor present).
  * "Lone pair" means >= LP_MIN_PCT of the orbital on heteroatom IN-PLANE p
    functions. WHICH p functions are in-plane is READ FROM THE GEOMETRY, never
    assumed. The first version hardcoded px+py, which is correct only when the
    molecular plane is xy -- true for Cs, where ORCA's convention (manual 2.19.4)
    puts the mirror plane in xy, and FALSE for C2v, where a vertical mirror plane
    becomes xz so the pi direction is py and in-plane means px+pz. That error
    made the gate report "no donor present" for pyridine__s00, whose MO17 is
    ACTIVE and carries N pz 52.3% -- the nitrogen lone pair, sitting exactly
    where it belongs. It would have sent me rotating a correct space.

THIS REPORTS A SUSPICION, NOT A VERDICT. It cannot say WHICH in-plane orbital is
the n and which is the sigma lone pair: for a carbonyl whose C=O bond lies at an
angle to the frame axes, both are near-equal px/py mixtures and the Loewdin
populations do not separate them (measured on propynal__s01, where rotating the
wrong one in changed nothing). So a hit means "composition is worth reading by
hand here", and the rotation target still has to be chosen from the geometry.

Usage:  python qtools/lone_pair_gate.py [mol_id ...]
        python qtools/lone_pair_gate.py --self-test
"""
from __future__ import annotations

import csv
import glob
import os
import re
import sys

QDBM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

LP_MIN_PCT = 40.0          # one heteroatom's in-plane p weight, summed
HEAVY = ("O", "N", "S", "Se", "P")
NEAR_DOUBLE = 1.90         # a donor lone pair is essentially doubly occupied


def latest_out(mol_id, attempt=None):
    if attempt:
        p = os.path.join(QDBM, "runs", mol_id, "attempt_%02d" % int(attempt),
                         "%s.out" % mol_id)
        return p if os.path.exists(p) else None
    c = [p for p in sorted(glob.glob(os.path.join(
        QDBM, "runs", mol_id, "attempt_*", "%s.out" % mol_id)))
        if re.match(r"^attempt_\d+$", os.path.basename(os.path.dirname(p)))]
    return c[-1] if c else None


def active_range(txt):
    m = re.search(r"Active\s+(\d+)\s*-\s*(\d+)", txt)
    return (int(m.group(1)), int(m.group(2))) if m else (None, None)


def loewdin_columns(txt):
    """-> {mo: {(atom_idx, elem, ao): pct}}, plus {mo: occupation}."""
    i = txt.find("LOEWDIN REDUCED ACTIVE MOs")
    if i < 0:
        return {}, {}
    comp, occ = {}, {}
    for chunk in re.split(r"\n\s*\n", txt[i:i + 20000]):
        lines = chunk.strip("\n").splitlines()
        if len(lines) < 4:
            continue
        head = lines[0].split()
        if not head or not all(x.isdigit() for x in head):
            continue
        idx = [int(x) for x in head]
        try:
            occs = [float(x) for x in lines[2].split()]
        except ValueError:
            continue
        if len(occs) == len(idx):
            for k, o in zip(idx, occs):
                occ[k] = o
        for ln in lines[4:]:
            m = re.match(r"\s*(\d+)\s+(\S+)\s+(\S+)\s+(.*)$", ln)
            if not m:
                continue
            atom, el, ao, rest = m.groups()
            vals = rest.split()
            if len(vals) != len(idx):
                continue
            for k, v in zip(idx, vals):
                try:
                    f = float(v)
                except ValueError:
                    continue
                comp.setdefault(k, {})[(int(atom), el, ao)] = f
    return comp, occ


def plane_normal_axis(txt):
    """-> 'x'|'y'|'z'|None: the axis the planar molecule has ~zero extent along.

    Read from ORCA's own printed coordinates rather than assumed from the point
    group, because the two differ: manual 2.19.4 puts a Cs mirror plane in xy but
    a C2v vertical plane in xz, so the pi direction is pz for one and py for the
    other. Returns None for a non-planar molecule, where "in-plane" is undefined
    and the gate should stay silent rather than guess.
    """
    i = txt.find("CARTESIAN COORDINATES (ANGSTROEM)")
    if i < 0:
        return None
    xs, ys, zs = [], [], []
    for ln in txt[i:i + 4000].splitlines()[2:]:
        p = ln.split()
        if len(p) != 4:
            if xs:
                break
            continue
        try:
            xs.append(float(p[1])); ys.append(float(p[2])); zs.append(float(p[3]))
        except ValueError:
            break
    if len(xs) < 3:
        return None
    spread = {"x": max(xs) - min(xs), "y": max(ys) - min(ys), "z": max(zs) - min(zs)}
    ax = min(spread, key=spread.get)
    return ax if spread[ax] < 1e-3 else None


def inplane_heteroatom_weight(rows, normal="z"):
    """-> (total_pct, label): in-plane p summed over ALL heteroatoms, not the best one.

    Summed, never per-atom-maximum. In a polyaza ring the n orbitals are
    DELOCALISED symmetric/antisymmetric combinations over several equivalent
    nitrogens, so no single atom carries much: tetrazine's active n orbital shows
    about 17% on each of four N, which a per-atom test reads as 17% and flags,
    while the orbital is really ~68% nitrogen in-plane and perfectly correct.
    That is the delocalisation trap CLAUDE.md documents for expected_active_atoms
    -- "a pi orbital over equivalent ring carbons has its dominant atom decided
    by noise" -- and it caused this gate to flag all 13 tetrazine specs, all 6
    pyrimidine and all 5 pyridine ones on its first run. For a single-heteroatom
    molecule the sum and the maximum coincide, so the thiopropynal cases that
    calibrated the thresholds are unaffected.
    """
    inplane = tuple("p" + a for a in "xyz" if a != normal)
    tot = 0.0
    atoms = set()
    for (atom, el, ao), pct in rows.items():
        if el in HEAVY and ao in inplane:
            tot += pct
            atoms.add("%s%d" % (el, atom))
    if not atoms:
        return 0.0, ""
    return tot, "in-plane p on " + "+".join(sorted(atoms))


def check(mol_id, attempt=None):
    """-> (verdict, note). verdict in {SUSPECT, ok, n/a}."""
    out = latest_out(mol_id, attempt)
    if not out:
        return "n/a", "no output"
    txt = open(out, errors="replace").read()
    lo, hi = active_range(txt)
    if lo is None:
        return "n/a", "no 'Determined orbital ranges' block"
    comp, occ = loewdin_columns(txt)
    if not comp:
        return "n/a", "no LOEWDIN REDUCED ACTIVE MOs block"
    normal = plane_normal_axis(txt)
    if normal is None:
        return "n/a", "molecule is not planar -- 'in-plane p' is undefined here"
    # No heteroatom anywhere -> there is no lone-pair donor to look for. vinyl
    # reached SUSPECT this way on the first run purely because its state label
    # matched the n-donor regex.
    if not any(el in HEAVY for rows in comp.values() for (_a, el, _ao) in rows):
        return "n/a", "molecule has no heteroatom -- no lone-pair donor to find"
    # Is a heteroatom in-plane lone pair present among the ACTIVE orbitals?
    inside = [k for k in comp if lo <= k <= hi]
    if not inside:
        return "n/a", "no active orbitals parsed"
    best, best_mo, best_lab = 0.0, None, ""
    for mo in inside:
        pct, lab = inplane_heteroatom_weight(comp[mo], normal)
        if pct > best:
            best, best_mo, best_lab = pct, mo, lab
    if best >= LP_MIN_PCT:
        return "ok", ("MO%d carries %.1f%% %s inside the window (%d-%d) -- a donor "
                      "lone pair is present" % (best_mo, best, best_lab, lo, hi))
    outside = [k for k in comp if k < lo and occ.get(k, 0.0) >= NEAR_DOUBLE
               and inplane_heteroatom_weight(comp[k], normal)[0] >= LP_MIN_PCT]
    extra = (" and one IS available just below (MO%s)" % max(outside)) if outside else ""
    return "SUSPECT", ("no active orbital carries >=%.0f%% heteroatom in-plane p "
                       "(best is MO%s at %.1f%%, pi axis %s) in window %d-%d%s -- the published "
                       "donor is likely outside the space"
                       % (LP_MIN_PCT, best_mo, best, normal, lo, hi, extra))


def wants_n_donor(spec_row):
    lab = (spec_row.get("state_labels") or "") + (spec_row.get("state_characters") or "")
    return bool(re.search(r"\bn\s*[,→-]|\(n[,_]|n\s*->", lab, re.I))


def self_test():
    fails = 0
    # KNOWN-POSITIVE: the two specs whose repair validated this whole approach,
    # read at their PRE-rotation attempt_01 where the lone pair was still outside.
    for m in ("thiopropynal__s00", "thiopropynal__s01"):
        v, note = check(m, 1)
        if v != "SUSPECT":
            print("FAIL %s attempt_01 should be SUSPECT, got %s (%s)" % (m, v, note))
            fails += 1
    # KNOWN-NEGATIVE: the same specs AFTER the rotation -- the lone pair is now
    # inside the window, so the gate must fall silent. Without this the check
    # could be a constant "SUSPECT" and every test above would still pass.
    for m, att in (("thiopropynal__s00", 2), ("thiopropynal__s01", 2)):
        v, note = check(m, att)
        if v == "SUSPECT":
            print("FAIL %s attempt_%02d still SUSPECT after the repair: %s" % (m, att, note))
            fails += 1
    # The label filter must actually discriminate, or every spec gets checked.
    rows = {r["mol_id"]: r for r in csv.DictReader(
        open(os.path.join(QDBM, "logs", "spec_index.csv")))}
    n_yes = sum(1 for r in rows.values() if wants_n_donor(r))
    if n_yes == 0 or n_yes == len(rows):
        print("FAIL wants_n_donor selected %d of %d specs -- not discriminating"
              % (n_yes, len(rows)))
        fails += 1
    print("self-test: %s" % ("all checks pass" if not fails else "%d FAILURES" % fails))
    return fails


def main(argv):
    rows = {r["mol_id"]: r for r in csv.DictReader(
        open(os.path.join(QDBM, "logs", "spec_index.csv")))}
    ids = [a for a in argv[1:] if not a.startswith("-")]
    if not ids:
        ids = [m for m, r in rows.items() if wants_n_donor(r)]
    tal = {}
    for m in sorted(ids):
        v, note = check(m)
        tal[v] = tal.get(v, 0) + 1
        if v == "SUSPECT":
            print("   %-28s %s" % (m, note))
    print("   --- " + "  ".join("%s %d" % (k, v) for k, v in sorted(tal.items())))
    return 0


if __name__ == "__main__":
    sys.exit(self_test() if "--self-test" in sys.argv else main(sys.argv))
