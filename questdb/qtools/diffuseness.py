#!/usr/bin/env python3
"""Score each MO for diffuse (Rydberg) character from a molden file.

CLAUDE.md rule G's measure, and its two stated warnings:

  * score by the **smallest Gaussian exponent per (atom, angular
    momentum)** -- in an aug- basis the augmenting function is the
    lowest-exponent one and the molden file lists it explicitly, so no
    guessing is involved;
  * do **not** score by basis-function INDEX. In an augmented basis the
    virtual space is largely spanned by diffuse functions, so an
    index-based weight over-reports badly and flags the LUMO and much of
    the whole virtual manifold.

The two classes separate by an order of magnitude when the measure works
(valence well under 0.1, Rydberg 0.8-1.0), and that separation is the
thing that makes the verdict trustworthy -- a result that moves when the
cut moves is a threshold, not a measurement. Anything in between is a
genuinely mixed state, not a borderline call.

Usage:  python qtools/diffuseness.py <file.molden.input> [--mos 13-24]
"""
import re
import sys

L_ORDER = {"s": 0, "p": 1, "d": 2, "f": 3, "g": 4}
# spherical-harmonic function counts, which is what ORCA writes for cc- sets
NFUNC = {"s": 1, "p": 3, "d": 5, "f": 7, "g": 9}


def parse_molden(path):
    txt = open(path, errors="replace").read()
    lines = txt.splitlines()

    # ---- [GTO] : per-atom shells, each with (l, [exponents]) ----
    i = next(k for k, l in enumerate(lines) if l.strip().upper().startswith("[GTO]"))
    j = next((k for k in range(i + 1, len(lines))
              if lines[k].strip().startswith("[") and not lines[k].strip().upper().startswith("[GTO]")),
             len(lines))
    shells = []          # (atom_index, l_letter, min_exponent)
    atom = None
    k = i + 1
    while k < j:
        t = lines[k].split()
        if len(t) == 2 and t[1] == "0" and t[0].isdigit():
            atom = int(t[0]) - 1
            k += 1
            continue
        if len(t) >= 2 and t[0].lower() in L_ORDER and t[1].isdigit():
            l, nprim = t[0].lower(), int(t[1])
            exps = []
            for m in range(1, nprim + 1):
                p = lines[k + m].replace("D", "E").replace("d", "E").split()
                if p:
                    exps.append(float(p[0]))
            shells.append((atom, l, min(exps) if exps else float("inf")))
            k += nprim + 1
            continue
        k += 1

    # basis functions in molden order, one entry per function
    bf_shell = []
    for si, (atom, l, e) in enumerate(shells):
        bf_shell.extend([si] * NFUNC[l])

    # the augmenting function is the SMALLEST exponent for that (atom, l)
    min_by_atom_l = {}
    for atom, l, e in shells:
        key = (atom, l)
        min_by_atom_l[key] = min(min_by_atom_l.get(key, float("inf")), e)
    is_diffuse = [
        abs(shells[s][2] - min_by_atom_l[(shells[s][0], shells[s][1])]) < 1e-12
        for s in bf_shell
    ]

    # ---- [MO] ----
    i = next(k for k, l in enumerate(lines) if l.strip().upper().startswith("[MO]"))
    mos, cur = [], None
    for line in lines[i + 1:]:
        s = line.strip()
        if not s:
            continue
        if "=" in s and not s[0].isdigit():
            key, val = [x.strip() for x in s.split("=", 1)]
            key = key.lower()
            if key.startswith("sym"):
                cur = {"sym": val, "occ": 0.0, "ene": 0.0, "c": []}
                mos.append(cur)
            elif cur is not None and key.startswith("ene"):
                cur["ene"] = float(val)
            elif cur is not None and key.startswith("occup"):
                cur["occ"] = float(val)
            continue
        p = s.split()
        if len(p) == 2 and cur is not None:
            cur["c"].append(float(p[1].replace("D", "E")))
    return mos, is_diffuse


def diffuse_weight(coeffs, is_diffuse):
    """Fraction of the (unnormalised, overlap-free) MO weight on the
    lowest-exponent function of each (atom, l).

    Deliberately crude -- no overlap matrix. It is used ONLY as an
    order-of-magnitude separator, which is the regime CLAUDE.md says it
    works in; it is not quoted as a physical population.
    """
    tot = sum(c * c for c in coeffs)
    if tot <= 0:
        return 0.0
    dif = sum(c * c for c, d in zip(coeffs, is_diffuse) if d)
    return dif / tot


def main():
    path = sys.argv[1]
    lo, hi = 0, 10**9
    if "--mos" in sys.argv:
        rng = sys.argv[sys.argv.index("--mos") + 1]
        lo, hi = (int(x) for x in rng.split("-"))
    mos, is_diffuse = parse_molden(path)
    print("%d MOs, %d basis functions, %d of them lowest-exponent (diffuse)"
          % (len(mos), len(is_diffuse), sum(is_diffuse)))
    print("%4s %-6s %10s %9s   %s" % ("MO", "sym", "occ", "E(Eh)", "diffuse weight"))
    for n, mo in enumerate(mos):
        if not (lo <= n <= hi):
            continue
        w = diffuse_weight(mo["c"], is_diffuse)
        bar = "#" * int(round(w * 40))
        print("%4d %-6s %10.5f %9.4f   %.3f %s" % (n, mo["sym"], mo["occ"], mo["ene"], w, bar))


if __name__ == "__main__":
    main()


def sensitivity(mos, is_diffuse, lo=0.2, hi=0.8, step=0.1, mo_range=None):
    """How many MOs change class as the cut sweeps lo..hi.

    CLAUDE.md: "a derived classifier needs a sensitivity check before its
    verdicts are quoted, not after. If the answer moves when the cut moves
    across a plausible range, it is a threshold, not a measurement."
    The tests that survived in this project separate by orders of
    magnitude, and that separation is what made them trustworthy.

    Returns (n_unstable, n_tested, per_cut_counts).
    """
    rng = range(len(mos)) if mo_range is None else range(*mo_range)
    w = {n: diffuse_weight(mos[n]["c"], is_diffuse) for n in rng}
    cuts, counts = [], []
    c = lo
    while c <= hi + 1e-9:
        cuts.append(round(c, 3))
        counts.append(sum(1 for n in rng if w[n] > c))
        c += step
    unstable = [n for n in rng if any((w[n] > c) != (w[n] > cuts[0]) for c in cuts)]
    return len(unstable), len(list(rng)), list(zip(cuts, counts)), unstable
