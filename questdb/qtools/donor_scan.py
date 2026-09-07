#!/usr/bin/env python3
"""Rank candidate seed orbitals for a spec by how well their REALISED window
matches this spec's published one.

Under `! UseSym` the guess ordering is the only lever on the per-irrep
distribution, and the guess need not be one of the molecule's `guess_*` probes:
a converged CASSCF `.gbw` from a SIBLING spec is a different class of ordering,
and twice this session it was the lever that mattered --

  allyl__s03      wanted {B1:2, B2:1, A2:1}; no guess probe ever produced a B2
                  orbital at all, but allyl__s04 attempt 1 realised
                  {A1:1, A2:1, B1:2, B2:1}, a strict SUPERSET.
  butadiene__s03  wanted {Ag:3, Bg:2, Au:2, Bu:5}; every ordering tried landed
                  on Ag:5, while butadiene__s02 attempt 1 already carried three
                  of the four counts.

Doing this by hand is a shell pipeline over every sibling's every attempt, which
is exactly the throwaway-Python shape TASK.md blames for the arm's false
verdicts. Hence a tool, with the two cases above as its known-answer test.

A donor is only reported if its own run is SOUND -- converged and below the HF
gate -- because a guess is an input like any other. Note that passing that check
is necessary and NOT sufficient: two energy-checked donors drove acetone__s04
hundreds of mEh above HF (see runs/acetone__s04/verdict.md). Always run
readback 1 on the RESULT.

Usage:
    python qtools/donor_scan.py <mol_id> [--all]   # --all: include unsound donors
    python qtools/donor_scan.py --self-test
"""
from __future__ import annotations
import csv, json, os, re, sys

QDBM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(QDBM, "qtools"))
import readback as RB  # noqa: E402
REF  = os.path.join(QDBM, "logs", "questdb_sc_nevpt2_reference.csv")

IRREP_RE = re.compile(r"Irrep\s+(\S+)\s+has.*#\(active\)=\s*(\d+)")


def published_window(mol_id):
    """-> ({irrep: count}, molecule) from the reference row, or (None, None)."""
    for r in csv.DictReader(open(REF)):
        if r["mol_id"] == mol_id:
            labels = [x.strip() for x in r["point_group_labels"].split(",")]
            counts = [int(x) for x in r["active_space"].split(",")]
            return ({l.capitalize(): c for l, c in zip(labels, counts) if c},
                    r["molecule"])
    return None, None


def realised(out_path):
    """-> {irrep: count} for the active orbitals, or {} if symmetry was off.

    ORCA prints the SALC block twice; a dict keyed on irrep collapses that
    naturally. With symmetry off nothing is printed at all, which is the
    UNVERIFIABLE case -- returning {} rather than guessing is the point.
    """
    try:
        txt = open(out_path, errors="replace").read()
    except OSError:
        return {}
    return {m.group(1): int(m.group(2))
            for m in IRREP_RE.finditer(txt) if int(m.group(2)) > 0}


def _sound(out_path, hf):
    """Converged AND below the HF gate -> (bool, ground, why).

    Delegates the parse to `readback.parse`, deliberately. This function
    originally re-implemented it with a regex over `EDIAG[n]` lines and was
    wrong twice over: it never compared against the gate at all, and the EDIAG
    values are not the CAS-SCF state energies. On
    benzoquinone__s01/attempt_01 it read -405.2249 Eh where readback reports a
    ground of -375.5087 Eh, i.e. +3.8595 Eh ABOVE the gate and CORRUPT -- and
    that run realises benzoquinone__s02's published window 6/6, so it was
    ranked top donor. TASK.md's rule applies exactly: reuse the scoring module,
    do not rewrite it, because the rewrite is where the bug returns.
    """
    try:
        r = RB.parse(out_path)
    except OSError:
        return False, None, "unreadable"
    if not r["terminated_normally"]:
        return False, None, "did not terminate normally"
    if not r["converged"] or r["ground"] is None:
        return False, None, "not converged"
    ground = r["ground"][3]
    if hf is None:
        return False, ground, "UNGATED (no HF reference registered)"
    if ground > hf:
        return False, ground, "ABOVE HF by %.4f Eh -- CORRUPT" % (ground - hf)
    return True, ground, "below HF"


def scan(mol_id, include_unsound=False):
    want, mol = published_window(mol_id)
    if want is None:
        return None, []
    hf = RB.reference_hf(mol_id)
    runs = os.path.join(QDBM, "runs")
    out = []
    for d in sorted(os.listdir(runs)):
        if not d.startswith(mol + "__") or d == mol_id:
            continue
        base = os.path.join(runs, d)
        for a in sorted(x for x in os.listdir(base) if re.match(r"^attempt_\d+$", x)):
            f = os.path.join(base, a, d + ".out")
            got = realised(f)
            if not got:
                continue
            ok, ground, why = _sound(f, hf)
            if not ok and not include_unsound:
                continue
            matched = sum(1 for k, v in want.items() if got.get(k) == v)
            superset = all(got.get(k, 0) >= v for k, v in want.items())
            out.append({"donor": d, "attempt": a, "realised": got,
                        "matched": matched, "superset": superset,
                        "ground": ground, "why": why,
                        "gbw": os.path.join(base, a, d + ".gbw")})
    out.sort(key=lambda r: (-r["matched"], not r["superset"]))
    return want, out


def self_test():
    """Known answers from two specs this session actually turned on."""
    fails = 0
    want, got = scan("allyl__s03")
    if want != {"B1": 2, "B2": 1, "A2": 1}:
        print("FAIL allyl__s03 published window parsed as %r" % want); fails += 1
    tops = [(r["donor"], r["attempt"]) for r in got if r["superset"]]
    if ("allyl__s04", "attempt_01") not in tops:
        print("FAIL allyl__s04/attempt_01 not reported as a superset donor "
              "(supersets found: %r)" % tops); fails += 1

    want2, got2 = scan("butadiene__s03")
    if want2 != {"Ag": 3, "Bg": 2, "Au": 2, "Bu": 5}:
        print("FAIL butadiene__s03 published window parsed as %r" % want2); fails += 1
    if not got2 or got2[0]["matched"] != 3:
        print("FAIL butadiene__s03 best donor should match 3 of 4 counts, got %r"
              % (got2[0] if got2 else None)); fails += 1
    elif got2[0]["donor"] != "butadiene__s02":
        print("FAIL butadiene__s03 best donor is %s, expected butadiene__s02"
              % got2[0]["donor"]); fails += 1

    # KNOWN-FAIL: a symmetry-off run prints no per-irrep counts, and realised()
    # must return {} rather than inventing a window. allyl__s03 attempt 5 is one.
    f = os.path.join(QDBM, "runs", "allyl__s03", "attempt_05", "allyl__s03.out")
    if os.path.exists(f) and realised(f) != {}:
        print("FAIL a symmetry-off run returned a window: %r" % realised(f)); fails += 1

    # KNOWN-FAIL for the gate bug this tool shipped with: benzoquinone__s00
    # attempt 4 realises benzoquinone__s02's published window 6/6 and sits
    # 2.16 Eh ABOVE the HF gate. A perfect count match on a corrupt run is
    # exactly what the gate is for, so it must NOT be offered as a donor.
    _w, g3 = scan("benzoquinone__s02")
    if any(r["donor"] == "benzoquinone__s00" and r["attempt"] == "attempt_04"
           for r in g3):
        print("FAIL benzoquinone__s00/attempt_04 offered as a sound donor "
              "despite sitting above the HF gate"); fails += 1
    # ...and it must still be FOUND when unsound donors are requested, or the
    # case above would pass merely because the scan sees nothing.
    _w, g4 = scan("benzoquinone__s02", include_unsound=True)
    if not any(r["donor"] == "benzoquinone__s00" and r["attempt"] == "attempt_04"
               for r in g4):
        print("FAIL the known-fail donor is invisible even with --all, so the "
              "check above is vacuous"); fails += 1

    # KNOWN-FAIL for the EDIAG mis-parse: benzoquinone__s01 attempt 1 realises
    # benzoquinone__s02's window 6/6 and sits +3.8595 Eh ABOVE the gate.
    # readback reports its ground as -375.5087; the old regex read -405.2249.
    _w, g5 = scan("benzoquinone__s02")
    if any(r["donor"] == "benzoquinone__s01" and r["attempt"] == "attempt_01"
           for r in g5):
        print("FAIL benzoquinone__s01/attempt_01 offered as a sound donor "
              "despite being 3.86 Eh above the HF gate"); fails += 1
    _g = RB.parse(os.path.join(QDBM, "runs", "benzoquinone__s01",
                               "attempt_01", "benzoquinone__s01.out"))["ground"][3]
    if abs(_g - (-375.5086641)) > 1e-3:
        print("FAIL readback ground for the known-fail donor moved: %r" % _g); fails += 1

    print("donor_scan self-test: %s"
          % ("all checks pass" if not fails else "%d FAILURES" % fails))
    return fails


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        sys.exit(self_test())
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    want, got = scan(args[0], include_unsound="--all" in sys.argv)
    if want is None:
        print("no reference row for %s" % args[0]); sys.exit(1)
    print("%s published window: %s" % (args[0], want))
    if not got:
        print("  no sound sibling donor with a readable window")
    for r in got[:10]:
        print("  %-24s %-12s matched %d/%d%s  %s  ground %.4f"
              % (r["donor"], r["attempt"], r["matched"], len(want),
                 "  SUPERSET" if r["superset"] else "        ",
                 r["realised"], r["ground"] or 0.0))
