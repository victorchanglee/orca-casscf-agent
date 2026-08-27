#!/usr/bin/env python3
"""Read an MCRPA probe and report the diffuse ACCEPTOR orbitals (rule G step 1).

This encodes the reading procedure worked out by hand on ketene__s02,
thioacetone__s02, pyridine__s00, pyrimidine__s05 and ketene__s06, including the
three things that went wrong or nearly went wrong while doing it:

  1. SPURIOUS NULL ROOTS. ketene__s02 and ketene__s06 both open with two states
     at E = 0.000000 carrying eigenvector coefficients like c = -3.09 and squared
     weights above 9 -- not normalisable, not states. Reading the first block at
     face value produces nonsense. thioacetone__s02, pyridine__s00 and
     pyrimidine__s05 have NONE of these: their STATE 1 is real. So the artefact
     tracks the RUN, and "skip the first two" would have thrown away two real
     states on three of five probes. They are detected by |E| ~ 0, never by
     position.

  2. SCAN EVERY STATE, NOT THE FIRST FEW. pyrimidine__s05's first four states are
     valence (inactive->active) with active->virtual weights of only 0.011-0.016;
     its Rydberg signature does not appear until STATE 7 at 0.357. Stopping early
     would have concluded "no low-lying acceptor", which is false.

  3. THE SIGNATURE HAS TWO SHAPES. ketene showed SEVERAL donors into ONE virtual;
     pyridine showed ONE donor into SEVERAL virtuals. Both are rule G's
     inactive/active -> virtual block. Keying on either shape alone misses half.

What this does NOT do: decide that an acceptor is diffuse. That is
qtools/diffuse_score.py, which measures it from Gaussian exponents against a
calibrated valence/Rydberg pair. MCRPA locates candidates; the exponent score is
the gate. Rule G is explicit that occupying an added orbital and being diffuse
are separate facts, both required.

Usage:  python qtools/mcrpa_read.py <mol_id> [...]
        python qtools/mcrpa_read.py --self-test
"""
from __future__ import annotations

import os
import re
import sys

QDBM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NULL_E_EV = 1e-6          # |E| below this is a spurious null root, not a state
SIGNIFICANT = 0.05        # a ->V contribution worth reporting at all


def read(mol_id, path=None):
    """-> dict with active/virtual ranges, states, and ranked acceptor MOs."""
    p = path or os.path.join(QDBM, "runs", mol_id, "probe_mcrpa", "%s.out" % mol_id)
    if not os.path.exists(p):
        return {"error": "no probe output at %s" % p}
    t = open(p, errors="replace").read()
    out = {"path": p,
           "terminated": "ORCA TERMINATED NORMALLY" in t,
           "converged": bool(re.search(
               r"THE CAS-SCF (ENERGY|GRADIENT)\s+HAS CONVERGED|CASSCF CONVERGED AFTER", t))}
    m = re.search(r"^ROOT\s+0:\s+E=\s*(-?\d+\.\d+)", t, re.M)
    out["root0"] = float(m.group(1)) if m else None

    rng = re.search(r"Active\s+(\d+)\s*-\s*(\d+)", t)
    out["active"] = (int(rng.group(1)), int(rng.group(2))) if rng else None

    states, nulls = [], 0
    hdr = re.compile(r"^STATE\s+(\d+)\s+\d*A\S*\s*:\s+E=\s*(-?\d+\.\d+)\s+au\s+(-?\d+\.\d+)\s+eV",
                     re.M)
    hits = list(hdr.finditer(t))
    for i, h in enumerate(hits):
        ev = float(h.group(3))
        body = t[h.end(): hits[i + 1].start() if i + 1 < len(hits) else len(t)]
        if abs(ev) < NULL_E_EV:
            nulls += 1
            continue          # spurious null root, detected by energy not position
        rows = re.findall(
            # S268. The tag is "(+)" under full RPA and "( )" under TDA -- ORCA drops
            # the de-excitation half, so there is no sign to print. Keying on "(+)"
            # alone reports EVERY TDA state as carrying zero A/I->V amplitude, i.e.
            # a false "no Rydberg acceptor". That is exactly what happened to
            # beh__s04 and beh__s06 after TDA was made the default for open-shell
            # probes: 5168 and 3991 amplitude lines, 0 matched. Found by reading
            # energies/mcrpa_classify.py, which had already hit and documented it.
            r"\((?:\+| )\)\s+([AI])\s+(\d+)\s*\(\s*(\d+)\)\s*->\s*V\s+(\d+)\s*\(\s*(\d+)\)\s*:\s+(\d+\.\d+)",
            body)
        tov = [(float(w), int(dmo), int(amo)) for _k, _d, dmo, _v, amo, w in rows]
        tov.sort(reverse=True)
        states.append({"n": int(h.group(1)), "eV": ev,
                       "max_toV": tov[0][0] if tov else 0.0,
                       "acceptor": tov[0][2] if tov else None,
                       "donor": tov[0][1] if tov else None,
                       "toV": tov})
    out["n_null_roots"] = nulls
    out["states"] = states

    # S256. NORMALISABILITY GATE. A printed contribution is a SQUARED coefficient,
    # so it cannot exceed 1. Measured across the first five probes: thioacetone,
    # pyridine and pyrimidine peak at 0.53, 0.40 and 0.36 -- all sane -- while both
    # ketene probes peak at 57.8 and 60.0, with the RPA Davidson solver restarting
    # repeatedly in the same outputs. Those eigenvectors are not normalisable and
    # the probe's ordering cannot be trusted, even where an individual state's
    # contributions happen to look reasonable. This is invisible when reading one
    # state by hand, which is exactly how it was missed: ketene__s02's STATE 5 has
    # weights of 0.25/0.18/0.13 and looks fine in isolation.
    out["max_weight"] = max([s["max_toV"] for s in states] or [0.0])
    out["normalisable"] = out["max_weight"] <= 1.0

    # Rank candidate acceptors by the total weight promoting into each.
    acc = {}
    for s in states:
        for w, _d, a in s["toV"]:
            if w >= SIGNIFICANT:
                acc[a] = acc.get(a, 0.0) + w
    out["acceptors"] = sorted(acc.items(), key=lambda kv: -kv[1])
    ryd = [s for s in states if s["max_toV"] >= 0.2]
    out["lowest_rydberg_like"] = ryd[0] if ryd else None
    return out


def report(mol_id):
    r = read(mol_id)
    if "error" in r:
        print("  %-22s %s" % (mol_id, r["error"])); return r
    ok = r["terminated"] and r["converged"] and (r["root0"] or 0) < 0
    print("  %-22s terminated=%s converged=%s ROOT0=%s  %s"
          % (mol_id, r["terminated"], r["converged"], r["root0"],
             "OK" if ok else "<-- SANITY FAIL, do not read"))
    if not ok:
        return r
    print("       active MOs %s   spurious null roots discarded: %d   states read: %d"
          % (r["active"], r["n_null_roots"], len(r["states"])))
    if not r.get("normalisable", True):
        print("       *** NOT NORMALISABLE: max squared weight %.1f (must be <= 1). "
              "The eigenvectors are unphysical and this probe's acceptor ordering "
              "is NOT trustworthy. Any extension based on it must be re-verified "
              "by diffuse_score on the resulting active orbitals."
              % r["max_weight"])
        return r
    if r["lowest_rydberg_like"]:
        s = r["lowest_rydberg_like"]
        print("       lowest Rydberg-like: STATE %d at %.3f eV  MO %s -> MO %s (w=%.3f)"
              % (s["n"], s["eV"], s["donor"], s["acceptor"], s["max_toV"]))
    else:
        print("       NO state with a ->V weight >= 0.2 in %d states -- a real negative "
              "for this spec" % len(r["states"]))
    if r["acceptors"]:
        print("       candidate acceptor MOs (by summed weight): %s"
              % ", ".join("%d(%.2f)" % (a, w) for a, w in r["acceptors"][:6]))
    return r


def self_test():
    """Reproduce the acceptors established BY HAND on the first five probes."""
    fails = 0
    # (mol_id, an acceptor MO that hand-reading identified)
    KNOWN = [("thioacetone__s02", 23), ("ketene__s02", 17), ("pyridine__s00", 25),
             ("pyrimidine__s05", 25)]
    for mol, want in KNOWN:
        r = read(mol)
        if "error" in r:
            print("  SKIP %s (%s)" % (mol, r["error"])); continue
        accs = [a for a, _w in r["acceptors"]]
        if want not in accs:
            print("  FAIL %s: hand-reading found acceptor MO %d, tool gives %s"
                  % (mol, want, accs[:6])); fails += 1
    # The null-root rule must be by ENERGY, not position: ketene probes have 2,
    # thioacetone/pyridine/pyrimidine have 0. Both must come out right.
    k = read("ketene__s02"); th = read("thioacetone__s02")
    if "error" not in k and k.get("n_null_roots") != 2:
        print("  FAIL ketene__s02 should have 2 spurious null roots, got %s"
              % k.get("n_null_roots")); fails += 1
    if "error" not in th and th.get("n_null_roots") != 0:
        print("  FAIL thioacetone__s02 should have 0 spurious null roots, got %s"
              % th.get("n_null_roots")); fails += 1
    # pyrimidine's signature appears only at STATE 7 -- the early-stop failure.
    pm = read("pyrimidine__s05")
    if "error" not in pm and pm.get("lowest_rydberg_like"):
        if pm["lowest_rydberg_like"]["n"] < 5:
            print("  FAIL pyrimidine__s05 lowest Rydberg-like should be a late state, got %d"
                  % pm["lowest_rydberg_like"]["n"]); fails += 1
    print("mcrpa_read self-test: %s"
          % ("all checks pass" if not fails else "%d FAILURES" % fails))
    return fails


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        sys.exit(self_test())
    for m in [a for a in sys.argv[1:] if not a.startswith("-")]:
        report(m)
