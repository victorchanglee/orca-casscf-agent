"""Read a rule-G MCRPA probe: run the four gates, then the full state scan.

Written after a hand-rolled regex on butadiene returned ZERO amplitudes and ZERO
states -- which reads exactly like "this molecule has no Rydberg acceptor" on a
run whose output is full of them. That is rule G's own named failure mode, and it
was caught only because a second count (127 `(+)` tags) contradicted the first.
So the contradiction check is built in here as gate 0 rather than left to luck:
if tags are present and amplitudes are not, this raises instead of reporting an
empty scan.

The amplitude line is `(+) A   1 (  14) -> V   0 (  17) :   0.39969 (c= ...)` --
the TAG COMES FIRST, then the transition, then the SQUARED coefficient. Full RPA
prints `(+)` (and `(-)`); TDA prints `( )` because it drops the de-excitation
half. Both are accepted: a parser keyed on one reports the other as empty, and
TDA is the recommended setting for open-shell probes, so keying on `(+)` alone
fails precisely where the probe was hardest to get running.

Gates (CLAUDE.md rule G / TASK.md "MCRPA probes mislead in four ways"):
  0. tags-vs-amplitudes contradiction (see above)
  1. ORCA TERMINATED NORMALLY
  2. largest printed contribution < 1 -- it is a SQUARED coefficient, so a
     breach means unnormalisable eigenvectors. Checked over the WHOLE run,
     because it is invisible per state: one state can look entirely reasonable
     while another carries an impossible weight.
  3. null roots at E = 0 discarded BY ENERGY, never by position -- the count
     varies between runs, so "skip the first two" throws away real states.

What this tool does NOT do is classify a state. The A/I->V channel weight it
reports is a SCREEN; the verdict is the exponent-based diffuseness score of the
acceptor NTO (tools/diffuseness.py), and the two have now disagreed eleven times
across eight molecules in this sweep. Keeping the screen and the verdict in
separate tools is deliberate.

Usage:
  python tools/read_mcrpa.py <mol_id>
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

BASE = Path("/anvil/projects/x-phy250069/Claude/decision")

AMP = re.compile(
    r"\(\s*[+\- ]\s*\)\s+([AI])\s+(\d+)\s*\(\s*(\d+)\)\s*->\s*([VA])\s+(\d+)\s*\(\s*(\d+)\)\s*:\s+(\d+\.\d+)")
HDR = re.compile(r"(\d+)\s+(\S+)\s*:\s*E=\s*(-?\d+\.\d+)\s*au\s+(-?\d+\.\d+)\s*eV")
# A state can be carried ENTIRELY by CAS-CI amplitudes -- `(+) CI  0.38773 [ 10]: 212100`
# -- with no particle-hole amplitudes at all. Those are excitations WITHIN the
# active space, i.e. the valence states. Dropping a state for having no A/I->V
# amplitude therefore discards valence states specifically, which biases the whole
# scan toward "this molecule is Rydberg". Found on benzene, whose lowest state
# (4.675 eV, the 1B2u) is pure CI.
CIA = re.compile(r"\(\s*[+\- ]\s*\)\s+CI\s+(\d+\.\d+)\s*\[\s*\d+\]:\s*(\S+)")


class ProbeGateFailure(RuntimeError):
    pass


def read(mol_id: str):
    d = BASE / "mcrpa" / mol_id
    out = d / f"{mol_id}_mcrpa.out"
    if not out.exists():
        # ORCA basenames cannot carry every character a mol_id can: CO+ was run as
        # COp_mcrpa. The directory is still named for the mol_id, so fall back to the
        # single *_mcrpa.out inside it rather than reporting the probe as absent --
        # "no probe output" and "the file is named differently" are indistinguishable
        # in the message, and rule G treats a missing probe as a real finding.
        cand = sorted(d.glob("*_mcrpa.out")) if d.is_dir() else []
        if len(cand) == 1:
            out = cand[0]
        elif len(cand) > 1:
            raise SystemExit(f"{mol_id}: several *_mcrpa.out in {d} -- name the file explicitly: "
                             + ", ".join(p.name for p in cand))
        else:
            raise SystemExit(f"no probe output at {out}"
                             + ("" if d.is_dir() else f" (directory {d} does not exist)"))
    t = out.read_text(errors="replace")

    gates = {}
    gates["terminated_normally"] = t.count("ORCA TERMINATED NORMALLY") > 0

    n_plus = len(re.findall(r"\(\+\)", t))
    n_tda = len(re.findall(r"\(\s\)", t))
    gates["tags_rpa"], gates["tags_tda"] = n_plus, n_tda

    # The SECTION HEADER differs between the two solvers as well as the amplitude
    # tag: full RPA writes "MCRPA Eigenvector Analysis", TDA writes "MCTDA ...".
    # Rule G documents the tag difference but not this one, and a parser keyed on
    # the RPA header reports "no section" on a perfectly good TDA run -- which
    # reads as an aborted probe rather than as a parse fault. Accept both.
    hdrs = [h for h in ("MCRPA Eigenvector Analysis", "MCTDA Eigenvector Analysis") if h in t]
    if not hdrs:
        raise ProbeGateFailure(f"{mol_id}: no MCRPA/MCTDA Eigenvector Analysis section")
    body = t.split(hdrs[0])[1]

    states = []
    for b in re.split(r"\nSTATE\s+", body)[1:]:
        h = HDR.match(b)
        if not h:
            continue
        amps = AMP.findall(b)
        cis = CIA.findall(b)
        if not amps and not cis:   # a second, amplitude-free listing follows the real one
            continue
        states.append({
            "n": int(h.group(1)), "label": h.group(2), "eV": float(h.group(4)),
            "amps": [(a[0], int(a[2]), a[3], int(a[5]), float(a[6])) for a in amps],
            "ci": [(float(c[0]), c[1]) for c in cis],
        })

    # --- gate 0: the contradiction that exposed the original parser fault ---
    if (n_plus + n_tda) > 0 and not states:
        raise ProbeGateFailure(
            f"{mol_id}: {n_plus + n_tda} amplitude tags present but ZERO states parsed. "
            f"This is a PARSER fault, not a negative result -- do not record it as "
            f"'no Rydberg acceptor'.")

    all_w = ([a[4] for s in states for a in s["amps"]]
             + [c[0] for s in states for c in s["ci"]])
    gates["max_contribution"] = max(all_w) if all_w else None

    # PER-STATE TOTAL, not just the largest single amplitude. A set of squared
    # coefficients cannot SUM above 1 any more than one of them can exceed it, so
    # a state whose individual amplitudes all sit under 1 while totalling 2.03 is
    # exactly as unnormalisable as one printing 2.03 outright -- and the global
    # max cannot see it. Found on H2BO, where the largest single amplitude was
    # 1.366 ("MILD") while three states totalled over 2.
    #
    # Reporting it PER STATE rather than as one number is the point: it localises
    # the damage. H2BO's states 1-5 total ~0.9-1.0 and are perfectly readable,
    # while 6-15 are not -- so the probe is sound in the valence region and
    # unusable in the Rydberg one. A single global verdict would have thrown away
    # the good half or accepted the bad half.
    for s in states:
        s["total"] = (sum(a[4] for a in s["amps"]) + sum(c[0] for c in s["ci"]))
    bad = [s["n"] for s in states if s["total"] > 1.10]   # 10% slack for rounding
    gates["states_unnormalisable"] = bad
    gates["max_state_total"] = max((s["total"] for s in states), default=None)
    # Gate 2 is GRADED, not binary. CLAUDE.md says a pathological run breaches
    # "by orders of magnitude" -- and ORCA's own manual example prints 1.553,
    # while acetaldehyde's probe reached 1.650 and was deliberately accepted at
    # the time. Flagging those identically to cyclopentadienone's 2415.998 or
    # cyclopentadienethione's 1233.847 destroys the distinction that matters.
    mx = max(all_w) if all_w else None
    gates["normalisable"] = bool(all_w) and mx < 1.0
    gates["severity"] = (None if mx is None else
                         "PASS" if mx < 1.0 else
                         "MILD (cf. manual 1.553, acetaldehyde 1.650 accepted)" if mx < 2.0 else
                         "ELEVATED - judge on independent evidence" if mx < 10.0 else
                         "PATHOLOGICAL - unusable")
    gates["n_states"] = len(states)
    gates["null_roots"] = sum(1 for s in states if abs(s["eV"]) < 1e-6)

    for s in states:
        s["chan_AV"] = sum(a[4] for a in s["amps"] if a[2] == "V")
        s["chan_A"] = sum(a[4] for a in s["amps"] if a[2] == "A")
        s["chan_CI"] = sum(c[0] for c in s["ci"])
        cand = [(a[4], f"{a[0]}({a[1]}) -> {a[2]}({a[3]}) {a[4]:.5f}") for a in s["amps"]] \
             + [(c[0], f"CI {c[1]} {c[0]:.5f}") for c in s["ci"]]
        s["dominant"] = max(cand)[1] if cand else "-"
    return gates, states


def main(mol_id):
    g, states = read(mol_id)
    tag = "plain RPA" if g["tags_rpa"] and not g["tags_tda"] else (
          "TDA" if g["tags_tda"] and not g["tags_rpa"] else "MIXED/unknown")
    print(f"{mol_id}: gates")
    print(f"  1 terminated normally : {g['terminated_normally']}")
    print(f"  2 max contribution    : {g['max_contribution']:.5f} -> {g['severity']}")
    print(f"  2b per-state total    : max {g['max_state_total']:.3f}; "
          f"unnormalisable states {g['states_unnormalisable'] or 'none'}")
    print(f"  3 null roots at E=0   : {g['null_roots']} (discarded by energy, not position)")
    print(f"  4 states scanned      : {g['n_states']}")
    print(f"    amplitude tags      : (+)={g['tags_rpa']}  ( )={g['tags_tda']}  -> {tag}")
    print(f"\n st  {'E(eV)':>8}  {'A/I->V':>7} {'->A':>6} {'CI':>6}   dominant amplitude")
    for s in states:
        print(f" {s['n']:>2}  {s['eV']:8.3f}  {s['chan_AV']:7.3f} {s['chan_A']:6.3f} "
              f"{s['chan_CI']:6.3f}   {s['dominant']}")


if __name__ == "__main__":
    main(sys.argv[1])
