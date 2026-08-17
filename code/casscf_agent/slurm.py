"""Submit and poll SLURM jobs. Step 3 (submit) and step 4 (wait) of the loop.

Polling uses squeue while the job is queued/running and falls back to sacct
once it has left the queue, per CLAUDE.md step 4. We poll on an interval
(default ~2 minutes) rather than tightly looping, to avoid hammering the
scheduler.
"""

from __future__ import annotations

import re
import subprocess
import time
from pathlib import Path

from . import config


class SlurmError(RuntimeError):
    pass


# The rendered job script writes this file (job id, ORCA exit code,
# timestamp) into the attempt folder as its last step — see job.sbatch.j2.
SENTINEL_NAME = "JOB_FINISHED"
SENTINEL_POLL_SECONDS = 15


def sentinel_path(work_dir: Path) -> Path:
    return Path(work_dir) / SENTINEL_NAME


def read_sentinel_exit_code(work_dir: Path) -> int | None:
    """ORCA's exit code from the sentinel, or None if absent/malformed."""
    p = sentinel_path(work_dir)
    if not p.exists():
        return None
    parts = p.read_text().split()
    try:
        return int(parts[1])
    except (IndexError, ValueError):
        return None


def submit_job(work_dir: Path, sbatch_filename: str) -> str:
    """Run `sbatch <sbatch_filename>` from work_dir, return the job id."""
    result = subprocess.run(
        ["sbatch", sbatch_filename],
        cwd=work_dir,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise SlurmError(f"sbatch failed: {result.stderr.strip()}")
    match = re.search(r"Submitted batch job (\d+)", result.stdout)
    if not match:
        raise SlurmError(f"could not parse job id from sbatch output: {result.stdout!r}")
    return match.group(1)


def is_in_queue(job_id: str) -> bool:
    """True if squeue still lists the job (pending or running).

    Raises SlurmError on a squeue command failure (nonzero exit -- e.g. a
    transient "slurm_load_jobs error: Socket timed out" from the controller)
    rather than returning False. A failed squeue call and a job that has
    genuinely left the queue both produce empty/no stdout, and conflating
    them made wait_for_job() below declare a still-running job "finished"
    the moment squeue hiccuped, with no sentinel and no real completion
    (seen on cyclopentadienethione attempt 5: a socket-timeout blip was
    read as the job leaving the queue mid-CASSCF). Callers must treat a
    squeue failure as "unknown, keep waiting", not as an absence signal.
    """
    result = subprocess.run(
        ["squeue", "-j", job_id, "-h"],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise SlurmError(f"squeue failed: {result.stderr.strip() or result.stdout.strip()}")
    return bool(result.stdout.strip())


def sacct_state(job_id: str, retries: int = 5, retry_delay: int = 15) -> str:
    """Final SLURM state for job_id via sacct (e.g. COMPLETED, FAILED, TIMEOUT).

    sacct reports one line per job step; the first line (the job itself,
    not '.batch'/'.extern' steps) is what we want. The accounting record
    can lag a few seconds behind the job leaving squeue, so retry briefly
    before giving up.
    """
    for i in range(retries):
        result = subprocess.run(
            ["sacct", "-j", job_id, "--format=State", "--noheader", "--parsable2"],
            capture_output=True,
            text=True,
        )
        lines = [l.strip() for l in result.stdout.splitlines() if l.strip()]
        if lines:
            # State can look like "CANCELLED by <uid>"; keep just the keyword.
            return lines[0].split()[0]
        if i < retries - 1:
            time.sleep(retry_delay)
    raise SlurmError(f"sacct returned no rows for job {job_id} after {retries} tries")


def wait_for_job(
    job_id: str,
    poll_interval: int = config.POLL_INTERVAL_SECONDS,
    work_dir: Path | None = None,
) -> str:
    """Block until the job finishes, then return its final SLURM state.

    With work_dir given, the primary completion signal is the JOB_FINISHED
    sentinel the job script writes as its last step — checked every
    SENTINEL_POLL_SECONDS (cheap local stat, no scheduler load). squeue is
    only consulted every poll_interval as a fallback for jobs SLURM killed
    before the sentinel could be written (timeout, OOM, node failure).
    Without work_dir, falls back to plain squeue polling.
    """
    def _still_queued(jid: str) -> bool:
        # A squeue failure (transient controller hiccup) must read as "yes,
        # still queued, poll again" -- not as the job having left the queue.
        # See is_in_queue()'s docstring for the false-completion this caused.
        try:
            return is_in_queue(jid)
        except SlurmError:
            return True

    if work_dir is None:
        while _still_queued(job_id):
            time.sleep(poll_interval)
        return sacct_state(job_id)

    since_squeue_check = 0
    while not sentinel_path(work_dir).exists():
        time.sleep(SENTINEL_POLL_SECONDS)
        since_squeue_check += SENTINEL_POLL_SECONDS
        if since_squeue_check >= poll_interval:
            since_squeue_check = 0
            if not _still_queued(job_id):
                # Confirm before trusting it: sacct lagging or itself flaky
                # right after the job leaves squeue could still read back a
                # stale non-terminal state. Only break on a state that is
                # actually terminal; otherwise keep polling the sentinel.
                try:
                    state = sacct_state(job_id)
                except SlurmError:
                    continue
                if state in ("PENDING", "RUNNING", "SUSPENDED"):
                    continue
                break  # left the queue without a sentinel — killed by SLURM

    try:
        return sacct_state(job_id)
    except SlurmError:
        # Accounting unavailable but the sentinel tells us how ORCA exited.
        code = read_sentinel_exit_code(work_dir)
        if code is None:
            raise
        return "COMPLETED" if code == 0 else "FAILED"


def poll_job_once(job_id: str, work_dir: Path, check_queue: bool) -> str | None:
    """Non-blocking single check: the job's final SLURM state if it has
    finished, else None if it's still queued/running.

    Mirrors wait_for_job's sentinel-first, squeue-fallback logic (see its
    docstring) but as one poll instead of a blocking loop, so a caller can
    interleave polling many concurrently in-flight jobs (orchestrator.
    run_until_done_concurrent) without blocking on any single one.

    check_queue gates the squeue/sacct fallback, which is a real scheduler
    call unlike the sentinel's cheap local stat. A caller polling N jobs in
    flight should pass True for a given job only once every ~poll_interval
    (the same cadence wait_for_job uses for one job), not on every pass --
    otherwise N jobs in flight means N squeue calls every poll pass instead
    of one every poll_interval.
    """
    if sentinel_path(work_dir).exists():
        try:
            return sacct_state(job_id)
        except SlurmError:
            code = read_sentinel_exit_code(work_dir)
            if code is None:
                raise
            return "COMPLETED" if code == 0 else "FAILED"

    if not check_queue:
        return None

    try:
        still_queued = is_in_queue(job_id)
    except SlurmError:
        return None  # transient squeue hiccup -- treat as still running

    if still_queued:
        return None

    # Left the queue without a sentinel -- confirm via sacct before trusting
    # it (accounting can lag briefly right after a job leaves squeue); a
    # still-non-terminal read means keep waiting, same as wait_for_job.
    try:
        final_state = sacct_state(job_id)
    except SlurmError:
        return None
    if final_state in ("PENDING", "RUNNING", "SUSPENDED"):
        return None
    return final_state


def is_slurm_failure(state: str) -> bool:
    return any(state.startswith(s) for s in config.SLURM_FAILURE_STATES)
