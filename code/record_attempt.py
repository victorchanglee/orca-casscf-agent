"""Record a finished CASSCF attempt: parse, decide, update state, log.

The other half of submit_attempt.py. That script renders and submits, then
stops so the driving Claude session keeps decision authority; this one closes
the loop once the job has finished — it parses the .out, runs the escalation
ladder, writes state.json (status, last_gbw, diagnosis/energy history) and
appends the runs/<mol_id>/verdict.md entry.

Skipping it leaves the attempt looking like it is still in flight: status
stays "running" with a stale current_job_id, last_gbw is never set so the
next attempt loses orbital continuity, and no audit-trail entry is written —
the record CLAUDE.md relies on in place of human sign-off.

Usage:
    python submit_attempt.py --mol-id <mol_id>          # 1. render + submit
    python -m casscf_agent wait --mol-id <mol_id>       # 2. block until done
    python record_attempt.py --mol-id <mol_id>          # 3. parse + decide + log

The session is free to overrule the ladder's suggestion afterwards by editing
state.json — but the entry recording what happened is written either way.
"""

from __future__ import annotations

import argparse

from casscf_agent.logging_utils import verdict_path
from casscf_agent.orchestrator import attempt_dir, record_attempt


def main() -> int:
    parser = argparse.ArgumentParser(prog="record_attempt")
    parser.add_argument("--mol-id", required=True)
    parser.add_argument(
        "--attempt",
        type=int,
        default=None,
        help="attempt number to record (default: the current one in state.json)",
    )
    parser.add_argument(
        "--slurm-state",
        default=None,
        help="override the SLURM final state instead of querying sacct",
    )
    args = parser.parse_args()

    st = record_attempt(args.mol_id, args.attempt, args.slurm_state)
    adir = attempt_dir(args.mol_id, st.attempt)

    print(f"{st.mol_id}: attempt {st.attempt} recorded, status={st.status}")
    print(f"  space:  ({st.active_space.nel},{st.active_space.norb}) mults={st.mults} nroots={st.nroots}")
    if st.diagnosis_history:
        print(f"  diagnosis: {st.diagnosis_history[-1]}")
    if st.actions_tried:
        print(f"  action:    {st.actions_tried[-1]}")
    if st.last_gbw:
        print(f"  last_gbw:  {st.last_gbw}")
    print(f"  dir:    {adir}")
    print(f"  log:    {verdict_path(args.mol_id)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
