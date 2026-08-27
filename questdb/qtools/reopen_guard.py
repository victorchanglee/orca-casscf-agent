#!/usr/bin/env python3
"""Should this spec be reopened with a GUESS SWAP? Often the answer is no.

S218. TASK.md step 3 is right that a `not_computed` written at attempt <= 3 with
no give-up condition fired is not a finished spec. But acting on that by swapping
the guess ordering is only sound when the guess is actually the defect, and a
batch reopen that skipped this check DESTROYED six previously-correct spaces:

    cn__s00   scored run realised the published space exactly
              -> guess swap moved it OFF the published space, ground +0.106 Eh
    cno__s07  same, and the broken run came back 0.013 Eh LOWER

Those last two matter most. An energy-based acceptance would have banked both
regressions, because the wrong space produced the better-looking number --
CLAUDE.md's near-miss bias, measured again here.

THE PREMISE, NOT THE MECHANICS, WAS WRONG. A spec lands on the unearned-negative
list when SOME of its reference states are `not_computed`. That can mean the
space is wrong -- or it can mean the space is right and the missing states are a
coverage, root-count or identification problem. A guess swap is the only in-policy
lever on the per-irrep DISTRIBUTION under `! UseSym`, so it is the right tool for
the first case and can only do harm in the second.

So the rule this enforces: if the spec's own run already realises the published
per-irrep space, the guess is not the defect and a swap is CONTRAINDICATED. Look
for the missing states somewhere else -- root count, window coverage, state
identification, or a Rydberg acceptor (rule G).

Reads the SCORED run where one is identifiable. After a `--force` reopen the
scored run is the preserved `attempt_NN_stale_*` directory and the live
`attempt_NN` is the new one, so "latest" is exactly the wrong thing to read --
that is what made the original audit misread these six as undisclosed failures.

Usage:  python qtools/reopen_guard.py <mol_id> [...]
        python qtools/reopen_guard.py --self-test
"""
from __future__ import annotations

import csv
import glob
import os
import re
import sys

QDBM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIVE = re.compile(r"^attempt_\d+$")
STALE = re.compile(r"^attempt_\d+_stale_\d+$")


def _spec(mol_id):
    for r in csv.DictReader(open(os.path.join(QDBM, "logs", "spec_index.csv"))):
        if r["mol_id"] == mol_id:
            return r
    return None


def published_space(mol_id):
    r = _spec(mol_id)
    if not r or not r.get("point_group_labels") or not r.get("active_space"):
        return None
    labs = [x.strip() for x in r["point_group_labels"].split(",") if x.strip()]
    try:
        cnt = [int(x) for x in r["active_space"].split(",") if x.strip()]
    except ValueError:
        return None
    if len(labs) != len(cnt):
        return None
    return {l.capitalize(): c for l, c in zip(labs, cnt) if c}


def realised_space(out_path):
    """ORCA's own per-irrep print. Never inferred -- it is declared, not derived."""
    if not os.path.exists(out_path):
        return None
    t = open(out_path, errors="replace").read()
    sp = {}
    for m in re.finditer(r"Irrep\s+(\S+)\s+has\s+\d+\s+SALCs.*?#\(active\)=\s*(\d+)", t):
        if int(m.group(2)):
            sp[m.group(1).strip().capitalize()] = int(m.group(2))
    return sp or None


def candidate_runs(mol_id):
    """Preserved (stale) dirs FIRST -- after a --force reopen they hold the scored run."""
    d = os.path.join(QDBM, "runs", mol_id)
    stale = sorted(p for p in glob.glob(os.path.join(d, "attempt_*"))
                   if STALE.match(os.path.basename(p)))
    live = sorted(p for p in glob.glob(os.path.join(d, "attempt_*"))
                  if LIVE.match(os.path.basename(p)))
    return stale + live


def check(mol_id):
    """-> (verdict, note). verdict in {CONTRAINDICATED, warranted, unknown}."""
    want = published_space(mol_id)
    if not want:
        return "unknown", "no published per-irrep space (symmetry-free or unparsed)"
    hits = []
    for p in candidate_runs(mol_id):
        got = realised_space(os.path.join(p, "%s.out" % mol_id))
        if got is None:
            continue
        if got == want:
            hits.append(os.path.basename(p))
    if hits:
        return "CONTRAINDICATED", (
            "a run already realises the published space exactly (%s) -- the guess is NOT "
            "the defect, and a swap can only move it off a correct space. Look for the "
            "missing states in root count, window coverage, state identification or a "
            "Rydberg acceptor instead." % ", ".join(hits))
    return "warranted", "no run realises the published space; the distribution is a real defect"


def self_test():
    fails = 0
    # KNOWN-CONTRAINDICATED: the six specs the batch reopen damaged. Their preserved
    # run matches the published space, so the guard must refuse them.
    for m in ("cn__s00", "cn__s01", "cn__s03", "cn__s06"):
        v, note = check(m)
        if v != "CONTRAINDICATED":
            print("FAIL %s: guard said %r, expected CONTRAINDICATED (%s)" % (m, v, note))
            fails += 1
    # KNOWN-WARRANTED: pyrazine's published space is realised by NO run and no guess
    # ordering can produce it, which is precisely the case a swap is meant for.
    v, note = check("pyrazine__s00")
    if v == "CONTRAINDICATED":
        print("FAIL pyrazine__s00 refused, but no run realises its published space: %s" % note)
        fails += 1
    # The published-space parser must not return an empty dict and pass vacuously.
    w = published_space("cn__s00")
    if not w or sum(w.values()) == 0:
        print("FAIL published_space('cn__s00') came back empty -- check would pass vacuously")
        fails += 1
    # Stale dirs must be searched, or the six damaged specs read as 'warranted' again.
    if not any(STALE.match(os.path.basename(p)) for p in candidate_runs("cn__s00")):
        print("NOTE cn__s00 has no preserved dir -- the stale-first path is untested here")
    if LIVE.match("attempt_01_stale_1787769707"):
        print("FAIL LIVE regex matches a stale dir"); fails += 1
    print("self-test: %s" % ("all checks pass" if not fails else "%d FAILURES" % fails))
    return fails


def main(argv):
    ids = [a for a in argv[1:] if not a.startswith("-")]
    tal = {}
    for m in ids:
        v, note = check(m)
        tal[v] = tal.get(v, 0) + 1
        print("   %-28s %-16s %s" % (m, v, note))
    print("   --- " + "  ".join("%s %d" % (k, v) for k, v in sorted(tal.items())))
    return 0


if __name__ == "__main__":
    sys.exit(self_test() if "--self-test" in sys.argv else main(sys.argv))


# ---------------------------------------------------------------------------
# S244. A SECOND way a reopen goes wrong, which check() above cannot see.
#
# check() refuses a guess swap when the spec ALREADY realises the published
# per-irrep space -- the swap can then only move it off a correct space. But a
# swap can also be harmful when NEITHER run realises the published space: it can
# replace a converged, correlating wavefunction with a non-converged or
# non-correlating one. check() returns "warranted" for exactly that case, because
# its only question is whether the space is already right.
#
# Measured on 35 specs after a batch --force reopen. The signature is blunt: the
# preserved runs carry CI weights of 0.84-0.96 while their live replacements sit
# at 0.996-0.99998 -- single determinants, active space doing no work (readback
# 2), often several tens of mEh higher in energy, and in nine cases not converged
# at all. pyrazine__s04 is typical: preserved E=-262.8623 ciw=0.868 converged,
# live E=-262.7638 ciw=0.99888 NOT converged and 7.7 mEh ABOVE HF.
#
# THE COMPARISON IS ONLY VALID AT AN UNCHANGED SETUP. CLAUDE.md: compare across
# attempts only at the same nel, norb AND nroots -- a resize is variationally
# lower for free, and a different state-average legitimately shifts the ground
# root. So setups are compared first and a spec whose setup differs is reported
# as not-comparable rather than as a regression. On the 35 above, all setups
# matched, so none was excluded -- but the check is what makes that a finding
# instead of an assumption.
SETUP_KEYS = ("nel", "norb", "mult", "nroots")
REGRESSION_EH = 0.02


def _setup(inp_path):
    """-> (nel, norb, mult, nroots) as written in the input, or None."""
    if not os.path.exists(inp_path):
        return None
    t = open(inp_path, errors="replace").read()
    out = []
    for k in SETUP_KEYS:
        m = re.search(r"^\s*%s\s+([\d,\s]+)$" % k, t, re.I | re.M)
        out.append(m.group(1).replace(" ", "") if m else None)
    return tuple(out)


def _ground(run_dir, mol_id):
    """-> dict(conv, E, ciw) from a run's own output, or None."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import readback as RB
    try:
        r = RB.parse(os.path.join(run_dir, "%s.out" % mol_id))
    except Exception:
        return None
    if not r.get("blocks"):
        return None
    g = r["ground"]
    return {"conv": bool(r["converged"]), "E": g[3] if g else None,
            "ciw": g[4] if g else None}


def regression_check(mol_id):
    """Did an earlier reopen REPLACE a better run? -> (verdict, note).

    verdict in {REGRESSED, ok, not-comparable, n/a}.
    """
    d = os.path.join(QDBM, "runs", mol_id)
    live = [p for p in glob.glob(os.path.join(d, "attempt_*"))
            if LIVE.match(os.path.basename(p))]
    stale = [p for p in glob.glob(os.path.join(d, "attempt_*"))
             if STALE.match(os.path.basename(p))]
    if not stale:
        return "n/a", "no preserved run -- nothing was replaced"
    if not live:
        return "n/a", "no live run"

    def best(paths):
        c = [(p, _ground(p, mol_id)) for p in paths]
        c = [(p, s) for p, s in c if s and s["conv"] and s["E"] is not None]
        return min(c, key=lambda x: x[1]["E"]) if c else None

    bs, bl = best(stale), best(live)
    if not bs:
        return "ok", "no converged preserved run to prefer"
    su_s = _setup(os.path.join(bs[0], "%s.inp" % mol_id))
    ref = bl[0] if bl else max(live, key=os.path.getmtime)
    su_l = _setup(os.path.join(ref, "%s.inp" % mol_id))
    if su_s != su_l:
        return "not-comparable", (
            "setup differs (preserved %s vs live %s) -- an energy comparison "
            "across a changed nel/norb/nroots is invalid, per CLAUDE.md"
            % (su_s, su_l))
    if not bl:
        return "REGRESSED", (
            "NO live run converged, but preserved %s did (E=%.6f, CI weight %s). "
            "Continue from best_converged_gbw, not from the live attempt."
            % (os.path.basename(bs[0]), bs[1]["E"], bs[1]["ciw"]))
    if bs[1]["E"] < bl[1]["E"] - REGRESSION_EH:
        return "REGRESSED", (
            "preserved %s is %.4f Eh LOWER at an identical setup (E=%.6f ciw=%s vs "
            "live E=%.6f ciw=%s). Continue from best_converged_gbw."
            % (os.path.basename(bs[0]), bl[1]["E"] - bs[1]["E"], bs[1]["E"],
               bs[1]["ciw"], bl[1]["E"], bl[1]["ciw"]))
    return "ok", "live run is no worse than the preserved one"


def self_test_regression():
    fails = 0
    # KNOWN-REGRESSED: measured above -- preserved converged, live did not.
    v, note = regression_check("pyrazine__s04")
    if v != "REGRESSED":
        print("FAIL pyrazine__s04: %r, expected REGRESSED (%s)" % (v, note)); fails += 1
    # KNOWN-REGRESSED with both converged: cn__s00, the original damaged spec.
    v, note = regression_check("cn__s00")
    if v != "REGRESSED":
        print("FAIL cn__s00: %r, expected REGRESSED (%s)" % (v, note)); fails += 1
    # KNOWN-N/A: a spec with no preserved run must not be reported as regressed.
    v, note = regression_check("acrolein__s03")
    if v == "REGRESSED":
        print("FAIL acrolein__s03 has no preserved run yet reported REGRESSED"); fails += 1
    # The setup parser must actually read a real input, or every comparison
    # silently comes back (None,None,None,None) and every setup looks equal.
    s = _setup(os.path.join(QDBM, "runs", "pyrazine__s04", "attempt_01",
                            "pyrazine__s04.inp"))
    if not s or s[0] is None or s[1] is None:
        print("FAIL _setup did not read nel/norb from a real input: %r" % (s,)); fails += 1
    print("regression self-test: %s"
          % ("all checks pass" if not fails else "%d FAILURES" % fails))
    return fails
