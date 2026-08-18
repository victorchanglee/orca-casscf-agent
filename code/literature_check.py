"""Re-derive the figures CLAUDE.md quotes from literature.csv, and flag drift.

Several rules quote numbers read off the database -- the state-average bound per
system class, and the observation that no entry in a degenerate-irrep point
group selects states by irrep. `literature.csv` grows, so those numbers go stale
silently: the policy keeps asserting them and nothing complains. This recomputes
them and prints what the policy should say now.

It is a REPORT, not a gate. It does not edit CLAUDE.md, because a figure moving
is not automatically a reason to change a rule -- a handful of new rows can
shift a median without changing what the rule should be. Read the output and
decide.

Run it after adding rows to literature.csv, and before trusting any quoted
figure in a writeup.

    python code/literature_check.py
"""
from __future__ import annotations

import collections
import csv
import os
import re
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
CSV = os.path.join(os.path.dirname(HERE), "database", "literature.csv")

# What CLAUDE.md currently asserts. Update these when the policy text changes,
# so the check compares against the claim actually in force.
CLAIMED = {
    "main group / organic": 6,
    "transition metal": 25,
    "f-block": 21,
}
TM = set("Sc Ti V Cr Mn Fe Co Ni Cu Zn Y Zr Nb Mo Tc Ru Rh Pd Ag Cd "
         "Hf Ta W Re Os Ir Pt Au Hg".split())
LN = set("La Ce Pr Nd Pm Sm Eu Gd Tb Dy Ho Er Tm Yb Lu Ac Th Pa U Np Pu Am Cm Bk Cf Es Fm".split())
DEGENERATE = ("Oh", "Td", "D4h", "D3h", "D3d", "D6h", "C3v", "C4v", "D2d", "Ih", "D5h", "O", "T")


def total_roots(row: dict) -> int | None:
    """Sum the integers in nroots_per_mult.

    The column is free text, so a prose entry describing an X-ray manifold can
    sum to tens of thousands. Those are real calculations but not comparable
    state-averages, so callers drop them by threshold rather than by guessing
    which prose is which.
    """
    n = [int(x) for x in re.findall(r"\d+", row.get("nroots_per_mult", "") or "")]
    return sum(n) if n else None


def classify(row: dict) -> str:
    m = (row.get("metal_center") or "").strip()
    if m in LN:
        return "f-block"
    if m in TM:
        return "transition metal"
    if m in ("", "none"):
        return "main group / organic"
    return "other metal"


def main() -> None:
    if not os.path.exists(CSV):
        print(f"literature.csv not found at {CSV}")
        sys.exit(1)
    rows = list(csv.DictReader(open(CSV)))
    print(f"literature.csv: {len(rows)} rows\n")

    g: dict[str, list[int]] = collections.defaultdict(list)
    for r in rows:
        t = total_roots(r)
        if t and t <= 200:
            g[classify(r)].append(t)

    print("STATE-AVERAGE SIZE BY SYSTEM CLASS  (rule E's bound)")
    print(f"  {'class':24s}{'n':>5s}{'median':>8s}{'p75':>6s}{'p90':>6s}   vs policy")
    drift = []
    for k, v in sorted(g.items(), key=lambda kv: -len(kv[1])):
        v = sorted(v)
        med = statistics.median(v)
        claim = CLAIMED.get(k)
        note = ""
        if claim is not None:
            delta = med - claim
            note = f"says {claim}" + (f"  DRIFT {delta:+.0f}" if abs(delta) >= 2 else "  ok")
            if abs(delta) >= 2:
                drift.append((k, claim, med))
        print(f"  {k:24s}{len(v):5d}{med:8.0f}{v[int(.75*len(v))-1]:6d}"
              f"{v[int(.9*len(v))-1]:6d}   {note}")

    deg = [r for r in rows
           if any((r.get("point_group") or "").strip().startswith(x) for x in DEGENERATE)]
    byirrep = [r for r in deg
               if re.search(r"irrep", (r.get("nroots_per_mult") or "") +
                            (r.get("active_space_protocol") or ""), re.I)]
    complete = [r for r in deg
                if re.search(r"\ball\b|complete|manifold|entire",
                             (r.get("nroots_per_mult") or "") +
                             (r.get("active_space_protocol") or ""), re.I)]
    print(f"\nDEGENERATE-IRREP POINT GROUPS  (rule E's manifold rule)")
    print(f"  entries: {len(deg)}")
    print(f"  taking a COMPLETE manifold : {len(complete)}")
    print(f"  SELECTING BY IRREP         : {len(byirrep)}   <- policy asserts 0")
    if byirrep:
        drift.append(("irrep selection", 0, len(byirrep)))
        for r in byirrep[:5]:
            print(f"      {(r.get('compound_name') or '')[:40]:40s} "
                  f"{(r.get('nroots_per_mult') or '')[:60]}")

    print()
    if drift:
        print("DRIFT -- the policy quotes figures the database no longer supports:")
        for k, claim, now in drift:
            print(f"   {k}: policy says {claim}, database now {now:.0f}")
        print("Read the rule before changing the number: a median can move without the")
        print("rule being wrong, and the rule is about degeneracy, not about a count.")
        sys.exit(1)
    print("No drift: the figures quoted in CLAUDE.md still match the database.")


if __name__ == "__main__":
    main()
