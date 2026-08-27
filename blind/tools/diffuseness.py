"""Exponent-based diffuseness score for active MOs.

CLAUDE.md rule G names this as THE rigorous test, and acetaldehyde__s01 showed
exactly why the cheap substitute is not enough: its MO 13 reads as 43.6% carbon
p_y in the Loewdin table -- indistinguishable from a valence pi orbital -- while
sitting at 0.042 Eh, because "ORCA's Loewdin table aggregates over principal
quantum number, so a diffuse 3s is indistinguishable from a valence 2s there."
A 3p Rydberg orbital IS carbon p character to Loewdin.

Method (CLAUDE.md): score by SMALLEST Gaussian exponent per (atom, angular
momentum). In an aug- basis the augmenting function is the lowest-exponent one
and is listed explicitly in the molden file, so no guessing is needed. NOT by
basis-function index -- in an augmented basis the virtual space is largely
spanned by diffuse functions, so index-weight over-reports badly.

The score is sum(c^2) over augmenting shells / sum(c^2) over all, read from the
molden [MO] block. This omits the overlap matrix, so it is not a population in
the Mulliken sense; it does not need to be. The claim being tested is that the
two classes separate by an order of magnitude, and a metric only has to resolve
that gap. Whether it actually does is checked below, not assumed.

Usage: python tools/diffuseness.py <molden_file> <mo_index> [<mo_index> ...]
"""
import sys, re

L_NCART = {"s": 1, "p": 3, "d": 5, "f": 7, "g": 9}


def parse_molden(path):
    lines = open(path, errors="replace").read().splitlines()
    i = next(k for k, l in enumerate(lines) if l.strip().lower().startswith("[gto]"))
    # basis functions in order, tagged (atom_index, l, exponent_min_of_its_shell)
    bfs = []
    atom = None
    k = i + 1
    while k < len(lines) and not lines[k].strip().startswith("["):
        parts = lines[k].split()
        if len(parts) == 2 and parts[1] == "0":
            atom = int(parts[0]); k += 1; continue
        if len(parts) == 3 and parts[0].lower() in L_NCART:
            l = parts[0].lower(); nprim = int(parts[1])
            exps = []
            for j in range(1, nprim + 1):
                p = lines[k + j].replace("D", "E").replace("d", "E").split()
                if p:
                    exps.append(float(p[0]))
            for _ in range(L_NCART[l]):
                bfs.append((atom, l, min(exps)))
            k += nprim + 1
            continue
        k += 1
    # the augmenting function for an (atom, l) pair is the single lowest-exponent shell
    lowest = {}
    for a, l, e in bfs:
        key = (a, l)
        lowest[key] = min(e, lowest.get(key, e))
    is_diffuse = [abs(e - lowest[(a, l)]) < 1e-12 for (a, l, e) in bfs]

    # [MO] blocks
    j = next(k for k, l in enumerate(lines) if l.strip().lower().startswith("[mo]"))
    mos, cur = [], None
    for l in lines[j + 1:]:
        s = l.strip()
        if not s:
            continue
        if re.match(r"(?i)^(sym|ene|spin|occup)\s*=", s):
            if s.lower().startswith("sym"):
                if cur:
                    mos.append(cur)
                cur = {"c": []}
            if cur is None:
                cur = {"c": []}
            if s.lower().startswith("ene"):
                cur["ene"] = float(s.split("=")[1])
            if s.lower().startswith("occup"):
                cur["occ"] = float(s.split("=")[1])
            continue
        p = s.split()
        if len(p) == 2 and cur is not None:
            try:
                cur["c"].append(float(p[1].replace("D", "E")))
            except ValueError:
                pass
    if cur:
        mos.append(cur)
    return bfs, is_diffuse, mos


def score(path, idxs):
    bfs, is_diffuse, mos = parse_molden(path)
    out = []
    for m in idxs:
        c = mos[m]["c"]
        n = min(len(c), len(is_diffuse))
        tot = sum(c[k] * c[k] for k in range(n))
        dif = sum(c[k] * c[k] for k in range(n) if is_diffuse[k])
        out.append((m, mos[m].get("ene"), mos[m].get("occ"), dif / tot if tot else float("nan")))
    return out


if __name__ == "__main__":
    path = sys.argv[1]
    idxs = [int(a) for a in sys.argv[2:]]
    print("nbf=%d  nmo=%d" % (len(parse_molden(path)[0]), len(parse_molden(path)[2])))
    print(" MO      E(Eh)     occ    diffuse_weight")
    for m, e, o, d in score(path, idxs):
        print("%4d  %9.5f  %6.3f      %6.3f" % (m, e or 0, o or 0, d))
