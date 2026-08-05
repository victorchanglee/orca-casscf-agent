"""Initial state creation for a new molecule (attempt 0, step 1).

CLAUDE.md doesn't specify how the initial active space / multiplicities /
charge are chosen — that's a chemistry judgment call, not something the
escalation ladder covers. Rather than guess, this reads a metadata sidecar
molecules/<mol_id>.json that a human (or a separate chemistry-reasoning
step) is expected to provide alongside the .xyz file. If it's missing, we
stop and ask instead of inventing an active space.

Expected molecules/<mol_id>.json:
{
  "nel": 10, "norb": 15, "mults": "3,1", "nroots": "7,9",
  "charge": 0, "mult_ground": 3,
  "metal_center": "Mo", "d_electron_count": "d2",
  "ligand_keywords": ["tolyl", "aryl"],
  "basis": "cc-pVTZ-DK", "rel_method": "DKH",
  "nprocs": 16, "maxcore_mb": 4000, "mem": "64G",
  "max_attempts": 6,
  "do_soc": false, "do_ssc": false,
  "do_gtensor": false, "do_dtensor": false
}

Keep `mem` consistent with nprocs * maxcore_mb plus headroom: ORCA's
%maxcore is per process, so those two together are what the job actually
needs. Over-requesting is not free -- on a non-exclusive partition the
charge is the larger of cores requested and memory fraction, so an oversized
--mem silently inflates both the cost and the queue wait.

Everything in the %casscf `rel` subblock defaults OFF and is requested
independently, so a magnetic property is only ever computed because it was
asked for. Enable do_soc for molecules with expected strong spin-orbit
coupling (4d/5d metals, SOC-dominated ZFS targets); do_ssc when spin-spin
coupling is suspected to be strong (S >= 1 systems where the SS contribution
to zero-field splitting matters, notably 3d metals). do_gtensor (EPR
g-tensor) and do_dtensor (ZFS D-tensor) are separate property calculations
layered on top: they are only meaningful with the corresponding coupling
enabled, and are not implied by it.
"""

from __future__ import annotations

import json

from . import config
from .state import ActiveSpace, MoleculeState


class MoleculeSetupError(RuntimeError):
    pass


def metadata_path(mol_id: str):
    return config.MOLECULES_DIR / f"{mol_id}.json"


def xyz_path(mol_id: str):
    return config.MOLECULES_DIR / f"{mol_id}.xyz"


def init_state(mol_id: str) -> MoleculeState:
    if not xyz_path(mol_id).exists():
        raise MoleculeSetupError(f"no molecules/{mol_id}.xyz found.")

    meta_path = metadata_path(mol_id)
    if not meta_path.exists():
        raise MoleculeSetupError(
            f"molecules/{mol_id}.xyz has no matching {meta_path.name}. "
            "Initial active space, multiplicities, and charge are a chemistry "
            "judgment call not covered by the escalation ladder -- provide "
            "this metadata rather than have the agent guess it."
        )

    with open(meta_path) as f:
        meta = json.load(f)

    required = ["nel", "norb", "mults", "nroots"]
    missing = [k for k in required if k not in meta]
    if missing:
        raise MoleculeSetupError(f"{meta_path.name} is missing required field(s): {missing}")

    return MoleculeState(
        mol_id=mol_id,
        status="running",
        attempt=0,
        max_attempts=meta.get("max_attempts", config.DEFAULT_MAX_ATTEMPTS),
        active_space=ActiveSpace(nel=meta["nel"], norb=meta["norb"]),
        mults=str(meta["mults"]),
        nroots=str(meta["nroots"]),
        actions_tried=["initial"],
        charge=meta.get("charge", 0),
        mult_ground=meta.get("mult_ground"),
        metal_center=meta.get("metal_center"),
        d_electron_count=meta.get("d_electron_count"),
        ligand_keywords=meta.get("ligand_keywords", []),
        grounded_in=meta.get("grounded_in", []),
        basis=meta.get("basis"),
        rel_method=meta.get("rel_method"),
        nprocs=meta.get("nprocs", 16),
        maxcore_mb=meta.get("maxcore_mb", 4000),
        mem=meta.get("mem"),
        partition=meta.get("partition"),
        walltime=meta.get("walltime"),
        do_nevpt2=meta.get("do_nevpt2", True),
        do_soc=meta.get("do_soc", False),
        do_ssc=meta.get("do_ssc", False),
        do_gtensor=meta.get("do_gtensor", False),
        do_dtensor=meta.get("do_dtensor", False),
    )
