"""Paths and defaults, matching the layout in CLAUDE.md.

BASE_DIR defaults to the parent of the `code/` directory this package lives
in, so the agent works out of the box when run from a checkout of this
project. Override with the CASSCF_AGENT_BASE_DIR env var if needed.
"""

import os
from pathlib import Path

BASE_DIR = Path(os.environ.get("CASSCF_AGENT_BASE_DIR") or Path(__file__).resolve().parents[2])

MOLECULES_DIR = BASE_DIR / "molecules"
RUNS_DIR = BASE_DIR / "runs"
TEMPLATES_DIR = BASE_DIR / "templates"
DATABASE_DIR = BASE_DIR / "database"
LOGS_DIR = BASE_DIR / "logs"

LITERATURE_CSV = DATABASE_DIR / "literature.csv"
STRUCTURES_DIR = DATABASE_DIR / "structures"
DECISIONS_LOG = LOGS_DIR / "decisions.csv"

INPUT_TEMPLATE = "orca_casscf.inp.j2"
SBATCH_TEMPLATE = "job.sbatch.j2"

DEFAULT_MAX_ATTEMPTS = 6
POLL_INTERVAL_SECONDS = 120

# Rule E: occupation numbers just outside the active space window that
# signal the space is too small.
BOUNDARY_LOW = (0.02, 0.05)
BOUNDARY_HIGH = (1.95, 1.98)

# Rule C: orbitals inside the active space are "chemically reasonable" if
# their occupations fall solidly inside this window (i.e. genuinely
# multi-configurational, not just mis-slotted closed/virtual orbitals).
MULTICONFIG_WINDOW = (0.02, 1.98)

SLURM_FAILURE_STATES = {"FAILED", "TIMEOUT", "OUT_OF_MEMORY", "NODE_FAIL", "CANCELLED"}

# Site-specific: max walltime of the partition jobs are submitted to
# (Quest "normal" partition). Timeout bumps are clamped to this.
MAX_WALLTIME = "2-00:00:00"
