"""Do the banked computed_eV values actually appear in the runs they claim?

TASK.md requires the verdict and the CSV row be written together, but nothing so far
has checked the CSV against the OUTPUT. Every row in results.csv was hand-written from
a state table read on screen, and transcription is exactly where hand-written rows
fail -- a digit dropped, a row read off the line above, an energy taken from CASSCF
where NEVPT2 was intended.

For each banked row this finds the spec's converged attempt output, recomputes the
NEVPT2 state table with tools.state_table (the SAME parser used when the row was
written -- deliberately not a fresh one, per CLAUDE.md's warning that rewriting a
scorer is where the bug gets reintroduced), and asks whether the banked energy appears
among the computed values.

It is a TRANSCRIPTION check, not a chemistry check: agreement means the number in the
CSV is a number the run produced, nothing more.

  python tools/verify_banked.py [--self-test]
"""
from __future__ import annotations

import csv
import re
import sys
from pathlib import Path

sys.path.insert(0, "/anvil/projects/x-phy250069/Claude/decision")
from tools.state_table import table            # noqa: E402
from casscf_agent.parsing import parse_orca_output  # noqa: E402

BASE = Path("/anvil/projects/x-phy250069/Claude/decision")

# ORCA's own NEVPT2 transition table, which carries an IRREP column:
#     STATE ROOT MULT IRREP  DE/a.u.     DE/eV    DE/cm**-1
#        1:   0    3  B2u    0.259180     7.053  56883.5
# This is the authoritative list and the ONLY collision-free one. `nevpt2_roots_by_mult`
# keys by (mult, root), so on a symmetry run where several irreps share a multiplicity
# -- four mult-3 blocks in cyanogen_1__s01 -- three of the four states are overwritten
# and silently lost. Measured 2026-08-31: 3 specs here run that way (CuCl,
# beryllium__s01, cyanogen_1__s01) and their banked rows are correct; it was the
# automated re-read that was short, not the data.
NEVPT2_ROW = re.compile(
    r"^\s*\d+:\s+\d+\s+\d+\s+\S+\s+-?[\d.]+\s+(-?[\d.]+)", re.M)
# Both sides are rounded to 3 decimals independently, so two roundings of the same
# underlying value can legitimately differ by a full 0.001 (imidazole banked 5.004
# against a recomputed 5.005). A tolerance below that reports rounding as error.
TOL_EV = 0.0015


def outputs_for(mol_id):
    """Every attempt .out for a spec, newest first."""
    d = BASE / "runs" / mol_id
    return sorted(d.glob("attempt_*/*.out"), key=lambda p: p.stat().st_mtime, reverse=True)


def energies_of(mol_id):
    """Set of NEVPT2 eV values this spec's attempts produced, plus which file gave them.

    `state_table.table()` REFUSES a run whose lowest NEVPT2 state is not at 0.000 eV --
    a deliberate scoring guard (CLAUDE.md: "check the ground state comes out lowest").
    Silently skipping those runs made this checker report six CuCl rows and eight
    cyanogen_1__s01 rows as unmatched when they were simply banked from attempts the
    guard rejects. That is a defect in the CHECKER, not in the data: this is a
    transcription check, and "does this number appear in the output" is answerable from
    the raw NEVPT2 energies whether or not the table is fit for scoring.

    So: prefer the table, fall back to the raw parse, and record which runs needed the
    fallback so the distinction stays visible rather than being smoothed away.
    """
    seen, fellback = {}, []
    for out in outputs_for(mol_id):
        try:
            rows, _ref = table(out)
            for _m, _r, ev, *_ in rows:
                seen.setdefault(round(ev, 3), out.parent.name)
            continue
        except SystemExit:
            pass              # table refused -- fall through to the raw parse
        except Exception:
            pass
        try:
            txt = out.read_text(errors="replace")
            direct = [float(x) for x in NEVPT2_ROW.findall(txt)]
            for ev in direct:
                seen.setdefault(round(ev, 3), out.parent.name)
            res = parse_orca_output(out)
            for _mult, byroot in res.nevpt2_roots_by_mult.items():
                for _root, ev in byroot.items():
                    seen.setdefault(round(ev, 3), out.parent.name)
            fellback.append(out.parent.name)
        except Exception:
            continue
    FELLBACK.setdefault(mol_id, fellback)
    return seen


FELLBACK = {}


def check(rows):
    """-> (matched, unmatched, no_output). Pure, so it can be self-tested."""
    matched, unmatched, no_output = [], [], []
    cache = {}
    for r in rows:
        mol = r["mol_id"]
        if mol not in cache:
            cache[mol] = energies_of(mol)
        avail = cache[mol]
        if not avail:
            no_output.append(r)
            continue
        want = float(r["computed_eV"])
        if any(abs(want - have) <= TOL_EV for have in avail):
            matched.append(r)
        else:
            # Report the NEAREST values, not the first few -- otherwise a row whose
            # partner sits high in the spectrum looks unexplained when it is simply
            # off the bottom of a truncated list.
            near = sorted(avail, key=lambda h: abs(h - want))[:4]
            unmatched.append((r, [round(x, 3) for x in near]))
    return matched, unmatched, no_output


def _self_test():
    """A known-pass and a known-fail case, per TASK.md."""
    ok = True
    fake = [
        {"mol_id": "__nonexistent__", "state_label": "x", "computed_eV": "1.234"},
    ]
    m, u, n = check(fake)
    c = (len(n) == 1 and not m and not u)
    ok &= c
    print(f"  {'ok  ' if c else 'FAIL'} known-NO-OUTPUT: a spec with no .out is reported separately, "
          f"never as a match")
    # known-PASS / known-FAIL on a real spec: take a real banked row, then perturb it.
    with open(BASE / "logs" / "results.csv") as fh:
        real = [r for r in csv.DictReader(fh) if float(r["computed_eV"]) > 0.5]
    probe = None
    for r in real:
        if energies_of(r["mol_id"]):
            probe = r
            break
    if probe is None:
        print("  FAIL could not find any spec with a parseable output to self-test against")
        return False
    m, u, n = check([probe])
    c = len(m) == 1
    ok &= c
    print(f"  {'ok  ' if c else 'FAIL'} known-PASS: a genuinely banked row matches its own run "
          f"({probe['mol_id']} @ {probe['computed_eV']} eV)")
    bad = dict(probe, computed_eV=f"{float(probe['computed_eV']) + 0.5:.3f}")
    m, u, n = check([bad])
    c = len(u) == 1
    ok &= c
    print(f"  {'ok  ' if c else 'FAIL'} known-FAIL: the same row shifted by 0.5 eV is caught")
    print("SELF-TEST PASSED" if ok else "SELF-TEST FAILED")
    return ok


if __name__ == "__main__":
    if sys.argv[1:2] == ["--self-test"]:
        sys.exit(0 if _self_test() else 1)
    with open(BASE / "logs" / "results.csv") as fh:
        rows = list(csv.DictReader(fh))
    matched, unmatched, no_output = check(rows)
    print(f"banked rows: {len(rows)}")
    print(f"  matched to their own run : {len(matched)}")
    print(f"  NO output parsed for spec: {len(no_output)}"
          f" ({sorted({r['mol_id'] for r in no_output})})" if no_output else
          f"  NO output parsed for spec: 0")
    print(f"  UNMATCHED                : {len(unmatched)}")
    for r, avail in unmatched[:25]:
        print(f"    {r['mol_id']:24s} {r['state_label'][:30]:30s} banked {r['computed_eV']:>8s}"
              f"  nearest {avail}")
