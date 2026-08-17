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


def partition_for_walltime(walltime: str, bands: list[tuple[str, int]]) -> str:
    """Shortest auto-selectable partition whose cap covers `walltime`.

    `bands` is a list of (name, max_walltime_seconds) pairs, shortest cap
    first -- see site_config.auto_select_partition_names() /
    site/config.json for where these come from. Each partition accepts
    walltimes only up to its own cap, so --time and --partition must be
    chosen together: a job whose time exceeds the chosen partition's cap is
    rejected at submission.
    """
    seconds = walltime_to_seconds(walltime)
    if seconds <= 0:
        raise ValueError(f"walltime must be positive: {walltime!r}")
    for name, max_seconds in bands:
        if seconds <= max_seconds:
            return name
    longest = max(b[1] for b in bands) if bands else 0
    raise ValueError(
        f"walltime {walltime} exceeds every auto-selectable partition in "
        f"site/config.json (longest cap: {seconds_to_walltime(longest)}); "
        "split the job, request more time on a priority/buyin partition set "
        "explicitly, or contact this cluster's support for an exception."
    )
