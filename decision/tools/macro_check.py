#!/usr/bin/env python3
"""Per-macro structural check on a running (or finished) CASSCF .out.

Written as a file rather than retyped each cycle: a hand-typed check drifts
narrower without anyone noticing (decision/logs -- the isolation grep did exactly
that).  The three quantities below are the ones ZnS__s01's committed
acceptance conditions are stated in, so they must be computed the same way
every cycle.

  E(CAS) trend   -- running minimum over the WHOLE run, never the last few
                    macros (a traverse rises for tens of macros then drops).
  ||g||          -- start / max / last.  Condition 1 asks whether it ever
                    exceeded its starting value.
  sorted-NOON L1 -- step-to-step L1 drift of the SORTED N(occ) vector.
                    max(NOON) and pair-splits pass through real excursions;
                    the sorted vector's L1 does not.  Sorted because ORCA's
                    natural-orbital ordering reshuffles between macros.

Usage:  macro_check.py <path/to/run.out> [...]
        macro_check.py --selftest
"""
import re
import sys

E_RE = re.compile(r"E\(CAS\)=\s*(-?\d+\.\d+)")
N_RE = re.compile(r"N\(occ\)=\s*([0-9. ]+)")
G_RE = re.compile(r"\|\|g\|\|\s*=\s*(\d\.\d+e[-+]\d+)", re.I)
G_RE2 = re.compile(r"Orbital gradient\s*\(\|\|g\|\|\)\s*[:=]?\s*(\d\.\d+e[-+]\d+)", re.I)
# TRAH prints neither `E(CAS)=` nor `N(occ)=` nor `||g||=`. Its macro line is
#   328       -167.109580450803     2.827577e-02      0.000 (TRAH MAcro)   No
# Without this the whole COND 1 line is SILENTLY ABSENT on any `orbstep TRAH`
# run -- which is a converger this arm reaches by following rule C, so the check
# was blind on exactly the runs it was most needed for.
TRAH_RE = re.compile(
    r"^\s*\d+\s+(-?\d+\.\d+)\s+(\d\.\d+e[-+]\d+).*\(TRAH MAcro\)", re.M)


def parse(text):
    """-> (energies, noon_vectors, gradients).  Lists, in file order."""
    e = [float(m) for m in E_RE.findall(text)]
    n = [[float(x) for x in m.split()] for m in N_RE.findall(text)]
    g = [float(m) for m in G_RE.findall(text)] or [float(m) for m in G_RE2.findall(text)]
    if not g or not e:
        trah = TRAH_RE.findall(text)
        if trah:
            e = e or [float(a) for a, _ in trah]
            g = g or [float(b) for _, b in trah]
    return e, n, g


TAIL_N = 12          # how many trailing macro gradients to print
TAIL_OUTLIER = 3.0   # last value this many times below the tail median
TAIL_FLAT = 2.0      # preceding tail counts as FLAT if its max/min is under this


def _tail_note(g):
    """Flag a final ||g|| that is an outlier against a FLAT tail before it.

    `cyanogen_1__s02` attempt 07 finished a 500-macro plateau at 8.2-9.5e-03 and
    then printed 1.347e-03 on the stopping macro. Reported alone as "last", that
    reads as a run converging nicely into the wall; the plateau is only visible
    in the tail. A single terminal value is not a trend, so say so in the line
    that would otherwise be mistaken for one.

    BOTH tests are needed, and the flatness one is why. A smoothly descending
    run also has a last value well below its tail median -- that is the trend,
    not an outlier -- so a median test alone flags every healthy convergence.
    Caught by a self-test case below before this shipped: `[1e-1 ... 2e-3]` was
    flagged by the median rule and must not be.
    """
    if len(g) < 4:
        return ""
    prev = g[-(TAIL_N + 1):-1]
    if min(prev) <= 0:
        return ""
    if max(prev) / min(prev) >= TAIL_FLAT:          # tail is moving: no outlier call
        return ""
    med = sorted(prev)[len(prev) // 2]
    if g[-1] * TAIL_OUTLIER < med:
        return "  <-- OUTLIER vs FLAT tail (median %.2e); ONE macro is not a trend" % med
    return ""


def l1_steps(noons):
    """Step-to-step L1 drift of the SORTED occupation vector."""
    out = []
    prev = None
    for i, v in enumerate(noons):
        s = sorted(v, reverse=True)
        if prev is not None and len(s) == len(prev):
            out.append((i, sum(abs(a - b) for a, b in zip(s, prev))))
        prev = s
    return out


def report(path, big_step=0.1):
    text = open(path, errors="replace").read()
    e, n, g = parse(text)
    lines = []
    if e:
        emin = min(e)
        imin = e.index(emin)
        lines.append("macros %d | min %.9f @%d | last %.9f | from_min %+.2e"
                     % (len(e), emin, imin, e[-1], e[-1] - emin))
    else:
        lines.append("macros 0 -- no E(CAS) lines")
    if not g:
        lines.append("COND 1: NO GRADIENT LINES FOUND -- not 'converged', just unparsed."
                     " Check the converger's output style before reading anything else.")
    if g:
        gmax = max(g)
        lines.append("COND 1: ||g|| start %.4e | max %.4e @%d | last %.4e%s"
                     % (g[0], gmax, g.index(gmax), g[-1], _tail_note(g)))
        lines.append("        last %d: %s" % (min(len(g), TAIL_N),
                                              " ".join("%.2e" % x for x in g[-TAIL_N:])))
    if n:
        steps = l1_steps(n)
        cum = sum(s for _, s in steps)
        big = [(i, round(s, 2)) for i, s in steps if s > big_step]
        lines.append("COND 2: maxNOON %.5f | L1 %.4f | steps>%.1f %s"
                     % (max(n[-1]), cum, big_step, big))
    return "\n".join(lines)


def _selftest():
    # known-fail shape: an exchange the summary statistics pass through.
    # positions reshuffle AND the vector really moves -> large sorted L1.
    a = [1.99, 1.50, 0.50, 0.01]
    b = [1.99, 0.01, 0.50, 1.50]           # pure reorder, same multiset
    c = [1.99, 1.20, 0.80, 0.01]           # real move of 0.30 each way
    assert abs(l1_steps([a, b])[0][1]) < 1e-9, "pure reorder must give L1 0"
    assert abs(l1_steps([a, c])[0][1] - 0.60) < 1e-9, l1_steps([a, c])
    # ragged vectors (a resize mid-file) are skipped, not crashed on
    assert l1_steps([a, [1.0, 0.0]]) == []
    # parse picks E(CAS)/N(occ) out of surrounding noise
    txt = ("MACRO-ITERATION  1:\n   E(CAS)= -100.5 Eh DE=  -1e-3\n"
           "   N(occ)=  1.98000 0.02000\n"
           "   ||g||= 3.6843e-01\n")
    e, n, g = parse(txt)
    assert e == [-100.5] and n == [[1.98, 0.02]] and g == [0.36843], (e, n, g)

    # the terminal-outlier flag, on the two real cases it has to separate.
    # known-FAIL: cyanogen_1__s02 a07 -- a flat plateau then one small last macro.
    plateau = [8.3e-3] * 14 + [1.347e-3]
    assert "OUTLIER" in _tail_note(plateau), _tail_note(plateau)
    # known-PASS: ZnS__s01 a05 -- genuinely settled, last value in line with the tail.
    settled = [9.0e-4, 8.2e-4, 7.5e-4, 7.0e-4, 6.8e-4, 6.7e-4, 6.65e-4, 6.65e-4]
    assert _tail_note(settled) == "", _tail_note(settled)
    # a real descent is NOT flagged: each step improves on the last by < 3x
    descent = [1e-1, 6e-2, 3e-2, 1.5e-2, 8e-3, 5e-3, 3e-3, 2e-3]
    assert _tail_note(descent) == "", _tail_note(descent)
    assert _tail_note([1e-2, 1e-3]) == "", "too short to judge"

    # TRAH's macro line, which prints none of E(CAS)/N(occ)/||g||
    trah = ("  328       -167.109580450803     2.827577e-02       0.000 (TRAH MAcro)   No\n"
            "  329       -167.109599039027     1.828294e-02       0.000 (TRAH MAcro)   No\n")
    e2, _, g2 = parse(trah)
    assert e2 == [-167.109580450803, -167.109599039027], e2
    assert g2 == [2.827577e-02, 1.828294e-02], g2
    # and a file with neither style yields nothing rather than a wrong number
    assert parse("nothing here\n") == ([], [], [])
    print("selftest ok")


if __name__ == "__main__":
    args = sys.argv[1:]
    if not args or args[0] == "--selftest":
        _selftest()
    else:
        for p in args:
            print("==", p)
            print(report(p))
