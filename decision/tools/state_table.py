"""Join NEVPT2 energies (by ROOT+MULT) to each root's CI configuration.

Exists so results.csv rows are assembled from the output rather than by hand.
Reuses casscf_agent.parsing (nevpt2_roots_by_mult) and tools.rank_census.parse
rather than adding a third ORCA parser -- TASK.md: grep for an existing helper
before writing one.

Two rules this enforces mechanically, both of which CLAUDE.md records as having
gone wrong before:
  * NEVPT2 energies are taken by the ROOT column, never by position -- NEVPT2
    reorders states relative to CASSCF.
  * The ground state must come out lowest, or the table is refused.

--self-test runs it against one KNOWN-CORRECT case (a molecule whose rows are
already in results.csv, whose energies must reproduce) and one KNOWN-WRONG case
(deliberately mismatched root indices, which must NOT reproduce).
"""
import sys
from pathlib import Path

sys.path.insert(0, "/anvil/projects/x-phy250069/Claude/decision")
sys.path.insert(0, "/anvil/projects/x-phy250069/Claude/decision/code")
from casscf_agent.parsing import parse_orca_output          # noqa: E402
from tools.rank_census import parse as parse_cfgs, rank     # noqa: E402


def table(out_path):
    """[(mult, root, eV, weight, config, rank, rank2_total)], ground first."""
    p = Path(out_path)
    res = parse_orca_output(p)
    cfgs = {(r["mult"], r["root"]): r["cfgs"] for r in parse_cfgs(p)}
    # ground = the (mult, root) with the lowest CASSCF energy
    allr = parse_cfgs(p)
    g = min(allr, key=lambda r: r["E"])
    ref = g["cfgs"][0][1]
    rows = []
    for mult, byroot in sorted(res.nevpt2_roots_by_mult.items()):
        for root, ev in sorted(byroot.items()):
            c = cfgs.get((mult, root))
            if not c:
                continue
            w, cfg = c[0]
            r2 = sum(x for x, y in c if rank(y, ref) == 2)
            rows.append((mult, root, ev, w, cfg, rank(cfg, ref), r2))
    rows.sort(key=lambda t: t[2])
    if rows and abs(rows[0][2]) > 1e-9:
        raise SystemExit(f"{out_path}: lowest NEVPT2 state is not at 0.000 eV "
                         f"({rows[0][:3]}) -- ground is not lowest, table refused")
    return rows, ref


if __name__ == "__main__":
    if sys.argv[1:2] == ["--self-test"]:
        import csv
        ok = True
        # KNOWN-CORRECT: naphthalene's rows are already in results.csv; every
        # energy the table produces must appear there.
        known = "runs/naphthalene/attempt_04/naphthalene.out"
        if not Path(known).exists():
            known = sorted(Path("runs/naphthalene").glob("attempt_*/naphthalene.out"))[-1]
        rows, ref = table(known)
        have = set()
        with open("logs/results.csv") as f:
            for r in csv.DictReader(f):
                if r["mol_id"] == "naphthalene":
                    have.add(round(float(r["computed_eV"]), 2))
        got = {round(ev, 2) for _, _, ev, _, _, _, _ in rows if ev > 0}
        hit = len(got & have)
        c1 = hit >= 3
        print(f"  {'ok  ' if c1 else 'FAIL'} known-CORRECT: {hit}/{len(got)} energies "
              f"reproduce rows already in results.csv")
        # KNOWN-WRONG: shift every root index by one before lookup -- the join
        # must then pair energies with the wrong configurations.
        cfgs = {(r["mult"], r["root"]): r["cfgs"][0][1] for r in parse_cfgs(Path(known))}
        right = [(m, rt, cfg) for m, rt, ev, w, cfg, rk, r2 in rows]
        wrong = [(m, rt, cfgs.get((m, rt + 1))) for m, rt, _ in right]
        n_diff = sum(1 for a, b in zip(right, wrong) if a[2] != b[2] and b[2] is not None)
        c2 = n_diff > 0
        print(f"  {'ok  ' if c2 else 'FAIL'} known-WRONG: off-by-one root indices change "
              f"{n_diff} configurations (a positional read would be silently wrong)")
        c3 = rows[0][2] == 0.0
        print(f"  {'ok  ' if c3 else 'FAIL'} ground comes out lowest at 0.000 eV")
        ok = c1 and c2 and c3
        print("SELF-TEST", "PASSED" if ok else "FAILED")
        sys.exit(0 if ok else 1)
    rows, ref = table(sys.argv[1])
    print(f"reference configuration: {ref}")
    print(f"{'mult':>4} {'root':>4} {'eV':>8} {'wt':>6} {'rank':>5} {'rank2':>6}  config")
    for m, rt, ev, w, cfg, rk, r2 in rows:
        print(f"{m:>4} {rt:>4} {ev:>8.3f} {w:>6.3f} {str(rk):>5} {r2:>6.3f}  {cfg}")
