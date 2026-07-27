"""Helpers for rule A: bump --mem / --time by a factor, keeping SLURM's
unit conventions (e.g. "64G", "48:00:00")."""

from __future__ import annotations

import re


def bump_mem(mem: str, factor: float = 1.5) -> str:
    m = re.match(r"^(\d+(?:\.\d+)?)([A-Za-z]*)$", mem.strip())
    if not m:
        raise ValueError(f"unrecognized --mem value: {mem!r}")
    value, unit = m.groups()
    return f"{int(round(float(value) * factor))}{unit}"


def walltime_to_seconds(walltime: str) -> int:
    """Parse HH:MM:SS or D-HH:MM:SS into seconds."""
    walltime = walltime.strip()
    days = 0
    rest = walltime
    if "-" in walltime:
        day_part, rest = walltime.split("-", 1)
        days = int(day_part)
    parts = [int(p) for p in rest.split(":")]
    while len(parts) < 3:
        parts.insert(0, 0)
    hours, minutes, seconds = parts
    return days * 86400 + hours * 3600 + minutes * 60 + seconds


def seconds_to_walltime(total_seconds: int) -> str:
    days, rem = divmod(total_seconds, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, seconds = divmod(rem, 60)
    if days:
        return f"{days}-{hours:02d}:{minutes:02d}:{seconds:02d}"
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}"


def bump_walltime(walltime: str, factor: float = 1.5, max_walltime: str | None = None) -> str:
    """Scale a HH:MM:SS or D-HH:MM:SS walltime, clamping to max_walltime
    (e.g. the partition limit) so the resubmission isn't rejected."""
    total = int(round(walltime_to_seconds(walltime) * factor))
    if max_walltime is not None:
        total = min(total, walltime_to_seconds(max_walltime))
    return seconds_to_walltime(total)


# Quest general-access partitions, from the Slurm guide in
# runs/<mol_id>/hpc_instructions/. Each partition accepts only a walltime
# band, so --time and --partition must be chosen together: a job whose time
# falls outside the band is rejected at submission. Ordered shortest-first;
# `short` has access to the most nodes and starts soonest, so the shortest
# partition that fits the request is always the right pick.
#   short   0 - 4h     most nodes, starts soonest
#   normal  4h - 48h   fewer nodes than short
#   long    48h - 168h fewest nodes
# `buyin` (priority access) is deliberately not auto-selected: its limits are
# governed by the Slurm account's own policy, not these bands.
PARTITION_BANDS = (
    ("short", 0, 4 * 3600),
    ("normal", 4 * 3600, 48 * 3600),
    ("long", 48 * 3600, 168 * 3600),
)


def partition_for_walltime(walltime: str) -> str:
    """Shortest general-access partition whose band contains `walltime`.

    Requests longer than the `long` limit have no valid partition (Quest
    asks users to contact support for those), so this raises rather than
    silently submitting something the scheduler will reject.
    """
    seconds = walltime_to_seconds(walltime)
    for name, low, high in PARTITION_BANDS:
        if low < seconds <= high:
            return name
    if seconds <= 0:
        raise ValueError(f"walltime must be positive: {walltime!r}")
    raise ValueError(
        f"walltime {walltime} exceeds the longest general-access partition "
        f"({seconds_to_walltime(PARTITION_BANDS[-1][2])} on 'long'); "
        "split the job or request an exception from quest-help."
    )
