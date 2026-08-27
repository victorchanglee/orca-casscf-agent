#!/usr/bin/env python3
"""Score an orbital's DIFFUSE character from a molden file, by Gaussian exponent.

Rule G's verification gate: a run only produced a Rydberg state if the orbital it
occupies is actually diffuse. Occupying a newly added slot is necessary and NOT
sufficient -- an extended window can pick up an ordinary valence orbital purely
because the range grew.

METHOD, as CLAUDE.md specifies it: in an `aug-` basis the augmenting function is
the LOWEST-EXPONENT shell for each (atom, angular momentum), and the molden file
lists every exponent explicitly, so no guessing is needed. The score is the
fraction of the orbital's squared coefficients carried by those lowest-exponent
shells.

WHY NOT BASIS-FUNCTION INDEX, which is the obvious shortcut: CLAUDE.md records
that scoring by index over-reports badly, because in an augmented basis the
virtual space is largely SPANNED by diffuse functions -- it flags the LUMO and
much of the virtual space. Exponent is the physical quantity; index is
bookkeeping.

CALIBRATION IS MANDATORY BEFORE QUOTING A VERDICT. CLAUDE.md: "a derived
classifier needs a sensitivity check before its verdicts are quoted, not after.
If the answer moves when the cut moves across a plausible range, it is a
threshold, not a measurement." The published separation is valence well under
0.1 against Rydberg 0.8-1.0 -- an order of magnitude. `--calibrate` runs a
known-valence and a known-Rydberg orbital through and reports whether that
separation is reproduced. If it is not, the score is NOT used.

Usage:
    python qtools/diffuse_score.py <file.molden.input> [--mo N]
    python qtools/diffuse_score.py --calibrate <valence.molden> <rydberg.molden>
    python qtools/diffuse_score.py --self-test
"""
from __future__ import annotations

import os
import re
import sys

# Spherical-harmonic function counts. ORCA writes [5D7F]/[5D9G] markers; the
# cartesian fallback is handled by reading those markers, never assumed.
SPH = {"s": 1, "p": 3, "d": 5, "f": 7, "g": 9}
CART = {"s": 1, "p": 3, "d": 6, "f": 10, "g": 15}


def parse_molden(path):
    """-> (basis_functions, mos). Each BF is a dict with atom, l, exponent_min."""
    txt = open(path, errors="replace").read()
    spherical = bool(re.search(r"^\s*\[5D", txt, re.M)) or "[5D7F]" in txt

    gto = re.search(r"\[GTO\](.*?)(?=\n\s*\[)", txt, re.S)
    if not gto:
        raise ValueError("no [GTO] section in %s" % path)

    bfs = []
    atom = None
    lines = gto.group(1).split("\n")
    i = 0
    while i < len(lines):
        ln = lines[i].strip()
        if not ln:
            i += 1
            continue
        m_at = re.match(r"^(\d+)\s+0\s*$", ln)
        if m_at:
            atom = int(m_at.group(1))
            i += 1
            continue
        m_sh = re.match(r"^([spdfgSPDFG])\s+(\d+)\s+([\d.]+)\s*$", ln)
        if m_sh and atom is not None:
            l = m_sh.group(1).lower()
            nprim = int(m_sh.group(2))
            exps = []
            for k in range(1, nprim + 1):
                if i + k >= len(lines):
                    break
                parts = lines[i + k].replace("D", "E").replace("d", "E").split()
                if parts:
                    try:
                        exps.append(float(parts[0]))
                    except ValueError:
                        pass
            nfunc = (SPH if spherical else CART).get(l, 1)
            emin = min(exps) if exps else float("inf")
            for _ in range(nfunc):
                bfs.append({"atom": atom, "l": l, "emin": emin})
            i += nprim + 1
            continue
        i += 1

    mo_sec = txt[txt.find("[MO]"):]
    mos = []
    cur = None
    for ln in mo_sec.split("\n"):
        s = ln.strip()
        if s.lower().startswith("sym="):
            if cur:
                mos.append(cur)
            cur = {"occ": 0.0, "ene": 0.0, "coef": []}
        elif s.lower().startswith("occup="):
            if cur is not None:
                cur["occ"] = float(s.split("=")[1])
        elif s.lower().startswith("ene="):
            if cur is not None:
                cur["ene"] = float(s.split("=")[1])
        else:
            m = re.match(r"^(\d+)\s+(-?[\d.]+([eEdD][-+]?\d+)?)\s*$", s)
            if m and cur is not None:
                cur["coef"].append(float(m.group(2).replace("D", "E").replace("d", "E")))
    if cur:
        mos.append(cur)
    return bfs, mos, spherical


def diffuse_shells(bfs):
    """-> set of (atom, l) -> the minimum exponent, i.e. the augmenting shell."""
    best = {}
    for b in bfs:
        k = (b["atom"], b["l"])
        if k not in best or b["emin"] < best[k]:
            best[k] = b["emin"]
    return best


def score(path, mo_index=None):
    """-> (diffuse_fraction, n_bf, mo_used, occ). Highest-occupation MO by default."""
    bfs, mos, sph = parse_molden(path)
    if not mos:
        raise ValueError("no [MO] section in %s" % path)
    if mo_index is None:
        mo_index = max(range(len(mos)), key=lambda i: mos[i]["occ"])
    mo = mos[mo_index]
    c = mo["coef"]
    if len(c) != len(bfs):
        raise ValueError("MO has %d coefficients but basis has %d functions -- "
                         "the two are not aligned, refusing to score"
                         % (len(c), len(bfs)))
    best = diffuse_shells(bfs)
    tot = sum(x * x for x in c)
    if tot <= 0:
        raise ValueError("orbital has zero norm")
    dif = sum(x * x for b, x in zip(bfs, c)
              if abs(b["emin"] - best[(b["atom"], b["l"])]) < 1e-12)
    return dif / tot, len(bfs), mo_index, mo["occ"]


def calibrate(valence_path, rydberg_path):
    """Reproduce the published separation, or report that it was not reproduced."""
    v, nv, iv, ov = score(valence_path)
    r, nr, ir, orr = score(rydberg_path)
    print("  known-VALENCE  %-44s diffuse=%.4f  (mo %d, occ %.3f, %d bf)"
          % (os.path.basename(valence_path), v, iv, ov, nv))
    print("  known-RYDBERG  %-44s diffuse=%.4f  (mo %d, occ %.3f, %d bf)"
          % (os.path.basename(rydberg_path), r, ir, orr, nr))
    ratio = (r / v) if v > 1e-9 else float("inf")
    ok = r > v and ratio >= 3.0
    print("  separation: rydberg/valence = %.1fx  -> %s"
          % (ratio, "USABLE" if ok else "NOT REPRODUCED -- do not quote verdicts"))
    if not ok:
        print("  CLAUDE.md: a derived classifier whose answer moves with the cut is a "
              "threshold, not a measurement. The tests that survived in this repo "
              "separate by orders of magnitude.")
    return ok, v, r


def self_test():
    fails = 0
    # The parser must align basis functions with MO coefficients; a mismatch is
    # the single most likely bug and is fatal rather than silent.
    here = os.path.dirname(os.path.abspath(__file__))
    cands = []
    for root, _d, files in os.walk(os.path.join(os.path.dirname(here), "runs")):
        for f in files:
            if f.endswith(".molden.input"):
                cands.append(os.path.join(root, f))
        if len(cands) >= 2:
            break
    if not cands:
        print("self-test: no molden files on disk yet -- parser untested")
        return 0
    try:
        frac, nbf, idx, occ = score(cands[0])
    except Exception as e:
        print("FAIL could not score %s: %s" % (cands[0], e)); return 1
    if not (0.0 <= frac <= 1.0):
        print("FAIL diffuse fraction out of range: %r" % frac); fails += 1
    bfs, mos, sph = parse_molden(cands[0])
    if len(bfs) != len(mos[0]["coef"]):
        print("FAIL basis/MO length mismatch went undetected"); fails += 1
    best = diffuse_shells(bfs)
    # Every (atom,l) must have a finite minimum exponent, or the diffuse set is
    # silently empty and every orbital scores 0.
    if any(v == float("inf") for v in best.values()):
        print("FAIL some shells have no exponents parsed"); fails += 1
    if not best:
        print("FAIL no shells parsed at all"); fails += 1
    print("  parsed %s: %d basis functions, %d MOs, spherical=%s, %d (atom,l) shells"
          % (os.path.basename(cands[0]), len(bfs), len(mos), sph, len(best)))
    print("diffuse_score self-test: %s"
          % ("all checks pass" if not fails else "%d FAILURES" % fails))
    return fails


if __name__ == "__main__":
    a = sys.argv[1:]
    if "--self-test" in a:
        sys.exit(self_test())
    if "--calibrate" in a:
        i = a.index("--calibrate")
        ok, _v, _r = calibrate(a[i + 1], a[i + 2])
        sys.exit(0 if ok else 1)
    mo = None
    if "--mo" in a:
        mo = int(a[a.index("--mo") + 1])
        a = [x for j, x in enumerate(a) if j not in (a.index("--mo"), a.index("--mo") + 1)]
    frac, nbf, idx, occ = score(a[0], mo)
    print("%s : diffuse=%.4f  (mo %d, occ %.3f, %d basis functions)"
          % (os.path.basename(a[0]), frac, idx, occ, nbf))
