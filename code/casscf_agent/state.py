"""Load/save runs/<mol_id>/state.json, matching the schema in CLAUDE.md."""

from __future__ import annotations

import json
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any

from . import config


@dataclass
class ActiveSpace:
    nel: int
    norb: int

    def to_dict(self) -> dict:
        return {"nel": self.nel, "norb": self.norb}


@dataclass
class MoleculeState:
    mol_id: str
    status: str = "running"  # running | converged | needs_review | abandoned
    attempt: int = 0
    max_attempts: int = config.DEFAULT_MAX_ATTEMPTS
    current_job_id: str | None = None
    active_space: ActiveSpace = field(default_factory=lambda: ActiveSpace(nel=0, norb=0))
    mults: str = ""
    nroots: str = ""
    # Symmetry switch (see templates/orca_casscf.inp.j2): one irrep INDEX per
    # multiplicity block, comma-parallel to mults/nroots. Setting this turns
    # on `! UseSym` and emits the mandatory `irrep` line. None reproduces
    # symmetry-free behaviour. The index is a per-point-group, per-molecule
    # convention (CLAUDE.md "Symmetry") -- never guessed, always read off a
    # probe run's own ORBITAL ENERGIES "N-LABEL" tags for this molecule.
    irreps: str | None = None
    actions_tried: list[str] = field(default_factory=list)
    last_gbw: str | None = None
    notes: str = ""

    # Distinct from last_gbw: the most recent attempt's .gbw whose CASSCF
    # itself converged. Orbital rotation (rule D) must only ever start from
    # here, never from a non-converged wavefunction.
    last_converged_gbw: str | None = None

    # The lowest ground-state energy seen among converged attempts AT THE
    # CURRENT active_space SIZE, and the .gbw/energy that achieved it. Reset
    # whenever the active space resizes (a larger space is essentially always
    # lower by the variational principle regardless of solution quality, so
    # comparing energies across sizes isn't meaningful -- only within one
    # size does "lower energy" mean "found a better minimum, not a bigger
    # space"). Set in orchestrator.record_attempt alongside last_converged_gbw.
    #
    # last_converged_gbw alone chains every rotation off whichever attempt
    # happened to finish MOST RECENTLY, even if an earlier attempt at the
    # same size had already converged to a better (lower-energy) minimum --
    # e.g. a molecule bouncing between two electronic states across attempts
    # (state-averaging/intruder-state artifacts) always propagated the LATEST
    # state forward, not the best one. decision._rotation_source_gbw() prefers
    # best_converged_gbw when set. See CLAUDE.md rule D.
    best_converged_gbw: str | None = None
    best_converged_energy: float | None = None
    best_converged_active_space: dict | None = None

    # One-shot: when rule D rotates orbitals, the next attempt must restart
    # from last_converged_gbw specifically (not last_gbw). Cleared after use.
    moinp_override: str | None = None

    # One-shot: suppress MOREAD for the next attempt because the active space
    # changed size and continuing from the old orbitals would reproduce the old
    # solution. Set by rule E; cleared after the attempt it applies to.
    suppress_moinp: bool = False

    # Rule E, occupied-side expansion tracking. That branch asks a question
    # CASSCF cannot answer -- every inactive orbital is pinned at exactly 2.0
    # by construction, so "is there a correlated orbital just below the
    # window" reads identically whether the answer is yes or no. Measured over
    # one sweep it was 0-for-4 (alch2, butadiene, formamide, acrolein), adding
    # an inert orbital every time.
    #
    # Rather than delete the branch outright, an occupied-side expansion is
    # treated as a hypothesis and checked on the next attempt: {"nel", "norb"}
    # of the space it expanded FROM, so the move can be undone if the added
    # orbital comes back inert. Cleared once the verdict is in.
    pending_occupied_expansion: dict | None = None
    # Set when such an expansion has been tried and reverted. Suppresses the
    # occupied side of rule E from then on for this molecule -- the direction
    # is answered, and retrying it just burns attempts. The virtual side is
    # unaffected; it is sound and stays live.
    occupied_expansion_exhausted: bool = False

    # Fields carried between cycles that aren't part of the persisted schema
    # verbatim in CLAUDE.md but are needed to apply "one change at a time":
    extra_convergence_keywords: str | None = None
    rotate_pairs: list[dict] | None = None

    # Free-form pass-throughs for keywords/blocks the template has no field
    # for. Syntax must be verified against manual/orca/text/ first — see
    # "ORCA manual" in CLAUDE.md. Both persist across attempts (like
    # extra_convergence_keywords, unlike one-shot rotate_pairs); clear them
    # in state.json when no longer wanted.
    # extra_casscf_lines: rendered verbatim inside the %casscf block,
    #   e.g. ["shiftup 2.0", "trafostep RI"].
    # extra_input_blocks: whole %blocks rendered verbatim before %casscf,
    #   e.g. ["%method\n   FrozenCore FC_NONE\nend"].
    extra_casscf_lines: list[str] | None = None
    extra_input_blocks: list[str] | None = None
    casscf_maxiter: int | None = None
    scf_maxiter: int | None = None
    maxrot: str | None = None
    orbstep: str | None = None
    mem: str | None = None
    walltime: str | None = None
    # SLURM partition/queue. None -> site_config.default_partition(). Valid
    # names and their walltime caps are cluster-specific -- see
    # site/config.json (not tracked; site/config.example.json is the
    # schema). Cheap CASSCF-only buildup stages should target this cluster's
    # fastest-turnaround partition; the large final NEVPT2/SOC production
    # run needs whichever partition's cap covers its expected walltime.
    partition: str | None = None
    diagnosis_history: list[str] = field(default_factory=list)
    energy_history: list[list[float]] = field(default_factory=list)
    # {nel, norb, nroots} in effect for each entry of energy_history, appended
    # in lockstep (orchestrator.record_attempt) -- both are only appended for
    # attempts that actually converged. decision._energy_diverging uses this
    # to compare ground energies only WITHIN a run of attempts with an
    # unchanged setup: an orbital-space resize always restarts from a fresh
    # guess (never the previous size's orbitals -- see the input-context
    # comment in orchestrator.py) precisely so it can land in a different
    # local minimum, and a larger space is essentially always lower by the
    # variational principle regardless of solution quality (the same
    # reasoning best_converged_gbw's size-scoping already relies on). nroots
    # is included for the same kind of reason on a different axis: widening
    # the SA-CASSCF root window changes what the orbitals are compromising
    # across, and the ground state's own energy can legitimately drift as
    # roots are added even though nothing is chemically wrong. Comparing
    # energies across either kind of change is therefore not a meaningful
    # continuity signal. Empty for molecules whose attempts all predate this
    # field.
    active_space_history: list[dict] = field(default_factory=list)

    # Molecule metadata used for the literature cross-check and for
    # identifying expected orbital character (rule D). Set once from the
    # molecule's metadata sidecar (see molecule_setup.py); not guessed.
    metal_center: str | None = None
    d_electron_count: str | None = None
    ligand_keywords: list[str] = field(default_factory=list)

    # Atomic symbols the active-space orbitals are declared to be built from
    # (e.g. ["C", "O"] for a carbonyl n->pi* space, ["Sc", "F"] for ScF's
    # metal+ligand valence space). Set once from the sidecar, same as
    # metal_center/grounded_in -- this is what the active orbital's dominant
    # ELEMENT (from decision.find_element_mismatch, using the same Loewdin
    # composition rule D already parses) is checked against on every
    # convergence, not just when something else already looks wrong. See
    # CLAUDE.md rule D's "systematic composition check". Empty/unset disables
    # the check for that molecule rather than guessing at what "should" be in
    # the space from orbital-count statistics alone -- a small deliberate
    # active space can have its true chromophore atom as a minority of the
    # orbitals by count, which majority-vote can't distinguish from a
    # corrupted space with a genuinely spurious atom mixed in.
    expected_active_elements: list[str] = field(default_factory=list)

    # Optional, finer-grained companions to expected_active_elements -- same
    # degrade-gracefully pattern (empty disables that specific check, not the
    # whole composition check), but neither is required the way elements is.
    # Element alone can't catch two real failure modes: a same-element orbital
    # with the wrong ANGULAR CHARACTER (e.g. a sigma-type C 2s orbital sitting
    # in a space declared as pure pi), or a same-element orbital on the WRONG
    # SPECIFIC ATOM (e.g. a spectator methyl carbon standing in for the
    # conjugated ring carbon it's meant to represent -- indistinguishable from
    # the right carbon by element/shell alone when a molecule has several of
    # the same element). Like expected_active_elements, neither is inferred
    # by majority vote over the space's own orbitals: a deliberately
    # minority-role orbital (one sigma lone pair among several pi orbitals,
    # or the one atom that's genuinely different from its symmetry-equivalent
    # neighbors) is legitimate, not evidence of corruption -- only a stated
    # expectation can tell the two apart from a real mistake.
    #
    # expected_active_shells: AO shell types (first-letter granularity: "s",
    # "p", "d", "f" -- not px/py/pz) the active space's orbitals should carry.
    # Compared against decision.find_element_mismatch's parsed shell string's
    # first character.
    expected_active_shells: list[str] = field(default_factory=list)
    # expected_active_atoms: 0-indexed atom numbers (ORCA's own LOEWDIN
    # numbering, matching the .xyz file's atom order) the active space's
    # orbitals should be built from.
    expected_active_atoms: list[int] = field(default_factory=list)

    # literature.csv entry_ids the initial active space was grounded in, from
    # the sidecar. CLAUDE.md already requires citing them ("an uncited active
    # space is indistinguishable from a guess"), but until this field existed
    # the citation lived only in sidecar prose and decisions.csv text and was
    # never read back.
    #
    # This is what makes rule F work for non-metals. find_comparable() selects
    # rows by metal_center -> d_electron_count -> ligand_set, and an organic
    # has none of those: metal_center 'none' matches all 739 organic rows
    # indiscriminately, so the cross-check was gated off entirely and every
    # organic reached "converged" with no literature check at all. Analogy for
    # organics runs on chromophore (carbonyl n->pi*, conjugated pi, amide),
    # which literature.csv has no column for -- but the agent already names its
    # own comparison set when it cites what it grounded the space in. Checking
    # against those rows tests the result against the reasoning that chose it,
    # and needs no new schema.
    grounded_in: list[str] = field(default_factory=list)
    # "chemical_intuition" when the initial active space has no literature.csv
    # citation and was sized from general quantum-chemistry reasoning instead
    # (user override 2026-08-08, see CLAUDE.md "Starting a new molecule").
    # None/absent for the normal, literature-grounded case.
    grounding_type: str | None = None
    charge: int = 0
    mult_ground: int | None = None
    basis: str | None = None
    rel_method: str | None = None
    nprocs: int = 16
    maxcore_mb: int = 4000
    do_nevpt2: bool = True
    # Simple-input keyword for the PT2 method, e.g. "SC-NEVPT2" or
    # "FIC-NEVPT2" (ORCA's actual keyword for what QUESTDB calls
    # PC-NEVPT2 -- manual 3.16: "we use the term FIC-NEVPT2 in place of
    # PC-NEVPT2"). None falls back to the template's own default
    # ("SC-NEVPT2"). Manual 3.16: "NEVPT2 requires a single keyword" --
    # SC and FIC cannot both be requested in one job, so getting both
    # variants for one converged CASSCF means two attempts, each setting
    # this field before submit_attempt.
    nevpt2_keyword: str | None = None
    # Everything in the %casscf `rel` subblock is opt-in per molecule, and
    # each is requested independently -- asking for a coupling must not
    # silently also compute properties on top of it, since those cost time
    # and change the output.
    #   do_soc     spin-orbit coupling (heavier metals, ZFS/relativistic states)
    #   do_ssc     spin-spin coupling (S >= 1 with ZFS of interest, especially
    #              3d metals where the SS contribution to D can rival SOC)
    #   do_gtensor EPR g-tensor      -- needs do_soc to be meaningful
    #   do_dtensor ZFS D-tensor      -- needs do_soc and/or do_ssc
    do_soc: bool = False
    do_ssc: bool = False
    do_gtensor: bool = False
    do_dtensor: bool = False

    def to_dict(self) -> dict:
        d = asdict(self)
        d["active_space"] = self.active_space.to_dict()
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "MoleculeState":
        d = dict(d)
        active_space = d.pop("active_space", {"nel": 0, "norb": 0})
        known = {f for f in cls.__dataclass_fields__}
        extra = {k: v for k, v in d.items() if k not in known}
        d = {k: v for k, v in d.items() if k in known}
        state = cls(active_space=ActiveSpace(**active_space), **d)
        if extra:
            state.notes += f"\n[unrecognized fields preserved: {extra}]"
        return state


def state_path(mol_id: str) -> Path:
    return config.RUNS_DIR / mol_id / "state.json"


def load_state(mol_id: str) -> MoleculeState | None:
    path = state_path(mol_id)
    if not path.exists():
        return None
    with open(path) as f:
        return MoleculeState.from_dict(json.load(f))


def save_state(state: MoleculeState) -> None:
    path = state_path(state.mol_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w") as f:
        json.dump(state.to_dict(), f, indent=2)
        f.write("\n")


def append_note(state: MoleculeState, note: str) -> None:
    state.notes = (state.notes + "\n" + note).strip() if state.notes else note


def discover_molecules() -> list[str]:
    """mol_ids from molecules/*.xyz, in filename order."""
    if not config.MOLECULES_DIR.exists():
        return []
    return sorted(p.stem for p in config.MOLECULES_DIR.glob("*.xyz"))
