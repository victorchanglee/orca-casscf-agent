#!/usr/bin/env python3
"""Arm-wide screen for the S51 signature: a run tens of Eh above the HF gate.

Under `! UseSym`, a run whose REALISED active space contains no totally-symmetric
orbital comes back tens of hartrees above the HF gate with a clean convergence
banner and correct per-irrep counts. Screen = (converged) AND (UseSym) AND
(ground more than THRESH Eh ABOVE the molecule's HF gate).

The rotation column is reported but NOT part of the screen, and that is
deliberate. Reading naphthalene alone I concluded the corruption came from a
cross-irrep `%scf rotate`, because its sound attempt had no rotation and its two
corrupt ones did. octatetraene__s00 refutes that: attempts 2 and 3 (rotated) and
attempt 5 (NOT rotated) all return -282.5682 Eh, identical to four decimals, and
all three realise Ag=0 while the sound attempt 1 realises Ag=1. The variable is
the realised census, not the rotation. Keeping the column visible is what makes
that refutable rather than assumed.

KNOWN-FAIL (must flag): naphthalene__s00 attempts 2 and 4.
KNOWN-PASS (must NOT flag): naphthalene__s00 attempt 1.
"""
import os, re, sys, json
sys.path.insert(0, "qtools")
import readback as RB
QDBM = os.path.abspath(".")
THRESH = 1.0                      # Eh above the gate; corruption is tens, noise is milli

def ground(path):
    txt = open(path, errors="replace").read()
    i = txt.find("CAS-SCF STATES FOR BLOCK")
    if i < 0: return None
    lows = [float(m) for m in re.findall(r"^ROOT\s+\d+:\s+E=\s+(-?\d+\.\d+) Eh", txt[i:], re.M)]
    return min(lows) if lows else None

def scan():
    hits, checked = [], 0
    for mol in sorted(os.listdir("runs")):
        d = os.path.join("runs", mol)
        if not os.path.isdir(d): continue
        try: hf = RB.reference_hf(mol)
        except Exception: hf = None
        if hf is None: continue
        for a in sorted(x for x in os.listdir(d) if re.match(r"^attempt_\d+$", x)):
            out = os.path.join(d, a, "%s.out" % mol)
            inp = os.path.join(d, a, "%s.inp" % mol)
            if not (os.path.exists(out) and os.path.exists(inp)): continue
            itxt = open(inp, errors="replace").read()
            if "UseSym" not in itxt: continue
            g = ground(out)
            if g is None: continue
            checked += 1
            if g - hf > THRESH:
                rot = re.findall(r"rotate\s*((?:\{\s*\d+\s*,\s*\d+\s*,\s*\d+\s*\}\s*)+)", itxt)
                hits.append((mol, a, g, hf, g - hf, rot[0].strip() if rot else ""))
    return hits, checked

if __name__ == "__main__":
    hits, checked = scan()
    # fixtures
    names = {(m, a) for m, a, *_ in hits}
    kf = [("naphthalene__s00", "attempt_02"), ("naphthalene__s00", "attempt_04")]
    kp = [("naphthalene__s00", "attempt_01")]
    bad = 0
    for f in kf:
        if f not in names: print("FIXTURE FAIL: known-fail %s not flagged" % (f,)); bad += 1
    for f in kp:
        if f in names: print("FIXTURE FAIL: known-pass %s was flagged" % (f,)); bad += 1
    print("fixtures: %s   (%d UseSym attempts screened)"
          % ("both known cases behave" if not bad else "%d BROKEN" % bad, checked))
    if bad: sys.exit(1)
    print("\n%-26s %-11s %12s %12s %9s  rotate" % ("spec", "attempt", "ground", "HF gate", "above"))
    for m, a, g, hf, dd, rot in sorted(hits, key=lambda x: -x[4]):
        print("%-26s %-11s %12.4f %12.4f %+9.3f  %s" % (m, a, g, hf, dd, rot or "(none)"))
    print("\n%d attempts above the gate by more than %.1f Eh" % (len(hits), THRESH))
