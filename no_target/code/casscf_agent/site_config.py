"""Loads the per-checkout cluster config from site/config.json.

Everything cluster-specific -- the SLURM account, the ORCA binary path,
module names, partition names and their walltime caps -- lives in that one
gitignored file instead of the templates or the rest of this package, so a
checkout on a different cluster only requires editing site/config.json (see
site/config.example.json for the schema), not the code.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from . import config


class SiteConfigError(RuntimeError):
    pass


@dataclass
class Partition:
    name: str
    max_walltime: str
    auto_select: bool


def _config_path() -> Path:
    override = os.environ.get("CASSCF_AGENT_SITE_CONFIG")
    return Path(override) if override else config.BASE_DIR / "site" / "config.json"


@lru_cache(maxsize=1)
def load() -> dict:
    path = _config_path()
    if not path.exists():
        raise SiteConfigError(
            f"no site config at {path}. Copy site/config.example.json to "
            "site/config.json and fill in this cluster's account, ORCA "
            "binary path, module load lines, and partition table."
        )
    with open(path) as f:
        return json.load(f)


def account() -> str:
    return load()["account"]


def orca_bin() -> str:
    return load()["orca_bin"]


def module_load_lines() -> list[str]:
    return list(load()["module_load_lines"])


def default_partition() -> str:
    return load()["default_partition"]


def partitions() -> list[Partition]:
    return [
        Partition(name=p["name"], max_walltime=p["max_walltime"], auto_select=p["auto_select"])
        for p in load()["partitions"]
    ]


def auto_select_partition_names() -> set[str]:
    return {p.name for p in partitions() if p.auto_select}


def auto_select_bands() -> list[tuple[str, int]]:
    """(name, max_walltime_seconds) pairs for auto-selectable partitions,
    shortest cap first -- resources.partition_for_walltime()'s input."""
    from .resources import walltime_to_seconds

    bands = [(p.name, walltime_to_seconds(p.max_walltime)) for p in partitions() if p.auto_select]
    return sorted(bands, key=lambda b: b[1])


def max_auto_walltime() -> str:
    """Longest walltime cap among auto-selectable partitions -- the ceiling
    a timeout bump can be clamped to before it needs a human to pick a
    priority/buyin partition explicitly."""
    from .resources import seconds_to_walltime

    bands = auto_select_bands()
    if not bands:
        raise SiteConfigError("site/config.json has no partitions with auto_select: true")
    return seconds_to_walltime(max(seconds for _, seconds in bands))


def clear_cache() -> None:
    """Testing hook: drop the cached config so a later load() re-reads disk."""
    load.cache_clear()
