"""Does the converger ORCA actually RAN match the one the input asked for?

Readback 3's principle applied to a keyword instead of an orbital: what was asked
for and what ORCA built are different objects. Written after `diazete__s01` a07 ran
four macros of DIIS while its verdict said it was rule C's SuperCI_PT restart.

Three faults it catches, all measured on real runs in this arm:

  1. SILENT OVERRIDE. `! SlowConv` replaces ORCA's documented CASSCF default
     (orbstep/switchstep SuperCI_PT, manual 3.13) with SuperCI/DIIS -- the pair
     manual 3.13 warns "can struggle with active orbitals, that have an occupation
     of exactly 2.0 or 0.0". Measured 257/257 with SlowConv vs 105/105 without.
     See logs/slowconv_overrides_casscf_converger.md.
  2. HALF-FIX. `orbstep SuperCI_PT` alone does NOT undo it: the switchstep stays
     DIIS. Both keywords are required.
  3. IGNORED KEY / DOUBLE RENDER. `switchstep` has no state.json field, so setting
     it there is silently dropped; and `orbstep` exists BOTH as a dedicated field
     and as something extra_casscf_lines can set, so it can render twice.

It reports what the INPUT asks and what the OUTPUT reports. It cannot know what a
verdict *decided* -- that is prose, and stays a human read. What it removes is the
retyping, which is how a hand-run check drifts narrower every cycle.

Usage:
  python tools/converger_check.py                # every attempt with an .out
  python tools/converger_check.py --in-flight    # only specs whose status is running
  python tools/converger_check.py --self-test
"""
from __future__ import annotations
import glob, json, os, re, sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ALGO = re.compile(r"ORBITAL-IMPROVEMENT-STEP:\s*\n\s*Algorithm\s*\.\.\.\s*(\S+)")
SWITCH = re.compile(r"Switch step to\s*\.\.\.\s*(\S+)")
ORBSTEP_IN = re.compile(r"^\s*orbstep\s+(\S+)", re.M | re.I)
SWITCHSTEP_IN = re.compile(r"^\s*switchstep\s+(\S+)", re.M | re.I)
SLOWCONV_IN = re.compile(r"^\s*!.*\bslowconv\b", re.M | re.I)

# ORCA spells the same converger differently in input and output.
def _norm(s):
    return (s or "").lower().replace("(", "_").replace(")", "").replace("__", "_").strip("_")


def inspect(inp_text, out_text):
    """-> (asked_orbstep, asked_switchstep, ran_algo, ran_switch, [problems], [background])"""
    orb = ORBSTEP_IN.findall(inp_text)
    sw = SWITCHSTEP_IN.findall(inp_text)
    slow = bool(SLOWCONV_IN.search(inp_text))
    m, s = ALGO.search(out_text or ""), SWITCH.search(out_text or "")
    ran_algo = m.group(1) if m else None
    ran_sw = s.group(1) if s else None
    problems, background = [], []
    if len(orb) > 1:
        problems.append(f"DOUBLE-RENDER: {len(orb)} orbstep lines {orb}")
    if len(sw) > 1:
        problems.append(f"DOUBLE-RENDER: {len(sw)} switchstep lines {sw}")
    if orb and ran_algo and _norm(orb[-1]) != _norm(ran_algo):
        problems.append(f"IGNORED: input orbstep {orb[-1]!r} but ORCA ran {ran_algo!r}")
    if sw and ran_sw and _norm(sw[-1]) != _norm(ran_sw):
        problems.append(f"IGNORED: input switchstep {sw[-1]!r} but ORCA switches to {ran_sw!r}")
    # THE MIRROR HALF-FIX, added 2026-09-04 after it bit NCO__s01 on its LAST attempt:
    # `switchstep` set, `orbstep` left to the default. Under SlowConv the default
    # orbstep is plain `SuperCI`, not `SuperCI_PT` -- so a run that asks only for
    # `switchstep SuperCI_PT` gets SuperCI/SuperCI_PT and is NOT rule C's remedy,
    # while looking corrected because the switchstep line is right there in the input.
    # The original check only looked at the orbstep-set case and would have passed this.
    if sw and not orb and ran_algo and _norm(ran_algo) == "superci" and slow:
        problems.append(f"MIRROR HALF-FIX: switchstep {sw[-1]!r} set but no orbstep, so "
                        f"SlowConv leaves orbstep at plain SuperCI (not SuperCI_PT) -- "
                        f"both keywords are required")
    # THE HALF-FIX is the dangerous one and is the only SlowConv case that alarms:
    # the input explicitly asks for SuperCI_PT, so the run LOOKS corrected, and the
    # switchstep silently stays DIIS because `orbstep` alone does not undo SlowConv.
    if orb and not sw and ran_sw and _norm(ran_sw) == "diis" and slow:
        problems.append(f"HALF-FIX: orbstep {orb[-1]!r} set but no switchstep, so "
                        f"SlowConv still switches to DIIS -- both keywords are required")
    # The blanket case -- nothing asked, SlowConv silently gives SuperCI/DIIS instead
    # of manual 3.13's SuperCI_PT -- is BACKGROUND, not a per-run defect: it is how
    # every ordinary attempt in this arm has always run. Reported as a COUNT only.
    # Printing it per run flagged 260 of 327 runs, which is this arm's own recorded
    # anti-pattern ("standing false alarms train you to ignore the one real one").
    elif not orb and not sw and ran_sw and _norm(ran_sw) == "diis" and slow:
        background.append("slowconv-default")
    return orb[-1] if orb else None, sw[-1] if sw else None, ran_algo, ran_sw, problems, background


def scan(only_running=False):
    rows = []
    for inp in sorted(glob.glob(os.path.join(BASE, "runs/*/attempt_*/*.inp"))):
        spec = inp.split(os.sep)[-3]
        if only_running:
            sj = os.path.join(BASE, "runs", spec, "state.json")
            try:
                if json.load(open(sj)).get("status") != "running":
                    continue
            except OSError:
                continue
        out = inp[:-4] + ".out"
        if not os.path.exists(out):
            continue
        rows.append((os.path.relpath(inp, BASE),) + inspect(
            open(inp, errors="replace").read(),
            open(out, errors="replace").read(300000)))
    return rows


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        # Every case below is a REAL file in this arm, not an invented string --
        # self-invented pass cases are what hid an 18% false-positive rate the last
        # time a classifier here was validated against made-up input.
        cases = [
            ("runs/formaldehyde_1__s01/attempt_02", "known-PASS: both keywords set and honoured", False),
            ("runs/nitrosomethane_1__s01/attempt_02", "known-FAIL (HALF-FIX): orbstep SuperCI_PT set, switchstep silently DIIS", True),
            ("runs/ScF__s01/attempt_03", "known-BACKGROUND: nothing set, SlowConv default -- counted, not alarmed", False),
            ("runs/NCO__s01/attempt_07", "known-PASS: orbstep TRAH once, honoured, no switchstep", False),
        ]
        ok = True
        for d, name, want_problem in cases:
            g = glob.glob(os.path.join(BASE, d, "*.inp"))
            if not g:
                print(f"  SKIP {name} (file gone)"); continue
            _, _, _, _, probs, _bg = inspect(open(g[0], errors="replace").read(),
                                        open(g[0][:-4] + ".out", errors="replace").read(300000))
            good = bool(probs) == want_problem
            ok &= good
            print(f"  {'ok  ' if good else 'FAIL'} {name}  -> {probs or 'clean'}")
        print("SELF-TEST", "PASSED" if ok else "FAILED")
        sys.exit(0 if ok else 1)
    rows = scan(only_running="--in-flight" in sys.argv)
    flagged = [r for r in rows if r[5]]
    bg = sum(1 for r in rows if r[6])
    for path, ao, asw, ra, rsw, probs, _b in rows:
        if probs or "--all" in sys.argv:
            print(f"{path}\n  asked orbstep={ao} switchstep={asw} | ran {ra} -> {rsw}")
            for p in probs:
                print(f"    !! {p}")
    print(f"\nscanned {len(rows)} run(s); {len(flagged)} carry a converger DEFECT "
          f"(double-render / ignored keyword / half-fix)")
    print(f"background: {bg} run(s) took SlowConv's SuperCI+DIIS instead of manual 3.13's "
          f"SuperCI_PT default -- expected, see logs/slowconv_overrides_casscf_converger.md")
