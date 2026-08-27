"""Diffuseness score for an NTO, by SMALLEST GAUSSIAN EXPONENT per (atom, l).

CLAUDE.md rule G: "score by smallest Gaussian exponent per (atom, angular
momentum) -- the augmenting function of an aug- basis is the lowest-exponent
one, listed explicitly in the molden file, no guessing needed. ... Do NOT score
by basis-function INDEX instead -- in an augmented basis the virtual space is
largely *spanned* by diffuse functions, so index-weight over-reports badly."

Reads an ORCA `-molden` dump (orca_2mkl <base> -molden) and reports, for the
first MO in the file (an NTO acceptor has one dominant orbital), the fraction of
its norm carried by the lowest-exponent shell of each (atom, angular momentum).

The two classes are documented to separate by an order of magnitude -- valence
well under 0.1, Rydberg 0.8-1.0 -- so an approximate norm (sum of c^2, ignoring
inter-shell overlap) is ample. Anything in between is a genuinely MIXED state,
not a borderline metric call; do not force it either way with a threshold.
"""

from __future__ import annotations

import sys
from pathlib import Path

L_NFUNC = {"s": 1, "p": 3, "sp": 4, "d": 5, "f": 7, "g": 9}


def parse_molden(path: Path):
    lines = path.read_text(errors="replace").splitlines()
    i = 0
    while i < len(lines) and not lines[i].strip().upper().startswith("[GTO]"):
        i += 1
    i += 1
    # shells[] in basis-function order: (atom_index, l, min_exponent_of_shell)
    shells = []
    atom = None
    while i < len(lines):
        s = lines[i].strip()
        if s.startswith("["):
            break
        parts = s.split()
        if len(parts) == 2 and parts[1] == "0":          # "<atom> 0" starts an atom
            atom = int(parts[0])
            i += 1
            continue
        if len(parts) >= 2 and parts[0].lower() in L_NFUNC:
            l = parts[0].lower()
            nprim = int(parts[1])
            exps = []
            for k in range(1, nprim + 1):
                p = lines[i + k].replace("D", "E").replace("d", "E").split()
                if p:
                    exps.append(float(p[0]))
            shells.append((atom, l, min(exps) if exps else 0.0))
            i += nprim + 1
            continue
        i += 1

    # [MO] -- collect ALL orbitals' coefficients
    while i < len(lines) and not lines[i].strip().upper().startswith("[MO]"):
        i += 1
    i += 1
    mos, cur = [], []
    while i < len(lines):
        s = lines[i].strip()
        low = s.lower()
        if low.startswith(("sym", "ene", "spin", "occup")):
            if cur:
                mos.append(cur)
                cur = []
            i += 1
            continue
        parts = s.split()
        if len(parts) == 2:
            try:
                cur.append(float(parts[1].replace("D", "E")))
            except ValueError:
                pass
        elif s.startswith("["):
            break
        i += 1
    if cur:
        mos.append(cur)
    return shells, mos


def score(path: Path, mo: int = 0):
    shells, mos = parse_molden(path)
    if mo >= len(mos):
        raise IndexError(f"{path.name}: asked for MO {mo}, file has {len(mos)}")
    coeffs = mos[mo]
    # lowest exponent present for each (atom, l)
    lowest: dict[tuple, float] = {}
    for atom, l, e in shells:
        k = (atom, l)
        lowest[k] = min(lowest.get(k, e), e)

    tot = dif = 0.0
    bf = 0
    for atom, l, e in shells:
        n = L_NFUNC[l]
        w = sum(c * c for c in coeffs[bf:bf + n])
        tot += w
        if abs(e - lowest[(atom, l)]) < 1e-12:
            dif += w
        bf += n
    if bf != len(coeffs):
        print(f"  (warning: {bf} basis functions mapped vs {len(coeffs)} coefficients)")
    return (dif / tot if tot else float("nan")), tot, bf


if __name__ == "__main__":
    args = sys.argv[1:]
    mo_list = [0]
    if "--mo" in args:
        k = args.index("--mo")
        mo_list = [int(x) for x in args[k + 1].split(",")]
        args = args[:k] + args[k + 2:]
    for p in args:
      for mo in mo_list:
        frac, tot, nbf = score(Path(p), mo)
        if frac < 0.1:
            verdict = "VALENCE"
        elif frac > 0.8:
            verdict = "RYDBERG (diffuse)"
        else:
            verdict = "MIXED -- genuinely intermediate, not a threshold call"
        print(f"{Path(p).name} MO {mo}: diffuse-exponent weight = {frac:.3f}  ({nbf} bf)  -> {verdict}")
