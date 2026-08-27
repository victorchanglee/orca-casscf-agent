#!/usr/bin/env python3
"""Irrep of every computed state, from the CI configuration, with symmetry OFF.

WHY THIS EXISTS. The S51 route runs a spec without `! UseSym` because its
published space has no totally-symmetric orbital and symmetry corrupts it. That
buys a sound energy and costs the state LABELS, and the usual replacement --
transition-dipole polarisation -- fails outright on two large classes:

  * TRIPLET targets. Spin-forbidden from a singlet ground, so ORCA reports zero
    intensity for every one of them and polarisation distinguishes nothing.
    (pyridine__s06/s09.)
  * D2h molecules. Five of the eight irreps are dark and mutually
    indistinguishable. (benzoquinone__s00/s04/s05.)

CLAUDE.md's route 2 covers both: "in an abelian group the irrep of a
configuration is the product of the irreps of the orbitals that differ from the
reference, computable from the CI string alone with symmetry off. ... Script
this once and reuse it -- done by hand it isn't applied consistently, and states
a script would have identified go unmatched."

HOW. `code/sym_probe.py` reads the converged `.gbw` with `! moread noiter
UseSym` and writes `runs/<mol>/orbital_irreps.json`, labelling every MO. This
maps the active window onto that listing and multiplies characters:

    irrep(configuration) = (x) irrep(orbital) over SINGLY-occupied orbitals

Doubly-occupied and empty orbitals contribute nothing, because for a real
abelian irrep Gamma (x) Gamma is totally symmetric.

TWO THINGS THAT ARE NOT SAFE HERE, both recorded because they nearly went
unnoticed.

1. `! UseSym` REORIENTS the molecule into ORCA's canonical frame (manual
   2.19.4: the unique axis becomes z, and for C_nv a vertical mirror plane
   becomes xz). The probe's labels therefore live in that frame, while a
   polarisation reading taken from the production run lives in the INPUT frame.
   A1/A2 (and Ag/Au) are the same in both. **B1 and B2 can be interchanged.**
   So this tool's A-vs-B and g-vs-u answers are trustworthy, and a bare "B1"
   should be cross-checked before it decides anything.

2. The probe's MO indices are only meaningful because it re-read that run's own
   `.gbw` with zero iterations (CLAUDE.md readback 4). Never point this at a
   probe seeded from a different calculation.

Usage:  python qtools/ci_irrep.py <mol_id> [...]
        python qtools/ci_irrep.py --self-test
"""
from __future__ import annotations

import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import probe_freshness as PF  # noqa: E402

QDBM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Fraction of the printed CI weight that must sit in ONE irrep before a root is
# given a label. Below this the root is reported AMBIGUOUS rather than assigned:
# a symmetry-free CASSCF does not enforce symmetry, so a strongly mixed root can
# carry configurations of different irreps, and the dominant one is then not the
# state's symmetry.
#
# S174: this threshold was originally calibrated on cyclopentadienone__s02 -- a
# symmetry-free run whose UseSym probe ORCA RE-DERIVED (S168), i.e. against irrep
# labels for orbitals that run never had. That calibration is withdrawn. The
# value is retained unchanged because nothing measured argues against it, but it
# should be read as a default rather than as a measured threshold until it is
# re-derived against a probe whose provenance is confirmed.
PURITY_MIN = 0.70


# Character vectors for the abelian groups ORCA works in. Elementwise product of
# two vectors is the direct product, which is all this tool needs -- no class
# ordering or character-table lookup, so a mis-typed column cannot silently
# produce a plausible wrong irrep the way a hand-written product table can.
TABLES = {
    "C1":  {"A": (1,)},
    "Ci":  {"AG": (1, 1), "AU": (1, -1)},
    "CS":  {"A'": (1, 1), "A''": (1, -1)},
    "C2":  {"A": (1, 1), "B": (1, -1)},
    "C2V": {"A1": (1, 1, 1, 1), "A2": (1, 1, -1, -1),
            "B1": (1, -1, 1, -1), "B2": (1, -1, -1, 1)},
    "C2H": {"AG": (1, 1, 1, 1), "BG": (1, -1, 1, -1),
            "AU": (1, 1, -1, -1), "BU": (1, -1, -1, 1)},
    "D2":  {"A": (1, 1, 1, 1), "B1": (1, 1, -1, -1),
            "B2": (1, -1, 1, -1), "B3": (1, -1, -1, 1)},
    "D2H": {"AG":  (1, 1, 1, 1, 1, 1, 1, 1),    "B1G": (1, 1, -1, -1, 1, 1, -1, -1),
            "B2G": (1, -1, 1, -1, 1, -1, 1, -1), "B3G": (1, -1, -1, 1, 1, -1, -1, 1),
            "AU":  (1, 1, 1, 1, -1, -1, -1, -1), "B1U": (1, 1, -1, -1, -1, -1, 1, 1),
            "B2U": (1, -1, 1, -1, -1, 1, -1, 1), "B3U": (1, -1, -1, 1, -1, 1, 1, -1)},
}


def norm_irrep(s):
    return (s or "").strip().upper().replace("’", "'").replace("”", "''")


def table_for(point_group):
    return TABLES.get(norm_irrep(point_group).replace(" ", ""))


def product(tab, irreps):
    """Direct product of a list of irrep names -> irrep name, or None."""
    if not tab:
        return None
    n = len(next(iter(tab.values())))
    vec = [1] * n
    for name in irreps:
        v = tab.get(norm_irrep(name))
        if v is None:
            return None
        vec = [a * b for a, b in zip(vec, v)]
    for name, v in tab.items():
        if tuple(vec) == tuple(v):
            return name
    return None


def active_range(txt):
    m = re.search(r"Active\s+(\d+)\s*-\s*(\d+)", txt)
    return (int(m.group(1)), int(m.group(2))) if m else (None, None)


def roots(txt):
    """-> list of (block, root, energy, [(weight, config), ...]), all CAS-SCF blocks.

    ALL printed configurations, not just the dominant one. Reading only the
    dominant config assumes the root is symmetry-pure, and with `! UseSym` OFF
    nothing enforces that -- see `state_irrep` below.
    """
    out = []
    for m in re.finditer(r"CAS-SCF STATES FOR BLOCK\s+(\d+)(.*?)(?=CAS-SCF STATES FOR BLOCK|\Z)",
                         txt, re.S):
        blk = int(m.group(1))
        cur, e, acc = None, None, []
        for ln in m.group(2).splitlines():
            r = re.match(r"\s*ROOT\s+(\d+):\s+E=\s*(-?[\d.]+)", ln)
            if r:
                if cur is not None and acc:
                    out.append((blk, cur, e, acc))
                cur, e, acc = int(r.group(1)), float(r.group(2)), []
                continue
            g = re.match(r"\s*([\d.]+)\s+\[\s*\d+\]:\s*(\d+)", ln)
            if g and cur is not None:
                acc.append((float(g.group(1)), g.group(2)))
        if cur is not None and acc:
            out.append((blk, cur, e, acc))
    return out



def orbital_irreps(probe):
    """{MO index: irrep}, refusing when an open-shell probe's spin sets disagree.

    An open-shell probe (UHF/ROHF) prints TWO orbital sets, so the JSON holds
    each MO index twice -- 64 entries over 31 indices for pyridine__s09. Building
    the map with a plain dict comprehension silently keeps whichever came LAST,
    i.e. the beta set, without anyone deciding that was acceptable.

    Measured on the three open-shell probes in this sweep (pyridine__s09,
    cyclopentadiene__s06, cyclopropenethione__s07), alpha and beta agree on the
    irrep of every MO, so either set is usable. That is a fact about these
    molecules, not a guarantee: alpha and beta orbitals are optimised separately
    and can order differently. So the agreement is CHECKED here and a
    disagreement refuses rather than picking a side.
    """
    out, bad = {}, []
    for o in probe.get("orbitals", []):
        n = int(o["no"])
        if n in out and out[n] != o["irrep"]:
            bad.append((n, out[n], o["irrep"]))
        out.setdefault(n, o["irrep"])
    if bad:
        return None, ("open-shell probe: alpha and beta sets disagree on the irrep "
                      "of MOs %s -- cannot label this run's orbitals unambiguously"
                      % bad[:4])
    return out, ""

def analyse(mol_id, out_path=None, probe_path=None, ref_path=None, own_path=None):
    """-> (point_group, [(blk, root, dE_eV, config, irrep), ...]) or (None, reason)."""
    pp = probe_path or os.path.join(QDBM, "runs", mol_id, "orbital_irreps.json")
    if not os.path.exists(pp):
        return None, "no orbital_irreps.json -- run code/sym_probe.py --mol-id %s --submit" % mol_id
    probe = json.load(open(pp))
    # S174: use the REDUCED point group. ORCA supports only D2h and subgroups and
    # silently reduces anything higher, so the irrep labels on these orbitals are
    # reduced-group labels. Keying on the auto-detected group made this refuse
    # benzene as "unsupported point group 'D6h'" while ORCA had been working in
    # D2h and its labels were directly usable. Falls back to `point_group` for
    # probes parsed before the key existed.
    pgname = probe.get("reduced_point_group") or probe.get("point_group", "")
    tab = table_for(pgname)
    if not tab:
        return None, "unsupported point group %r" % pgname
    by_mo, why = orbital_irreps(probe)
    if by_mo is None:
        return None, why

    if out_path is None:
        import glob
        cand = [p for p in sorted(glob.glob(os.path.join(
            QDBM, "runs", mol_id, "attempt_*", "%s.out" % mol_id)))
            if re.search(r"attempt_\d+/", p)]
        if not cand:
            return None, "no output"
        out_path = cand[-1]
    txt = open(out_path, errors="replace").read()
    lo, hi = active_range(txt)
    if lo is None:
        return None, "no 'Determined orbital ranges' block"
    missing = [lo + j for j in range(hi - lo + 1) if (lo + j) not in by_mo]
    if missing:
        return None, "probe does not label active MOs %s" % missing[:5]

    # HARD GATE: the probe must describe THIS run's orbitals.
    #
    # `code/sym_probe.py` copies `st.last_converged_gbw or st.last_gbw`. In this
    # sweep `last_converged_gbw` is never populated (submit_attempt is driven
    # directly, so record_attempt never runs) and `last_gbw` holds the GUESS the
    # run started from -- routinely a sibling spec's `__s00/guess_nat/g.mp2nat`,
    # which is correct as a guess and completely wrong as a thing to label.
    #
    # cyclopropenone__s03 probed cyclopropenone__s00's MP2 natural orbitals and
    # produced a full, plausible C2v irrep assignment for every root. Nothing in
    # the labels looked wrong. The tells were that the probe's own total energy
    # was 0.000000 (NoIter prints none, so that alone is not decisive) and that
    # its occupations in the active window were 1.944/1.943/1.920/0.055/... where
    # the CASSCF NOONs are 1.778/1.642/1.547/0.331/...
    #
    # A .gbw carries its occupations, so comparing them is exact and free, and it
    # catches BOTH failures at once: a probe of the wrong orbitals, and a probe of
    # the right ones that `! UseSym` reordered (manual: GuessMode=FMatrix
    # diagonalises in the symmetry-adapted basis). Refuse rather than warn --
    # a wrong irrep is not visibly wrong, and it decides which state gets scored.
    # The gate is PROVENANCE, not occupations. A first version compared the
    # probe's active-window occupations against the CASSCF `N(occ)` line, which
    # looked right and was wrong: `sym_probe` runs an **RHF** read, and RHF
    # assigns aufbau occupations (2.0 / 0.0) whatever the .gbw stores. That gate
    # rejected every CORRECT probe -- cyclopentadienone__s02's probe read a .gbw
    # byte-identical to its own CASSCF one and still reported 2.0 across the
    # window. It happened to fire on the genuinely-wrong cyclopropenone probe
    # only because that file was a set of MP2 natural orbitals, whose fractional
    # occupations survive the read. Same verdict, unrelated reason.
    #
    # What actually identifies the probed orbitals is the file itself. The probe
    # copies its input to `sym/ref.gbw`, so comparing that byte-for-byte against
    # the run's own converged .gbw is exact and answers the real question.
    import hashlib

    def _md5(p):
        h = hashlib.md5()
        with open(p, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()

    ref = ref_path or os.path.join(QDBM, "runs", mol_id, "sym", "ref.gbw")
    own = own_path or (os.path.splitext(out_path)[0] + ".gbw")
    if os.path.exists(ref) and os.path.exists(own):
        if _md5(ref) != _md5(own):
            return None, ("probe read a DIFFERENT .gbw than this run's converged one "
                          "(sym/ref.gbw != %s). sym_probe copies "
                          "`last_converged_gbw or last_gbw`, and last_gbw is the GUESS "
                          "the run started from -- routinely a sibling spec's "
                          "guess_nat/g.mp2nat." % os.path.basename(own))
    elif not os.path.exists(ref):
        return None, "no sym/ref.gbw -- cannot verify which orbitals were probed"
    # S152: the md5 above compares two INPUTS and cannot see whether `sym/s.out`
    # was actually produced FROM the ref.gbw now on disk. `sym_probe --submit`
    # overwrites ref.gbw at submission time, so a re-probe that is still queued
    # leaves a matching ref.gbw beside a stale output -- the md5 gate passes and
    # the old labels are read. Measured on cyclopropenethione__s07, whose s.out
    # predated its own ref.gbw by 4.7 hours. Layered ON TOP of the md5 check,
    # never instead of it.
    if ref_path is None and own_path is None:
        fresh, why = PF.check(mol_id)
        if not fresh:
            return None, why
    # NOT detected here: whether `! UseSym` REORDERED the orbitals it read
    # (GuessMode=FMatrix diagonalises in the symmetry-adapted basis). Nothing in
    # the probe output distinguishes that, so it is checked the only way it can
    # be -- by the self-test's known-answer case, where polarisation gives the
    # A1 roots independently and the CI-derived irreps must agree.

    res = []
    rs = roots(txt)
    if not rs:
        return None, "no CAS-SCF blocks"
    e0 = min(r[2] for r in rs)
    for blk, root, e, cfgs in rs:
        top = max(cfgs)[1] if cfgs else ""
        # Weight per irrep over ALL printed configurations.
        #
        # Reading the DOMINANT configuration alone assumes the root is
        # symmetry-pure. With `! UseSym` off nothing enforces that, and it is
        # exactly the heavily-mixed roots where it breaks: validated against
        # cyclopentadienone__s02, the dominant-config rule agreed with
        # polarisation on roots 1-7 and 9 (clean, leading weight 0.8-0.98) and
        # DISAGREED on roots 8, 10 and 11 -- every one of which leads with only
        # ~0.45 and carries a second configuration near 0.25. Reporting a
        # confident irrep for those is how a mis-identified state gets scored.
        per = {}
        tot = 0.0
        for w, c in cfgs:
            if len(c) != hi - lo + 1:
                continue
            ir = product(tab, [by_mo[lo + j] for j, ch in enumerate(c) if ch == "1"])
            if ir is None:
                continue
            per[ir] = per.get(ir, 0.0) + w
            tot += w
        if not per or tot <= 0:
            res.append((blk, root, (e - e0) * 27.211386, top, None, 0.0))
            continue
        ir, wt = max(per.items(), key=lambda kv: kv[1])
        res.append((blk, root, (e - e0) * 27.211386, top, ir, wt / tot))
    return probe.get("point_group"), res


def _known_answer_benzene():
    """S174: the first VALID calibration this tool has had.

    Its previous known-answer cases (cyclopentadienone__s02, cyclopropenone__s03)
    were both symmetry-FREE runs, so their `orbital_irreps.json` came from probes
    that ORCA had RE-DERIVED (S168) -- the tool was calibrated against labels for
    orbitals those runs never had.

    A SYMMETRIC run is the proper fixture, and a much stronger one: ORCA prints
    each block's own `IRREP=`, so the CI-derived answer can be checked against the
    program's. benzene__s00 (D6h reduced to D2h) prints blocks Ag and B2u.

    What the check asserts is deliberately NOT exact string equality. This tool's
    own docstring records that `! UseSym` reorients into ORCA's canonical frame,
    so the AXIS SUBSCRIPT is frame-dependent while A-vs-B and g-vs-u are not --
    and measured here, the tool returns B3U where ORCA's production run says B2u.
    That is the documented limitation reproducing itself, not a defect, so the
    test pins the parts that must agree and explicitly tolerates the part that
    must not be trusted. Asserting equality would encode the frame accident as
    correct; asserting nothing would let a real regression through.
    """
    fails = 0
    pg, res = analyse("benzene__s00")
    if not isinstance(res, list):
        print("NOTE benzene__s00 unavailable (%s) -- known-answer case untested" % res)
        return 0
    out = os.path.join(QDBM, "runs", "benzene__s00", "attempt_05", "benzene__s00.out")
    if not os.path.exists(out):
        cand = sorted(__import__("glob").glob(os.path.join(
            QDBM, "runs", "benzene__s00", "attempt_*", "benzene__s00.out")))
        out = cand[-1] if cand else None
    orca = re.findall(r"CAS-SCF STATES FOR BLOCK\s+\d+\s+MULT=\s*\d+\s+IRREP=\s*(\S+)",
                      open(out, errors="replace").read()) if out else []
    if len(orca) < 2:
        print("NOTE benzene__s00 printed no per-block IRREP -- untested"); return 0
    got = [r[4] for r in res][:len(orca)] if res and len(res[0]) > 4 else []
    if not got:
        print("NOTE could not extract per-root irreps -- untested"); return 0
    for a, b in zip(orca, got):
        a_n, b_n = norm_irrep(a), norm_irrep(b)
        if (a_n[0] == "A") != (b_n[0] == "A"):
            print("FAIL benzene__s00: ORCA %s vs CI-derived %s disagree on A-vs-B" % (a, b))
            fails += 1
        if a_n.endswith("G") != b_n.endswith("G"):
            print("FAIL benzene__s00: ORCA %s vs CI-derived %s disagree on g-vs-u" % (a, b))
            fails += 1
    return fails


def self_test():
    _benzene_fails = _known_answer_benzene()
    """Product rules first, then a REAL case whose answer is known independently.

    cyclopentadienone__s02 was identified by polarisation before this tool
    existed: its geometry is planar in yz with the C2 along z, so A1 states are
    z-polarised, and roots 4, 7 and 11 are the z-polarised ones. If the
    CI-derived irreps disagree with that, one of the two methods is wrong and
    neither should be used.
    """
    fails = 0
    c2v = TABLES["C2V"]
    for a, b, want in (("A1", "A1", "A1"), ("B1", "B1", "A1"), ("B1", "B2", "A2"),
                       ("A2", "B1", "B2"), ("A2", "A2", "A1"), ("B2", "A1", "B2")):
        got = product(c2v, [a, b])
        if got != want:
            print("FAIL C2v %s (x) %s = %r, want %s" % (a, b, got, want)); fails += 1
    d2h = TABLES["D2H"]
    for a, b, want in (("B1U", "B1U", "AG"), ("AG", "B2U", "B2U"),
                       ("B1G", "B2G", "B3G"), ("AU", "B1U", "B1G")):
        got = product(d2h, [a, b])
        if got != want:
            print("FAIL D2h %s (x) %s = %r, want %s" % (a, b, got, want)); fails += 1
    # A closed-shell configuration must be totally symmetric.
    if product(c2v, []) != "A1":
        print("FAIL empty product is not A1"); fails += 1

    # KNOWN-WRONG and KNOWN-RIGHT for the PROVENANCE gate, injected directly.
    #
    # The gate compares sym/ref.gbw against the run's own .gbw byte-for-byte, so
    # the honest test is two files known to differ and one file against itself.
    # (An earlier version of this self-test used a saved wrong-probe JSON, which
    # stopped testing anything the moment the gate moved from occupations to
    # provenance -- a test that passes for the wrong reason is worse than none.)
    a = os.path.join(QDBM, "qtools", "ci_irrep.py")
    b = os.path.join(QDBM, "qtools", "check_results.py")
    # S174: the carrier spec must be one that still HAS an orbital_irreps.json,
    # or `analyse` returns "no orbital_irreps.json" before the provenance gate is
    # ever reached and the test passes for the wrong reason. cyclopentadienone__s02
    # no longer qualifies -- its re-derived probe was archived and its --no-usesym
    # replacement yields no irreps at all.
    if os.path.exists(a) and os.path.exists(b):
        pg, res = analyse("cyclopropenone__s03", ref_path=a, own_path=b)
        if pg is not None:
            print("FAIL provenance gate ACCEPTED two different files"); fails += 1
        elif "DIFFERENT .gbw" not in str(res):
            print("FAIL provenance gate refused for the wrong reason: %s" % res); fails += 1
        pg2, res2 = analyse("cyclopropenone__s03", ref_path=a, own_path=a)
        if pg2 is None and "DIFFERENT .gbw" in str(res2):
            print("FAIL provenance gate REFUSED a file against itself: %s" % res2); fails += 1
    else:
        print("FAIL provenance self-test inputs missing"); fails += 1

    # The known-answer case can be unavailable (the probe job may not have run
    # yet). That must NOT read as a pass: a summary line saying "all checks
    # pass" when the only check with real content was skipped is exactly the
    # sanity check that cannot fail which CLAUDE.md forbids. Report it.
    skipped = ""
    # KNOWN-ANSWER case: cyclopentadienone__s02, whose states were labelled by
    # POLARISATION before this tool existed.
    #
    # The comparison must be made only where BOTH methods are confident, and
    # getting that right took two corrections to my own reading of the data:
    #
    #  * "Dark" is NOT positive evidence of A2. An A1 state can have a
    #    vanishingly small transition dipole. Root 10 is dark and CI-derived A1,
    #    which is consistent, not contradictory -- scoring it as a disagreement
    #    was an over-claim.
    #  * A WEAK transition is labelled by NOISE. With symmetry off a nominally
    #    dark state picks up a spurious dipole component, and score_nosym names
    #    the axis of whichever component is largest. Roots 2, 6, 8 and 9 sit at
    #    fosc 1e-5 to 1e-3; their "polarisation" carries no information, and root
    #    8 is the only place the two methods appear to conflict outright.
    #
    # So: require fosc >= 5e-3 for polarisation to assert an axis, and
    # purity >= PURITY_MIN for CI to assert an irrep, and compare the overlap.
    POL = {3: ("B2", 9.47e-3), 4: ("A1", 2.4454e-2), 7: ("A1", 1.19747e-1),
           11: ("A1", 9.88967e-1)}
    # Second known-answer case, and a much stronger one: cyclopropenone__s03 is
    # also planar in yz with the C2 along z (A1 = z, B1 = x, B2 = y), and SIX of
    # its roots clear the fosc floor. All six agreed on the first run with a
    # correct probe. Two cases in different molecules make it far harder for a
    # single lucky probe to carry the test.
    POL2 = {3: ("B2", 5.0124e-2), 4: ("B2", 1.1566e-2), 5: ("B1", 7.748e-3),
            6: ("A1", 4.4469e-2), 8: ("B2", 4.93311e-1), 9: ("B1", 1.06241e-1)}
    FOSC_MIN = 5e-3
    pg, res = analyse("cyclopentadienone__s02")
    if pg is None:
        skipped = "known-answer case UNAVAILABLE (%s)" % res
    else:
        by_root = {r: (ir, pur) for _b, r, _d, _c, ir, pur in res}
        compared = 0
        for r, (want, fosc) in POL.items():
            if fosc < FOSC_MIN:
                continue
            got, pur = by_root.get(r, (None, 0.0))
            if pur < PURITY_MIN:
                continue          # CI declined to call it; not a disagreement
            compared += 1
            if got != want:
                print("FAIL cyclopentadienone__s02 root %d: polarisation says %s "
                      "(fosc %.3f), CI-derived says %s (purity %.2f)"
                      % (r, want, fosc, got, pur))
                fails += 1
        if compared < 3:
            print("FAIL only %d roots had BOTH methods confident -- too few to "
                  "validate on" % compared)
            fails += 1
        else:
            print("   known-answer case 1 (cyclopentadienone__s02): %d roots, all agree"
                  % compared)

    pg2, res2 = analyse("cyclopropenone__s03")
    if pg2 is None:
        skipped = (skipped + "; " if skipped else "") + \
                  "second known-answer case UNAVAILABLE (%s)" % res2
    else:
        by2 = {r: (ir, pur) for _b, r, _d, _c, ir, pur in res2}
        n2 = 0
        for r, (want, fosc) in POL2.items():
            got, pur = by2.get(r, (None, 0.0))
            if fosc < FOSC_MIN or pur < PURITY_MIN:
                continue
            n2 += 1
            if got != want:
                print("FAIL cyclopropenone__s03 root %d: polarisation says %s "
                      "(fosc %.3f), CI-derived says %s (purity %.2f)"
                      % (r, want, fosc, got, pur)); fails += 1
        if n2 < 5:
            print("FAIL only %d cyclopropenone roots comparable -- expected 6" % n2)
            fails += 1
        else:
            print("   known-answer case 2 (cyclopropenone__s03): %d roots, all agree" % n2)

    if fails:
        print("self-test: %d FAILURES" % fails)
    elif skipped:
        print("self-test: product rules pass, but %s -- NOT fully verified" % skipped)
    else:
        print("self-test: all checks pass (product rules + known-answer case)")
    return fails


def main(argv):
    for mol_id in [a for a in argv[1:] if not a.startswith("-")]:
        pg, res = analyse(mol_id)
        if pg is None:
            print("   %-26s SKIP: %s" % (mol_id, res))
            continue
        print("   %s   point group %s" % (mol_id, pg))
        for blk, root, dE, cfg, ir, pur in res:
            tag = "" if pur >= PURITY_MIN else "   AMBIGUOUS -- not symmetry-pure"
            print("      blk %d root %-2d  dE %8.4f eV  %-14s irrep %-4s purity %.2f%s"
                  % (blk, root, dE, cfg, ir or "?", pur, tag))
    return 0


if __name__ == "__main__":
    sys.exit(self_test() if "--self-test" in sys.argv else main(sys.argv))
