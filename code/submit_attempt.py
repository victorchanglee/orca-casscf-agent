"""Submit one CASSCF attempt without auto-deciding the next step.

This is the submit half of orchestrator.run_cycle, split out so the driving
Claude session keeps decision authority: it renders + submits the current
state, records the job id, and stops. The session then waits on the
JOB_FINISHED sentinel (python -m casscf_agent wait ...), parses the output,
and decides the next active-space / keyword move itself — grounding the
choice in the databases and the ORCA manual per CLAUDE.md, rather than the
programmatic ladder in decision.py.

Usage:
    python submit_attempt.py --mol-id <mol_id>
"""

from __future__ import annotations

import argparse

from casscf_agent import config, molecule_setup, rendering, slurm, state
from casscf_agent.orchestrator import (
    _build_input_context,
    _build_sbatch_context,
    _load_or_init,
    attempt_dir,
)


def submit_attempt(mol_id: str) -> None:
    st = _load_or_init(mol_id)
    if st.status != "running":
        print(f"{mol_id}: status={st.status}, nothing to submit")
        return
    if st.current_job_id:
        print(f"{mol_id}: attempt {st.attempt} already in flight (job {st.current_job_id})")
        return

    attempt_no = st.attempt + 1
    adir = attempt_dir(mol_id, attempt_no)
    # Never write a new run into a directory still holding a previous one's
    # scratch. ORCA picks up leftover .gbw/.densities and says so only as
    # "WARNING: Old DensityContainer found on disk!" among dozens of warnings --
    # measured on methylenecyclopropene__s00, whose CASSCF came back 9.9 Eh
    # ABOVE HF on a correctly realised space with sound guess orbitals.
    #
    # This bites whenever state.json is reset (an infrastructure fix, a
    # corrected control), because attempt numbering restarts at 1 and lands back
    # on an existing attempt_01. The stale run is archived rather than deleted:
    # it may be the only copy of a converged wavefunction (see S44a, where an
    # overwritten .gbw turned out to be unrecoverable).
    if adir.exists() and any(adir.glob("*.gbw")):
        import time as _t
        keep = adir.with_name(adir.name + "_stale_%d" % int(_t.time()))
        adir.rename(keep)
        print(f"{mol_id}: archived a previous run in {adir.name} -> {keep.name} "
              f"(stale ORCA scratch would contaminate the new one)")
    adir.mkdir(parents=True, exist_ok=True)

    xyz_src = molecule_setup.xyz_path(mol_id)
    xyz_dst = adir / xyz_src.name
    xyz_dst.write_text(xyz_src.read_text())

    input_file = f"{mol_id}.inp"
    output_file = f"{mol_id}.out"
    sbatch_file = f"{mol_id}.sbatch"

    rendering.render_to_file(
        config.INPUT_TEMPLATE, _build_input_context(mol_id, st, xyz_dst.name), adir / input_file
    )
    rendering.render_to_file(
        config.SBATCH_TEMPLATE,
        _build_sbatch_context(mol_id, st, input_file, output_file),
        adir / sbatch_file,
    )

    # One-shot fields only apply to the attempt they were set for. Missing
    # suppress_moinp here left it sticky: an expansion set it, and every later
    # attempt silently rendered without MOREAD. That reached acrolein attempt 5,
    # where a rule-D rotation whose indices came from the previous attempt's
    # converged CASSCF orbitals was applied to a fresh SCF guess instead.
    st.moinp_override = None
    st.rotate_pairs = None
    st.suppress_moinp = False

    job_id = slurm.submit_job(adir, sbatch_file)
    st.current_job_id = job_id
    st.attempt = attempt_no
    state.save_state(st)

    print(f"{mol_id}: submitted attempt {attempt_no} as job {job_id}")
    print(f"  dir:   {adir}")
    print(f"  input: {adir / input_file}")
    print(f"  space: ({st.active_space.nel},{st.active_space.norb}) mults={st.mults} nroots={st.nroots}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="submit_attempt")
    parser.add_argument("--mol-id", required=True)
    args = parser.parse_args(argv)
    submit_attempt(args.mol_id)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
