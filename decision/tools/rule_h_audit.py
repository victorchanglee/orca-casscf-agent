#!/usr/bin/env python3
"""Rule-H precondition audit over every CONVERGED spec, with a baseline.

CLAUDE.md: "Two things must be on record before H may fire ... Rule G's MCRPA
probe (run on every molecule, however it came out) and rule E's rank census."
Neither is detectable by anything in H's own list, so a spec closed without them
is closed on the absence of evidence rather than on evidence of absence.

WHY THIS IS A FILE AND NOT A GREP TYPED EACH CYCLE
--------------------------------------------------
Retyped, it drifts narrower, three cycles running in this arm:
  * the `>=5 retained` bar screen missed isobutene__s01 and imidazole__s01,
    and an "only spec" claim got written to disk on the strength of it;
  * this same census check, typed fresh on 2026-09-02, demanded a fixed
    `ground=/single=/double=` shape and flagged 26 of 140 specs as censusless.
    ALL of the sampled ones had a perfectly good census in ordinary English.
    An 18% false-positive rate, entirely in the pattern.
So the patterns below are the ones that were verified BY READING real verdicts,
frozen here with a baseline count. A regression is then visible as a number
moving rather than as a fresh pattern quietly finding less.

THE TWO HALVES ARE NOT EQUALLY TRUSTWORTHY, and the file says so:
  * PROBE  -- checked by ARTEFACT: `ORCA TERMINATED NORMALLY` inside a real
    `.out` under mcrpa/. Strong; this half has never produced a false positive.

    BUT IT MEASURES "THE PROBE RAN", NOT "THE PROBE IS READABLE", and those
    are different statements. Demonstrated 2026-09-02 by ScH: its probe
    terminates normally and passes this test while being ENTIRELY unreadable
    -- largest printed contribution 3.60516 where a squared coefficient cannot
    exceed 1, per-state totals to 16.893, 14 of 15 states unnormalisable. So
    read this tool's count as "every converged spec has a probe that RAN",
    never as "every converged spec has a probe whose spectrum could be read".
    Readability is gated per-probe by tools/read_mcrpa.py, which is where the
    four MCRPA gates live; deliberately NOT folded in here, because that would
    reclassify specs on a threshold rather than on an artefact and this file's
    value is that its probe half has no threshold in it.
  * CENSUS -- checked by PROSE, because the census is written as narrative.
    Weaker by construction. When it flags something, READ THE HIT before
    reporting a number.

Usage:  rule_h_audit.py [--selftest]
"""
import glob
import json
import os
import re
import sys

BASE = "/anvil/projects/x-phy250069/Claude/decision"

# Baseline verified 2026-09-02 by reading flagged specs, not by trusting the regex.
# Grows as specs converge; its job is to catch a DROP (a spec reopened, or a
# state.json gone unreadable), so bump it when a close is recorded, never down.
BASELINE_CONVERGED = 141   # +1: ZnS__s01 closed converged 2026-09-02

NUM = (r"(?:zero|no|one|two|three|four|five|six|seven|eight|nine|ten|eleven|"
       r"twelve|\d+)")

# Every shape this arm has ACTUALLY used to state a census. Each entry below was
# copied from a real verdict.md, not invented -- see _selftest().
CENSUS_PATTERNS = [re.compile(p, re.I) for p in [
    r"(ground|single|double)\s*=\s*\d+",            # "DOUBLE=4, ground=1, single=11"
    r"\b" + NUM + r"\s+rank-?\s?2\b",               # "three rank-2 roots" / "zero rank-2"
    r"rank-?\s?2\s+(roots?|doubles?|weight|state)",  # "rank-2 roots at 13.482..."
    r"\d+\s+ground\s*\+\s*\d+\s+single",            # "1 ground + 11 singles"
    r"rank-?\s?2\s*[:=]\s*\d+",
    r"\bDOUBLE\b",                                   # "flags root 10 as a DOUBLE"
    r"census[^.\n]{0,80}\b" + NUM + r"\b",
]]


def converged_specs(base=BASE):
    out = []
    for p in sorted(glob.glob(os.path.join(base, "runs/*/state.json"))):
        try:
            s = json.load(open(p))
        except Exception:
            continue
        if s.get("status") == "converged":
            out.append(os.path.basename(os.path.dirname(p)))
    return out


def _parent(mol):
    return re.sub(r"__s\d+$", "", mol)


def probe_ok(mol, base=BASE):
    """ARTEFACT check: a real mcrpa .out that terminated normally.

    Returns (found_any, terminated_ok). A probe that ABORTED still leaves a
    .gbw and an .out, so 'a file exists' is not the test -- the banner is.
    """
    cands = [os.path.join(base, "mcrpa", mol),
             os.path.join(base, "mcrpa", _parent(mol))]
    cands += glob.glob(os.path.join(base, "mcrpa", "*" + _parent(mol) + "*"))
    outs = []
    for c in dict.fromkeys(cands):
        outs += glob.glob(os.path.join(c, "*.out"))
    if not outs:
        return False, False
    ok = any("ORCA TERMINATED NORMALLY" in open(o, errors="replace").read()
             for o in outs)
    return True, ok


def census_stated(mol, base=BASE):
    v = os.path.join(base, "runs", mol, "verdict.md")
    if not os.path.exists(v):
        return False
    t = open(v, errors="replace").read()
    return any(p.search(t) for p in CENSUS_PATTERNS)


def report(base=BASE):
    conv = converged_specs(base)
    no_probe, dead_probe, no_census = [], [], []
    for m in conv:
        found, ok = probe_ok(m, base)
        if not found:
            no_probe.append(m)
        elif not ok:
            dead_probe.append(m)
        if not census_stated(m, base):
            no_census.append(m)
    lines = ["converged specs: %d (baseline %d)" % (len(conv), BASELINE_CONVERGED)]
    if len(conv) < BASELINE_CONVERGED:
        lines.append("  !! FEWER converged specs than baseline -- a spec was reopened"
                     " or a state.json is unreadable. Not necessarily wrong; check.")
    lines.append("  probe artefact MISSING  : %d %s" % (len(no_probe), no_probe))
    lines.append("  probe did NOT terminate : %d %s" % (len(dead_probe), dead_probe))
    lines.append("  census NOT stated       : %d %s" % (len(no_census), no_census))
    if no_census:
        lines.append("  ^ PROSE check. READ each hit before reporting it -- this test"
                     " has a measured false-positive history (26/140 on 2026-09-02).")
    return "\n".join(lines)


def _selftest():
    # Census strings copied VERBATIM from this arm's verdicts. Self-invented
    # known-pass cases are what hid the false positives the first time, so every
    # PASS case below is real text from a real file.
    real_pass = [
        "**Rank census**: `DOUBLE=4, ground=1, single=11` -- unchanged from attempt 04.",
        "### Rank census - **one rank-2 double**",
        "**Rank census: three rank-2 roots** - 3.665 (rank-2 weight 0.980), 5.886",
        "rank-2 roots at 13.482 (rank-2 weight 0.970), 14.607 (0.981) and 15.553",
        "The census flags **root 10 as a DOUBLE** (`211210000000000`) while",
        "**Rank census** recomputed (attempt 04: 1 ground + 11 singles, zero rank-2).",
        "5. **Rank census** recomputed (attempt 03: `DOUBLE=16, ground=1, single=13`).",
    ]
    for s in real_pass:
        assert any(p.search(s) for p in CENSUS_PATTERNS), "FALSE NEGATIVE: " + s
    # known-FAIL: prose that merely PROMISES a census, stating no distribution.
    # This is the shape the check must still reject, or it tests nothing.
    real_fail = [
        "7. **Rank census** via `tools/rank_census.py`.",
        "its rule-G probe then ran and the space was left unchanged.",
        "Rule F stays SKIPPED and says so.",
    ]
    for s in real_fail:
        assert not any(p.search(s) for p in CENSUS_PATTERNS), "FALSE POSITIVE: " + s
    # _parent strips only a trailing spec suffix
    assert _parent("nitroxyl__s01") == "nitroxyl"
    assert _parent("streptocyanine-c3__s01") == "streptocyanine-c3"
    assert _parent("benzoquinone") == "benzoquinone"
    print("selftest ok (%d real pass strings, %d real fail strings)"
          % (len(real_pass), len(real_fail)))


if __name__ == "__main__":
    if "--selftest" in sys.argv[1:]:
        _selftest()
    else:
        print(report())
