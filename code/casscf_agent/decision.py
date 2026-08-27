"""Step 6: apply the escalation ladder (rules A-G) and give-up conditions
from CLAUDE.md, in order, first match wins.

Rules C and D lean on ORCA's free-form orbital-composition text (see the
caveat in parsing.py). Where the available data isn't enough to make the
call with confidence — e.g. rule D needs a specific mismatched orbital and
a converged .gbw to rotate from — this module flags needs_review instead
of guessing, per the project's "stop and ask rather than guessing" policy.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from enum import Enum

from . import config, site_config
from .literature import CrossCheckNote
from .parsing import OrcaResult
from .slurm import is_slurm_failure
from .state import MoleculeState


class Diagnosis(str, Enum):
    SLURM_FAILURE = "slurm_failure"
    SCF_NOT_CONVERGED = "scf_not_converged"
    CASSCF_NOT_CONVERGED_CLEAN_ORBITALS = "casscf_not_converged_clean_orbitals"
    WRONG_ORBITAL_CHARACTER = "wrong_orbital_character"
    ACTIVE_SPACE_TOO_SMALL = "active_space_too_small"
    NROOTS_TOO_SMALL = "nroots_too_small"
    LITERATURE_DISCREPANCY = "literature_discrepancy"
    CONVERGED_CLEAN = "converged_clean"
    UNHANDLED = "unhandled"
    GIVE_UP = "give_up"
    IMPLAUSIBLE_EXCITATION_ENERGY = "implausible_excitation_energy"
    OCCUPIED_EXPANSION_WAS_INERT = "occupied_expansion_was_inert"


class Action(str, Enum):
    RESUBMIT_INCREASE_RESOURCES = "resubmit_increase_resources"
    ADD_SLOWCONV = "add_slowconv"
    ADD_SOSCF_RAISE_MAXITER = "add_soscf_raise_maxiter"
    REDUCE_MAXROT = "reduce_maxrot"
    SWITCH_ORBSTEP = "switch_orbstep"
    ROTATE_ORBITALS = "rotate_orbitals"
    EXPAND_ACTIVE_SPACE = "expand_active_space"
    REVERT_ACTIVE_SPACE = "revert_active_space"
    EXPAND_NROOTS = "expand_nroots"
    FLAG_NEEDS_REVIEW = "flag_needs_review"
    MARK_CONVERGED = "mark_converged"


@dataclass
class Decision:
    diagnosis: Diagnosis
    action: Action
    reasoning: str
    state_updates: dict = field(default_factory=dict)
    stop: bool = False  # True => don't submit another attempt this cycle


def _bad_orbitals(noons: list[float]) -> list[float]:
    lo, hi = config.MULTICONFIG_WINDOW
    return [x for x in noons if x < lo or x > hi]


def _boundary_orbitals(noons: list[float]) -> tuple[list[float], list[float]]:
    """Edges where correlation is being cut off: (occupied side, virtual side).

    Scans EVERY active orbital to find the true extremes by VALUE -- the
    most-occupied orbital (max) for the occupied side, the least-occupied
    (min) for the virtual side -- rather than trusting positional indices.

    The question each side asks is about the boundary of the correlated
    manifold, not about any individual orbital:
      - occupied: if even the MOST occupied active orbital is still well
        short of 2.0, the window may be cutting off correlated orbitals
        below it.
      - virtual: if even the LEAST occupied active orbital still carries
        real weight, the window may be cutting off correlated orbitals
        above it.
    An extreme already at 2.0 or 0.0 means the window has reached the end of
    the correlated manifold and growing it only adds inert orbitals.

    Previously this read noons[0] and noons[-1] by position, relying on
    ORCA's energy ordering to make those the extremes. max/min are exactly
    equivalent whenever that ordering holds, and correct rather than
    silently wrong when it doesn't -- and strictly more conservative, since
    max(noons) >= noons[0] and min(noons) <= noons[-1], so this can only
    ever fire less often than the positional form, never more.

    Deliberately NOT a test over all orbitals individually: the thresholds
    here delimit the CORRELATED range, so "is any active orbital correlated"
    is true of every healthy space by construction (measured on a real
    converged cno space: 8 of 10 orbitals sit inside these bounds, and 9 of
    10 are genuinely multireference). Applying the test per-orbital would
    expand every molecule on every attempt until its budget ran out. Only
    the manifold's edges carry the "is correlation being clipped" signal.

    This deliberately does NOT use config.BOUNDARY_LOW/BOUNDARY_HIGH, which
    test for edge orbitals that are *weakly* correlating -- the opposite
    signal. See the note in config.py for the four-molecule comparison that
    showed the band test firing only where expansion was harmful.
    """
    if not noons:
        return [], []
    most_occupied = max(noons)
    least_occupied = min(noons)
    occupied_side = [most_occupied] if most_occupied < config.EDGE_OCCUPIED_MIN else []
    virtual_side = [least_occupied] if least_occupied > config.EDGE_VIRTUAL_MAX else []
    return occupied_side, virtual_side


def _nroots_edge_gap(
    mults: str, nroots: str, roots_by_mult: dict[int, dict[int, float]]
) -> tuple[int, float] | None:
    """(mult, gap_eV) for whichever requested multiplicity's top two computed
    roots sit closest together, if that gap is under config.NROOTS_EDGE_GAP_EV.

    None when no multiplicity qualifies: nroots is per-mult (parallel to
    mults), so each block's own top two roots are compared independently
    rather than the merged, cross-mult energy ordering -- a block requesting
    only 1 root has no "top two" and is skipped.
    """
    try:
        mult_list = [int(m.strip()) for m in mults.split(",")]
        nroots_list = [int(n.strip()) for n in nroots.split(",")]
    except ValueError:
        return None
    if len(mult_list) != len(nroots_list):
        return None
    best: tuple[int, float] | None = None
    for mult, n in zip(mult_list, nroots_list):
        if n < 2:
            continue
        block = roots_by_mult.get(mult)
        if not block or len(block) < n:
            continue
        # Requested roots are indices 0..n-1; NEVPT2 can reorder states relative
        # to CASSCF's index order (dynamic correlation corrects some states far
        # more than others -- e.g. an "ionic" state overestimated by minimal-space
        # CASSCF dropping well below states that started lower), so block[n-1]
        # is not reliably the highest-ENERGY requested root. Sort by energy and
        # compare the top two values directly; comparing by index instead
        # (block[n-1] - block[n-2]) produced large, spurious NEGATIVE "gaps" on
        # benzene/hexatriene/cyclopentadienone this sweep -- a real physical
        # reordering misread as a truncated near-degenerate manifold.
        requested = sorted(block[i] for i in range(n))
        gap = requested[-1] - requested[-2]
        if gap < config.NROOTS_EDGE_GAP_EV and (best is None or gap < best[1]):
            best = (mult, gap)
    return best


def _bump_nroots_for_mult(mults: str, nroots: str, target_mult: int, by: int = 1) -> str:
    """nroots with the entry for target_mult increased by `by`, same
    comma-parallel format as the mults it lines up with."""
    mult_list = [m.strip() for m in mults.split(",")]
    nroots_list = [int(n.strip()) for n in nroots.split(",")]
    for i, m in enumerate(mult_list):
        if int(m) == target_mult:
            nroots_list[i] += by
            break
    return ",".join(str(n) for n in nroots_list)


def _implausible_excitation_energy(orca: OrcaResult) -> str | None:
    """A physical sanity bound on relative state energies (DE), checked
    across BOTH the CASSCF and NEVPT2 transition tables.

    Found on a real run: cyclobutadiene's NEVPT2 table reported DE up to
    576 eV for a molecule whose real valence spectrum tops out under 10 eV.
    Root mislabeling was NOT the cause there (parsing.py separately fixed
    that bug, and this molecule's true reference root was still correctly
    identified) -- the OTHER states' NEVPT2 corrections were themselves
    catastrophic, a genuine perturbation-theory breakdown (most likely an
    intruder state), not a bookkeeping error. No other check in this ladder
    would catch it: rule F compares against literature, which is meaningless
    once the numbers are this corrupted, and no occupation-based check has
    anything to look at here at all -- it was only found by a human noticing
    the number was absurd. This is the automated version of that same
    judgment call. Vertical excitation energies for the light main-group
    systems in this sweep are never legitimately anywhere near
    config.MAX_PLAUSIBLE_EXCITATION_EV eV, so a DE that large is always a
    corrupted result, not a real answer worth reporting.
    """
    for table in (orca.roots_by_mult, orca.nevpt2_roots_by_mult):
        for mult_block in table.values():
            for de in mult_block.values():
                if abs(de) > config.MAX_PLAUSIBLE_EXCITATION_EV:
                    return (
                        f"a computed relative state energy of {de:.1f} eV exceeds the "
                        f"{config.MAX_PLAUSIBLE_EXCITATION_EV} eV physical sanity bound -- "
                        "this is a corrupted CASSCF/NEVPT2 result (e.g. an intruder-state "
                        "PT2 breakdown), not a real excitation energy."
                    )
    return None


def _energy_diverging(energy_history: list[list[float]], active_space_history: list[dict]) -> bool:
    """True if the ground energy has been getting WORSE across the most
    recent attempts AT THE SAME ACTIVE-SPACE SIZE, rather than improving.

    Both lists are appended in lockstep (orchestrator.record_attempt), only
    for attempts that actually converged, so energy_history[i] was computed
    at active_space_history[i]'s size. A resize always restarts from a fresh
    guess and a larger space is essentially always lower by the variational
    principle regardless of solution quality (the same reasoning
    best_converged_gbw's size-scoping already relies on) -- so a jump across
    a resize is not a meaningful continuity signal, and comparing it raw
    misread ordinary, healthy rule-E expansion sequences as divergence. That
    is not hypothetical: every molecule this fired for in the QUEST
    session-3 sweep (allyl, beh, carbon_dimer, criegee_intermediate, and
    more) had gone through 2+ consecutive active-space expansions and
    nothing else -- no real oscillation, just successive fresh-guess minima
    at growing sizes compared as if they were the same calculation refining.

    A molecule whose attempts predate active_space_history being tracked
    (or that hasn't yet accumulated 3 converged attempts since its last
    resize) has too little size-labeled data to say anything -- returns
    False rather than guessing, same as the old "too little history" case.
    """
    if len(active_space_history) < 3:
        return False
    tail_size = active_space_history[-1]
    paired_energies = energy_history[-len(active_space_history):]
    grounds = []
    for size, e in zip(reversed(active_space_history), reversed(paired_energies)):
        if size != tail_size or not e:
            break
        grounds.append(min(e))
    grounds.reverse()
    if len(grounds) < 3:
        return False
    grounds = grounds[-3:]
    deltas = [abs(grounds[i + 1] - grounds[i]) for i in range(len(grounds) - 1)]
    return deltas[-1] > deltas[0] and deltas[-1] > 1e-3


# MaxRot caps the orbital-rotation *step size* for SuperCI_PT (manual 3.13.3.1,
# mirrored in manual/orca/text/). ORCA's documented default is 0.2 and the
# manual's own tightening example is 0.05. Tightening means taking smaller
# steps, not freezing rotation: drive MaxRot toward zero and the orbitals stop
# moving, so the calculation can never converge. This ladder therefore steps
# down through the documented range and stops, handing off to switch_orbstep
# rather than shrinking without bound.
MAXROT_LADDER = ("0.05", "0.02", "0.01")


def _next_maxrot(current: str | None) -> str | None:
    """Next tighter MaxRot, or None once the documented range is exhausted."""
    if current is None:
        return MAXROT_LADDER[0]
    try:
        current_value = float(current)
    except (TypeError, ValueError):
        return MAXROT_LADDER[0]
    for step in MAXROT_LADDER:
        if float(step) < current_value:
            return step
    return None


# Orbital optimizers, in the order the manual recommends escalating them
# (3.13.3.1 / 3.13.3.2): SuperCI_PT is ORCA's default and, unlike
# SuperCI/DIIS/KDIIS, is robust to active orbitals sitting at exactly 2.0 or
# 0.0. TRAH is the manual's explicit first recommendation when the default
# struggles. NR converges hard near the minimum but is a wildcard when
# started far from it, so it comes last.
ORBSTEP_LADDER = ("SuperCI_PT", "TRAH", "NR")


def locate_active_window(
    noons: list[float], occupations: dict[int, float], tol: float = 1e-3
) -> list[int]:
    """Absolute MO indices of the active space.

    The natural occupations ORCA reports for the active space are the same
    numbers that appear against those MOs in the LOEWDIN block, so the window
    can be found by matching the NOON sequence rather than reconstructing it
    from electron counts (which would need the total electron count, and would
    break for any non-default frozen-core setting). Returns [] if the run of
    MOs cannot be matched, so callers fall back rather than guess an index.
    """
    if not noons or not occupations:
        return []
    ordered = sorted(occupations)
    for start in range(len(ordered) - len(noons) + 1):
        window = ordered[start:start + len(noons)]
        if all(abs(occupations[mo] - n) <= tol for mo, n in zip(window, noons)):
            return window
    return []


def propose_reallocation(
    noons: list[float],
    composition: dict[int, tuple[str, str]],
    occupations: dict[int, float],
) -> tuple[int, int, str] | None:
    """A (spectator_mo, replacement_mo, why) swap that improves the space.

    An active orbital pinned at ~2.0 or ~0.0 contributes no correlation: it is
    occupying a slot. That is only worth acting on when a better candidate
    exists, which is what composition decides -- the replacement must share the
    character the rest of the active space is built from, and must come from
    the same side (occupied for an over-occupied spectator, virtual for an
    empty one) so the electron count is preserved.

    Returns None when no such candidate exists, rather than rotating for the
    sake of it: a spectator with nothing better to swap in is a space that
    should shrink, not rotate, and shrinking is not something this ladder does.
    """
    window = locate_active_window(noons, occupations)
    if not window or not composition:
        return None

    lo, hi = config.MULTICONFIG_WINDOW
    # "Pinned" means pinned, not merely weakly correlating. Testing membership
    # in MULTICONFIG_WINDOW counted 1.984 and 0.017 as spectators, and rotating
    # those out of acrolein's converged CAS(8,7) destroyed it -- see
    # SPECTATOR_PINNED_TOL in config.py for the two-rotation comparison.
    tol = config.SPECTATOR_PINNED_TOL
    spectators = [(mo, n) for mo, n in zip(window, noons)
                  if n <= tol or n >= 2.0 - tol]
    if not spectators:
        return None

    # Character the space is actually built on: the most common shell among the
    # orbitals that ARE correlating. Require a STRICT MAJORITY, because a swap
    # is only justified when there is a clear character to swap towards.
    #
    # Measured on the two molecules that exercised this: acrolein's conjugated
    # pi system gave 3/4 = 75% and the swap cut the n->pi* error from +0.272 eV
    # to +0.053. Acetone's deliberately mixed sigma/pi/n carbonyl space gave
    # only 2/4 = 50%, and swapping towards that plurality left the spectator
    # worse than before (NOON 1.985 -> 2.000) for a marginal energy gain. A
    # plurality in a mixed space is not evidence of the space's character, so
    # below a majority the honest move is to leave the space alone and let rule
    # G record the passenger.
    working = [composition[mo][1] for mo, n in zip(window, noons)
               if lo <= n <= hi and mo in composition]
    if not working:
        return None
    dominant, count = Counter(working).most_common(1)[0]
    if count * 2 <= len(working):
        return None

    for mo, noon in sorted(spectators, key=lambda s: -abs(s[1] - 1.0)):
        if composition.get(mo, ("", "", -1))[1] == dominant:
            continue  # right character already; a rotation would not help
        over_occupied = noon >= 2.0 - tol
        candidates = [
            other for other in occupations
            if other not in window
            and composition.get(other, ("", "", -1))[1] == dominant
            and ((occupations[other] > hi) if over_occupied else (occupations[other] < lo))
        ]
        if not candidates:
            continue
        # Nearest to the active window: the least disruptive swap that still
        # brings in the right character.
        replacement = min(candidates, key=lambda other: abs(other - mo))
        spec_el, spec_sh, _spec_atom = composition.get(mo, ("?", "?", -1))
        rep_el, rep_sh, _rep_atom = composition.get(replacement, ("?", "?", -1))
        why = (
            f"MO {mo} ({spec_el} {spec_sh}, NOON {noon:.3f}) is pinned at "
            f"{'full' if over_occupied else 'zero'} occupancy and is not the "
            f"{dominant} character the rest of the active space is built from; "
            f"MO {replacement} ({rep_el} {rep_sh}, occ {occupations[replacement]:.3f}) "
            f"is {dominant} and sits just outside the window"
        )
        return mo, replacement, why
    return None


def _rotation_source_gbw(state: MoleculeState) -> str | None:
    """Which .gbw a rotation should restart from: the best (lowest-energy)
    converged attempt at the current active-space size if one has been
    tracked, else whatever converged most recently.

    Chaining every rotation off last_converged_gbw meant a molecule that
    bounced between two electronic states across attempts (a state-averaging
    or intruder-state artifact -- see cyclopentadienethione's energy swinging
    between -590.16 and -589.23 Ha, or tetrazine jumping to -294.79 and never
    recovering, both from the 2026-08-08/09 QUEST sweep) always propagated
    forward from whichever attempt happened to finish last, even when an
    earlier attempt in the same active-space size had already found a better
    minimum. best_converged_gbw (state.py, set in orchestrator.record_attempt)
    tracks the lowest ground energy seen at the CURRENT active-space size
    specifically -- comparing energies across different sizes isn't
    meaningful, since a larger active space is essentially always lower by
    the variational principle regardless of solution quality, so the
    tracking resets whenever the space resizes.
    """
    return state.best_converged_gbw or state.last_converged_gbw


def _composition_matches(
    entry: tuple[str, str, int],
    expected_elements_lower: set[str],
    expected_shells_lower: set[str] | None,
    expected_atoms: set[int] | None,
) -> bool:
    """True if a (element, shell, atom_idx) composition entry satisfies every
    declared criterion. Each of shell/atoms is independently optional
    (None = that dimension isn't being checked); element is always required
    since find_element_mismatch already refuses to run without it.
    """
    elem, shell, atom_idx = entry
    if not elem or elem.lower() not in expected_elements_lower:
        return False
    if expected_shells_lower is not None and shell[:1].lower() not in expected_shells_lower:
        return False
    if expected_atoms is not None and atom_idx not in expected_atoms:
        return False
    return True


def find_weight_mismatch(
    noons: list[float],
    element_weights: dict[int, dict[str, float]],
    occupations: dict[int, float],
    expected_elements: list[str] | None,
) -> tuple[int, int, str] | None:
    """A (wrong_mo, replacement_mo, why) swap when an active orbital's TOTAL
    Loewdin weight on the declared elements falls below
    config.MIN_EXPECTED_ELEMENT_WEIGHT_PCT.

    This is the composition check that actually runs on every molecule.
    find_element_mismatch below needs expected_active_shells /
    expected_active_atoms to see anything beyond the dominant row, and those
    are optional fields nobody has filled -- so in practice they never fire.
    This one needs only expected_active_elements, which is REQUIRED and set
    on every sidecar, so it fires everywhere with no new data and no guessing.

    It is also strictly better evidence than the dominant-row test, because
    summing removes the ambiguity that made the atom dimension unsafe:

      spurious carbonyl orbital   dominant row = H s (36%)  -> looks H-ish
                                  weight       = 68% H, 32% C+O -> IS wrong
      benzene delocalized pi      dominant atom = noise-decided
                                  weight       = 99% C -> obviously fine

    The dominant-row view calls the first "H" only because 36 > 32 between
    two hydrogens, and can call the second "the wrong carbon" on a 0.4%
    margin. Neither ambiguity survives summation.

    Returns None when nothing is below threshold, or when no same-side
    replacement with acceptable composition exists outside the window --
    rotating without somewhere better to rotate to is not an improvement.
    """
    if not expected_elements or not element_weights:
        return None
    window = locate_active_window(noons, occupations)
    if not window:
        return None

    expected_lower = {e.lower() for e in expected_elements}
    threshold = config.MIN_EXPECTED_ELEMENT_WEIGHT_PCT

    def declared_pct(mo: int) -> float | None:
        weights = element_weights.get(mo)
        if not weights:
            return None
        total = sum(weights.values())
        if total <= 0:
            return None
        declared = sum(w for el, w in weights.items() if el.lower() in expected_lower)
        return 100.0 * declared / total

    lo, hi = config.MULTICONFIG_WINDOW
    # Worst offender first: the orbital least built from what was declared.
    scored = [(mo, declared_pct(mo)) for mo in window]
    offenders = sorted(
        ((mo, pct) for mo, pct in scored if pct is not None and pct < threshold),
        key=lambda p: p[1],
    )
    for mo, pct in offenders:
        noon = occupations.get(mo, 1.0)
        over_occupied = noon >= 1.0
        candidates = [
            other for other in occupations
            if other not in window
            and (declared_pct(other) or 0.0) >= threshold
            and ((occupations[other] > hi) if over_occupied else (occupations[other] < lo))
        ]
        if not candidates:
            continue
        replacement = min(candidates, key=lambda other: abs(other - mo))
        weights = element_weights.get(mo, {})
        total = sum(weights.values()) or 1.0
        breakdown = ", ".join(
            f"{el} {100.0 * w / total:.0f}%"
            for el, w in sorted(weights.items(), key=lambda kv: -kv[1])[:4]
        )
        why = (
            f"MO {mo} (NOON {noon:.3f}) draws only {pct:.0f}% of its Loewdin weight "
            f"from the declared active elements ({', '.join(sorted(expected_elements))}), "
            f"below the {threshold:.0f}% floor -- composition is {breakdown}; "
            f"MO {replacement} ({declared_pct(replacement):.0f}% declared, "
            f"occ {occupations[replacement]:.3f}) sits just outside the window"
        )
        return mo, replacement, why
    return None


def find_shell_mismatch(
    noons: list[float],
    shell_weights: dict[int, dict[str, float]],
    occupations: dict[int, float],
) -> tuple[int, int, str] | None:
    """A (wrong_mo, replacement_mo, why) swap when one active orbital carries
    the wrong ANGULAR CHARACTER for a space that has an unambiguous one.

    No sidecar field is consulted. expected_active_shells exists but is
    optional and unset everywhere, so a check depending on it never runs;
    the expectation here is derived from the converged space itself, which
    is the same thing propose_reallocation already does for shell -- just
    on summed Loewdin weight instead of a single dominant row, so a
    genuinely mixed orbital can't swing the vote on a 1-row margin.

    Two guards keep the self-reference honest:
      1. The SPACE must be at least config.SPACE_SHELL_DOMINANCE_PCT one
         shell letter by total weight. A deliberately mixed sigma/pi/n
         space (a carbonyl) never qualifies, and the check stays silent
         rather than inventing a character for it.
      2. Only an orbital below config.MIN_ORBITAL_SHELL_WEIGHT_PCT of that
         character is flagged -- clearly the odd one out, not merely the
         least typical.

    The gap between the thresholds is the point: a space must be clearly one
    thing before any orbital is called out for being mostly not it. Catches
    what the element check structurally cannot -- a sigma-type C 2s orbital
    in a declared-pure-pi carbon space is 100% carbon and sails through
    every element test.
    """
    if not shell_weights:
        return None
    window = locate_active_window(noons, occupations)
    if not window:
        return None

    # Character of the space as a whole, pooled over its orbitals.
    pooled: dict[str, float] = {}
    for mo in window:
        for shell, w in shell_weights.get(mo, {}).items():
            pooled[shell] = pooled.get(shell, 0.0) + w
    pooled_total = sum(pooled.values())
    if pooled_total <= 0:
        return None
    dominant_shell, dominant_w = max(pooled.items(), key=lambda kv: kv[1])
    space_pct = 100.0 * dominant_w / pooled_total
    if space_pct < config.SPACE_SHELL_DOMINANCE_PCT:
        return None  # no unambiguous character to hold orbitals to

    def shell_pct(mo: int) -> float | None:
        weights = shell_weights.get(mo)
        if not weights:
            return None
        total = sum(weights.values())
        if total <= 0:
            return None
        return 100.0 * weights.get(dominant_shell, 0.0) / total

    lo, hi = config.MULTICONFIG_WINDOW
    floor = config.MIN_ORBITAL_SHELL_WEIGHT_PCT
    offenders = sorted(
        ((mo, p) for mo in window if (p := shell_pct(mo)) is not None and p < floor),
        key=lambda kv: kv[1],
    )
    for mo, pct in offenders:
        noon = occupations.get(mo, 1.0)
        over_occupied = noon >= 1.0
        candidates = [
            other for other in occupations
            if other not in window
            and (shell_pct(other) or 0.0) >= config.SPACE_SHELL_DOMINANCE_PCT
            and ((occupations[other] > hi) if over_occupied else (occupations[other] < lo))
        ]
        if not candidates:
            continue
        replacement = min(candidates, key=lambda other: abs(other - mo))
        own = shell_weights.get(mo, {})
        own_total = sum(own.values()) or 1.0
        breakdown = ", ".join(
            f"{s} {100.0 * w / own_total:.0f}%"
            for s, w in sorted(own.items(), key=lambda kv: -kv[1])[:3]
        )
        why = (
            f"the active space is {space_pct:.0f}% {dominant_shell}-character overall, "
            f"but MO {mo} (NOON {noon:.3f}) is only {pct:.0f}% {dominant_shell} "
            f"({breakdown}); MO {replacement} "
            f"({shell_pct(replacement):.0f}% {dominant_shell}, "
            f"occ {occupations[replacement]:.3f}) sits just outside the window"
        )
        return mo, replacement, why
    return None


def _are_bonded(
    geometry: dict[int, tuple[str, float, float, float]], a: int, b: int
) -> bool:
    """True if atoms a and b are within covalent-bonding distance of each
    other, judged PER ELEMENT PAIR from covalent radii.

    A single global distance cannot do this job: measured on this sweep's own
    geometries, a 1.9 A cutoff fails to recognise the only bond in cucl
    (Cu-Cl 2.07 A) and zns (Zn-S 2.07 A), both diatomics, and Al-C in alch2
    (1.96 A) -- while still being loose enough elsewhere. Radii scale with
    the elements involved, so the test has to as well.
    """
    if a not in geometry or b not in geometry:
        return False
    el_a, ax, ay, az = geometry[a]
    el_b, bx, by, bz = geometry[b]
    r_a = config.COVALENT_RADII_ANG.get(el_a.capitalize(), config.FALLBACK_COVALENT_RADIUS_ANG)
    r_b = config.COVALENT_RADII_ANG.get(el_b.capitalize(), config.FALLBACK_COVALENT_RADIUS_ANG)
    limit = (r_a + r_b) * config.COVALENT_BOND_TOLERANCE
    dist = ((ax - bx) ** 2 + (ay - by) ** 2 + (az - bz) ** 2) ** 0.5
    return dist <= limit


def _bonded_neighbourhood(
    geometry: dict[int, tuple[str, float, float, float]], core: set[int]
) -> set[int]:
    """core plus every atom covalently bonded to it (see _are_bonded)."""
    near = set(core)
    for idx in geometry:
        if idx in near:
            continue
        if any(_are_bonded(geometry, idx, c) for c in core):
            near.add(idx)
    return near


def find_remote_atom_orbital(
    noons: list[float],
    atom_weights: dict[int, dict[int, float]],
    occupations: dict[int, float],
    geometry: dict[int, tuple[str, float, float, float]],
) -> tuple[int, int, str] | None:
    """A (wrong_mo, replacement_mo, why) swap when an active orbital sits on
    atoms that are geometrically REMOTE from the rest of the active space.

    The atom dimension can't be derived by majority vote -- a spectator-
    contaminated space includes the spectator in its own majority, and a
    small space can legitimately have its chromophore atom in the minority.
    Geometry breaks that circularity with information from outside the
    orbitals: the .out's own coordinates.

    Method, LEAVE-ONE-OUT so an orbital cannot vote itself legitimate:
      1. For the orbital under test, the active core is recomputed from the
         OTHER active orbitals only -- atoms carrying at least
         config.ACTIVE_CORE_WEIGHT_PCT of their pooled weight.
      2. Allowed = that core plus everything directly bonded to it
         (config.BONDED_DISTANCE_ANG). Bonded neighbours are legitimate --
         a substituent can genuinely donate into a chromophore.
      3. An orbital drawing the majority of its weight from atoms OUTSIDE
         that neighbourhood is not part of the same electronic system. It is
         a spectator that drifted in, and the replacement is chosen from
         orbitals whose weight sits on the allowed set -- i.e. rotating in
         the nearest genuine participant to test whether it correlates.

    Leave-one-out is what makes this work at all. Pooling over the WHOLE
    space, a real spectator contributes enough weight to clear the core
    threshold itself (measured: a methyl carbon 4.3 A off the chromophore
    carried 18.4% of the pooled weight, well over the 5% bar), so it lands
    in the core, the core becomes contaminated, and everything is trivially
    "allowed" -- reproducing exactly the self-reference that makes majority
    vote unusable for atoms. Excluding the orbital under test drops that
    same atom to 0% and the check fires correctly.

    Silent when geometry is unavailable (older .out, parse failure) or the
    core is empty, rather than guessing.
    """
    if not geometry or not atom_weights:
        return None
    window = locate_active_window(noons, occupations)
    if not window:
        return None

    def core_excluding(skip: int) -> set[int]:
        pooled: dict[int, float] = {}
        for mo in window:
            if mo == skip:
                continue
            for atom, w in atom_weights.get(mo, {}).items():
                pooled[atom] = pooled.get(atom, 0.0) + w
        if not pooled:
            return set()
        # Relative to the LARGEST contributor, not to the total: an absolute
        # share-of-total bar means different things at different molecule
        # sizes (an even split is 50% each for a diatomic but ~10% each for
        # naphthalene), so a fixed percentage silently changes strictness
        # with atom count. "Comparable to the biggest participant" does not.
        largest = max(pooled.values())
        if largest <= 0:
            return set()
        return {a for a, w in pooled.items()
                if 100.0 * w / largest >= config.ACTIVE_CORE_WEIGHT_PCT}

    def pct_on(mo: int, allowed: set[int]) -> float | None:
        weights = atom_weights.get(mo)
        if not weights:
            return None
        total = sum(weights.values())
        if total <= 0:
            return None
        return 100.0 * sum(w for a, w in weights.items() if a in allowed) / total

    lo, hi = config.MULTICONFIG_WINDOW
    scored: list[tuple[int, float, set[int], set[int]]] = []
    for mo in window:
        core = core_excluding(mo)
        if not core:
            continue
        allowed = _bonded_neighbourhood(geometry, core)
        pct = pct_on(mo, allowed)
        if pct is not None and pct < 50.0:
            scored.append((mo, pct, core, allowed))

    for mo, pct, core, allowed in sorted(scored, key=lambda t: t[1]):
        def allowed_pct(other: int, _allowed: set[int] = allowed) -> float | None:
            return pct_on(other, _allowed)
        noon = occupations.get(mo, 1.0)
        over_occupied = noon >= 1.0
        candidates = [
            other for other in occupations
            if other not in window
            and (allowed_pct(other) or 0.0) >= 50.0
            and ((occupations[other] > hi) if over_occupied else (occupations[other] < lo))
        ]
        if not candidates:
            continue
        replacement = min(candidates, key=lambda other: abs(other - mo))
        own = atom_weights.get(mo, {})
        own_total = sum(own.values()) or 1.0
        top = sorted(own.items(), key=lambda kv: -kv[1])[:3]
        breakdown = ", ".join(
            f"atom {a} ({geometry.get(a, ('?',))[0]}) {100.0 * w / own_total:.0f}%"
            for a, w in top
        )
        why = (
            f"MO {mo} (NOON {noon:.3f}) draws only {pct:.0f}% of its weight from the "
            f"active core {sorted(core)} or atoms bonded to it -- it sits on "
            f"{breakdown}, geometrically remote from the rest of the space; "
            f"MO {replacement} ({allowed_pct(replacement):.0f}% on the core "
            f"neighbourhood, occ {occupations[replacement]:.3f}) is the nearest "
            "genuine participant to rotate in and test for correlation"
        )
        return mo, replacement, why
    return None


def find_element_mismatch(
    noons: list[float],
    composition: dict[int, tuple[str, str, int]],
    occupations: dict[int, float],
    expected_elements: list[str] | None,
    expected_shells: list[str] | None = None,
    expected_atoms: list[int] | None = None,
) -> tuple[int, int, str] | None:
    """A (wrong_mo, replacement_mo, why) swap when an active orbital's
    composition doesn't match what the sidecar declared the space should be
    built from -- independent of that orbital's occupation number.

    Checks up to three independent dimensions, each read straight from the
    sidecar (MoleculeState.expected_active_elements/_shells/_atoms), never
    inferred by majority vote over the space's own orbitals: a deliberately
    small active space can legitimately have its true chromophore atom (or
    a single minority-character orbital, or the one atom that genuinely
    differs from its symmetry-equivalent neighbors) as a minority by count,
    which no orbital-count statistic can distinguish from a corrupted space
    that mixed in something genuinely spurious. Only a stated expectation can
    tell the two apart.

    - ELEMENT (required -- this check doesn't run at all without it): does
      the dominant atom's element belong to the declared set. This is the
      original form of the check, and what it alone catches: propose_
      reallocation() above only looks at orbitals PINNED near 0 or 2 (a
      "spectator"), but a mid-window occupation is normally good evidence an
      orbital is genuinely correlating -- and "genuinely correlating" and
      "the wrong atom" are not mutually exclusive. That is exactly what a
      spot-check of converged QUEST-sweep formaldehyde-family carbonyls
      turned up: a CAS(6,5) orbital at NOON 0.33 (safely mid-window,
      invisible to any occupation-based test) whose Loewdin composition was
      68% combined H-1s character in a space the citation describes as
      entirely C-O centered. Occupation-based checks cannot see this at all;
      only reading the composition table itself can.
    - SHELL (optional, via expected_active_shells): does the dominant AO
      shell type (s/p/d/f) belong to the declared set. Catches a same-
      element orbital with the wrong angular character that ELEMENT alone
      can't -- e.g. a sigma-type C-2s orbital sitting in a space declared as
      pure pi.
    - ATOM (optional, via expected_active_atoms): does the dominant atom's
      0-indexed position belong to the declared set. Catches a same-element
      orbital on the wrong specific atom that ELEMENT alone can't -- e.g. a
      spectator methyl carbon standing in for the conjugated ring carbon it's
      meant to represent; indistinguishable from the right carbon by element
      (or even shell) alone when a molecule has several atoms of the same
      element.

      CAUTION -- this dimension is only sound for LOCALIZED orbitals. All
      three dimensions come from a single dominant Loewdin row, and for a
      delocalized orbital that pick is noise: a benzene pi orbital spread
      over six carbons at ~16.5% each gets its "dominant atom" from whichever
      carbon landed a few tenths higher. Verified directly -- declaring a
      subset ([0,1]) of a pi system that truly spans [0..5] makes this flag
      and rotate out a perfectly good pi orbital. Element and shell are
      immune (every row is C, every row is pz); only atom is sensitive.
      Declare every atom the space is genuinely delocalized over, or leave
      this empty for delocalized systems. See CLAUDE.md rule D.

    Unset/empty for either optional dimension skips that dimension of the
    check rather than guessing at what "should" be there -- the same
    degrade-gracefully behavior expected_active_elements itself has when
    entirely unset (except elements is required, so an empty list there
    disables the whole check, per molecule_setup.init_state()).
    """
    if not expected_elements:
        return None
    window = locate_active_window(noons, occupations)
    if not window or not composition:
        return None

    expected_elements_lower = {e.lower() for e in expected_elements}
    expected_shells_lower = {s[:1].lower() for s in expected_shells} if expected_shells else None
    expected_atoms_set = set(expected_atoms) if expected_atoms else None

    lo, hi = config.MULTICONFIG_WINDOW
    for mo, noon in sorted(zip(window, noons), key=lambda p: -abs(p[1] - 1.0)):
        entry = composition.get(mo, ("", "", -1))
        elem, shell, atom_idx = entry
        if not elem:
            continue
        if _composition_matches(entry, expected_elements_lower, expected_shells_lower, expected_atoms_set):
            continue
        reasons = []
        if elem.lower() not in expected_elements_lower:
            reasons.append(f"element {elem} not in {sorted(expected_elements)}")
        if expected_shells_lower is not None and shell[:1].lower() not in expected_shells_lower:
            reasons.append(f"shell {shell} not in {sorted(expected_shells)}")
        if expected_atoms_set is not None and atom_idx not in expected_atoms_set:
            reasons.append(f"atom index {atom_idx} not in {sorted(expected_atoms)}")

        over_occupied = noon >= 1.0
        candidates = [
            other for other in occupations
            if other not in window
            and _composition_matches(
                composition.get(other, ("", "", -1)),
                expected_elements_lower, expected_shells_lower, expected_atoms_set,
            )
            and ((occupations[other] > hi) if over_occupied else (occupations[other] < lo))
        ]
        if not candidates:
            continue
        replacement = min(candidates, key=lambda other: abs(other - mo))
        rep_elem, rep_shell, rep_atom = composition.get(replacement, ("?", "?", -1))
        why = (
            f"MO {mo} ({elem} {shell}, NOON {noon:.3f}) is not built from the active "
            f"space's declared composition ({'; '.join(reasons)}); "
            f"MO {replacement} ({rep_elem} {rep_shell}, atom {rep_atom}, "
            f"occ {occupations[replacement]:.3f}) is, and sits just outside the window"
        )
        return mo, replacement, why
    return None


def _next_orbstep(current: str | None) -> str:
    """Next optimizer in the escalation order, wrapping at the end."""
    try:
        index = [s.lower() for s in ORBSTEP_LADDER].index((current or "SuperCI_PT").lower())
    except ValueError:
        return ORBSTEP_LADDER[1]  # unrecognized/explicit choice -> try TRAH
    return ORBSTEP_LADDER[(index + 1) % len(ORBSTEP_LADDER)]


def decide(
    state: MoleculeState,
    slurm_state: str | None,
    orca: OrcaResult | None,
    lit_notes: list[CrossCheckNote] | None = None,
    expected_metal: str | None = None,
) -> Decision:
    """Ladder verdict, plus any advisory signals that must NOT stop the loop.

    Energy divergence and an implausible (>30 eV) excitation energy used to be
    give-up conditions. They are not: a diverging energy says the previous
    ACTION was wrong, and an implausible energy says that NUMBER is unusable
    (a scoring matter). Both are still worth knowing when choosing the next
    fix, so they are appended to the reasoning instead of ending the run.
    """
    d = _decide(state, slurm_state, orca, lit_notes, expected_metal)

    signals: list[str] = []
    if _energy_diverging(state.energy_history, state.active_space_history):
        signals.append(
            "energy diverging/oscillating across attempts at an unchanged setup -- the "
            "last action made things worse; pick a different one"
        )
    if orca is not None:
        implausible = _implausible_excitation_energy(orca)
        if implausible:
            signals.append(implausible + " Exclude that value from scoring; keep attempting")
    if signals:
        d.reasoning = d.reasoning + "".join(
            "  [SIGNAL, not a stop: %s]" % s for s in signals)
    return d


def _decide(
    state: MoleculeState,
    slurm_state: str | None,
    orca: OrcaResult | None,
    lit_notes: list[CrossCheckNote] | None = None,
    expected_metal: str | None = None,
) -> Decision:
    lit_notes = lit_notes or []

    # The ONLY stopping condition (user 2026-08-24): the attempt budget.
    if state.attempt >= state.max_attempts:
        return Decision(
            Diagnosis.GIVE_UP, Action.FLAG_NEEDS_REVIEW,
            f"attempt {state.attempt} reached max_attempts {state.max_attempts}.",
            stop=True,
        )

    # REMOVED: energy-divergence and >30 eV implausible-excitation give-ups.
    # Neither is a reason to stop trying. A diverging/oscillating energy says
    # the previous ACTION was wrong -- change the action, not the verdict; and
    # an implausible excitation energy says that NUMBER is unusable, which is a
    # scoring matter (drop it from the aggregate, with the reason recorded), not
    # a statement that the molecule is finished. Both helpers are kept below
    # because the signals are still worth reporting when CHOOSING the next fix.

    # CANCELLED means a human (or admin) killed the job deliberately —
    # auto-resubmitting with more resources (rule A) would fight them, and
    # no other rule covers it, so it goes straight to needs_review.
    if slurm_state is not None and slurm_state.startswith("CANCELLED"):
        return Decision(
            Diagnosis.UNHANDLED, Action.FLAG_NEEDS_REVIEW,
            "job was cancelled externally; not auto-resubmitting.",
            stop=True,
        )

    # A. SLURM-level failure. Rule A's fix (more mem/time) only makes sense
    # for jobs the scheduler killed (OOM, timeout, node failure). An ORCA
    # error termination is an input/program/environment problem — more
    # resources won't fix it, so it goes to needs_review with the excerpt.
    #
    # Deliberately NOT conditioned on the SLURM state. ORCA can abort and
    # still exit 0 (a broken `module load` leaves mpirun missing, ORCA dies
    # in Startup, the job script records exit 0 and SLURM reports COMPLETED).
    # Gating this on FAILED let such a run fall through to rule C, which read
    # "no CASSCF convergence line" as a chemistry problem and started
    # tightening MaxRot on a job that never actually ran — burning every
    # attempt on a calculation that could not converge because it never began.
    if (
        orca is not None
        and orca.error_termination
        # A recognizable convergence failure still belongs to rules B/C
        # below, even though ORCA exits non-zero for those too.
        and orca.scf_converged is not False
        and orca.casscf_converged is not False
    ):
        return Decision(
            Diagnosis.UNHANDLED, Action.FLAG_NEEDS_REVIEW,
            f"ORCA error termination (not a resource issue, SLURM said {slurm_state}): "
            f"{orca.error_message}",
            stop=True,
        )

    # ORCA exits non-zero on convergence failures too, so a generic FAILED
    # with a recognizable chemistry diagnosis in the output belongs to
    # rules B/C below, not rule A. Scheduler kills (TIMEOUT/OOM/NODE_FAIL)
    # always take rule A — their outputs are truncated mid-run.
    failed_with_chemistry_diagnosis = (
        slurm_state is not None
        and slurm_state.startswith("FAILED")
        and orca is not None
        and (orca.scf_converged is False or orca.casscf_converged is False)
    )

    if slurm_state is not None and is_slurm_failure(slurm_state) and not failed_with_chemistry_diagnosis:
        prior_slurm_failures = state.diagnosis_history.count(Diagnosis.SLURM_FAILURE.value)
        if prior_slurm_failures >= 2:
            return Decision(
                Diagnosis.SLURM_FAILURE, Action.FLAG_NEEDS_REVIEW,
                f"SLURM failure ({slurm_state}) recurred a 3rd time; not resubmitting again.",
                stop=True,
            )
        # Bump only the resource that was actually exhausted: more walltime
        # won't fix an OOM, and a blanket time bump can exceed the partition
        # cap and get the resubmission rejected outright.
        if slurm_state.startswith("OUT_OF_MEMORY"):
            bump, what = "mem", "bumping --mem +50%"
        elif slurm_state.startswith("TIMEOUT"):
            from .resources import bump_walltime, walltime_to_seconds
            current = state.walltime or "48:00:00"
            max_walltime = site_config.max_auto_walltime()
            bumped = bump_walltime(current, max_walltime=max_walltime)
            if walltime_to_seconds(bumped) <= walltime_to_seconds(current):
                return Decision(
                    Diagnosis.SLURM_FAILURE, Action.FLAG_NEEDS_REVIEW,
                    f"TIMEOUT at {current}, already at the partition walltime cap "
                    f"({max_walltime}) — more time isn't available; needs more "
                    "cores, a smaller calculation, or a different partition.",
                    stop=True,
                )
            bump, what = "time", "bumping --time +50% (clamped to the partition cap)"
        else:
            bump, what = "none", "resubmitting unchanged (transient node/system failure)"
        return Decision(
            Diagnosis.SLURM_FAILURE, Action.RESUBMIT_INCREASE_RESOURCES,
            f"SLURM-level failure ({slurm_state}), not a chemistry problem; {what}, otherwise identical.",
            state_updates={"_bump_resources": bump},
        )

    if orca is None:
        return Decision(
            Diagnosis.UNHANDLED, Action.FLAG_NEEDS_REVIEW,
            "no SLURM failure but no parseable ORCA output either; not covered by the ladder.",
            stop=True,
        )

    # B. SCF did not converge. Escalate based on which keywords were
    # actually in effect for the failed attempt, not on a failure count:
    # the input template defaults to SlowConv even when the state carries
    # no explicit keywords, so "add SlowConv" as a first rung would
    # resubmit an identical input and waste an attempt.
    if orca.scf_converged is False:
        prior_scf_failures = state.diagnosis_history.count(Diagnosis.SCF_NOT_CONVERGED.value)
        if prior_scf_failures >= 3:
            return Decision(
                Diagnosis.SCF_NOT_CONVERGED, Action.FLAG_NEEDS_REVIEW,
                "SCF still not converging after VerySlowConv and SOSCF+raised MAXITER; "
                "not guessing further keywords.",
                stop=True,
            )
        effective = state.extra_convergence_keywords or "SlowConv"  # template default
        # SlowConv and VerySlowConv are alternative settings of the same solver
        # parameters (manual 2.6), so the second replaces the first rather than
        # joining it. Test for VerySlowConv first: "SlowConv" is a substring of
        # it, so the looser check would match an already-escalated input.
        if "VerySlowConv" not in effective:
            if "SlowConv" not in effective:
                return Decision(
                    Diagnosis.SCF_NOT_CONVERGED, Action.ADD_SLOWCONV,
                    "SCF did not converge before CASSCF started; adding SlowConv.",
                    state_updates={"extra_convergence_keywords": (effective + " SlowConv").strip()},
                )
            # manual 2.6: SlowConv targets "difficult cases -- most transition
            # metal complexes"; VerySlowConv is the documented next step for
            # "very difficult cases", which is where this project's systems sit.
            return Decision(
                Diagnosis.SCF_NOT_CONVERGED, Action.ADD_SLOWCONV,
                "SCF not converging with SlowConv (in effect via the template default); "
                "escalating to VerySlowConv.",
                state_updates={
                    "extra_convergence_keywords": effective.replace("SlowConv", "VerySlowConv").strip()
                },
            )
        if "SOSCF" not in effective:
            return Decision(
                Diagnosis.SCF_NOT_CONVERGED, Action.ADD_SOSCF_RAISE_MAXITER,
                "SCF not converging with VerySlowConv; adding SOSCF and raising SCF MAXITER to 2000.",
                state_updates={
                    "extra_convergence_keywords": (effective + " SOSCF").strip(),
                    "scf_maxiter": 2000,
                },
            )
        return Decision(
            Diagnosis.SCF_NOT_CONVERGED, Action.FLAG_NEEDS_REVIEW,
            "SCF not converging with VerySlowConv and SOSCF already in effect; "
            "not guessing further keywords.",
            stop=True,
        )

    bad = _bad_orbitals(orca.noons)
    occupied_boundary, virtual_boundary = _boundary_orbitals(orca.noons)
    # The occupied side of rule E is a hypothesis, not a signal (see
    # state.pending_occupied_expansion). Once it has been tried and reverted
    # for this molecule, the direction is answered -- stop re-proposing it.
    if state.occupied_expansion_exhausted:
        occupied_boundary = []

    # E, occupied-side verdict. An occupied-side expansion is checked on the
    # attempt that follows it: if the space now holds an orbital pinned at
    # config.INERT_AFTER_EXPANSION_NOON or above, the added orbital is a
    # passenger and the expansion captured nothing, so it is undone and the
    # direction marked exhausted. This runs BEFORE rule E can fire again, so
    # a useless expansion cannot chain into another one.
    if state.pending_occupied_expansion and orca.casscf_converged and orca.noons:
        previous = state.pending_occupied_expansion
        if max(orca.noons) >= config.INERT_AFTER_EXPANSION_NOON:
            return Decision(
                Diagnosis.OCCUPIED_EXPANSION_WAS_INERT, Action.REVERT_ACTIVE_SPACE,
                f"the occupied-side expansion to ({state.active_space.nel},"
                f"{state.active_space.norb}) added an orbital that converged to "
                f"{max(orca.noons):.5f} -- inert, so it captured no correlation. "
                f"Reverting to ({previous['nel']},{previous['norb']}) and not "
                "retrying this direction: CASSCF pins every inactive orbital at "
                "exactly 2.0, so a low occupied edge cannot distinguish 'more "
                "correlation below' from 'bottom of the manifold', and measured "
                "over a full sweep this branch was 0-for-4.",
                state_updates={
                    "active_space.nel": previous["nel"],
                    "active_space.norb": previous["norb"],
                    "pending_occupied_expansion": None,
                    "occupied_expansion_exhausted": True,
                    "suppress_moinp": True,
                },
            )
        # Productive after all -- keep the larger space, clear the hypothesis,
        # and leave the direction available.
        state.pending_occupied_expansion = None

    # E. Converged cleanly but boundary occupations show the space is too small.
    # Checked ahead of C/D since it applies specifically to a converged result.
    if orca.casscf_converged and (occupied_boundary or virtual_boundary):
        if occupied_boundary:
            updates = {
                "active_space.norb": state.active_space.norb + 1,
                "active_space.nel": state.active_space.nel + 2,
                # Remember what to fall back to: this expansion is a
                # hypothesis, and the next attempt decides its fate.
                "pending_occupied_expansion": {
                    "nel": state.active_space.nel,
                    "norb": state.active_space.norb,
                },
            }
            detail = (f"occupied-side boundary NOON(s) {occupied_boundary} near the "
                      "active-space edge (hypothesis -- reverted automatically if the "
                      "added orbital comes back inert)")
        else:
            updates = {"active_space.norb": state.active_space.norb + 1}
            detail = f"virtual-side boundary NOON(s) {virtual_boundary} near the active-space edge"
        # Start the larger space from a fresh guess. Continuing from the
        # converged orbitals of the SMALLER space reproduces that space's
        # solution and pads it with orbitals that do nothing: alch2 (9,10) ->
        # (11,11) this way gained 0.046 mEh and the added orbital converged to
        # 1.99998, so the expansion never happened. The same comparison on
        # acetaldehyde (6,5) -> (8,7) put the continued solution 20 mEh ABOVE
        # the fresh-guess one. Orbital continuity is right when the space keeps
        # its size; a resize needs the guess re-made.
        updates["suppress_moinp"] = True
        return Decision(
            Diagnosis.ACTIVE_SPACE_TOO_SMALL, Action.EXPAND_ACTIVE_SPACE,
            f"{detail} indicate the active space is too small; expanding by 1 orbital. "
            "Starting from a fresh guess rather than the converged .gbw -- continuing from the "
            "smaller space's orbitals reproduces its solution with the new orbital left inert.",
            state_updates=updates,
        )

    # E, root-count sub-check. Same rule, different axis: a converged CASSCF
    # whose highest-numbered requested root for some multiplicity sits very
    # close in energy to the one just below it is probably state-averaging
    # over a near-degenerate manifold it cut off mid-way rather than after.
    # Checked only after the orbital-boundary branch above has had first
    # crack -- if both fire, fix the active space before touching root count,
    # one change per attempt.
    if orca.casscf_converged:
        nroots_gap = _nroots_edge_gap(state.mults, state.nroots, orca.roots_by_mult)
        if nroots_gap is not None:
            mult, gap = nroots_gap
            new_nroots = _bump_nroots_for_mult(state.mults, state.nroots, mult)
            return Decision(
                Diagnosis.NROOTS_TOO_SMALL, Action.EXPAND_NROOTS,
                f"mult {mult}: gap between the top two requested roots is {gap:.3f} eV "
                f"(< {config.NROOTS_EDGE_GAP_EV} eV), likely truncating a near-degenerate "
                f"manifold mid-way; requesting one more root for that multiplicity "
                f"({state.nroots} -> {new_nroots}). Continuing from the same converged "
                ".gbw -- the orbital space hasn't changed size, only how many states are "
                "averaged over it.",
                state_updates={"nroots": new_nroots},
            )

    # D, systematic composition check. Checked after the boundary/root-count
    # sub-checks above (fix size before identity, one change per attempt) but
    # BEFORE the "not converged" gate below -- unlike every other branch of
    # rule D, this one runs on an otherwise clean, fully converged result, not
    # only when something else already looks wrong. See
    # find_element_mismatch()'s docstring: a spurious orbital can sit at a
    # perfectly ordinary mid-window occupation and be invisible to every
    # occupation-based test in this ladder, so the only way to catch it is to
    # read what atom it's actually built from every time, not just when a
    # NOON already looks suspicious. Requires state.expected_active_elements
    # (set from the sidecar, not inferred) and a converged .gbw to rotate
    # from -- both silently skip the check rather than guess.
    if orca.casscf_converged and state.expected_active_elements and state.last_converged_gbw:
        # Weight-based first: it needs only the REQUIRED expected_active_elements,
        # so it runs on every molecule, and summed weight is unambiguous where
        # the dominant row is not (see find_weight_mismatch). The dominant-row
        # form below still runs as a second pass -- it can catch a
        # shell/atom-level problem in an orbital whose overall element weight
        # is fine, but only for molecules that set those optional fields.
        # Four passes, cheapest/strongest evidence first. The first three need
        # no optional sidecar field, so they run on every molecule:
        #   1. element weight  -- vs the REQUIRED expected_active_elements
        #   2. shell character -- derived from the space's own dominant
        #      character, guarded by a strict space-level majority
        #   3. atom geometry   -- orbitals sitting on atoms remote from the
        #      active core, using the .out's own coordinates
        # The dominant-row form last, which only adds anything for molecules
        # that set expected_active_shells / expected_active_atoms.
        swap = find_weight_mismatch(
            orca.noons, orca.orbital_element_weights, orca.orbital_occupations,
            state.expected_active_elements,
        )
        if swap is None:
            swap = find_shell_mismatch(
                orca.noons, orca.orbital_shell_weights, orca.orbital_occupations,
            )
        if swap is None:
            swap = find_remote_atom_orbital(
                orca.noons, orca.orbital_atom_weights, orca.orbital_occupations,
                orca.geometry,
            )
        if swap is None:
            swap = find_element_mismatch(
                orca.noons, orca.orbital_composition, orca.orbital_occupations,
                state.expected_active_elements,
                state.expected_active_shells,
                state.expected_active_atoms,
            )
        if swap:
            wrong_idx, replacement, why = swap
            already = f"rotate_{wrong_idx}_{replacement}"
            if already not in state.actions_tried:
                return Decision(
                    Diagnosis.WRONG_ORBITAL_CHARACTER, Action.ROTATE_ORBITALS,
                    f"composition check: {why}; swapping them and restarting from the last "
                    "converged .gbw.",
                    state_updates={
                        "rotate_pairs": [{"orb1": wrong_idx, "orb2": replacement, "angle": 90}],
                        "moinp_override": _rotation_source_gbw(state),
                    },
                )

    # D. Not converged (or converged wrong) AND a wrong-character orbital is
    # identifiable inside the active space, with a converged .gbw to rotate from.
    #
    # mismatched/candidates used to scan orca.orbital_composition.items()
    # directly -- every MO ORCA printed a Loewdin row for, core through
    # virtual, not just the active window. wrong_idx could land on a core
    # orbital that was never in the active space at all, since nothing here
    # confirmed the index actually fell inside locate_active_window(). Scoped
    # now the same way propose_reallocation/find_element_mismatch already
    # are, including matching the replacement to the same occupied/virtual
    # side as the mismatched orbital -- a 90-degree rotation fully swaps the
    # two orbitals' occupations, so pairing an over-occupied active orbital
    # with an empty external one would badly perturb the electron count
    # rather than just fixing character.
    if bad and orca.orbital_composition and expected_metal and state.last_converged_gbw:
        window = locate_active_window(orca.noons, orca.orbital_occupations)
        lo, hi = config.MULTICONFIG_WINDOW
        mismatched = [
            (idx, orca.orbital_occupations.get(idx, 1.0)) for idx in window
            if orca.orbital_composition.get(idx, ("", "", -1))[0].lower() != expected_metal.lower()
        ]
        for wrong_idx, wrong_occ in sorted(mismatched, key=lambda p: -abs(p[1] - 1.0)):
            over_occupied = wrong_occ >= 1.0
            candidates = [
                idx for idx, (atom, _shell, _atom_idx) in orca.orbital_composition.items()
                if idx not in window
                and atom.lower() == expected_metal.lower()
                and ((orca.orbital_occupations.get(idx, 0.0) > hi) if over_occupied
                     else (orca.orbital_occupations.get(idx, 2.0) < lo))
            ]
            if not candidates:
                continue
            swap_idx = min(candidates, key=lambda other: abs(other - wrong_idx))
            return Decision(
                Diagnosis.WRONG_ORBITAL_CHARACTER, Action.ROTATE_ORBITALS,
                f"orbital {wrong_idx} in the active space has non-{expected_metal} dominant character; "
                f"rotating with orbital {swap_idx} ({expected_metal}), restarting from the last converged .gbw.",
                state_updates={
                    "rotate_pairs": [{"orb1": wrong_idx, "orb2": swap_idx, "angle": 90}],
                    "moinp_override": _rotation_source_gbw(state),
                },
            )

    # C. Not converged. Rule D above has already taken the case where a
    # wrong-character orbital is both identifiable and actionable; anything
    # else that failed to converge is a convergence problem, and belongs here.
    #
    # This was previously guarded by `and not bad`, so a single NOON marginally
    # outside the window diverted the run to D's needs_review stop instead. D
    # cannot act without a metal to compare against, so every organic with a
    # nearly-doubly-occupied sigma or lone pair -- which is most of them --
    # lost access to the convergence-repair rungs entirely and could only stop.
    if not orca.casscf_converged:
        prior_c = state.diagnosis_history.count(Diagnosis.CASSCF_NOT_CONVERGED_CLEAN_ORBITALS.value)
        new_maxrot = _next_maxrot(state.maxrot)
        if prior_c % 2 == 0 and new_maxrot is not None:
            return Decision(
                Diagnosis.CASSCF_NOT_CONVERGED_CLEAN_ORBITALS, Action.REDUCE_MAXROT,
                "CASSCF not converged but active-space occupations look chemically reasonable; "
                f"capping the orbital-rotation step at MaxRot {new_maxrot}.",
                state_updates={"maxrot": new_maxrot},
            )
        new_orbstep = _next_orbstep(state.orbstep)
        return Decision(
            Diagnosis.CASSCF_NOT_CONVERGED_CLEAN_ORBITALS, Action.SWITCH_ORBSTEP,
            f"CASSCF still not converged; switching orbstep to {new_orbstep}.",
            state_updates={"orbstep": new_orbstep},
        )

    # D (re-allocate). A spectator orbital is not merely worth noting: if the
    # active space is carrying an orbital of the wrong character while one of
    # the right character sits just outside the window, the fix is to rotate
    # them. Requires a converged .gbw, since rotation indices from a
    # non-converged wavefunction are not trustworthy (CLAUDE.md rule D).
    if bad and state.last_converged_gbw:
        swap = propose_reallocation(orca.noons, orca.orbital_composition, orca.orbital_occupations)
        if swap:
            spectator, replacement, why = swap
            already = f"rotate_{spectator}_{replacement}"
            if already not in state.actions_tried:
                return Decision(
                    Diagnosis.WRONG_ORBITAL_CHARACTER, Action.ROTATE_ORBITALS,
                    f"re-allocating the active space: {why}; swapping them and restarting "
                    "from the last converged .gbw.",
                    state_updates={
                        "rotate_pairs": [{"orb1": spectator, "orb2": replacement, "angle": 90}],
                        "moinp_override": _rotation_source_gbw(state),
                    },
                )

    # D (stop). Only when a fix is identifiable but cannot be executed -- a
    # re-allocation is available on the evidence, but there is no converged
    # .gbw to rotate from, and rotation indices taken from a non-converged
    # wavefunction are not trustworthy.
    #
    # Deliberately NOT fired merely because a spectator exists. An occupation
    # outside the window says the orbital is weakly correlated, not that it is
    # the wrong orbital; propose_reallocation is what distinguishes the two. If
    # it finds nothing, there is no character problem to report and no reason
    # to halt a converged run -- that case belongs to G, which records the
    # passenger. If a rotation was already tried and the spectator survived,
    # that too belongs to G: the fix was attempted and the result still stands.
    if bad and not state.last_converged_gbw:
        swap = propose_reallocation(orca.noons, orca.orbital_composition, orca.orbital_occupations)
        if swap:
            spectator, replacement, why = swap
            return Decision(
                Diagnosis.WRONG_ORBITAL_CHARACTER, Action.FLAG_NEEDS_REVIEW,
                f"a re-allocation is identifiable ({why}), but no converged .gbw exists to "
                "rotate from; rotation indices from a non-converged wavefunction are not "
                "trustworthy, so not attempting it.",
                stop=True,
            )

    # F. Converged, but literature cross-check flags a discrepancy.
    flags = [n for n in lit_notes if n.severity == "flag"]
    if orca.casscf_converged and flags:
        details = "; ".join(n.message for n in flags)
        return Decision(
            Diagnosis.LITERATURE_DISCREPANCY, Action.FLAG_NEEDS_REVIEW,
            f"converged but disagrees with literature.csv: {details}",
            stop=True,
        )

    # G. Converged, sensible, literature-consistent.
    #
    # `bad` here means only that an orbital sits outside the multi-configurational
    # window while everything else is in order -- it is weakly correlated, a
    # spectator the active space is carrying. That costs a little time and says
    # the space could probably be trimmed, but it does not make the result
    # wrong, and the ladder has no shrink action to offer anyway (rule E only
    # expands). So the run is accepted and the observation recorded, rather than
    # halting a converged calculation over a passenger orbital.
    if orca.casscf_converged:
        if bad:
            return Decision(
                Diagnosis.CONVERGED_CLEAN, Action.MARK_CONVERGED,
                f"CASSCF converged, no literature discrepancy flagged. Note: NOON(s) {bad} lie "
                "outside the multi-configurational window, so the active space is carrying "
                "weakly-correlated orbital(s); the result stands, but a smaller space may give "
                "the same answer more cheaply.",
                stop=True,
            )
        return Decision(
            Diagnosis.CONVERGED_CLEAN, Action.MARK_CONVERGED,
            "CASSCF converged, active-space occupations clean, no literature discrepancy flagged.",
            stop=True,
        )

    # REMOVED (user 2026-08-24): "same diagnosis category recurred 3 times" used
    # to give up here. It fired while real levers were still untried and turned
    # "I stopped looking" into a recorded "not reproducible". A repeated
    # diagnosis means the previous FIX was wrong, which is information about the
    # fix, not about the molecule -- so it is a reason to change the action, not
    # to stop. The attempt budget (max_attempts) is now the only count-based
    # stopping rule; see CLAUDE.md "Exhaust the budget".
    #
    # The recurrence count itself is not computed here any more, since nothing
    # consumed it once the give-up was removed. A session that wants it for
    # CHOOSING the next action can read state.diagnosis_history directly --
    # "this diagnosis has come back N times" argues for a different fix, never
    # for stopping.

    return Decision(
        Diagnosis.UNHANDLED, Action.FLAG_NEEDS_REVIEW,
        "result doesn't clearly match any rule A-G; stopping rather than guessing.",
        stop=True,
    )
