#!/usr/bin/env python3
"""Read back a SYMMETRY-FREE run and lay it beside its published values.

`readback.py` is built around readback 3 (the realised per-irrep space), which
ORCA does not print without `! UseSym` -- it correctly reports `(no symmetry)`
and MISMATCH rather than passing silently. For the S51 route that check is simply
unavailable, so what remains has to be gathered and judged explicitly:

  * readback 1, the HF gate -- the check that catches the S51 corruption itself;
  * readback 2, the ground CI weight;
  * the active occupations, which must sum to `nel` (a weak but free check that
    the window is the intended one);
  * the dominant CI configuration of EVERY root, because without irrep labels the
    target has to be identified by character;
  * degeneracy between roots, which identifies Pi/Delta terms positively.

Written once and reused rather than re-derived per molecule: CLAUDE.md records
that every false verdict in a scoring pass traced to a bug in throwaway Python,
and that the rewrite is where the bug gets reintroduced.

Usage:
    python qtools/score_nosym.py <mol_id> [...]
    python qtools/score_nosym.py --self-test
"""
from __future__ import annotations

import csv
import glob
import os
import re
import sys

QDBM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(QDBM, "qtools"))
HARTREE_EV = 27.211386245988


def hf_gate(name, geometry=None):
    """HF gate, preferring an entry keyed on this spec's own GEOMETRY.

    `hf_reference.csv` keys on the molecule, but five molecules in this set span
    TWO structures (the `[F]` rows), and the gate differs measurably between
    them -- 0.054 Eh for cyanogen_1 vs cyanogen_2. A gate from the wrong geometry
    is the same class of error CLAUDE.md warns about for a wrong charge or spin
    state: it silently passes corrupt runs and fails sound ones.
    """
    rows = list(csv.DictReader(open(os.path.join(QDBM, "logs", "hf_reference.csv"))))
    if geometry:
        stem = os.path.basename(geometry).rsplit(".", 1)[0]
        for r in rows:
            if r["molecule"] == stem:
                return float(r["hf_energy_eh"])
    for r in rows:
        if r["molecule"] == name:
            return float(r["hf_energy_eh"])
    return None


def spec(mol_id):
    for r in csv.DictReader(open(os.path.join(QDBM, "logs", "spec_index.csv"))):
        if r["mol_id"] == mol_id:
            return r
    return None


def read(path):
    """-> dict of everything a symmetry-free run can be judged on."""
    t = open(path, errors="replace").read()
    out = {"normal": "ORCA TERMINATED NORMALLY" in t,
           "converged": bool(re.search(
               r"THE CAS-SCF (ENERGY|GRADIENT)\s+HAS CONVERGED|"
               r"THE CASSCF CALCULATION HAS CONVERGED|CASSCF CONVERGED AFTER", t)),
           "blocks": [], "nevpt2": []}
    m = re.search(r"N\(occ\)=\s*([0-9.\s]+)", t)
    out["noons"] = [float(x) for x in m.group(1).split()] if m else []
    # Roots ONLY from inside CAS-SCF STATES blocks -- `ROOT ... E=` also appears
    # in the orbital-optimisation log, and pooling those puts iterates into the
    # spectrum (CLAUDE.md).
    for b in re.finditer(r"CAS-SCF STATES FOR BLOCK\s+(\d+)\s+MULT=\s*(\d+)[^\n]*\n(.*?)"
                         r"(?=CAS-SCF STATES FOR BLOCK|\n\s*-{20,}|\Z)", t, re.S):
        roots = []
        for r in re.finditer(r"ROOT\s+(\d+):\s+E=\s*(-?\d+\.\d+)[^\n]*\n"
                             r"((?:\s+[\d.]+ \[[^\]]*\]:.*\n)*)", b.group(3)):
            cfg = re.findall(r"([\d.]+) \[\s*\d+\]:\s*(\S+)", r.group(3))[:3]
            roots.append({"root": int(r.group(1)), "E": float(r.group(2)), "cfg": cfg})
        if roots:
            out["blocks"].append({"block": int(b.group(1)), "mult": int(b.group(2)),
                                  "roots": roots})
    # Transition dipole components per root. In an abelian group each component
    # spans a known irrep, so from a totally symmetric ground state the
    # polarisation names the excited state's symmetry directly -- CLAUDE.md's
    # identification route 3, and ORCA prints it even with symmetry OFF. This is
    # what distinguishes states the symmetry-free route otherwise cannot:
    # measured on cyclopropenethione, whose single computed n->pi* root came back
    # with fosc = 0 in every component, i.e. DARK, i.e. A2 (the only dark irrep
    # in C2v) -- fixing it as s00's target and NOT s01's B1.
    j = t.find("ABSORPTION SPECTRUM VIA TRANSITION ELECTRIC DIPOLE MOMENTS")
    if j >= 0:
        for l in t[j:j + 2500].splitlines():
            g = re.match(r"\s*\S+\s+->\s+(\S+)\s+([\d.]+)\s+\S+\s+\S+\s+([\d.E+-]+)\s+"
                         r"([\d.E+-]+)\s+(-?[\d.E+-]+)\s+(-?[\d.E+-]+)\s+(-?[\d.E+-]+)", l)
            if g:
                out.setdefault("dipole", []).append(
                    {"to": g.group(1), "eV": float(g.group(2)), "fosc": float(g.group(3)),
                     "dx": float(g.group(5)), "dy": float(g.group(6)), "dz": float(g.group(7))})

    i = t.find("NEVPT2 TRANSITION ENERGIES")
    if i >= 0:
        seg = t[i:t.find("NEVPT2 CORRECTION", i)]
        for l in seg.splitlines():
            g = re.match(r"\s*(\d+):\s+(\d+)\s+(\d+)\s+(-?[\d.]+)\s+(-?[\d.]+)", l)
            if g:
                out["nevpt2"].append({"root": int(g.group(2)), "mult": int(g.group(3)),
                                      "eV": float(g.group(5))})
    return out


def _mp2_correlation(name):
    """|E(MP2) - E(SCF)| from the molecule's own `nat` guess job, or None."""
    if not name:
        return None
    rows = [r for r in csv.DictReader(open(os.path.join(QDBM, "logs", "spec_index.csv")))
            if r["canonical_name"] == name]
    if not rows:
        return None
    first = sorted(r["mol_id"] for r in rows)[0]
    p = os.path.join(QDBM, "runs", first, "guess_nat", "g.out")
    if not os.path.exists(p):
        return None
    t = open(p, errors="replace").read()
    scf = re.findall(r"Total Energy       :\s+(-?\d+\.\d+)", t)
    mp2 = re.findall(r"MP2 TOTAL ENERGY:\s+(-?\d+\.\d+)", t)
    if not scf or not mp2:
        return None
    return abs(float(mp2[-1]) - float(scf[-1]))


def report(mol_id):
    outs = sorted(glob.glob(os.path.join(QDBM, "runs", mol_id, "attempt_*", "*.out")))
    outs = [o for o in outs if "_stale_" not in o]
    if not outs:
        print("%s: no output" % mol_id)
        return
    r = spec(mol_id)
    d = read(outs[-1])
    hf = hf_gate(r["canonical_name"], r.get("geometry")) if r else None
    print("=== %s   %s" % (mol_id, (r or {}).get("state_labels", "")))
    print("    file        : %s" % os.path.relpath(outs[-1], QDBM))
    print("    terminated  : %s   converged: %s" % (d["normal"], d["converged"]))
    if not d["blocks"]:
        print("    NO CAS-SCF STATES blocks -- nothing to score")
        return
    ground = min(rt["E"] for b in d["blocks"] for rt in b["roots"])
    if hf is not None:
        dv = ground - hf
        # Three bands, not two. The old wording printed "BELOW HF (ok)" for any
        # dv <= 0.05, so a ground ABOVE HF but inside the state-average allowance
        # -- triazine__s03 at +0.0318 Eh -- was reported as below it. The
        # allowance is real (a wide state-average can sit marginally above), but
        # calling it "below" is simply wrong and hides which side of HF the run is
        # on, which is the one thing readback 1 exists to say.
        verdict = ("BELOW HF (ok)" if dv <= 0.0 else
                   "above HF by %.1f mEh -- within the state-average allowance, not "
                   "corruption" % (1000 * dv) if dv <= 0.05 else
                   "ABOVE HF -- CORRUPT")
        # Readback 1 as CLAUDE.md states it is one-sided: it catches a ground
        # ABOVE HF and says nothing about one implausibly far BELOW. A CASSCF over
        # a small active space recovers STATIC correlation only, so it cannot beat
        # the molecule's own MP2 correlation energy -- which the `nat` guess job
        # already computed and left on disk. thiophene__s06 came back 1.02 Eh
        # below HF against an MP2 correlation of 0.83 Eh, and the one-sided check
        # called it "ok"; the cause was a stray `! DKH` making the two energies
        # different Hamiltonians entirely.
        mp2 = _mp2_correlation((r or {}).get("canonical_name"))
        if mp2 is not None and -dv > mp2 + 0.05:
            verdict = ("IMPLAUSIBLE: %.3f Eh below HF exceeds this molecule's MP2 "
                       "correlation energy of %.3f Eh -- a small active space cannot "
                       "recover that. Check the Hamiltonians match (DKH/ZORA) before "
                       "reading any number below." % (-dv, mp2))
        print("    [1] ground  : %.6f Eh vs HF %.6f -> %+.4f Eh   %s"
              % (ground, hf, dv, verdict))
    else:
        print("    [1] ground  : %.6f Eh" % ground)
        print("    *** READBACK 1 UNAVAILABLE: no HF gate registered for %r. This run is "
              "UNSCOREABLE until one is -- the HF gate is the only check that catches the "
              "corruption the symmetry-free route exists to avoid. Register it before "
              "reading any number below. ***" % (r or {}).get("canonical_name"))
    # Readback 2 must read the GROUND root's weight -- the lowest-energy root
    # across ALL blocks. Taking blocks[0] root 0 is wrong whenever the first
    # block is not the ground multiplicity, which is exactly the case for every
    # spec that targets a triplet and carries a ground block: pyrimidine__s10
    # reported 0.99996 (a triplet root, legitimately single-determinant) where
    # its actual ground weight is 0.97291.
    _gr = min((rt for b in d["blocks"] for rt in b["roots"]), key=lambda r: r["E"])
    if _gr["cfg"]:
        w, c = _gr["cfg"][0]
        note = ("   *** SINGLE DETERMINANT: the active space is contributing nothing "
                "(readback 2) ***" if float(w) >= 0.99 else "")
        print("    [2] CI weight: %s  config %s   (ground root, lowest of all blocks)%s"
              % (w, c, note))
    if d["noons"]:
        print("    occupations : %s   (sum %.3f)"
              % (" ".join("%.4f" % x for x in d["noons"]), sum(d["noons"])))
    for b in d["blocks"]:
        for rt in b["roots"]:
            dE = (rt["E"] - ground) * HARTREE_EV
            cfg = "  ".join("%s %s" % (w, c) for w, c in rt["cfg"][:2])
            print("    mult %d root %d  dE = %8.4f eV   %s" % (b["mult"], rt["root"], dE, cfg))
    for p in d.get("dipole", []):
        # fosc is the primary criterion, not the largest component. A state can
        # have a component at exactly the component threshold and still be dark:
        # benzoquinone's root 1 has fosc = 0.000000 with DX = -0.0001, which a
        # max-component test labels "x-pol" and a fosc test correctly calls DARK.
        # That distinction decides the state here -- in D2h, B2g <- Ag is g->g
        # forbidden while B1u is z-allowed.
        big = max(abs(p["dx"]), abs(p["dy"]), abs(p["dz"]))
        pol = ("DARK (fosc=%.2g)" % p["fosc"] if p["fosc"] < 1e-6 or big < 1e-4 else
               "x-pol" if abs(p["dx"]) == big else "y-pol" if abs(p["dy"]) == big else "z-pol")
        print("    dipole -> %-8s %7.4f eV  fosc %.6f  DX %+.4f DY %+.4f DZ %+.4f   %s"
              % (p["to"], p["eV"], p["fosc"], p["dx"], p["dy"], p["dz"], pol))
    for n in d["nevpt2"]:
        print("    NEVPT2 mult %d root %d = %.3f eV" % (n["mult"], n["root"], n["eV"]))
    try:
        import published_values as PV
        vals, note = PV.resolve(mol_id)
        print("    published   : %s   [%s]"
              % ({k: vals[k] for k in ("CASSCF", "SC-NEVPT2") if k in vals}, note[:60]))
    except Exception as e:                                 # noqa: BLE001
        print("    published   : lookup failed (%s)" % e)


def self_test():
    """The two pilots that reproduced EXACTLY -- if this module stops recovering
    their numbers, it is the module that broke, not the chemistry."""
    fails = 0
    for mid, want_cas in (("cyanoacetylene__s00", 6.538),
                          ("methylenecyclopropene__s00", 4.471)):
        outs = [o for o in sorted(glob.glob(os.path.join(QDBM, "runs", mid, "attempt_*", "*.out")))
                if "_stale_" not in o]
        if not outs:
            print("note: %s output missing, skipping" % mid); continue
        d = read(outs[-1])
        if not d["blocks"] or len(d["blocks"][0]["roots"]) < 2:
            print("FAIL %s: expected 2 roots in block 0" % mid); fails += 1; continue
        rs = d["blocks"][0]["roots"]
        dE = (rs[1]["E"] - rs[0]["E"]) * HARTREE_EV
        if abs(dE - want_cas) > 0.002:
            print("FAIL %s: dE %.4f, expected %.3f" % (mid, dE, want_cas)); fails += 1
        if not rs[0]["cfg"]:
            print("FAIL %s: no CI configuration parsed" % mid); fails += 1
    # known-wrong: a file with no CAS-SCF STATES block must not fabricate roots
    d = read(os.path.join(QDBM, "logs", "sweep_notes.md"))
    if d["blocks"]:
        print("FAIL: parsed CAS-SCF blocks out of a markdown file"); fails += 1
    print("self-test: %s" % ("all checks pass" if not fails else "%d FAILURES" % fails))
    return fails


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        sys.exit(self_test())
    for m in sys.argv[1:]:
        report(m)
        print()
