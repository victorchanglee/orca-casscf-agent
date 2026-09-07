"""The loop itself: one cycle per call, per CLAUDE.md steps 1-7."""

from __future__ import annotations

import time
from pathlib import Path

from . import config, literature, molecule_setup, parsing, rendering, resources, site_config, slurm, state
from .decision import Action, Decision, decide
from .logging_utils import log_decision
from .state import MoleculeState, append_note


def attempt_dir(mol_id: str, attempt_no: int) -> Path:
    return config.RUNS_DIR / mol_id / f"attempt_{attempt_no:02d}"


def _cleanup_scratch_files(adir: Path) -> list[str]:
    """Remove ORCA scratch files (config.SCRATCH_GLOBS) left in a failed attempt's dir.

    A normal ORCA exit cleans up after itself; a crash, SLURM kill, or
    non-convergence leaves .tmp/.densities scratch behind, and it doesn't get
    smaller than the wavefunction it came from. Never touches .gbw -- the
    next attempt may still need it as moinp -- or the .out/.inp/.sbatch/
    JOB_FINISHED/job.o*/job.e* that make up the audit trail.
    """
    removed = []
    for pattern in config.SCRATCH_GLOBS:
        for path in adir.glob(pattern):
            path.unlink()
            removed.append(path.name)
    return removed


def _load_or_init(mol_id: str) -> MoleculeState:
    existing = state.load_state(mol_id)
    if existing is not None:
        return existing
    return molecule_setup.init_state(mol_id)


REQUIRED_INPUT_FIELDS = ("nel", "norb", "mults", "nroots", "xyz_filename")


def _build_input_context(mol_id: str, st: MoleculeState, xyz_filename: str) -> dict:
    # Orbital continuity is the default (CLAUDE.md step 2) but it is wrong when
    # the active space changes SIZE. Reading the old orbitals then reproduces
    # the old solution and pads it with orbitals that do nothing:
    #   acetaldehyde (6,5)->(8,7) with MOREAD landed on the (6,5) answer with
    #   two orbitals at exactly 2.000 and 0.000, 20 mEh ABOVE the fresh-guess
    #   solution of the same space.
    #   alch2 (9,10)->(11,11) via rule E gained 0.046 mEh and the added orbital
    #   came out at 1.99998 -- the expansion never took effect at all.
    # So a resize starts from a fresh guess; a same-size change (rotation,
    # keyword or resource tweak) still continues from the converged orbitals,
    # where continuity is what keeps the orbital identity stable.
    moinp = None if st.suppress_moinp else (st.moinp_override or st.last_gbw)
    # ORCA runs FROM the attempt directory, so a project-relative `moinp` path
    # cannot resolve and the run dies in GUESS at zero macro-iterations with
    # "aborting the run" and nothing naming the file. Measured: five jobs lost
    # this way in one batch (sco__s00, scf__s03, clo2__s05, ch2n__s02, beh__s02),
    # each looking like a chemistry failure until the input was read.
    #
    # Absolutise against the project root, and REFUSE at submit time if the file
    # is not there. CLAUDE.md forbids resolving a missing `moinp` by searching
    # for its name -- a wildcard hit can belong to a different molecule and
    # nothing in the name says which system the orbitals describe -- so this
    # raises instead of guessing, turning a burned job into an instant error.
    if moinp:
        moinp = str(Path(moinp) if Path(moinp).is_absolute()
                    else (config.BASE_DIR / moinp))
        if not Path(moinp).exists():
            raise FileNotFoundError(
                "moinp orbitals not found: %s\nRefusing to submit: without this file ORCA "
                "aborts in GUESS, and locating a replacement by filename risks reading a "
                "DIFFERENT molecule's orbitals (CLAUDE.md). Point last_gbw/moinp_override at "
                "the run the orbitals actually came from." % moinp)
    # S241. `rotate_pairs` entries MUST be mappings with orb1/orb2. The template
    # writes `{{ pair.orb1 }},{{ pair.orb2 }},...` and the Jinja environment uses
    # non-strict Undefined on purpose (see rendering._env), so a list-of-lists --
    # the obvious shape to hand-write, and the one decision.py does NOT produce --
    # renders as `rotate {,,90} end` with the indices SILENTLY MISSING. That is a
    # no-op rotation inside an input that otherwise looks correct, and it would
    # spend an attempt from an 8-attempt budget proving nothing. Caught once on
    # sco__s00 attempt 3 by diffing the rendered input before the job started;
    # this raises instead of relying on that diff being done every time.
    for i, pair in enumerate(st.rotate_pairs or []):
        if not isinstance(pair, dict) or pair.get("orb1") is None or pair.get("orb2") is None:
            raise ValueError(
                "rotate_pairs[%d] = %r is not a {'orb1': i, 'orb2': j, 'angle': a} mapping. "
                "The template renders missing keys as empty strings, so this would have been "
                "submitted as a rotation with no orbital indices." % (i, pair))

    ctx = {
        "rel_method": st.rel_method,
        "basis": st.basis,
        "extra_convergence_keywords": st.extra_convergence_keywords,
        "moinp_gbw": moinp,
        "nprocs": st.nprocs,
        "maxcore_mb": st.maxcore_mb,
        "rotate_pairs": st.rotate_pairs,
        "extra_casscf_lines": st.extra_casscf_lines,
        "extra_input_blocks": st.extra_input_blocks,
        "nel": st.active_space.nel,
        "norb": st.active_space.norb,
        "mults": st.mults,
        "nroots": st.nroots,
        "irreps": st.irreps,
        "casscf_maxiter": st.casscf_maxiter,
        "maxrot": st.maxrot,
        "orbstep": st.orbstep,
        "scf_maxiter": st.scf_maxiter,
        "charge": st.charge,
        "mult_ground": st.mult_ground,
        "xyz_filename": xyz_filename,
        "do_nevpt2": st.do_nevpt2,
        "nevpt2_keyword": st.nevpt2_keyword,
        "do_soc": st.do_soc,
        "do_ssc": st.do_ssc,
        "do_gtensor": st.do_gtensor,
        "do_dtensor": st.do_dtensor,
    }
    missing = [k for k in REQUIRED_INPUT_FIELDS if ctx.get(k) is None]
    if missing:
        raise ValueError(f"{mol_id}: state is missing required render field(s): {missing}")

    # Drop Nones so the templates' bare `{% if x %}` checks and
    # `| default(...)` filters fall back to their built-in behavior.
    return {k: v for k, v in ctx.items() if v is not None}


def _build_sbatch_context(mol_id: str, st: MoleculeState, input_file: str, output_file: str) -> dict:
    ctx = {
        "account": site_config.account(),
        "partition": st.partition or site_config.default_partition(),
        "orca_bin": site_config.orca_bin(),
        "module_load_lines": site_config.module_load_lines(),
        "walltime": st.walltime,
        "nprocs": st.nprocs,
        "mem": st.mem,
        "job_name": mol_id,
        "input_file": input_file,
        "output_file": output_file,
    }
    return {k: v for k, v in ctx.items() if v is not None}


def _describe_action(decision: Decision) -> str:
    u = decision.state_updates
    if decision.action == Action.ADD_SLOWCONV:
        return "slowconv"
    if decision.action == Action.ADD_SOSCF_RAISE_MAXITER:
        return "slowconv+soscf"
    if decision.action == Action.REDUCE_MAXROT:
        return f"reduce_maxrot_{u.get('maxrot')}"
    if decision.action == Action.SWITCH_ORBSTEP:
        return f"orbstep_{u.get('orbstep')}"
    if decision.action == Action.ROTATE_ORBITALS:
        pair = u["rotate_pairs"][0]
        return f"rotate_{pair['orb1']}_{pair['orb2']}"
    if decision.action == Action.EXPAND_ACTIVE_SPACE:
        return f"expand_norb_{u.get('active_space.norb')}"
    if decision.action == Action.REVERT_ACTIVE_SPACE:
        return f"revert_norb_{u.get('active_space.norb')}"
    if decision.action == Action.EXPAND_NROOTS:
        return f"expand_nroots_{u.get('nroots')}"
    if decision.action == Action.RESUBMIT_INCREASE_RESOURCES:
        return "bump_resources"
    if decision.action == Action.FLAG_NEEDS_REVIEW:
        return "needs_review"
    if decision.action == Action.MARK_CONVERGED:
        return "converged"
    return decision.action.value


def _apply_state_updates(st: MoleculeState, updates: dict) -> None:
    for key, value in updates.items():
        if key == "active_space.norb":
            st.active_space.norb = value
        elif key == "active_space.nel":
            st.active_space.nel = value
        elif key == "_bump_resources":
            if value == "mem":
                st.mem = resources.bump_mem(st.mem or "64G")
            elif value == "time":
                st.walltime = resources.bump_walltime(
                    st.walltime or "48:00:00", max_walltime=site_config.max_auto_walltime()
                )
                # Each partition accepts walltimes only up to its own cap
                # (see site/config.json), so a bump that crosses a cap --
                # e.g. 1h on `debug` -> 3h -- must move partition too, or the
                # resubmission is rejected at sbatch time. Only retarget
                # auto-selected partitions; an explicitly set priority/buyin
                # partition is the user's choice to keep.
                if st.partition in (None, *site_config.auto_select_partition_names()):
                    st.partition = resources.partition_for_walltime(
                        st.walltime, site_config.auto_select_bands()
                    )
            # "none": transient failure, resubmit identically
        elif hasattr(st, key):
            setattr(st, key, value)
        else:
            append_note(st, f"[unhandled state update key: {key}={value!r}]")


def _submit_new_attempt(mol_id: str, st: MoleculeState) -> MoleculeState:
    """Render + submit the next attempt for mol_id. Caller must already have
    checked status == 'running' and current_job_id is unset (nothing in
    flight) -- shared by run_cycle (blocking, single molecule) and
    run_until_done_concurrent (many molecules, non-blocking poll) so the
    submission logic exists in exactly one place.
    """
    attempt_no = st.attempt + 1
    adir = attempt_dir(mol_id, attempt_no)
    adir.mkdir(parents=True, exist_ok=True)

    xyz_src = molecule_setup.xyz_path(mol_id)
    xyz_dst = adir / xyz_src.name
    xyz_dst.write_text(xyz_src.read_text())

    input_file = f"{mol_id}.inp"
    output_file = f"{mol_id}.out"
    sbatch_file = f"{mol_id}.sbatch"

    rendering.render_to_file(config.INPUT_TEMPLATE, _build_input_context(mol_id, st, xyz_dst.name), adir / input_file)
    rendering.render_to_file(config.SBATCH_TEMPLATE, _build_sbatch_context(mol_id, st, input_file, output_file), adir / sbatch_file)

    # moinp_override, rotate_pairs and suppress_moinp only apply to the
    # attempt they were set for — re-applying a rotation to an
    # already-rotated .gbw would swap the orbitals back, and once the
    # resized space has converged its own orbitals are the right ones to
    # continue from.
    st.moinp_override = None
    st.rotate_pairs = None
    st.suppress_moinp = False

    job_id = slurm.submit_job(adir, sbatch_file)
    st.current_job_id = job_id
    st.attempt = attempt_no
    state.save_state(st)
    return st


def run_cycle(mol_id: str, poll_interval: int = config.POLL_INTERVAL_SECONDS) -> MoleculeState:
    raise AutoModeDisabled(
        "Autonomous mode is disabled: this project is Claude-driven, so the "
        "programmatic ladder in decision.py does not choose what happens next. "
        "Use the submit -> wait -> read -> decide -> record loop instead:\n"
        "  python submit_attempt.py --mol-id <mol_id>\n"
        "  python -m casscf_agent wait --mol-id <mol_id>\n"
        "  then read the .out, apply CLAUDE.md's ladder yourself grounded in "
        "literature.csv and the ORCA manual, write state.json, and append your "
        "reasoning to runs/<mol_id>/verdict.md.\n"
        "record_attempt(..., apply_ladder=True) still exists for a deliberate, "
        "supervised comparison run, but is not reachable from the CLI."
    )
    st = _load_or_init(mol_id)
    if st.status != "running":
        return st

    # Re-attach if current_job_id is already set: a previous process died
    # after submitting (session crash). The attempt is already in flight or
    # finished — wait on it instead of submitting a duplicate.
    if not st.current_job_id:
        st = _submit_new_attempt(mol_id, st)

    attempt_no = st.attempt
    adir = attempt_dir(mol_id, attempt_no)
    sacct_state = slurm.wait_for_job(st.current_job_id, poll_interval, work_dir=adir)
    return record_attempt(mol_id, attempt_no, sacct_state, st)


class AutoModeDisabled(RuntimeError):
    """Raised when something tries to let decision.py drive the run."""


def record_attempt(
    mol_id: str,
    attempt_no: int | None = None,
    sacct_state: str | None = None,
    st: MoleculeState | None = None,
    apply_ladder: bool = False,
) -> MoleculeState:
    """Step 5-7 for a finished attempt: parse, decide, update state, log.

    apply_ladder defaults to FALSE: this project is Claude-driven, so the
    programmatic ladder in decision.py does not get to choose what happens
    next. With it false this records only FACTS -- the parsed result,
    last_gbw / last_converged_gbw / best_converged_*, the energy and
    active-space history, scratch cleanup -- leaves status "running", makes
    no change to the active space, roots or keywords, and writes NO
    verdict.md entry, because the entry belongs to the session that actually
    made the call and states its own reasoning.

    The ladder is still evaluated and returned as ADVICE on the result
    object's notes, so a session can see what it would have done and agree
    or overrule, per CLAUDE.md.

    Passing apply_ladder=True restores the old autonomous behaviour and is
    only for a deliberate, supervised comparison run -- it is not reachable
    from the CLI.

    Either way this persists the outcome. Skipping it entirely would leave
    the attempt looking like it is still in flight: status "running" with a
    stale current_job_id, and last_gbw never set, which loses orbital
    continuity for the next attempt.

    Safe to call on an attempt whose job has already finished; it re-reads
    the .out from disk rather than assuming anything is still in flight.
    """
    st = st or _load_or_init(mol_id)
    attempt_no = attempt_no if attempt_no is not None else st.attempt
    adir = attempt_dir(mol_id, attempt_no)
    output_file = f"{mol_id}.out"
    if sacct_state is None and st.current_job_id:
        try:
            sacct_state = slurm.sacct_state(st.current_job_id)
        except slurm.SlurmError:
            sacct_state = None

    # Parse the output even on SLURM-reported failure: a FAILED state with
    # an ORCA error termination in the .out is an input/program problem,
    # which decide() must distinguish from a resource problem.
    orca_result = None
    out_path = adir / output_file
    if out_path.exists():
        orca_result = parsing.parse_orca_output(out_path)

    gbw_path = adir / f"{mol_id}.gbw"
    if gbw_path.exists():
        st.last_gbw = str(gbw_path.resolve())
        if orca_result and orca_result.casscf_converged:
            st.last_converged_gbw = str(gbw_path.resolve())

            # Track the best (lowest-energy) converged attempt AT THIS
            # active-space size, separately from "most recent" -- see
            # MoleculeState.best_converged_gbw. Resizing invalidates the
            # comparison (a bigger space is essentially always lower), so a
            # size change starts the tracking over rather than comparing
            # across sizes.
            if orca_result.state_energies:
                ground_energy = min(orca_result.state_energies)
                current_space = st.active_space.to_dict()
                if st.best_converged_active_space != current_space:
                    st.best_converged_gbw = str(gbw_path.resolve())
                    st.best_converged_energy = ground_energy
                    st.best_converged_active_space = current_space
                elif st.best_converged_energy is None or ground_energy < st.best_converged_energy:
                    st.best_converged_gbw = str(gbw_path.resolve())
                    st.best_converged_energy = ground_energy

    # A crash, SLURM kill, or non-convergence leaves ORCA's .tmp/.densities
    # scratch behind (a clean exit removes its own); clear it out of this
    # attempt's directory now rather than letting it accumulate across
    # attempts. .gbw is untouched -- last_gbw above may still point at it.
    run_failed = bool(
        (sacct_state and slurm.is_slurm_failure(sacct_state))
        or (orca_result and (
            orca_result.error_termination
            or orca_result.scf_converged is False
            or orca_result.casscf_converged is False
        ))
    )
    if run_failed:
        removed = _cleanup_scratch_files(adir)
        if removed:
            append_note(
                st,
                f"attempt {attempt_no}: removed {len(removed)} ORCA scratch file(s) "
                f"after failed run ({', '.join(sorted(removed))}).",
            )

    # Rule F. Previously gated on st.metal_center, which silently disabled the
    # cross-check for every non-metal: find_comparable() keys on
    # metal_center -> d_electron_count -> ligand_set, and an organic has none of
    # them. The whole QUEST sweep ran with rule F dormant -- eight molecules
    # reached "converged" straight from G with no literature check whatsoever.
    #
    # grounded_in is the comparison set for those: the entry_ids the sidecar
    # cited for the initial active space. Preferred over the metal query even
    # when a metal IS present, because it checks the result against the rows
    # the agent itself called analogous rather than against a generic
    # similarity match.
    lit_notes = []
    if orca_result and orca_result.casscf_converged and st.mult_ground is not None:
        records = literature.load_literature()
        missing_ids: list[str] = []
        if st.grounded_in:
            comparable, missing_ids = literature.find_cited(records, st.grounded_in)
        elif st.metal_center:
            comparable = literature.find_comparable(
                records, st.metal_center, st.d_electron_count, st.ligand_keywords
            )
        else:
            comparable = []
        # Prefer NEVPT2-corrected energies over bare CASSCF for this
        # comparison specifically: literature.csv's low_lying_states_eV
        # values are themselves post-CASSCF (experimental, CASPT2, NEVPT2,
        # ...) in the overwhelming majority of citations, so the more
        # accurate number is the fairer one to check against. state_energies
        # (CASSCF-level) stays the ladder's own internal signal -- NOON
        # boundary checks, best_converged_gbw, _energy_diverging -- since
        # those concern the CASSCF wavefunction itself and NEVPT2 has no
        # "convergence" of its own to track.
        energies_for_lit_check = orca_result.nevpt2_state_energies or orca_result.state_energies
        rel_energies_eV = None
        if energies_for_lit_check:
            e0 = min(energies_for_lit_check)
            rel_energies_eV = [(e - e0) * config.HARTREE_TO_EV for e in energies_for_lit_check]
        lit_notes = literature.cross_check(
            st.active_space.norb, st.mult_ground, comparable,
            computed_rel_energies_eV=rel_energies_eV,
            soc_enabled=st.do_soc,
            ssc_enabled=st.do_ssc,
        )
        # A cited row that no longer exists is a broken grounding, not a
        # missing nicety: the space was justified by something unverifiable.
        for eid in missing_ids:
            lit_notes.append(literature.CrossCheckNote(
                "flag", f"grounded_in cites {eid}, which is not in literature.csv "
                        "-- the active space's stated grounding cannot be verified."))
        if not st.grounded_in and not st.metal_center:
            if st.grounding_type == "chemical_intuition":
                lit_notes.append(literature.CrossCheckNote(
                    "info", "CHEMICAL-INTUITION ACTIVE SPACE (no literature.csv citation, "
                            "user override 2026-08-08) -- no literature cross-check performed. "
                            "This result rests on judgment, not a citable precedent."))
            else:
                lit_notes.append(literature.CrossCheckNote(
                    "info", "No literature cross-check performed: the sidecar cites no "
                            "grounded_in entry_ids and no metal_center is set."))

    decision = decide(st, sacct_state, orca_result, lit_notes, st.metal_center)

    st.diagnosis_history.append(decision.diagnosis.value)
    # Only a converged attempt's energies are a trustworthy data point for
    # _energy_diverging -- a non-converged CASSCF's "energies" can be a
    # partial/garbage read from an iteration that never settled (seen on
    # beh attempt 3: casscf_not_converged_clean_orbitals still produced a
    # ground energy 0.07 Ha above its neighbors, feeding the divergence
    # check a swing that was never real). active_space_history records the
    # (orbital space, nroots) THIS attempt actually ran at (before
    # decision.state_updates, applied below, changes st.active_space/nroots
    # for the next one) so the check can compare only within a run of
    # attempts with an unchanged setup.
    #
    # nroots is part of that key, not just nel/norb: a wider SA-CASSCF root
    # window is a real resize of what's being optimized -- the orbitals now
    # compromise across more states -- and the ground state's own energy can
    # legitimately drift upward as roots are added, the same reasoning that
    # already justified excluding norb/nel resizes. Seen for real: beryllium
    # requested one more root three attempts running (rule E's root-count
    # sub-check, widened this session) at a fixed (4,7) orbital space, and
    # each addition nudged the ground energy up (-14.6115 -> -14.6100 ->
    # -14.5973) -- a real, expected side effect of averaging over more
    # states, not chemistry going wrong, but scoping only on nel/norb still
    # read it as divergence.
    if orca_result and orca_result.casscf_converged and orca_result.state_energies:
        st.energy_history.append(orca_result.state_energies)
        st.active_space_history.append({**st.active_space.to_dict(), "nroots": st.nroots})
    for note in lit_notes:
        if note.severity == "flag":
            append_note(st, f"literature: {note.message}")
        elif "CHEMICAL-INTUITION" in note.message:
            # Always persisted, unlike other "info" notes -- this is the
            # disclosure the user's 2026-08-08 override requires to be
            # visible wherever the molecule's result is reported, not just
            # inferable from an absent grounded_in list.
            append_note(st, f"literature: {note.message}")

    if not apply_ladder:
        # Claude-driven: record the facts, keep the ladder's view as advice
        # only, and change nothing the session is supposed to decide. Status
        # stays "running" so the molecule is visibly awaiting a call; no
        # verdict.md entry is written, because the entry belongs to whoever
        # actually decides and must carry their reasoning.
        st.diagnosis_history.append(f"observed:{decision.diagnosis.value}")
        append_note(
            st,
            f"attempt {attempt_no} ({sacct_state}): recorded, awaiting session decision. "
            f"Ladder ADVICE (not applied) -- {decision.diagnosis.value} / "
            f"{decision.action.value}: {decision.reasoning}",
        )
        st.current_job_id = None
        state.save_state(st)
        return st

    st.diagnosis_history.append(decision.diagnosis.value)
    st.actions_tried.append(_describe_action(decision))
    append_note(st, f"attempt {attempt_no} ({sacct_state}): {decision.reasoning}")

    _apply_state_updates(st, decision.state_updates)

    if decision.action == Action.MARK_CONVERGED:
        st.status = "converged"
    elif decision.action == Action.FLAG_NEEDS_REVIEW:
        st.status = "needs_review"
    else:
        st.status = "running"

    st.current_job_id = None
    state.save_state(st)
    log_decision(mol_id, attempt_no, decision.diagnosis.value, decision.action.value, decision.reasoning)
    return st


def run_all_once(poll_interval: int = config.POLL_INTERVAL_SECONDS) -> dict[str, MoleculeState]:
    """One cycle for every mol_id that's running (or new), sequentially."""
    raise AutoModeDisabled(
        "Autonomous mode is disabled: this project is Claude-driven, so the "
        "programmatic ladder in decision.py does not choose what happens next. "
        "Use the submit -> wait -> read -> decide -> record loop instead:\n"
        "  python submit_attempt.py --mol-id <mol_id>\n"
        "  python -m casscf_agent wait --mol-id <mol_id>\n"
        "  then read the .out, apply CLAUDE.md's ladder yourself grounded in "
        "literature.csv and the ORCA manual, write state.json, and append your "
        "reasoning to runs/<mol_id>/verdict.md.\n"
        "record_attempt(..., apply_ladder=True) still exists for a deliberate, "
        "supervised comparison run, but is not reachable from the CLI."
    )
    mol_ids = state.discover_molecules()
    results = {}
    for mol_id in mol_ids:
        st = state.load_state(mol_id)
        if st is not None and st.status != "running":
            continue
        try:
            results[mol_id] = run_cycle(mol_id, poll_interval)
        except molecule_setup.MoleculeSetupError as e:
            # e.g. missing metadata sidecar — skip this molecule so one
            # unconfigured .xyz doesn't block the whole sweep.
            print(f"skipping {mol_id}: {e}")
    return results


def run_until_done(poll_interval: int = config.POLL_INTERVAL_SECONDS) -> dict[str, MoleculeState]:
    """Repeatedly sweep all molecules until none are left with status running."""
    raise AutoModeDisabled(
        "Autonomous mode is disabled: this project is Claude-driven, so the "
        "programmatic ladder in decision.py does not choose what happens next. "
        "Use the submit -> wait -> read -> decide -> record loop instead:\n"
        "  python submit_attempt.py --mol-id <mol_id>\n"
        "  python -m casscf_agent wait --mol-id <mol_id>\n"
        "  then read the .out, apply CLAUDE.md's ladder yourself grounded in "
        "literature.csv and the ORCA manual, write state.json, and append your "
        "reasoning to runs/<mol_id>/verdict.md.\n"
        "record_attempt(..., apply_ladder=True) still exists for a deliberate, "
        "supervised comparison run, but is not reachable from the CLI."
    )
    while True:
        results = run_all_once(poll_interval)
        still_running = [mid for mid, st in results.items() if st.status == "running"]
        if not still_running:
            return {mid: state.load_state(mid) for mid in state.discover_molecules()}


def run_until_done_concurrent(
    max_concurrent: int = config.MAX_CONCURRENT_JOBS,
    poll_interval: int = config.POLL_INTERVAL_SECONDS,
) -> dict[str, MoleculeState]:
    """Drive every molecule to a terminal status, keeping up to
    max_concurrent SLURM jobs in flight across DIFFERENT molecules at once.

    run_until_done processes molecules strictly one at a time — submit,
    block on slurm.wait_for_job, decide, repeat — so only one SLURM job is
    ever in flight for the whole 94-molecule sweep, even though CLAUDE.md's
    "one attempt in flight at a time" rule (step 1) is scoped to a single
    molecule, not across molecules. This interleaves them instead: each pass
    tops up the in-flight pool from molecules that are status == 'running'
    with nothing currently submitted, then does one non-blocking poll sweep
    (slurm.poll_job_once) recording whatever finished via record_attempt and
    freeing its slot for the next attempt — of that molecule or another one.
    A molecule that fails MoleculeSetupError is skipped for the rest of this
    call, same as run_all_once.

    max_concurrent should stay comfortably under the site's QOS ceilings
    (site/config.json partition notes) — it's how many of this sweep's own
    jobs to keep queued/running at once, not a substitute for those caps.
    """
    raise AutoModeDisabled(
        "Autonomous mode is disabled: this project is Claude-driven, so the "
        "programmatic ladder in decision.py does not choose what happens next. "
        "Use the submit -> wait -> read -> decide -> record loop instead:\n"
        "  python submit_attempt.py --mol-id <mol_id>\n"
        "  python -m casscf_agent wait --mol-id <mol_id>\n"
        "  then read the .out, apply CLAUDE.md's ladder yourself grounded in "
        "literature.csv and the ORCA manual, write state.json, and append your "
        "reasoning to runs/<mol_id>/verdict.md.\n"
        "record_attempt(..., apply_ladder=True) still exists for a deliberate, "
        "supervised comparison run, but is not reachable from the CLI."
    )
    mol_ids = state.discover_molecules()
    in_flight: dict[str, MoleculeState] = {}
    last_queue_check: dict[str, float] = {}
    broken: set[str] = set()

    def refill() -> None:
        for mol_id in mol_ids:
            if len(in_flight) >= max_concurrent:
                return
            if mol_id in in_flight or mol_id in broken:
                continue
            st = _load_or_init(mol_id)
            if st.status != "running":
                continue
            if not st.current_job_id:
                try:
                    st = _submit_new_attempt(mol_id, st)
                except molecule_setup.MoleculeSetupError as e:
                    print(f"skipping {mol_id}: {e}")
                    broken.add(mol_id)
                    continue
            in_flight[mol_id] = st
            # Starts the squeue-fallback clock now, not at 0 -- else the very
            # first poll pass after submission would immediately hit squeue
            # for every job just added, before any could plausibly be done.
            last_queue_check[mol_id] = time.monotonic()

    refill()
    while in_flight:
        now = time.monotonic()
        finished = []
        for mol_id, st in in_flight.items():
            adir = attempt_dir(mol_id, st.attempt)
            check_queue = (now - last_queue_check.get(mol_id, 0.0)) >= poll_interval
            done_state = slurm.poll_job_once(st.current_job_id, adir, check_queue)
            if check_queue:
                last_queue_check[mol_id] = now
            if done_state is not None:
                record_attempt(mol_id, st.attempt, done_state, st)
                finished.append(mol_id)
        for mol_id in finished:
            del in_flight[mol_id]
        if finished:
            refill()
        if in_flight:
            time.sleep(slurm.SENTINEL_POLL_SECONDS)

    return {mid: state.load_state(mid) for mid in mol_ids}
