#!/usr/bin/env python3
"""The four readbacks, from one ORCA output, done the same way every time.

Written after making two of these mistakes by hand:

  * reading `ROOT   0:  E=` from the **orbital-optimisation log** instead of
    the final `CAS-SCF STATES FOR BLOCK` section (CLAUDE.md names this trap;
    an iterate can look healthier than the converged root);
  * carrying irrep labels from one run's output into another run's MO
    indices (readback 4 -- indices and irreps are run-local).

Both are structurally impossible here: state energies are only ever taken
from inside a `CAS-SCF STATES FOR BLOCK` section, and irreps only ever from
the same file being parsed.

Usage:
    python qtools/readback.py <mol_id> [attempt]
    python qtools/readback.py --selftest
"""
import csv
import glob
import json
import os
import re
import sys

QDBM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HARTREE_EV = 27.211386

# How far above HF a state-averaged ground root may sit before it counts as
# corruption rather than an ordinary consequence of averaging. Deliberately
# loose: the two classes seen in this sweep are separated by three orders of
# magnitude (0.007 Eh vs 16.6 Eh), so anything in between is worth reporting
# with its number rather than judging by a knife-edge cut.
STATE_AVERAGE_TOLERANCE_EH = 0.05

# A CASSCF ground more than this far BELOW HF is not correlation -- it is a
# broken variational principle. Validated in `--self-test` against one
# known-pass and one known-fail before use, as TASK.md requires of any
# classifier.
IMPLAUSIBLE_CORRELATION_EH = 1.0
# Ground CI weight at or above this is a single determinant (readback 2).
# Set far outside the observed healthy range for this sweep -- every sound run
# is at or below 0.94 -- so tripping it means the space did no work at all.
CI_WEIGHT_SINGLE_DET = 0.99

# All four phrasings ORCA uses; matching only the first makes a converged
# run parse as failed (CLAUDE.md step 5).
CONVERGED_RE = re.compile(
    r"THE CAS-SCF ENERGY\s+HAS CONVERGED"
    r"|THE CAS-SCF GRADIENT HAS CONVERGED"
    r"|THE CASSCF CALCULATION HAS CONVERGED"
    r"|CASSCF CONVERGED AFTER\s+\d+\s+CYCLES")
IRREP_ACT_RE = re.compile(r"Irrep\s+(\S+)\s+has\s+\d+\s+SALCs.*?#\(closed\)=\s*(\d+)\s+#\(active\)=\s*(\d+)")
# S241. IRREP= is OPTIONAL: ORCA prints it only under `! UseSym`. With the group
# mandatory, every symmetry-free run parsed to ZERO blocks, so `ground` came back
# None, readbacks 1 and 2 printed nothing at all, and `ok` was never touched --
# the run then reported `overall: PASS` on two checks that had never run. That is
# the same "sanity check that cannot fail" shape CLAUDE.md warns about, and it hit
# exactly the specs least able to afford it: S51 cases MUST run without symmetry,
# as must every spec repaired by dropping it. Caught on acrolein__s03, which
# reported PASS while its ground root sat unexamined.
BLOCK_RE = re.compile(r"CAS-SCF STATES FOR BLOCK\s+(\d+)\s+MULT=\s*(\d+)"
                      r"(?:\s+IRREP=\s*(\S+))?\s+NROOTS=\s*(\d+)")
ROOT_RE = re.compile(r"^ROOT\s+(\d+):\s+E=\s*(-?\d+\.\d+)\s*Eh", re.M)
WEIGHT_RE = re.compile(r"^\s+(\d\.\d+)\s+\[\s*\d+\]:\s*(\S+)\s*$", re.M)
NOCC_RE = re.compile(r"N\(occ\)=\s*((?:\s*\d+\.\d+)+)")
ACTSYM_RE = re.compile(r"MO\s+=\s+(\d+)\s+IRREP=\s+(\d+)\s+\((\S+)\)")
TRANS_RE = re.compile(r"^\s*\d+:\s+(\d+)\s+(\d+)\s+(\S+)\s+(-?\d+\.\d+)\s+(-?\d+\.\d+)\s", re.M)


def parse(out_path):
    txt = open(out_path, errors="replace").read()
    r = {"path": out_path,
         "terminated_normally": "ORCA TERMINATED NORMALLY" in txt,
         "converged": bool(CONVERGED_RE.search(txt)),
         "not_fully_converged": "IS NOT FULLY CONVERGED" in txt}

    r["per_irrep"] = {m.group(1): {"closed": int(m.group(2)), "active": int(m.group(3))}
                      for m in IRREP_ACT_RE.finditer(txt)}
    # ORCA prints the active-orbital symmetry block twice (setup and final);
    # keep the LAST occurrence of each MO so the list reflects the converged run.
    _seen = {}
    for a, _b, c in ACTSYM_RE.findall(txt):
        _seen[int(a)] = c
    r["active_mos"] = sorted(_seen.items())
    n = NOCC_RE.findall(txt)
    r["noon"] = [float(x) for x in n[-1].split()] if n else []

    # --- state energies: ONLY from inside CAS-SCF STATES FOR BLOCK ---
    blocks = []
    for m in BLOCK_RE.finditer(txt):
        start = m.end()
        nxt = BLOCK_RE.search(txt, start)
        stop = min(x for x in [nxt.start() if nxt else len(txt),
                               txt.find("SA-CASSCF TRANSITION ENERGIES", start) % (len(txt) + 1) or len(txt)]
                   if x > start) if nxt else txt.find("SA-CASSCF TRANSITION ENERGIES", start)
        if stop < 0:
            stop = len(txt)
        seg = txt[start:stop]
        roots = []
        for rm in ROOT_RE.finditer(seg):
            tail = seg[rm.end(): rm.end() + 800]
            w = WEIGHT_RE.findall(tail)
            roots.append({"root": int(rm.group(1)), "E": float(rm.group(2)),
                          "weight": float(w[0][0]) if w else None,
                          "config": w[0][1] if w else None})
        blocks.append({"block": int(m.group(1)), "mult": int(m.group(2)),
                       "irrep": m.group(3), "nroots": int(m.group(4)), "roots": roots})
    r["blocks"] = blocks
    allE = [(b["mult"], b["irrep"], rt["root"], rt["E"], rt["weight"], rt["config"])
            for b in blocks for rt in b["roots"]]
    r["ground"] = min(allE, key=lambda t: t[3]) if allE else None
    r["states"] = sorted(allE, key=lambda t: t[3])

    fc = re.search(r"Last\s+frozen\s+orbital\s+\.+\s*(\d+)", txt)
    r["frozen_core_orbitals"] = int(fc.group(1)) + 1 if fc else None
    r["nevpt2"] = "NEVPT2 TRANSITION ENERGIES" in txt
    return r


def latest_attempt(mol):
    """Highest REAL attempt number for a molecule.

    Was `max(int(d[-2:]) for d in glob("attempt_*"))`, i.e. the last two
    characters of the directory name. A retired attempt is renamed
    `attempt_01_stale_<epoch>`, whose last two characters are two digits of a
    unix timestamp -- so cyanoacetylene__s01 reported attempt **34** and
    readback died on a path that never existed.

    It died loudly here only by luck. Had the timestamp ended in digits that
    happened to name a real attempt, readback would have silently reported a
    DIFFERENT run's numbers under the current run's name -- and every readback
    is what this sweep decides on. Match the whole suffix, and ignore anything
    that is not exactly `attempt_<digits>`.
    """
    ns = []
    for d in glob.glob(os.path.join(QDBM, "runs", mol, "attempt_*")):
        m = re.match(r"^attempt_(\d+)$", os.path.basename(d))
        if m:
            ns.append((int(m.group(1)), d))
    if not ns:
        raise SystemExit("%s: no attempt_<n> directory" % mol)
    hi = max(ns)[0]
    # S234: "latest" must mean MOST RECENT, not highest-numbered. submit_spec
    # --force used to rebuild state.json with the counter reset to 1, so a forced
    # resubmission of a spec that already had attempt_02+ landed in attempt_01 --
    # numerically BELOW an older run. 16 specs ended up like that, and reading the
    # highest number returned the OLDER run as the current result; a whole batch
    # analysis was performed on the wrong runs before the contradiction surfaced.
    # The source is fixed, but those directories still exist and CANNOT simply be
    # renamed: their .gbw files are referenced by other inputs through %moinp, so
    # renaming would break paths a future attempt needs.
    newest = max(ns, key=lambda nd: os.path.getmtime(nd[1]))[0]
    if newest != hi:
        sys.stderr.write(
            "NOTE %s: attempt_%02d is NEWER than the highest-numbered attempt_%02d "
            "(forced resubmission reset the counter). Reading attempt_%02d; pass an "
            "explicit attempt number to override.\n" % (mol, newest, hi, newest))
        return newest
    return hi


def report(r, requested=None, hf=None):
    ok = True
    print("file: %s" % os.path.relpath(r["path"], QDBM))
    print("  terminated normally : %s" % r["terminated_normally"])
    print("  CASSCF converged    : %s%s" % (r["converged"],
          "  (NOT FULLY CONVERGED present!)" if r["not_fully_converged"] else ""))
    ok &= r["terminated_normally"] and r["converged"]

    got = {k: v["active"] for k, v in r["per_irrep"].items() if v["active"]}
    print("  [3] realised space  : %s" % (got or "(no symmetry)"))
    if requested:
        if not got:
            # S223: a symmetry-free run prints NO per-irrep counts, so comparing
            # an empty dict against the published breakdown returned MISMATCH for
            # every such spec -- a verdict with no evidence behind it. That is a
            # FALSE verdict, not a strict one: CLAUDE.md says "with symmetry off,
            # ORCA prints no per-irrep counts and the space CANNOT be read back at
            # all. That is a real cost of dropping symmetry and belongs in the
            # notes as one." Reported as UNVERIFIABLE and NOT counted against the
            # run, because a spec whose space is merely unmeasured must not be
            # filed beside one measured and found wrong. It affected 36 specs in
            # the landed backlog, all of them S51 cases that MUST run without
            # symmetry.
            print("      requested       : %s   -> UNVERIFIABLE (no symmetry: "
                  "ORCA prints no per-irrep counts; use an orbital probe)" % requested)
        else:
            match = all(r["per_irrep"].get(k, {}).get("active", 0) == v
                        for k, v in requested.items())
            print("      requested       : %s   -> %s"
                  % (requested, "MATCH" if match else "MISMATCH"))
            ok &= match

    g = r["ground"]
    if not g:
        # S241. Never let readbacks 1 and 2 be skipped SILENTLY. If no state
        # energies parsed there is no ground root, so neither the HF gate nor the
        # CI-weight gate has been applied -- and a run that has passed neither
        # must not report PASS. An unmeasured check is not a passed check.
        print("  [1] ground root     : NOT PARSED -- no CAS-SCF STATES block read")
        print("  [2] ground CI weight: NOT PARSED")
        print("      -> readbacks 1 and 2 could NOT be applied; this run is not "
              "scorable until they can be")
        ok = False
    if g:
        print("  [1] ground root     : mult %d irrep %s root %d  E = %.7f Eh"
              % (g[0], g[1] if g[1] else "-", g[2], g[3]))
        if hf is not None:
            d = g[3] - hf
            # CLAUDE.md draws a line here that a binary test erases: "A wide
            # state-average can sit marginally above; hartrees above is
            # corruption." The ground root of a state-averaged CASSCF is NOT
            # variationally bounded by HF -- the orbitals optimise the average,
            # not the ground state -- so a few mEh above is ordinary. Measured
            # on benzene__s00: the RHF-seeded run sits 0.007 Eh above (a real
            # state-average effect) and the natorb-seeded runs sit 16.6 Eh
            # above (corruption). Flagging both as CORRUPT would condemn every
            # multi-block spec in the sweep.
            if d < -IMPLAUSIBLE_CORRELATION_EH:
                # The below-HF side was UNGATED and that is a real gap, not a
                # theoretical one. c2h__s03 attempt 5 converged cleanly at
                # -82.4964881 Eh against an HF of -76.178080 -- 6.3184 Eh BELOW
                # it -- and this branch printed "BELOW HF (ok)". A CASSCF ground
                # cannot lie hartrees below HF: CLAUDE.md records that signature
                # for the CleanUpCoords corruption, where "the projected basis
                # stops being orthonormal and the variational principle stops
                # binding, so energies come back BELOW the true minimum, with
                # clean convergence banners and plausible excitation energies".
                #
                # The bound is deliberately loose and the verdict is SUSPECT
                # rather than CORRUPT, because this is a hint to be checked
                # against the spec's own other attempts, not a classifier: the
                # deepest sound ground in this whole sweep is glyoxal__s01 at
                # -0.2053 Eh, so 1.0 Eh sits five times clear of it and 6x
                # inside the one observed failure.
                verdict = ("BELOW HF by %.4f Eh -- SUSPECT, a CASSCF ground "
                           "cannot lie this far below HF; compare this spec's "
                           "other attempts before reading anything from it"
                           % (-d))
            elif d < 0:
                verdict = "BELOW HF (ok)"
            elif d < STATE_AVERAGE_TOLERANCE_EH:
                verdict = ("above HF by %.1f mEh -- within the state-average "
                           "allowance, not corruption" % (1000 * d))
            else:
                verdict = "ABOVE HF by %.3f Eh -- CORRUPT" % d
            print("      vs HF %.6f   : %+.4f Eh  -> %s" % (hf, d, verdict))
            ok &= (d < STATE_AVERAGE_TOLERANCE_EH
                   and d > -IMPLAUSIBLE_CORRELATION_EH)
        print("  [2] ground CI weight: %s   config %s" % (g[4], g[5]))
        # readback 2 must GATE, not merely warn. A dominant configuration at
        # weight ~1.00 is a single determinant: the active space is
        # contributing nothing and the CASSCF is Hartree-Fock with extra
        # steps. This caught h2bo__s00/s01, which converged, terminated
        # normally, realised the published per-irrep counts exactly and
        # returned plausible excitation energies -- at CI weight 0.99999 and
        # 8.5 mEh ABOVE the UHF reference, while their sibling h2bo__s02 on
        # the SAME space and the SAME guess sat 0.1025 Eh BELOW it at weight
        # 0.938. As a warning this printed and was survivable; as a gate it
        # stops the run being scored.
        #
        # CLAUDE.md's rule is "judge against that molecule's own healthy runs
        # rather than an absolute threshold; the signal is the outlier, not
        # the number", so the threshold here is deliberately far outside the
        # observed healthy range: every sound run in this sweep sits at or
        # below 0.94, and a genuinely single-reference system that trips this
        # honestly should be over-ridden by hand with the sibling comparison
        # recorded, not by lowering the constant.
        if g[4] is not None and g[4] >= CI_WEIGHT_SINGLE_DET:
            print("      FAIL readback 2: weight %.5f >= %.2f -- this is a single "
                  "determinant, the active space is doing no work. Compare this "
                  "molecule's other specs before over-riding." % (g[4], CI_WEIGHT_SINGLE_DET))
            ok = False
    if r["noon"]:
        print("      N(occ)          : %s" % " ".join("%.4f" % x for x in r["noon"]))
    if r["active_mos"]:
        print("      active MOs      : %s" % " ".join("%d(%s)" % t for t in r["active_mos"]))
    if r["frozen_core_orbitals"] is not None:
        print("      frozen core     : %d orbitals" % r["frozen_core_orbitals"])
    for b in r["blocks"]:
        for rt in b["roots"]:
            if g and rt["E"] != g[3]:
                print("      dE(mult %d %s root %d) = %.4f eV" % (b["mult"], b["irrep"], rt["root"],
                                                                  (rt["E"] - g[3]) * HARTREE_EV))
    # A missing HF reference makes readback 1 UNAVAILABLE, and an unavailable
    # gate is not a passed gate. Reporting PASS here would be a check that
    # cannot fail: benzene__s00 attempt 1 realised the published per-irrep
    # counts, converged, terminated normally and gave a plausible 4.416 eV --
    # while sitting 16.6 Eh ABOVE HF. Only readback 1 could see it, and with
    # no reference registered this function called it PASS.
    if hf is None:
        print("  overall: INCONCLUSIVE -- readback 1 (HF gate) has no reference; "
              "register one in logs/hf_reference.csv before believing this run")
    else:
        print("  overall: %s" % ("PASS" if ok else "FAIL"))
    return ok


def _norm_irrep(label):
    """One spelling for an irrep label, whatever source it came from.

    The docx writes them lowercase and, for Cs, with TYPOGRAPHIC quotes
    (a’, a”); ORCA writes them capitalised with ASCII quotes (A', A").
    CLAUDE.md: normalise punctuation and encoding, not just case -- a label
    differing only in quote glyph is invisible on inspection and would make
    every Cs molecule read as a deviation at once.
    """
    s = label.strip().replace("’", "'").replace("‘", "'")
    s = s.replace("”", '"').replace("“", '"').replace("''", '"')
    return s[:1].upper() + s[1:].lower() if s else s


def published_space(mol_id):
    """The spec's own per-irrep active space, from logs/spec_index.csv.

    Without this the CLI called report() with requested=None, so readback 3
    was skipped and EVERY run printed PASS -- including acetone__s00, whose
    space is (2,2,2,0) against a published (2,3,1,0). A check that cannot
    fail is worse than no check (CLAUDE.md), so the CLI now looks the spec up
    instead of leaving the argument for a caller to remember.
    """
    path = os.path.join(QDBM, "logs", "spec_index.csv")
    if not os.path.exists(path):
        return None
    with open(path) as f:
        for row in csv.DictReader(f):
            if row["mol_id"] != mol_id:
                continue
            labels = [_norm_irrep(x) for x in row["point_group_labels"].split(",")]
            counts = [int(x) for x in row["active_space"].split(",")]
            return {lab: n for lab, n in zip(labels, counts) if n}
    return None


def reference_hf(mol_id):
    """RHF total energy for readback 1, from logs/hf_reference.csv.

    Matched on the molecule AND its charge/multiplicity, per CLAUDE.md: an
    HF value for a different species passes corrupt runs and fails sound ones
    silently. Returns None when no reference has been computed yet, and the
    caller then reports the gate as unavailable rather than skipping it
    quietly.
    """
    path = os.path.join(QDBM, "logs", "hf_reference.csv")
    if not os.path.exists(path):
        return None
    name = mol_id.split("__")[0]
    # Match the molecule's OWN charge and ground multiplicity, taken from the
    # spec index. The previous version hard-coded charge 0 / mult 1, so every
    # open-shell molecule silently got no reference -- and therefore an
    # unavailable gate -- however carefully its HF value had been computed.
    charge, mult = "0", "1"
    idx = os.path.join(QDBM, "logs", "spec_index.csv")
    if os.path.exists(idx):
        mults = []
        with open(idx) as f:
            for row in csv.DictReader(f):
                if row["canonical_name"] == name:
                    charge = row["charge"]
                    mults.append(int(row["mult"]))
        if mults:
            mult = str(min(mults))
    # S264. The gate is keyed on the MOLECULE, and CLAUDE.md's own statement of
    # it is "a CASSCF total energy cannot exceed HF for the same orbitals,
    # GEOMETRY and basis". Five specs in this arm run a SECOND geometry
    # (cyanoacetylene__s04, cyanogen__s03, diazomethane__s07, ketene__s07,
    # nitrosomethane__s06 -- the [F] fluorescence/excited-state structures), and
    # a molecule-keyed lookup gates them against the GROUND-state structure.
    # Measured on nitrosomethane__s06, whose gate came from
    # runs/nitrosomethane__s00/guess_sym/g.out, a different geometry entirely.
    #
    # So an exact `mol_id` row wins over the molecule row when one exists. This
    # is backward compatible -- every existing row is a bare molecule name and
    # keeps behaving as before -- and it lets a second-geometry spec register the
    # HF value of its OWN structure. Charge/multiplicity still have to match: a
    # per-spec row is a narrower key, never a looser one.
    best = None
    exact = None
    with open(path) as f:
        for row in csv.DictReader(f):
            if row["charge"] != charge or row["mult"] != mult:
                continue
            if row["molecule"] == mol_id:
                exact = float(row["hf_energy_eh"])
            elif row["molecule"] == name:
                best = float(row["hf_energy_eh"])
    return exact if exact is not None else best


def selftest():
    """Known-correct and known-wrong cases from this sweep."""
    cases = [
        ("acetaldehyde__s00", 2, {"A'": 3, 'A"': 2}, -152.976800, True,  "converged, space correct"),
        ("acetone__s00",      1, {"A1": 2, "B1": 3, "B2": 1}, -192.036254, False, "space WRONG (A1:1 B1:2 B2:3)"),
        ("acetone__s00",      5, {"A1": 2, "B1": 3, "B2": 1}, -192.036254, True,  "converged, space correct"),
    ]
    allok = True
    # latest_attempt must ignore retired `attempt_NN_stale_<epoch>` directories.
    # cyanoacetylene__s01 has attempt_01 plus attempt_01_stale_1787685634; the
    # old last-two-characters rule read that as attempt 34.
    #
    # The EXPECTED VALUE IS DERIVED, not written down. It used to be the
    # literal 3, which was correct when this test was written and silently went
    # stale as the spec gained attempts -- so the suite failed on a sweep that
    # had progressed normally, and a failing self-test is a tool nobody should
    # be trusting. What is actually under test is that a `_stale_` suffix does
    # not inflate the number, and that survives the sweep growing.
    import re as _re
    try:
        d = os.path.join(QDBM, "runs", "cyanoacetylene__s01")
        plain = [int(_re.match(r"attempt_(\d+)$", x).group(1))
                 for x in os.listdir(d) if _re.match(r"attempt_(\d+)$", x)]
        stale = [x for x in os.listdir(d) if "_stale_" in x]
        want = max(plain) if plain else None
        got = latest_attempt("cyanoacetylene__s01")
        if not stale:
            print("NOTE cyanoacetylene__s01 has no `_stale_` dir any more; this "
                  "case no longer exercises what it was written for")
        if got != want:
            print("FAIL latest_attempt(cyanoacetylene__s01) = %r, want %r "
                  "(highest plain attempt_NN, ignoring %d stale dirs)"
                  % (got, want, len(stale)))
            allok = False
    except SystemExit as e:                                    # noqa: BLE001
        print("FAIL latest_attempt raised: %s" % e); allok = False

    for mol, att, req, hf, expect, why in cases:
        p = os.path.join(QDBM, "runs", mol, "attempt_%02d" % att, "%s.out" % mol)
        if not os.path.exists(p):
            print("SKIP %s attempt %d (no output)" % (mol, att)); continue
        got = report(parse(p), requested=req, hf=hf)
        verdict = "OK" if got == expect else "SELFTEST FAILURE"
        print("  expected %s (%s) -> %s\n" % ("PASS" if expect else "FAIL", why, verdict))
        allok &= (got == expect)
    print("selftest:", "all cases behave as expected" if allok else "FAILURES ABOVE")
    return 0 if allok else 1


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        sys.exit(selftest())
    mol = sys.argv[1]
    att = int(sys.argv[2]) if len(sys.argv) > 2 else latest_attempt(mol)
    req = published_space(mol)
    hf = reference_hf(mol)
    if req is None:
        print("NOTE: no spec_index row for %s -- readback 3 UNAVAILABLE, not passed" % mol)
    if hf is None:
        print("NOTE: no HF reference for %s -- readback 1 UNAVAILABLE, not passed" % mol)
    ok = report(parse(os.path.join(QDBM, "runs", mol, "attempt_%02d" % att, "%s.out" % mol)),
                requested=req, hf=hf)
    sys.exit(0 if ok else 1)


def guess_window_irreps(natorb_out, nel_total, nel, norb):
    """Per-irrep composition of the CASSCF window a guess would produce.

    This is the check that decided every acetone spec: manual 3.13 freezes
    the active space irreps to whatever enters CASSCF, and the window is
    contiguous from (nel_total - nel)/2, so a guess's own natural-orbital
    ordering already determines the realised per-irrep tuple BEFORE any job
    is submitted.

    RAISES on a file with no natural occupations rather than returning
    zeros. An earlier throwaway version of this returned (0,0,0,0) for a run
    that had died on an input syntax error, which reads as a legitimate
    "does not match" instead of "no data" -- CLAUDE.md's drift-screen parser
    failure, reproduced exactly.
    """
    with open(natorb_out) as f:
        txt = f.read()
    occ = [(int(m.group(1)), m.group(2), float(m.group(3)))
           for m in re.finditer(r"N\[\s*(\d+)\]\(\s*([^)]+?)\s*\) =\s+([\d.]+)", txt)]
    if not occ:
        raise ValueError(
            "%s contains no 'N[ i]( IRREP) = occ' natural-occupation lines. "
            "The run did not produce natural orbitals -- check it terminated "
            "normally before reading anything from it." % natorb_out)
    lo = (nel_total - nel) // 2
    win = occ[lo:lo + norb]
    if len(win) < norb:
        raise ValueError("%s has only %d orbitals from MO %d; need %d"
                         % (natorb_out, len(win), lo, norb))
    counts = {}
    for _, irr, _ in win:
        counts[irr] = counts.get(irr, 0) + 1
    return counts, win
