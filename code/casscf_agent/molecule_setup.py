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
  "expected_active_elements": ["Mo", "N"],
  "expected_active_shells": ["d", "p"],
  "expected_active_atoms": [0, 3, 4],
  "charge": 0, "mult_ground": 3,
  "metal_center": "Mo", "d_electron_count": "d2",
  "ligand_keywords": ["tolyl", "aryl"],
  "basis": "cc-pVTZ-DK", "rel_method": "DKH",
  "nprocs": 16, "maxcore_mb": 4000, "mem": "64G",
  "max_attempts": 8,
  "do_soc": false, "do_ssc": false,
  "do_gtensor": false, "do_dtensor": false
}

Required: nel, norb, mults, nroots, expected_active_elements (a non-empty list
of atomic symbols the active-space orbitals are claimed to be built from --
see CLAUDE.md rule D's composition check, which this feeds). Everything else
falls back to a default. init_state() refuses to run rather than invent any
of the required fields, expected_active_elements included -- an empty list
would silently disable the composition check for this molecule the same way
a missing nel/norb would silently invent an active space.

expected_active_shells and expected_active_atoms are OPTIONAL companions to
expected_active_elements, not required: element alone can't catch a same-
element orbital with the wrong angular character (e.g. a sigma-type C 2s
orbital in a space declared pure pi) or on the wrong specific atom (e.g. a
spectator methyl carbon standing in for the conjugated ring carbon it's
meant to represent -- indistinguishable from the right carbon by element
alone). Set them only when the sizing rationale actually pins down shell
type or specific atoms; leaving either empty just skips that dimension of
the check, same degrade-gracefully behavior as an unset metal_center.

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

    required = ["nel", "norb", "mults", "nroots", "expected_active_elements"]
    missing = [k for k in required if k not in meta]
    if missing:
        raise MoleculeSetupError(f"{meta_path.name} is missing required field(s): {missing}")
    if not meta["expected_active_elements"]:
        raise MoleculeSetupError(
            f"{meta_path.name}'s expected_active_elements is empty. This is what the "
            "escalation ladder's composition check (CLAUDE.md rule D) compares every "
            "converged active orbital's element against, on every attempt, to catch a "
            "spurious orbital an occupation-based test would never see -- an empty list "
            "silently disables that check for this molecule rather than refusing to "
            "guess, same failure mode a missing nel/norb would be. State which atoms "
            "the active space is actually built from (e.g. [\"C\", \"O\"] for a carbonyl "
            "n->pi* space); this was already stated in prose when the space was sized, "
            "so it costs nothing new to also put here."
        )

    return MoleculeState(
        mol_id=mol_id,
        status="running",
        attempt=0,
        max_attempts=meta.get("max_attempts", config.DEFAULT_MAX_ATTEMPTS),
        active_space=ActiveSpace(nel=meta["nel"], norb=meta["norb"]),
        mults=str(meta["mults"]),
        nroots=str(meta["nroots"]),
        irreps=str(meta["irreps"]) if meta.get("irreps") is not None else None,
        actions_tried=["initial"],
        charge=meta.get("charge", 0),
        mult_ground=meta.get("mult_ground"),
        metal_center=meta.get("metal_center"),
        d_electron_count=meta.get("d_electron_count"),
        ligand_keywords=meta.get("ligand_keywords", []),
        expected_active_elements=meta.get("expected_active_elements", []),
        expected_active_shells=meta.get("expected_active_shells", []),
        expected_active_atoms=meta.get("expected_active_atoms", []),
        grounded_in=meta.get("grounded_in", []),
        grounding_type=meta.get("grounding_type"),
        basis=meta.get("basis"),
        rel_method=meta.get("rel_method"),
        nprocs=meta.get("nprocs", 16),
        maxcore_mb=meta.get("maxcore_mb", 4000),
        mem=meta.get("mem"),
        partition=meta.get("partition"),
        walltime=meta.get("walltime"),
        # A space that has to be BUILT rather than taken from the frontier
        # (AVAS, manual 3.13.7) is part of the initial chemistry decision, so
        # it belongs in the sidecar alongside nel/norb -- but the template has
        # no AVAS field, and these are the two verbatim injection points
        # CLAUDE.md names. Without them here the sidecar could describe an
        # AVAS space in prose while attempt 1 silently rendered a frontier
        # one, which is exactly the "requested vs realised" gap readback 3
        # exists to catch. The ladder still owns them from attempt 2 on.
        extra_casscf_lines=meta.get("extra_casscf_lines"),
        extra_input_blocks=meta.get("extra_input_blocks"),
        # A split spec (mol_id__sNN) is a NEW mol_id, so last_gbw is unset and
        # attempt 1 renders with no MOREAD -- i.e. it solves an enlarged space
        # from a fresh guess, exactly what CLAUDE.md's "Things to never do"
        # forbids when converged orbitals for a smaller space already exist.
        # Caught on borole__s01 only by reading the rendered input before the
        # job started. Letting the sidecar name its seed makes the intent
        # explicit at creation instead of relying on a manual patch.
        moinp_override=meta.get("moinp_override"),
        do_nevpt2=meta.get("do_nevpt2", True),
        do_soc=meta.get("do_soc", False),
        do_ssc=meta.get("do_ssc", False),
        do_gtensor=meta.get("do_gtensor", False),
        do_dtensor=meta.get("do_dtensor", False),
    )
