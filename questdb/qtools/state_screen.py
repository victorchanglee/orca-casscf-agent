#!/usr/bin/env python3
"""S88 screen: is a scored value closer to a state OTHER than the one claimed?

WHY. S88 found six specs whose converged, space-matched, below-HF run returned
a DIFFERENT state than the published target -- in every case a lower state of
the same irrep that the published state-average had no spare root to get past.
Every readback in CLAUDE.md passed on all six. The only thing that exposed them
was comparing the computed value against EVERY published state of the molecule
instead of only against the target.

That comparison is what this tool automates. It is deliberately dumb about term
symbols: it does not try to decide which published entry the computed state IS.
It asks one question --

    is some other published state of the same multiplicity closer to our
    computed value than the target is?

-- and reports the answer. A hit is a HYPOTHESIS to check by character, exactly
as S88's six were checked (block degeneracy, a scored sibling spec, the CI
configuration). It is not a re-pairing instruction, and nothing here rewrites a
result.

USE SC-NEVPT2, NOT CASSCF. This is the whole point of S88: at CASSCF level the
states this screen looks for are often indistinguishable (CH's 2Delta and
2Sigma- differ by 15 meV, C2H's by 21 meV), so a CASSCF-based screen would
report nothing on precisely the cases that matter. NEVPT2 separates them by
hundreds of meV.

Usage:  python qtools/state_screen.py [canonical_name ...]   (default: all)
        python qtools/state_screen.py --self-test
"""
from __future__ import annotations

import csv
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import reference_states as RS  # noqa: E402

QDBM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# A rival must beat the target by more than this to be worth reporting, so
# that ordinary residual noise does not generate a queue of non-findings.
# S88's six were all beaten by 0.2 eV or more.
MIN_MARGIN_EV = 0.15


def mult_of(state_label):
    """Spin multiplicity from a docx state label.

    NOT simply the leading digit. These labels come in two shapes:

        `3A2(n,pi*)`    -> triplet A2                 (one digit  = mult)
        `22B1(n,pi*)`   -> the SECOND doublet B1      (two digits = ordinal,
                                                       then mult)

    Reading the leading digit blindly calls `32B2` a triplet when it is the
    third doublet B2. That is a silent false NEGATIVE, not an error: the screen
    then looks for triplet rivals in a molecule that publishes none, finds
    nothing, and reports a clean bill of health.
    """
    s = (state_label or "").strip()
    m = re.match(r"^(\d)(\d)(?=[A-Za-z\\])", s)
    if m:
        return int(m.group(2))
    m = re.match(r"^(\d)(?=[A-Za-z\\])", s)
    return int(m.group(1)) if m else None


_GREEK = {"Σ": "sigma", "Π": "pi", "Δ": "delta", "Φ": "phi",
          "σ": "sigma", "π": "pi", "δ": "delta"}


def term_of(label):
    """-> (base, frozenset(modifiers)) or None, comparable across sources.

    The two sources spell the SAME term differently and in different orders --
    quest_json writes `^1\\Sigma_g^+` and the docx table writes `1Sigma+g` --
    so the modifiers (+, -, g, u) are collected into a SET and the ordering is
    discarded. Comparing the strings directly makes identical terms look
    different, which would silence the screen exactly where the two sources
    disagree about a Sigma state, i.e. the S88 case.
    """
    if not label:
        return None
    s = label.split("(")[0]
    # Normalise PUNCTUATION and footnote markers before anything else.
    # CLAUDE.md readback 3: "Normalize punctuation and encoding, not just case,
    # before comparing any structural label from two sources ... invisible on
    # inspection, untouched by lowercasing". Measured here: a docx `12A2"` and a
    # quest_json `^2A_2''` are the SAME term and compared as different, as did
    # `1A''(n,pi*)` against `^1A'' [F]` where `[F]` is a fluorescence footnote
    # marker, not part of the symmetry label. Four of eleven screen hits were
    # this artifact.
    s = re.sub(r"\[[A-Za-z]\]", "", s)          # [F] and friends
    s = s.replace('\u201d', "''").replace('\u201c', "''")
    s = re.sub(r'(?<![A-Za-z0-9])"|(?<=[A-Za-z0-9])"', "''", s)
    for k, v in _GREEK.items():
        s = s.replace(k, v)
    s = s.replace("\\", "").replace("^", "").replace("_", "")
    s = s.replace("{", "").replace("}", "").replace(" ", "")
    s = re.sub(r"^\d+", "", s)                       # ordinal and/or multiplicity
    s = s.lower()
    mods = set(ch for ch in s if ch in "+-")
    # Trailing g/u is a parity label; a leading/embedded g in e.g. "sigma" is not.
    core = re.sub(r"[+-]", "", s)
    m = re.match(r"^(sigma|pi|delta|phi)(g|u)?$", core)
    if m:
        return m.group(1), frozenset(mods | ({m.group(2)} if m.group(2) else set()))
    m = re.match(r"^([ab]\d?)(g|u)?$", core)
    if m:
        return m.group(1), frozenset(mods | ({m.group(2)} if m.group(2) else set()))
    return core, frozenset(mods)


# A linear molecule's term maps onto SEVERAL abelian irreps, and that mapping is
# the whole S88 mechanism: Delta and Sigma- both put a component in A2, so they
# compete for the same root in the same block. Filtering rivals by TERM would
# therefore suppress exactly the cases this screen exists to find. Filter by the
# abelian irreps the term spans, and call two states rivals when those sets
# intersect. (CLAUDE.md: "linear-in-C2v: Pi = B1+B2, Delta = A1+A2, Sigma
# non-degenerate".)
_SPAN = {("sigma", "+"): {"a1"}, ("sigma", "-"): {"a2"},
         ("pi", ""): {"b1", "b2"}, ("delta", ""): {"a1", "a2"},
         ("phi", ""): {"b1", "b2"}}


def abelian_irreps(term):
    """(base, mods) -> set of abelian irrep labels, parity carried through."""
    if not term:
        return None
    base, mods = term
    parity = "".join(sorted(m for m in mods if m in "gu"))
    sign = "".join(sorted(m for m in mods if m in "+-"))
    key = (base, sign) if (base, sign) in _SPAN else (base, "")
    if key in _SPAN:
        return {s + parity for s in _SPAN[key]}
    if re.match(r"^[ab]\d?$", base) or base in ("a'", "a''"):
        return {base + parity}
    return None


def quest_mult(entry):
    try:
        return int(entry.get("Spin"))
    except (TypeError, ValueError):
        return None


def published_nevpt2(entry):
    v = entry.get("SC-NEVPT2")
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def screen_row(canonical_name, state_label, computed, target_pub):
    """-> (best_rival_value, margin) or None.

    `margin` is how much closer the rival is than the target, in eV.
    """
    mult = mult_of(state_label)
    if mult is None or computed is None or target_pub is None:
        return None
    d_target = abs(computed - target_pub)
    # Our computed state's irrep is FIXED by the symmetry block it came out of,
    # so a rival in a different irrep is not reachable and is not a rival. This
    # is what removed the h2bo__s04 false positive: a 2A1 value was being
    # "beaten" by a published 2B2 state 3 meV away that the A1 block cannot
    # produce. Where the term cannot be parsed on either side the filter is
    # skipped rather than guessed at -- a missed filter costs a false positive
    # to triage, a wrong one costs a real finding.
    want = abelian_irreps(term_of(state_label))
    best = None
    for e in RS.quest_entries(canonical_name):
        if quest_mult(e) != mult:
            continue
        got = abelian_irreps(term_of(str(e.get("State") or "")))
        if want and got and not (want & got):
            continue
        v = published_nevpt2(e)
        if v is None:
            continue
        # The target's own published value is not a rival to itself. Compare on
        # value rather than identity: quest_json and the docx table round
        # differently (7.963 vs 7.96), so an identity test on the float fails
        # exactly where it matters.
        if abs(v - target_pub) < 0.02:
            continue
        d = abs(computed - v)
        if d < d_target and (best is None or d < best[1]):
            best = (v, d)
    if best is None:
        return None
    return best[0], d_target - best[1]


def self_test():
    """One KNOWN-FAIL and one KNOWN-PASS, per CLAUDE.md.

    The known-fail is c2h__s03 as it stood BEFORE the S88 fix: its A2 root gave
    SC-NEVPT2 7.743 while the claimed target 2Delta publishes 7.963 and the
    rival 2Sigma- publishes 7.763. The screen must flag it.

    The known-pass is pyridine__s10, whose 3A2 came out at 5.403 against a
    published 5.369 -- no other pyridine triplet is closer, so the screen must
    stay silent.
    """
    fails = 0
    got = screen_row("c2h", "2Delta(pi_pi*)", 7.743, 7.963)
    if not got:
        print("FAIL known-fail c2h/2Delta 7.743 was NOT flagged"); fails += 1
    elif abs(got[0] - 7.763) > 0.02:
        print("FAIL known-fail flagged the wrong rival: %r" % (got,)); fails += 1

    got = screen_row("pyridine", "3A2(n,pi*)", 5.403, 5.369)
    if got and got[1] > MIN_MARGIN_EV:
        print("FAIL known-pass pyridine/3A2 5.403 was flagged: %r" % (got,)); fails += 1

    # A third guard: quest_entries must actually resolve, or every screen is a
    # silent pass. A null lookup and a clean bill of health look identical.
    for nm in ("c2h", "pyridine", "ch", "c3"):
        if not RS.quest_entries(nm):
            print("FAIL quest_entries(%r) is EMPTY -- screen would pass everything" % nm)
            fails += 1

    # Multiplicity: the two label shapes must both parse.
    for lab, want in (("3A2(n,pi*)", 3), ("22B1(n,pi*)", 2), ("32B2(pi,pi*)", 2),
                      ("2Delta(pi_pi*)", 2), ("1Sigma+g(n2_pi*2)", 1)):
        if mult_of(lab) != want:
            print("FAIL mult_of(%r) = %r, want %r" % (lab, mult_of(lab), want)); fails += 1

    # Term equality ACROSS the two spellings, which is the whole point of the
    # set-based modifier comparison.
    for a, b, same in (("1Sigma+g(n2_pi*2)", "^1\\Sigma_g^+", True),
                       # Delta and Sigma- must NOT be filtered apart: both span
                       # A2, which is the S88 mechanism itself.
                       ("2Delta(pi_pi*)",    "^2\\Sigma^-",   None),
                       ("2Delta(pi_pi*)",    "^2\\Delta",     True),
                       ("2Sigma-(pi_pi*)",   "^2\\Sigma^-",   True),
                       ("2Sigma-(pi_pi*)",   "^2\\Sigma^+",   False),
                       ("22A1(sigma*,n)",    "^2A_1",         True),
                       ("22A1(sigma*,n)",    "^2B_2",         False),
                       ("1A''(pi,pi*)",      "^1A''",         True),
                       ("1B2u(pi_pi*)",      "^1B_2u",        True)):
        if same is None:                       # rivalry test, not equality
            if not (abelian_irreps(term_of(a)) & abelian_irreps(term_of(b))):
                print("FAIL %r and %r should share an abelian irrep" % (a, b)); fails += 1
            continue
        if (term_of(a) == term_of(b)) is not same:
            print("FAIL term_of(%r)=%r vs term_of(%r)=%r, expected same=%s"
                  % (a, term_of(a), b, term_of(b), same)); fails += 1

    # And the irrep filter must actually suppress the known false positive:
    # h2bo__s04 is a 2A1 value 3 meV from a published 2B2 state.
    if screen_row("h2bo", "22A1(sigma*,n)", 7.727, 7.531):
        print("FAIL h2bo__s04 2A1 still beaten by a cross-irrep rival"); fails += 1
    print("self-test: %s" % ("all checks pass" if not fails else "%d FAILURES" % fails))
    return fails


def main(argv):
    names = [a for a in argv[1:] if not a.startswith("-")]
    specs = {r["mol_id"]: r for r in
             csv.DictReader(open(os.path.join(QDBM, "logs", "spec_index.csv")))}
    hits, checked, skipped = 0, 0, 0
    for r in csv.DictReader(open(os.path.join(QDBM, "logs", "benchmark_results.csv"))):
        if r["method"] != "SC-NEVPT2" or not r["computed_eV"]:
            continue
        spec = specs.get(r["mol_id"])
        if not spec:
            continue
        cn = spec["canonical_name"]
        if names and cn not in names:
            continue
        if not RS.quest_entries(cn):
            skipped += 1
            continue
        checked += 1
        try:
            got = screen_row(cn, r["state_label"], float(r["computed_eV"]),
                             float(r["questdb_published_eV"]))
        except ValueError:
            continue
        if got and got[1] > MIN_MARGIN_EV:
            hits += 1
            print("   %-26s %-30s ours %7.3f  target %7.3f (d %.3f)  RIVAL %7.3f (d %.3f)"
                  % (r["mol_id"], r["state_label"][:30], float(r["computed_eV"]),
                     float(r["questdb_published_eV"]),
                     abs(float(r["computed_eV"]) - float(r["questdb_published_eV"])),
                     got[0], abs(float(r["computed_eV"]) - got[0])))
    print("   --- %d flagged of %d NEVPT2 rows screened (%d skipped: no quest_json)"
          % (hits, checked, skipped))
    return 0


if __name__ == "__main__":
    sys.exit(self_test() if "--self-test" in sys.argv else main(sys.argv))
