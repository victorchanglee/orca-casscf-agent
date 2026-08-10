"""CLI entry point.

Usage:
    python -m casscf_agent propose --mol-id <mol_id> # literature evidence for the initial active space
    python -m casscf_agent run --mol-id <mol_id>     # one cycle, one molecule
    python -m casscf_agent run-all                   # one cycle each, all running molecules, one job at a time
    python -m casscf_agent loop                      # drive every molecule to a terminal status, up to
                                                       #   --max-concurrent SLURM jobs in flight at once
    python -m casscf_agent wait --mol-id <mol_id>    # block until the in-flight job finishes

`wait` is the notification hook for an interactive agent: launch it as a
background task, and when the process exits (the job's JOB_FINISHED sentinel
appeared, or SLURM killed the job) the harness re-invokes the agent, which
then analyzes the printed .out path.
"""

from __future__ import annotations

import argparse
import sys

from . import config, propose as propose_mod, slurm, state
from .orchestrator import attempt_dir, run_all_once, run_cycle, run_until_done, run_until_done_concurrent


def _wait(mol_id: str, poll_interval: int) -> int:
    st = state.load_state(mol_id)
    if st is None:
        print(f"{mol_id}: no state.json — nothing to wait for")
        return 1
    if not st.current_job_id:
        print(f"{mol_id}: no job in flight (status={st.status}, attempt={st.attempt})")
        return 0
    adir = attempt_dir(mol_id, st.attempt)
    final_state = slurm.wait_for_job(st.current_job_id, poll_interval, work_dir=adir)
    print(f"{mol_id}: job {st.current_job_id} finished, SLURM state {final_state}")
    print(f"output: {adir / (mol_id + '.out')}")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="casscf_agent")
    parser.add_argument("--poll-interval", type=int, default=config.POLL_INTERVAL_SECONDS,
                         help="seconds between squeue fallback polls while a job is queued/running")
    sub = parser.add_subparsers(dest="command", required=True)

    p_run = sub.add_parser("run", help="run one cycle for a single molecule")
    p_run.add_argument("--mol-id", required=True)

    sub.add_parser("run-all", help="run one cycle for every molecule with status running")
    p_loop = sub.add_parser("loop", help="drive every molecule to a terminal status, keeping up to "
                                          "--max-concurrent SLURM jobs in flight across different "
                                          "molecules at once")
    p_loop.add_argument("--max-concurrent", type=int, default=config.MAX_CONCURRENT_JOBS,
                         help=f"max SLURM jobs in flight at once, across molecules "
                              f"(default {config.MAX_CONCURRENT_JOBS}; stay under the site's QOS caps)")

    p_wait = sub.add_parser("wait", help="block until the in-flight job for a molecule finishes "
                                          "(run in the background to get notified on completion)")
    p_wait.add_argument("--mol-id", required=True)

    p_prop = sub.add_parser("propose", help="show literature.csv evidence for a molecule's initial "
                                            "active space (does not write the sidecar)")
    p_prop.add_argument("--mol-id", required=True)
    p_prop.add_argument("--metal", help="override the metal detected from the .xyz")
    p_prop.add_argument("--d-count", help="narrow by d-electron count, e.g. d6")
    p_prop.add_argument("--ligands", help="comma-separated ligand keywords to narrow by")
    p_prop.add_argument("--limit", type=int, default=8, help="max entries to show (default 8)")
    p_prop.add_argument("--name", action="append", metavar="TERM",
                        help="extra compound name to search literature.csv for when the molecule "
                             "has no metal (repeatable). Use for names the mol_id does not match "
                             "-- a systematic name, or a parent chromophore such as 'formaldehyde' "
                             "for a substituted carbonyl.")

    args = parser.parse_args(argv)

    if args.command == "run":
        st = run_cycle(args.mol_id, args.poll_interval)
        print(f"{st.mol_id}: attempt {st.attempt}, status={st.status}")
    elif args.command == "run-all":
        results = run_all_once(args.poll_interval)
        for mol_id, st in results.items():
            print(f"{mol_id}: attempt {st.attempt}, status={st.status}")
    elif args.command == "loop":
        results = run_until_done_concurrent(args.max_concurrent, args.poll_interval)
        for mol_id, st in results.items():
            if st is not None:
                print(f"{mol_id}: attempt {st.attempt}, status={st.status}")
    elif args.command == "wait":
        return _wait(args.mol_id, args.poll_interval)
    elif args.command == "propose":
        ligands = [k.strip() for k in args.ligands.split(",")] if args.ligands else None
        print(propose_mod.propose(args.mol_id, args.metal, args.d_count, ligands, args.limit, args.name))

    return 0


if __name__ == "__main__":
    sys.exit(main())
