#!/usr/bin/env python3
"""Is an orbital probe's output actually derived from the .gbw it claims?

S152. `realised_space` and `ci_irrep` both gate on an md5: `sym/ref.gbw` must
equal the run's own converged `.gbw`, which catches the failure that motivated it
(a probe copied `last_gbw` -- the GUESS -- and labelled a sibling spec's
orbitals). But that check compares two INPUTS. It says nothing about whether
`sym/s.out` was produced from the ref.gbw currently sitting there, and
`sym_probe --submit` overwrites `ref.gbw` in place at submission time.

So the following sequence passes the md5 gate while reading stale results:

    1. probe runs, writes sym/s.out from attempt_02's orbitals
    2. attempt_03 lands
    3. state.json is repointed, sym_probe --submit copies attempt_03's .gbw
       over sym/ref.gbw and queues a new job
    4. the job is still PENDING -- but ref.gbw now matches attempt_03, so the
       md5 gate passes, and s.out still holds attempt_02's labels

Measured on cyclopropenethione__s07: ref.gbw at 09:57:38, s.out at 05:14:20 --
the output predates its own input by 4.7 hours. cyclopentadiene__s06 showed the
second half of the same problem: s.out fresh, but `orbital_irreps.json` (a
SEPARATE `--parse` step) still four hours old.

This is the "sanity check that cannot fail" trap from CLAUDE.md, in the direction
the existing gate does not look. The fix is an ordering assertion on mtimes:

    ref.gbw  <=  s.out  <=  orbital_irreps.json

Mtimes are a weak instrument in general -- a copy can preserve them, and clock
skew across nodes is real -- so this is written to be conservative: it REFUSES on
a violation rather than repairing anything, and it never upgrades a run to
"trustworthy" on the strength of timestamps alone. It is strictly an additional
veto layered on top of the md5 identity check, never a replacement for it.

Usage:  python qtools/probe_freshness.py [mol_id ...]
        python qtools/probe_freshness.py --self-test
"""
from __future__ import annotations

import glob
import os
import sys

QDBM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Filesystem timestamp granularity plus a little slack for a job that writes its
# output in the same second it was queued. Deliberately small: the failures this
# catches are hours apart, not seconds.
SLACK_S = 2.0


def check(mol_id):
    """-> (ok, note). ok=False means the probe products must not be trusted."""
    d = os.path.join(QDBM, "runs", mol_id, "sym")
    ref = os.path.join(d, "ref.gbw")
    out = os.path.join(d, "s.out")
    js = os.path.join(QDBM, "runs", mol_id, "orbital_irreps.json")
    if not os.path.exists(ref):
        return False, "no sym/ref.gbw -- probe never set up"
    if not os.path.exists(out):
        return False, "no sym/s.out -- probe has not produced output yet"
    t_ref, t_out = os.path.getmtime(ref), os.path.getmtime(out)
    if t_out + SLACK_S < t_ref:
        return False, ("STALE: sym/s.out (%s) predates sym/ref.gbw (%s) by %.0f s "
                       "-- the output was produced from a DIFFERENT .gbw than the "
                       "one now on disk; a re-probe is queued or failed"
                       % (_ts(t_out), _ts(t_ref), t_ref - t_out))
    # S168: THE PROBE MUST HAVE READ THE RUN'S ORBITALS, NOT RE-DERIVED THEM.
    # `sym_probe` adds `! UseSym`. On a run that was ITSELF symmetry-free, ORCA
    # then reports "Using GuessMode=FMatrix for the initial guess" and rebuilds
    # the orbitals by diagonalising the Fock matrix in the symmetry-adapted
    # basis -- so every irrep label and every Loewdin population describes
    # orbitals the run never had. The tell is in the output and is exact:
    #
    #   read      "Occupation numbers from the input are taken because of NoIter"
    #   rebuilt   "Using GuessMode=FMatrix for the initial guess"
    #
    # and the occupations confirm it independently -- fractional CASSCF naturals
    # when read, aufbau 2/2/0 integers when rebuilt.
    #
    # CLAUDE.md already documents this route as closed ("AVAS orbitals fed into a
    # later UseSym run are discarded and re-derived from the frontier ... the
    # route is closed"), and `realised_space` was built on it anyway for exactly
    # the symmetry-free runs where it fails. Measured: 47 of 64 probes on disk
    # were re-derived, and ALL 47 were probes of symmetry-free runs.
    #
    # Fix at the source: re-probe with `sym_probe --no-usesym`. That loses the
    # irrep labels (which for a symmetry-free run were never obtainable -- that
    # is CLAUDE.md's stated cost of dropping symmetry) but gives the true
    # composition, which is what rule D actually needs.
    txt = open(out, errors="replace").read()
    if "Using GuessMode=FMatrix for the initial guess" in txt:
        return False, ("RE-DERIVED: the probe ran with `! UseSym` on a run whose "
                       "orbitals it then rebuilt (GuessMode=FMatrix). Its irrep "
                       "labels and populations describe orbitals this run never "
                       "had. Re-probe with sym_probe --no-usesym.")
    if "Occupation numbers from the input are taken because of NoIter" not in txt:
        return False, ("cannot confirm the probe READ the run's orbitals -- "
                       "neither the NoIter-occupation line nor the FMatrix line "
                       "is present; treat as unverified")
    if os.path.exists(js):
        t_js = os.path.getmtime(js)
        if t_js + SLACK_S < t_out:
            return False, ("STALE PARSE: orbital_irreps.json (%s) predates "
                           "sym/s.out (%s) -- re-run sym_probe --parse"
                           % (_ts(t_js), _ts(t_out)))
    return True, "ref.gbw <= s.out%s" % (" <= orbital_irreps.json"
                                         if os.path.exists(js) else "")


def _ts(t):
    import datetime
    return datetime.datetime.fromtimestamp(t).strftime("%Y-%m-%d %H:%M:%S")


def self_test():
    import tempfile, json, time
    fails = 0
    root = tempfile.mkdtemp()
    global QDBM
    real = QDBM
    QDBM = root

    def mk(mol, dt_out, dt_js=None):
        d = os.path.join(root, "runs", mol, "sym")
        os.makedirs(d, exist_ok=True)
        ref = os.path.join(d, "ref.gbw"); open(ref, "w").write("x")
        out = os.path.join(d, "s.out")
        # fixtures must carry the marker the S168 guard looks for, or every
        # timestamp case below would fail for the wrong reason
        open(out, "w").write("Occupation numbers from the input are taken because of NoIter\n")
        base = os.path.getmtime(ref)
        os.utime(out, (base + dt_out, base + dt_out))
        if dt_js is not None:
            js = os.path.join(root, "runs", mol, "orbital_irreps.json")
            json.dump({}, open(js, "w"))
            os.utime(js, (base + dt_js, base + dt_js))
        return base

    # KNOWN-PASS: output written after its input.
    mk("good", +30, +60)
    ok, note = check("good")
    if not ok:
        print("FAIL known-good refused: %s" % note); fails += 1

    # KNOWN-FAIL 1: the real cyclopropenethione__s07 shape -- output 4.7h older.
    mk("stale_out", -17000)
    ok, note = check("stale_out")
    if ok:
        print("FAIL stale s.out accepted"); fails += 1
    elif "STALE:" not in note:
        print("FAIL stale s.out gave the wrong reason: %s" % note); fails += 1

    # KNOWN-FAIL 2: the cyclopentadiene__s06 shape -- fresh output, stale parse.
    mk("stale_parse", +30, -14000)
    ok, note = check("stale_parse")
    if ok:
        print("FAIL stale orbital_irreps.json accepted"); fails += 1
    elif "STALE PARSE" not in note:
        print("FAIL stale parse gave the wrong reason: %s" % note); fails += 1

    # KNOWN-FAIL 3: no output at all must refuse, not pass vacuously.
    d = os.path.join(root, "runs", "noout", "sym"); os.makedirs(d, exist_ok=True)
    open(os.path.join(d, "ref.gbw"), "w").write("x")
    if check("noout")[0]:
        print("FAIL missing s.out accepted"); fails += 1

    # A probe within SLACK must NOT be flagged (guards against over-refusal,
    # which would be its own failure mode -- rejecting every good probe).
    mk("tight", -1, 0)
    if not check("tight")[0]:
        print("FAIL a 1-second ordering was refused: %s" % check("tight")[1]); fails += 1

    # S168 KNOWN-FAIL: a probe that RE-DERIVED the orbitals must be refused even
    # though its timestamps are perfectly ordered. Without this the guard could be
    # deleted and every other case here would still pass.
    d = os.path.join(root, "runs", "rederived", "sym"); os.makedirs(d, exist_ok=True)
    open(os.path.join(d, "ref.gbw"), "w").write("x")
    o = os.path.join(d, "s.out")
    open(o, "w").write("Using GuessMode=FMatrix for the initial guess\n")
    os.utime(o, (os.path.getmtime(os.path.join(d, "ref.gbw")) + 30,) * 2)
    ok, note = check("rederived")
    if ok:
        print("FAIL a GuessMode=FMatrix probe was accepted"); fails += 1
    elif "RE-DERIVED" not in note:
        print("FAIL re-derived probe gave the wrong reason: %s" % note); fails += 1

    # ...and a probe with NEITHER marker must refuse rather than pass by default.
    d = os.path.join(root, "runs", "silent", "sym"); os.makedirs(d, exist_ok=True)
    open(os.path.join(d, "ref.gbw"), "w").write("x")
    o = os.path.join(d, "s.out"); open(o, "w").write("nothing informative here\n")
    os.utime(o, (os.path.getmtime(os.path.join(d, "ref.gbw")) + 30,) * 2)
    if check("silent")[0]:
        print("FAIL a probe with no provenance marker was accepted"); fails += 1

    QDBM = real
    # REAL end-to-end pair, so the guard is exercised against actual ORCA output
    # rather than only against strings this test wrote itself.
    ok_real, _ = check("cuh__s12")          # run used UseSym -> probe READ the orbitals
    if not ok_real:
        print("NOTE cuh__s12 not currently clean -- real known-pass untested")
    # S174: the real known-FAIL fixture must be found by SCANNING for a probe that
    # still contains the FMatrix marker, not hard-coded to one spec. benzene__s06
    # was that fixture and has since been re-probed with --no-usesym -- i.e. the
    # test went red because the defect it tested was FIXED. A test pinned to
    # mutable live state is not a test, and here it also punished the repair.
    import glob as _glob
    rederived = None
    for _p in sorted(_glob.glob(os.path.join(real, "runs", "*", "sym", "s.out"))):
        try:
            if "Using GuessMode=FMatrix for the initial guess" in open(
                    _p, errors="replace").read():
                rederived = _p.split(os.sep)[-3]
                break
        except OSError:
            continue
    if rederived is None:
        print("NOTE no re-derived probe remains on disk -- the real known-fail case "
              "is untested (the synthetic one above still covers the logic)")
    else:
        ok_r, note_r = check(rederived)
        if ok_r:
            print("FAIL %s (probe reports GuessMode=FMatrix) accepted" % rederived)
            fails += 1
        elif "RE-DERIVED" not in note_r:
            print("FAIL %s refused for the wrong reason: %s" % (rederived, note_r))
            fails += 1

    print("self-test: %s" % ("all checks pass" if not fails else "%d FAILURES" % fails))
    return fails


def main(argv):
    ids = [a for a in argv[1:] if not a.startswith("-")]
    if not ids:
        ids = sorted(os.path.basename(os.path.dirname(os.path.dirname(p)))
                     for p in glob.glob(os.path.join(QDBM, "runs", "*", "sym", "ref.gbw")))
    bad = 0
    for m in ids:
        ok, note = check(m)
        bad += (not ok)
        print("   %-28s %-4s %s" % (m, "ok" if ok else "STOP", note))
    print("   --- %d of %d probes must not be trusted" % (bad, len(ids)))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(self_test() if "--self-test" in sys.argv else main(sys.argv))
