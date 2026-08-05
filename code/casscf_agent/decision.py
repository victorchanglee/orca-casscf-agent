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


class Action(str, Enum):
    RESUBMIT_INCREASE_RESOURCES = "resubmit_increase_resources"
    ADD_SLOWCONV = "add_slowconv"
    ADD_SOSCF_RAISE_MAXITER = "add_soscf_raise_maxiter"
    REDUCE_MAXROT = "reduce_maxrot"
    SWITCH_ORBSTEP = "switch_orbstep"
    ROTATE_ORBITALS = "rotate_orbitals"
    EXPAND_ACTIVE_SPACE = "expand_active_space"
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

    NOONs arrive energy-ordered, so noons[0] is the lowest active orbital and
    noons[-1] the highest. An edge orbital still far from its integer limit
    means the window is clipping correlation and should grow on that side; an
    edge already at 2.0 or 0.0 means the window has reached the end of the
    correlated manifold and growing it only adds inert orbitals.

    This deliberately does NOT use config.BOUNDARY_LOW/BOUNDARY_HIGH, which
    test for edge orbitals that are *weakly* correlating -- the opposite
    signal. See the note in config.py for the four-molecule comparison that
    showed the band test firing only where expansion was harmful.
    """
    if not noons:
        return [], []
    occupied_side = [noons[0]] if noons[0] < config.EDGE_OCCUPIED_MIN else []
    virtual_side = [noons[-1]] if noons[-1] > config.EDGE_VIRTUAL_MAX else []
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
        if not block or (n - 1) not in block or (n - 2) not in block:
            continue
        gap = block[n - 1] - block[n - 2]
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


def _energy_diverging(energy_history: list[list[float]]) -> bool:
    if len(energy_history) < 3:
        return False
    grounds = [min(e) for e in energy_history[-3:] if e]
    if len(grounds) < 3:
        return False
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
        if composition.get(mo, ("", ""))[1] == dominant:
            continue  # right character already; a rotation would not help
        over_occupied = noon >= 2.0 - tol
        candidates = [
            other for other in occupations
            if other not in window
            and composition.get(other, ("", ""))[1] == dominant
            and ((occupations[other] > hi) if over_occupied else (occupations[other] < lo))
        ]
        if not candidates:
            continue
        # Nearest to the active window: the least disruptive swap that still
        # brings in the right character.
        replacement = min(candidates, key=lambda other: abs(other - mo))
        spec_el, spec_sh = composition.get(mo, ("?", "?"))
        rep_el, rep_sh = composition.get(replacement, ("?", "?"))
        why = (
            f"MO {mo} ({spec_el} {spec_sh}, NOON {noon:.3f}) is pinned at "
            f"{'full' if over_occupied else 'zero'} occupancy and is not the "
            f"{dominant} character the rest of the active space is built from; "
            f"MO {replacement} ({rep_el} {rep_sh}, occ {occupations[replacement]:.3f}) "
            f"is {dominant} and sits just outside the window"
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
    lit_notes = lit_notes or []

    # Give-up conditions checked first — they override the ladder.
    if state.attempt >= state.max_attempts:
        return Decision(
            Diagnosis.GIVE_UP, Action.FLAG_NEEDS_REVIEW,
            f"attempt {state.attempt} reached max_attempts {state.max_attempts}.",
            stop=True,
        )
    if _energy_diverging(state.energy_history):
        return Decision(
            Diagnosis.GIVE_UP, Action.FLAG_NEEDS_REVIEW,
            "energy is diverging/oscillating across recent attempts rather than improving.",
            stop=True,
        )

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

    same_category_recurrences = state.diagnosis_history.count(
        state.diagnosis_history[-1] if state.diagnosis_history else ""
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

    # E. Converged cleanly but boundary occupations show the space is too small.
    # Checked ahead of C/D since it applies specifically to a converged result.
    if orca.casscf_converged and (occupied_boundary or virtual_boundary):
        if occupied_boundary:
            updates = {
                "active_space.norb": state.active_space.norb + 1,
                "active_space.nel": state.active_space.nel + 2,
            }
            detail = f"occupied-side boundary NOON(s) {occupied_boundary} near the active-space edge"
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

    # D. Not converged (or converged wrong) AND a wrong-character orbital is
    # identifiable inside the active space, with a converged .gbw to rotate from.
    if bad and orca.orbital_composition and expected_metal and state.last_converged_gbw:
        mismatched = [
            idx for idx, (atom, _shell) in orca.orbital_composition.items()
            if atom.lower() != expected_metal.lower()
        ]
        if mismatched:
            wrong_idx = mismatched[0]
            candidates = [
                idx for idx, (atom, _shell) in orca.orbital_composition.items()
                if atom.lower() == expected_metal.lower() and idx not in mismatched
            ]
            if candidates:
                swap_idx = candidates[0]
                return Decision(
                    Diagnosis.WRONG_ORBITAL_CHARACTER, Action.ROTATE_ORBITALS,
                    f"orbital {wrong_idx} in the active space has non-{expected_metal} dominant character; "
                    f"rotating with orbital {swap_idx} ({expected_metal}), restarting from the last converged .gbw.",
                    state_updates={
                        "rotate_pairs": [{"orb1": wrong_idx, "orb2": swap_idx, "angle": 90}],
                        "moinp_override": state.last_converged_gbw,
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
                        "moinp_override": state.last_converged_gbw,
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

    # Same diagnosis recurring 3x regardless of category, per give-up conditions.
    if same_category_recurrences >= 3:
        return Decision(
            Diagnosis.GIVE_UP, Action.FLAG_NEEDS_REVIEW,
            "same diagnosis category has recurred 3 times with different fixes and none helped.",
            stop=True,
        )

    return Decision(
        Diagnosis.UNHANDLED, Action.FLAG_NEEDS_REVIEW,
        "result doesn't clearly match any rule A-G; stopping rather than guessing.",
        stop=True,
    )
