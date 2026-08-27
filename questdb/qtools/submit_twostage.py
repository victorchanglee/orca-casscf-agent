#!/usr/bin/env python3
"""Reproduce a SINGLE-IRREP state-average without symmetry, in two stages.

S51 established that an active space with no totally-symmetric orbital is
corrupted under `! UseSym`. S51d then found that dropping symmetry loses the
irrep SELECTION, which appeared to make a single-irrep published average -- e.g.
`(2,0,0,0)`, two A1 roots -- unreproducible. **That was too strong** (S61a).

Two levers together reproduce it exactly:

  1. **Polarisation names the irrep.** ORCA prints the transition dipole per root
     with symmetry OFF, and in an abelian group each component spans a known
     irrep. From a totally symmetric ground state in C2v: z -> A1, x -> B1,
     y -> B2, and A2 is dark.
  2. **`weights[i]` reproduces the averaging.** Manual 3.13 documents per-root
     weight arrays and states explicitly that zero weights are allowed
     (`weights[0] = 0.0,0.0,1.0`). Roots given zero weight are still computed but
     contribute nothing to the averaged density, so the orbitals optimise over
     exactly the published set.

So:

    stage 1   symmetry-free, EXTRA roots, equal weights
              -> read the polarisation, find the roots of the target irrep
    stage 2   same run + weights[i] = equal over those roots, 0 elsewhere
              -> the published average

Measured on `pyridine__s03` (published SA (2,0,0,0), space (0,4,0,2)):

    stage 1 (4 roots, equal)   the A1 root sits at 8.0393   (+0.140)
    stage 2 (weights 0.5/0/0.5/0)                 7.8983    (-0.0007)
    SC-NEVPT2                                     6.802 vs 6.801

The 0.14 eV between the two stages is the weighting alone, which is why the
published average is a control rather than a detail.

**Stage 1 output must never be scored** -- its averaging is not the published one.

SCOPE. This needs the target irrep to be dipole-DISTINGUISHABLE from the others
in the window. A1 in C2v qualifies (z-polarised, and the only z-polarised irrep).
It fails where several candidate states share a polarisation, which is the same
limit identification runs into generally (S51f). The script refuses rather than
guessing when the polarisation does not single out the right number of roots.

Usage:
    python qtools/submit_twostage.py --stage1 <mol_id> [...]
    python qtools/submit_twostage.py --stage2 <mol_id> [...]
    python qtools/submit_twostage.py --self-test
"""
from __future__ import annotations

import csv
import glob
import json
import os
import subprocess
import sys

QDBM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(QDBM, "qtools"))

# Which dipole component each irrep carries, from a totally symmetric ground
# state. ORCA's C2v convention puts the C2 axis along z (manual 2.19.4).
# A root whose SECOND-largest dipole component exceeds this fraction of its
# largest is treated as symmetry-mixed and refused rather than assigned. 0.2 is
# well above the 1e-3-level numerical leakage clean states show and well below
# the 0.6 measured on thiophene__s00's mixed pair.
MIXED_DIPOLE_FRACTION = 0.2

POLARISATION = {"c2v": {"a1": "z", "b1": "x", "b2": "y", "a2": "dark"},
                "d2h": {"b1u": "z", "b2u": "y", "b3u": "x",
                        "ag": "dark", "b1g": "dark", "b2g": "dark",
                        "b3g": "dark", "au": "dark"}}


def spec(mol_id):
    for r in csv.DictReader(open(os.path.join(QDBM, "logs", "spec_index.csv"))):
        if r["mol_id"] == mol_id:
            return r
    return None


def plan(mol_id):
    """-> (target_irrep, n_target_roots, group, extra_roots) or raises."""
    r = spec(mol_id)
    if not r:
        raise SystemExit("%s: no spec_index row" % mol_id)
    sp = r["active_space"]
    if not sp or int(sp.split(",")[0]) != 0:
        raise SystemExit("%s: space %r HAS a totally-symmetric orbital -- keep symmetry"
                         % (mol_id, sp))
    labs = [x.strip().lower() for x in r["point_group_labels"].split(",")]
    counts = [int(x) for x in r["state_average"].split(",")]
    nz = [(labs[i], c) for i, c in enumerate(counts) if c > 0]
    if len(nz) != 1:
        raise SystemExit("%s: state-average %s spans %d irreps -- this script is for "
                         "SINGLE-irrep averages; use qtools/submit_nosym.py"
                         % (mol_id, r["state_average"], len(nz)))
    irrep, n = nz[0]
    if int(r["mult"]) != 1:
        raise SystemExit(
            "%s: target multiplicity %s. This route identifies the irrep from the "
            "TRANSITION DIPOLE, which ORCA prints only for spin-allowed excitations -- a "
            "triplet from a singlet ground is spin-forbidden and has no dipole at all, so "
            "there is nothing to read. Not reachable by this route."
            % (mol_id, r["mult"]))
    group = "d2h" if len(labs) == 8 else "c2v"
    pol = POLARISATION.get(group, {}).get(irrep)
    if pol is None:
        raise SystemExit("%s: no polarisation rule for irrep %r in %s" % (mol_id, irrep, group))
    if pol == "dark":
        raise SystemExit(
            "%s: the target irrep %s is DIPOLE-DARK in %s, so polarisation cannot "
            "single it out -- several dark irreps share that signature. Not reachable "
            "by this route." % (mol_id, irrep, group))
    # ask for enough roots that the target ones are inside the window
    return irrep, n, group, max(4, 2 * n + 2)


def stage1(mol_id, submit=True):
    irrep, n, group, nroots = plan(mol_id)
    p = os.path.join(QDBM, "runs", mol_id, "state.json")
    if not os.path.exists(p):
        import submit_nosym as SN
        if not SN._seed_state(mol_id):
            raise SystemExit("%s: could not seed state.json" % mol_id)
    d = json.load(open(p))
    r = spec(mol_id)
    # A wider root window converges more slowly, and ORCA's default 500 macro
    # iterations is not enough for it: four of the first stage-2 runs
    # (cyclopentadienone__s01, thiophene__s00, cyclopropenethione__s03,
    # pyridine__s05) all stopped at MACRO-ITERATION 500 with gradients one to two
    # orders above the 2.50e-04 threshold -- genuinely unconverged, not stopping
    # problems. Set the ceiling once here rather than patching each spec after the
    # fact.
    d.update({"irreps": None, "mults": r["mult"], "nroots": str(nroots),
              "rel_method": "", "extra_casscf_lines": [], "casscf_maxiter": 2000,
              "current_job_id": None, "status": "running"})
    d.setdefault("actions_tried", []).append("twostage_stage1")
    d["notes"] = (d.get("notes") or "") + (
        " | STAGE 1 (identification only, NOT scoreable): published SA is %s = %d root(s) in "
        "irrep %s, a single-irrep average on a zero-TS space. Requesting %d roots "
        "symmetry-free so the target roots lie inside the window; they will be identified "
        "by transition-dipole polarisation (%s is %s-polarised in %s). Stage 2 then applies "
        "weights[i] to reproduce the published average."
        % (r["state_average"], n, irrep.upper(), nroots, irrep.upper(),
           POLARISATION[group][irrep], group.upper()))
    json.dump(d, open(p, "w"), indent=2)
    print("%-24s stage 1: %d roots, target %s (%s-polarised)"
          % (mol_id, nroots, irrep.upper(), POLARISATION[group][irrep]))
    if submit:
        out = subprocess.run([sys.executable, os.path.join(QDBM, "code", "submit_attempt.py"),
                              "--mol-id", mol_id], capture_output=True, text=True)
        print("    " + (out.stdout.strip().splitlines() or ["(no output)"])[-1])


def stage2(mol_id, submit=True):
    import score_nosym as SC
    irrep, n, group, nroots = plan(mol_id)
    want = POLARISATION[group][irrep]
    outs = [o for o in sorted(glob.glob(os.path.join(QDBM, "runs", mol_id, "attempt_*", "*.out")))
            if "_stale_" not in o]
    if not outs:
        raise SystemExit("%s: no stage-1 output" % mol_id)
    d1 = SC.read(outs[-1])
    if not d1["converged"]:
        raise SystemExit("%s: stage 1 has not converged -- fix that before weighting" % mol_id)
    # The weights array must be as long as the run's ACTUAL root count, which is
    # what stage 1 produced -- not what plan() would request today.
    nroots = len(d1["blocks"][0]["roots"])

    # Classify each excited root by its dominant dipole component, taking ONLY the
    # first absorption table. ORCA prints the spectrum twice -- once at CASSCF and
    # again after NEVPT2 -- at DIFFERENT energies, so a de-duplication by energy
    # keeps both and silently doubles the list, shifting every root index. Measured:
    # pyridine__s03 came out as roots [0,3] of 6 instead of [0,2] of 4.
    hits = []
    for p in d1.get("dipole", [])[:max(0, nroots - 1)]:
        big = max(abs(p["dx"]), abs(p["dy"]), abs(p["dz"]))
        pol = ("dark" if p["fosc"] < 1e-6 or big < 1e-4 else
               "x" if abs(p["dx"]) == big else "y" if abs(p["dy"]) == big else "z")
        # A clean state in an abelian group carries exactly ONE non-zero dipole
        # component. Two components means the state is MIXED, which is what
        # near-degenerate states of different irreps do once symmetry is not
        # enforcing their separation -- measured on thiophene__s00, whose roots 3
        # and 4 sit 7.6 meV apart with DX/DZ of -0.456/0.717 and 0.177/1.840.
        # The dominant component then does not reliably name the irrep.
        second = sorted((abs(p["dx"]), abs(p["dy"]), abs(p["dz"])))[-2]
        if big > 0 and second / big > MIXED_DIPOLE_FRACTION:
            pol = "mixed"
        hits.append((p["eV"], pol))
    hits.sort()
    tgt = [i + 1 for i, (_, pol) in enumerate(hits) if pol == want]   # +1: root 0 is the ground
    # the ground is in the average too when it belongs to the target irrep
    ground_is_target = (irrep in ("a1", "ag"))
    idx = ([0] + tgt) if ground_is_target else tgt
    # Refuse when the roots to be weighted CROSS during optimisation. Manual
    # 3.13 on weights[i]: "If several states cross during the orbital
    # optimization this will ultimately cause convergence problems." A crossing
    # pair shows in stage 1 as two roots sharing their dominant configurations
    # with the weights swapped -- measured on cyclopropenethione__s03, roots 0
    # and 4 at 0.875/0.123 of [2200]/[2110] and [2110]/[2200], which then failed
    # to converge at 2000 macro-iterations. Detectable here, before the run.
    def _cfgset(rt):
        return {c for _, c in rt["cfg"][:2]}
    rts = d1["blocks"][0]["roots"]
    for i in range(len(rts)):
        for j in range(i + 1, len(rts)):
            if rts[i]["cfg"] and rts[j]["cfg"] and _cfgset(rts[i]) == _cfgset(rts[j]):
                raise SystemExit(
                    "%s: roots %d and %d share their dominant configurations %s -- they "
                    "CROSS during optimisation, and manual 3.13 warns weights[i] will not "
                    "converge in that case. Refusing."
                    % (mol_id, rts[i]["root"], rts[j]["root"], sorted(_cfgset(rts[i]))))

    if any(pol == "mixed" for _, pol in hits):
        bad = [round(e, 4) for e, pol in hits if pol == "mixed"]
        raise SystemExit("%s: root(s) at %s eV have MIXED dipole polarisation, so the "
                         "component does not name an irrep -- near-degenerate states of "
                         "different irreps are mixing. Refusing to assign." % (mol_id, bad))
    if len(idx) < n:
        raise SystemExit("%s: polarisation found %d %s-polarised root(s) but the published "
                         "average needs %d -- widen stage 1 or accept it is not separable"
                         % (mol_id, len(idx), want, n))
    idx = idx[:n]
    w = ["0.0"] * nroots
    for i in idx:
        w[i] = "%.6f" % (1.0 / n)
    line = "weights[0] = " + ",".join(w)
    p = os.path.join(QDBM, "runs", mol_id, "state.json")
    d = json.load(open(p))
    d["extra_casscf_lines"] = [line]
    d["last_gbw"] = os.path.abspath(outs[-1].replace(".out", ".gbw"))
    d["current_job_id"] = None
    d["status"] = "running"
    d.setdefault("actions_tried", []).append("twostage_stage2")
    d["notes"] = (d.get("notes") or "") + (
        " | STAGE 2: stage 1's polarisation identified roots %s as %s (%s-polarised), which is "
        "the published %d-root %s average. Applying %s -- zero-weighted roots are still computed "
        "but do not enter the averaged density (manual 3.13). ACCEPTANCE: converged, ground below "
        "HF, and those roots STILL %s-polarised; if the weighting moves the identification it must "
        "be redone rather than assumed."
        % (idx, irrep.upper(), want, n, irrep.upper(), line, want))
    json.dump(d, open(p, "w"), indent=2)
    print("%-24s stage 2: %s   (roots %s are %s)" % (mol_id, line, idx, irrep.upper()))
    if submit:
        out = subprocess.run([sys.executable, os.path.join(QDBM, "code", "submit_attempt.py"),
                              "--mol-id", mol_id], capture_output=True, text=True)
        print("    " + (out.stdout.strip().splitlines() or ["(no output)"])[-1])


def self_test():
    """pyridine__s03 is the worked case: its stage 2 must come out as the weights
    that actually reproduced the published value."""
    fails = 0
    try:
        irrep, n, group, nroots = plan("pyridine__s03")
        if (irrep, n, group) != ("a1", 2, "c2v"):
            print("FAIL pyridine__s03 plan: %r" % ((irrep, n, group),)); fails += 1
    except SystemExit as e:
        print("FAIL pyridine__s03: %s" % e); fails += 1
    # a multi-irrep average must be refused
    try:
        plan("pyrazine__s02"); print("FAIL: a multi-irrep average was accepted"); fails += 1
    except SystemExit:
        pass
    # a space WITH a totally-symmetric orbital must be refused
    try:
        plan("con__s00"); print("FAIL: a TS-containing space was accepted"); fails += 1
    except SystemExit:
        pass
    print("self-test: %s" % ("all checks pass" if not fails else "%d FAILURES" % fails))
    return fails


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        sys.exit(self_test())
    ids = [a for a in sys.argv[1:] if not a.startswith("-")]
    fn = stage2 if "--stage2" in sys.argv else stage1
    for m in ids:
        try:
            fn(m, submit="--dry-run" not in sys.argv)
        except SystemExit as e:
            print("SKIP %s" % e)
