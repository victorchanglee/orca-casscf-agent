#!/usr/bin/env python3
"""Validate logs/benchmark_results.csv before any aggregate is quoted.

CLAUDE.md: "Never write a fresh scoring/comparison script for a checkpoint
without running it against at least one known-correct and one known-wrong case
first." This is the standing check that the results file itself is well formed,
because a malformed row does not announce itself -- two bo2 rows carried an
unquoted comma inside the state label ("2Pi_u(pi,pi)"), which split them into
11 fields and silently shifted every column after it. The corrupted rows still
looked plausible: the outcome column read "0.312", and a Counter over outcomes
happily reported "0.312" as if it were an outcome category. Nothing else in the
pipeline would have caught it.

Checks, each with a stated failure mode:
  1. every row has exactly the header's field count  (the bug above)
  2. numeric columns parse as floats                  (a shifted column)
  3. residual == computed - reference, to 1 meV       (a stale hand-edit)
  4. outcome is one of the known vocabulary           (a shifted column again)
  5. no duplicate (mol_id, state_label, method)       (a spec scored twice)

Usage:  python qtools/check_results.py [--self-test]
"""
import csv, os, re, sys

QDBM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATH = os.path.join(QDBM, "logs", "benchmark_results.csv")
OUTCOMES = {"reproduced", "reproduced_marginal", "residual_open",
            "deviation_documented", "not_computed", "retracted"}

# Qualifier flags that may follow a base outcome after "|". These describe the
# CALCULATION, not the number: a result can be numerically close to the reference
# and still have been produced by a space that was not the published one, which is
# precisely what makes it worth flagging separately.
OUTCOME_FLAGS = {"space_polarisation_contaminated",
                 # S228: symmetry was dropped DELIBERATELY, and NOT for the S51
                 # reason. The spec's space does contain a totally-symmetric
                 # orbital, so it is safe under `! UseSym`; symmetry was removed
                 # because the published per-irrep distribution proved
                 # unreachable while the state itself was, and under symmetry a
                 # rotation is within-irrep and cannot move an orbital between
                 # blocks. Dropping it trades a verifiable space for a reachable
                 # state: the per-irrep counts become UNVERIFIABLE (readback 3's
                 # stated cost) and state selection moves to identification by
                 # character. Distinct from symmetry_dropped_S51, where symmetry
                 # would actively corrupt the energy and there is no choice.
                 "symmetry_dropped_to_reach_state",
                 # S220: the published space names a heteroatom lone pair as the
                 # DONOR of the scored state, and the positional active window did
                 # not contain it -- the lone pair sat just below, with an ordinary
                 # sigma orbital in its place, so the computed root was a different
                 # excitation entirely (in-plane pi->pi* rather than n->pi*). Fixed
                 # by a WITHIN-irrep rule-D rotation from a converged .gbw via
                 # MOREAD. Flagged because the realised per-irrep COUNT matched the
                 # published one both before and after: readback 3 cannot see this,
                 # and only orbital composition can, so a reader needs to know the
                 # space was repaired by composition rather than accepted on counts.
                 "rule_D_lone_pair_rotated_into_window",
                 # S51: computed WITHOUT `! UseSym` because the published space
                 # has no totally-symmetric orbital and is corrupted under it.
                 # The state-average is then one block per multiplicity rather
                 # than one per irrep -- weight-equivalent only when the published
                 # average had the same root count in every irrep.
                 "symmetry_dropped_S51",
                 # The published table specifies a frozen-core setting for the
                 # PT2 step that this run did not impose (e.g. ScS footnote c:
                 # "Core orbitals not correlated at PT2 level ... (8,3,3,0)",
                 # 14 orbitals). It is an unmatched CONTROL, so the PT2 number
                 # is not strictly comparable -- but it cannot explain a CASSCF
                 # residual, which is upstream of any PT2 core choice. Applies
                 # to the SC-NEVPT2 row only, never to SA-CASSCF.
                 "frozen_core_not_matched",
                 # S88: the published state-average allocates just enough roots
                 # to reach the target on the REFERENCE's ordering, and our run
                 # ordered a near-degenerate pair the other way, so a lower
                 # same-irrep state (typically a Delta component, which spans
                 # two abelian blocks) took the last slot. Fixed by ONE extra
                 # root in the target's own block, seeded from the base run's
                 # converged .gbw, with every other control unchanged. Rule E's
                 # coverage branch, not a convergence fix.
                 "state_average_widened_by_one_root",
                 # The scored run's PER-ROOT WEIGHTS differ from the published
                 # ones. Two ways this happens, both under S51: (a) the published
                 # SA is unbalanced across irreps, so dropping symmetry flattens
                 # weights that were 0.25/0.25/0.50 to equal; (b) the published SA
                 # names roots in ONE irrep, and without symmetry a wider window is
                 # needed to reach the same states, so each root carries 1/N for a
                 # larger N. Either way the averaged density is not the published
                 # one. Reproducing it exactly needs explicit weights[i], which
                 # needs knowing which symmetry-free root carries which irrep.
                 "state_average_flattened_equal_weights",
                 # S106: the run was computed WITHOUT symmetry (S51), and the
                 # per-irrep space it actually realised -- recovered by labelling
                 # the converged .gbw's orbitals with code/sym_probe.py -- is NOT
                 # the published one. With symmetry off there is no way to
                 # REQUEST a distribution: ORCA takes a contiguous window and the
                 # optimiser decides what falls in it, so these runs commonly
                 # acquire a totally-symmetric orbital that the published space
                 # explicitly excludes. The value stands as measured (readbacks 1
                 # and 2 and any character-based identification are untouched);
                 # what fails is the space CONTROL, and that belongs on the row.
                 "realised_space_differs_from_published",
                 # S168: the per-irrep space of a symmetry-free run is NOT
                 # measurable by the route that produced
                 # `realised_space_differs_from_published`. `sym_probe` adds
                 # `! UseSym`, and on a symmetry-free run ORCA then re-derives the
                 # orbitals (GuessMode=FMatrix) instead of reading them -- so those
                 # verdicts described orbitals the run never had. The control is
                 # therefore UNVERIFIED, which is a weaker and different statement
                 # from "differs", and the rows say so until a `--no-usesym`
                 # re-probe measures composition properly.
                 "realised_space_unverified",
                 # S170: rule D's element check, measured on a probe that
                 # actually READ the run's orbitals (--no-usesym). At least one
                 # active orbital draws under 50% of its Loewdin weight from
                 # heavy atoms -- i.e. it is built mostly from hydrogen 1s, in a
                 # space whose published rationale is a heavy-atom pi/n system.
                 # The VALUE stands (readbacks 1 and 2 are untouched); what fails
                 # is the claim that the space carries the published chromophore.
                 "active_orbital_not_chromophore",
                 # S175: the run is symmetry-free, so the state's irrep cannot be
                 # measured (ci_irrep needs orbital irreps, and a UseSym probe of a
                 # symmetry-free run re-derives the orbitals -- S168). The published
                 # target is identified by its irrep; taking the lowest root of the
                 # multiplicity instead is an assumption. The space and energy
                 # evidence may be sound while the state ASSIGNMENT is not measured.
                 "state_identity_unverified",
                 # S180: the run used FEWER roots than the published
                 # state-average, because that average spans two irreps while the
                 # target state lives in one and the run took the target's irrep
                 # alone. Measured across the sweep this direction reproduces
                 # BETTER (MAE 0.043 vs 0.168 at CASSCF), consistent with
                 # CLAUDE.md's "prefer narrower state-averaged windows" -- so this
                 # flags a CONTROL that differs, not a number in doubt. The
                 # opposite direction (running MORE roots than published) is not
                 # given a flag: it is a defect to fix, and was, on
                 # thiophene__s00 and nitrosomethane__s03.
                 "state_average_narrowed_vs_published"}


def _norm_label(s):
    """State label with NOTATION differences flattened: `n->pi*` == `n_pi*`.

    The prime is PRESERVED, because it is semantic rather than typographic. In
    Rydberg series a prime names a different member: beh__s03 carries both
    2Pi(sigma*,3px,y) at 6.216 eV and 2Pi(sigma*,3p'x,y) at 7.211 eV, which are
    two distinct published states whose labels differ ONLY by that mark.
    Stripping it collapsed them into one key and this guard reported a genuine
    pair as a duplicate -- the opposite of the fault it exists to catch, which is
    one state written two ways (acetaldehyde's "1A''(n_pi*)" versus
    "1A''(n->pi*)"). Arrow and separator spellings stay flattened; the prime does
    not.
    """
    s = (s or "").lower().replace("->", "_").replace("\u2192", "_")
    s = s.replace(",", "_").replace("-", "_")
    s = s.replace("\u2032", "'")          # unicode prime -> ascii, so both spell alike
    return re.sub(r"[^a-z0-9']+", "", s)


def check(rows):
    hdr, bad = rows[0], []
    n = len(hdr)
    seen = {}
    for i, r in enumerate(rows[1:], start=2):
        if not r:
            continue
        if len(r) != n:
            bad.append((i, "field count %d != %d" % (len(r), n))); continue
        # A NOT_COMPUTED row deliberately carries no computed value and no
        # residual: CLAUDE.md requires a reference with no like-character
        # computed counterpart to be recorded as uncomputed rather than paired
        # with something else. Demanding a number here would push exactly the
        # fabricated value the outcome exists to refuse.
        if r[9] == "not_computed":
            if r[4].strip() or r[7].strip():
                bad.append((i, "not_computed but carries a computed value/residual"))
        else:
            try:
                comp = float(r[4]); ref = float(r[5]); res = float(r[7])
            except ValueError as e:
                bad.append((i, "non-numeric: %s" % e)); continue
            if abs((comp - ref) - res) > 0.0015:
                bad.append((i, "residual %s != computed %s - published %s" % (res, comp, ref)))
        # An outcome may carry qualifier flags after a "|", e.g.
        # "reproduced|space_polarisation_contaminated" -- the base verdict on the
        # NUMBER, then a flag about the CALCULATION that produced it. Both halves
        # are validated: an unknown base or an unknown flag is still an error, so
        # this widens the vocabulary without weakening the check that caught the
        # shifted-column bug this validator exists for.
        base, _, flags = r[9].partition("|")
        if base not in OUTCOMES:
            bad.append((i, "unknown outcome %r" % base))
        for fl in [f for f in flags.split("|") if f]:
            if fl not in OUTCOME_FLAGS:
                bad.append((i, "unknown outcome flag %r" % fl))
        # Duplicate guard on a NORMALISED label, not the raw string.
        #
        # acetaldehyde__s00 carried the same reference state twice as
        # "1A''(n_pi*)" and "1A''(n->pi*)" -- identical published values, two
        # DIFFERENT computed values, so one of them was necessarily wrong, and
        # the aggregate counted the state twice. The exact-string key could not
        # see it. Normalising punctuation and arrow notation catches that class
        # while still distinguishing genuinely different states, and it is the
        # same lesson readback 3 already states: normalise punctuation and
        # encoding before comparing any structural label from two sources.
        key = (r[0], _norm_label(r[2]), r[3])
        if key in seen:
            bad.append((i, "duplicate (normalised label) of line %d: %s"
                        % (seen[key], key)))
        seen[key] = i
    return bad


def self_test():
    hdr = ["mol_id","spec","state_label","method","computed_eV",
           "questdb_published_eV","tbe_eV","residual_vs_questdb",
           "residual_vs_tbe","outcome"]

    good = [hdr,
            ["x__s00","s00","1A1","SA-CASSCF","2.000","2.001","1.9","-0.001","0.1","reproduced"],
            ["y__s00","s00","1Ag","SC-NEVPT2","","7.081","6.3","","","not_computed"]]
    if check(good):
        print("FAIL: known-good rejected: %s" % check(good)); return 1
    fails = 0
    cases = {
        "ragged row (the real bug)":
            [hdr, ["x__s00","s00","2Pi(pi","pi)","SA-CASSCF","2.0","2.0","1.9","0.0","0.1","reproduced"]],
        "residual inconsistent with the two energies":
            [hdr, ["x__s00","s00","1A1","SA-CASSCF","2.000","2.500","1.9","-0.001","0.1","reproduced"]],
        "outcome column holds a number":
            [hdr, ["x__s00","s00","1A1","SA-CASSCF","2.000","2.001","1.9","-0.001","0.1","0.312"]],
        "not_computed row carrying a value anyway":
            [hdr, ["x__s00","s00","1A1","SA-CASSCF","2.000","2.001","1.9","-0.001","0.1","not_computed"]],
        "same state scored twice":
            [hdr, ["x__s00","s00","1A1","SA-CASSCF","2.0","2.0","1.9","0.0","0.1","reproduced"],
                  ["x__s00","s00","1A1","SA-CASSCF","2.0","2.0","1.9","0.0","0.1","reproduced"]],
    }
    for name, rows in cases.items():
        if not check(rows):
            print("FAIL known-wrong (%s): accepted" % name); fails += 1
    print("self-test: %s" % ("all checks pass" if not fails else "%d FAILURES" % fails))
    return fails


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        sys.exit(self_test())
    rows = list(csv.reader(open(PATH)))
    bad = check(rows)
    for i, why in bad:
        print("line %d: %s" % (i, why))
    print("%d data rows, %d problems" % (len(rows) - 1, len(bad)))
    sys.exit(1 if bad else 0)
