"""CLI entry point.

Usage:
    python -m casscf_agent run --mol-id Mo_otolyl_4     # one cycle, one molecule
    python -m casscf_agent run-all                      # one cycle each, all running molecules
    python -m casscf_agent loop                         # sweep repeatedly until none are "running"
    python -m casscf_agent wait --mol-id Mo_otolyl_4    # block until the in-flight job finishes

`wait` is the notification hook for an interactive agent: launch it as a
background task, and when the process exits (the job's JOB_FINISHED sentinel
appeared, or SLURM killed the job) the harness re-invokes the agent, which
then analyzes the printed .out path.
"""

from __future__ import annotations

import argparse
import sys

from . import config, slurm, state
from .orchestrator import attempt_dir, run_all_once, run_cycle, run_until_done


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
    sub.add_parser("loop", help="sweep repeatedly until no molecule has status running")

    p_wait = sub.add_parser("wait", help="block until the in-flight job for a molecule finishes "
                                          "(run in the background to get notified on completion)")
    p_wait.add_argument("--mol-id", required=True)

    args = parser.parse_args(argv)

    if args.command == "run":
        st = run_cycle(args.mol_id, args.poll_interval)
        print(f"{st.mol_id}: attempt {st.attempt}, status={st.status}")
    elif args.command == "run-all":
        results = run_all_once(args.poll_interval)
        for mol_id, st in results.items():
            print(f"{mol_id}: attempt {st.attempt}, status={st.status}")
    elif args.command == "loop":
        results = run_until_done(args.poll_interval)
        for mol_id, st in results.items():
            if st is not None:
                print(f"{mol_id}: attempt {st.attempt}, status={st.status}")
    elif args.command == "wait":
        return _wait(args.mol_id, args.poll_interval)

    return 0


if __name__ == "__main__":
    sys.exit(main())
