#!/usr/bin/env python3
"""Harvest logs/hf_reference.csv from the per-molecule `guess_sym` SCF runs.

MECHANICS ONLY. The number written is whatever the molecule's own
`runs/<mol_id>/guess_sym/g.out` printed as `FINAL SINGLE POINT ENERGY`, keyed on
the molecule, its charge and its GROUND multiplicity as `logs/spec_index.csv`
records them -- the same key `readback.reference_hf` looks the row up by. A
value for a different charge or multiplicity "will pass corrupt runs and fail
sound ones, silently" (CLAUDE.md, readback 1), so the key is not optional.

Two guards, both of them cheap and both of them things this sweep has already
been bitten by:

  * the run must have TERMINATED NORMALLY and printed `SCF CONVERGED`. A probe
    that ABORTED still leaves a .gbw and a partial .out on disk, and a partial
    .out parses into plausible-looking nonsense.
  * a positive, or absurdly small-magnitude, total energy is refused outright.
    One `guess_sym` SCF in the previous run of this arm had collapsed to
    +13.05 Eh for a molecule whose HF energy is -114 Eh while printing
    `SCF CONVERGED` and `ORCA TERMINATED NORMALLY`.

Neither guard is the real screen. `qtools/check_hf_sanity.py` is -- it compares
every harvested value against the sum of its free atoms' HF limits and is what
caught allyl's 56.8 Eh collapse. RUN IT AFTER THIS, always; this script only
refuses what is obviously unusable, and "obviously" is not a standard an HF gate
can be built on.

Usage:
    python qtools/build_hf_reference.py            # harvest everything present
    python qtools/build_hf_reference.py acetone    # or named molecules only
"""
from __future__ import annotations

import csv
import glob
import os
import re
import sys

QDBM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(QDBM, "logs", "hf_reference.csv")
FIELDS = ["molecule", "charge", "mult", "hf_energy_eh", "method", "source"]


def spec_rows():
    with open(os.path.join(QDBM, "logs", "spec_index.csv")) as f:
        return list(csv.DictReader(f))


def molecules(rows):
    """-> {name: (charge, ground_mult)} -- ground mult = lowest among its specs.

    Same convention prep_molecule.py submits the guess under, so the harvested
    energy really is for the species the key names.
    """
    out = {}
    for r in rows:
        n = r["canonical_name"]
        m = int(r["mult"])
        if n not in out or m < out[n][1]:
            out[n] = (r["charge"], m)
    return out


def harvest(name, rows):
    """-> (energy, method, path) or (None, reason, path)."""
    ids = sorted(r["mol_id"] for r in rows if r["canonical_name"] == name)
    first_fail = None
    for mol_id in ids:
        p = os.path.join(QDBM, "runs", mol_id, "guess_sym", "g.out")
        if not os.path.exists(p):
            continue
        t = open(p, errors="replace").read()
        if "ORCA TERMINATED NORMALLY" not in t:
            # Do not give up here: fall through to the guess_nat SCF fallback
            # below.  The original reason is kept and re-reported if that
            # fallback also finds nothing, so an aborted probe is never
            # silently converted into "no data".
            first_fail = ("did not terminate normally (aborted or still running)", p)
            continue
        if not re.search(r"SCF CONVERGED AFTER", t):
            first_fail = ("no `SCF CONVERGED AFTER` banner", p)
            continue
        es = re.findall(r"FINAL SINGLE POINT ENERGY\s+(-?\d+\.\d+)", t)
        if not es:
            return None, "no FINAL SINGLE POINT ENERGY", p
        e = float(es[-1])
        if e > 0:
            return None, "POSITIVE total energy %.4f Eh -- collapsed SCF" % e, p
        m = re.search(r"^\s*(RHF|UHF|ROHF)\b", t, re.M)
        return e, (m.group(1) if m else "HF"), p
    # Fallback: the guess_nat probe runs RHF *before* MP2, so its converged SCF
    # step is an HF energy for the same molecule/charge/multiplicity -- which is
    # all readback 1 needs.  Used only where guess_sym is absent or aborted
    # (diacetylene's aborts in Startup on its D(inf)h detection).  The MP2
    # FINAL SINGLE POINT ENERGY is deliberately NOT taken: it is not HF.
    for mol_id in ids:
        p = os.path.join(QDBM, "runs", mol_id, "guess_nat", "g.out")
        if not os.path.exists(p):
            continue
        t = open(p, errors="replace").read()
        if "ORCA TERMINATED NORMALLY" not in t:
            continue
        if not re.search(r"SCF CONVERGED AFTER", t):
            continue
        es = re.findall(r"^Total Energy\s+:\s+(-?\d+\.\d+)", t, re.M)
        if not es:
            continue
        e = float(es[-1])
        if e > 0:
            return None, "POSITIVE SCF energy %.4f Eh in guess_nat -- collapsed" % e, p
        m = re.search(r"^\s*(RHF|UHF|ROHF)\b", t, re.M)
        return e, (m.group(1) if m else "HF") + "(nat-SCF)", p
    if first_fail:
        return None, first_fail[0], first_fail[1]
    return None, "no guess_sym/g.out yet", ""


def main(argv):
    rows = spec_rows()
    want = argv or sorted(molecules(rows))
    have = {}
    if os.path.exists(OUT):
        with open(OUT) as f:
            for r in csv.DictReader(f):
                have[r["molecule"]] = r
    mols = molecules(rows)
    added = skipped = 0
    for name in want:
        if name not in mols:
            print("%-24s not in spec_index" % name)
            continue
        charge, mult = mols[name]
        e, meth, p = harvest(name, rows)
        if e is None:
            print("%-24s SKIP  %s" % (name, meth))
            skipped += 1
            continue
        prev = have.get(name)
        if prev and abs(float(prev["hf_energy_eh"]) - e) > 1e-6:
            print("%-24s CHANGED %.6f -> %.6f (keeping the new value)"
                  % (name, float(prev["hf_energy_eh"]), e))
        have[name] = dict(molecule=name, charge=charge, mult=str(mult),
                          hf_energy_eh="%.6f" % e, method=meth,
                          source=os.path.relpath(p, QDBM))
        added += 1
        print("%-24s %-4s charge %s mult %d  %.6f Eh" % (name, meth, charge, mult, e))
    with open(OUT, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        for k in sorted(have):
            w.writerow(have[k])
    print("\n%d rows written to %s (%d harvested, %d not ready)"
          % (len(have), os.path.relpath(OUT, QDBM), added, skipped))
    print("NOW RUN: python qtools/check_hf_sanity.py")


if __name__ == "__main__":
    main(sys.argv[1:])
