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

# How many SLURM jobs the concurrent driver (orchestrator.run_until_done_concurrent)
# keeps in flight at once, across different molecules. CLAUDE.md's "one attempt
# in flight at a time" rule (step 1) is scoped to a single molecule, not the
# whole sweep -- but this cap should still stay comfortably under the site's
# QOS ceilings (site/config.json partition notes: part-shared's MaxTRESPU is
# 2048 CPUs/user, and part-debug allows only 1 job/user regardless of this
# setting), and under it deliberately: only a fraction of the sweep has
# exercised the current decision.py ladder so far, so a systematic bug there
# should waste at most this many concurrent jobs' worth of cluster time, not
# the whole sweep at once.
MAX_CONCURRENT_JOBS = 20

HARTREE_TO_EV = 27.211386

# Rule E: occupation numbers just outside the active space window that
# signal the space is too small.
BOUNDARY_LOW = (0.02, 0.05)
BOUNDARY_HIGH = (1.95, 1.98)

# Rule E, corrected. The space is too small when its EDGE orbitals are still
# strongly correlating, because that is correlation being cut off by the
# window. NOONs come energy-ordered, so noons[0] is the lowest active orbital
# and noons[-1] the highest.
#
# The bands above test the opposite -- an edge orbital sitting at 1.97 or 0.03
# is barely correlating, which means the window has already reached the edge of
# correlation and is adequate, not too small. Measured across the four
# molecules run so far, the band test fired once (alch2, where expanding was
# actively harmful) and stayed silent in the two cases where expanding
# demonstrably helped. It is anti-correlated with the truth, so these
# thresholds replace it for rule E.
EDGE_OCCUPIED_MIN = 1.95   # noons[0] below this -> correlation cut off below
EDGE_VIRTUAL_MAX = 0.05    # noons[-1] above this -> correlation cut off above

# Rule C: orbitals inside the active space are "chemically reasonable" if
# their occupations fall solidly inside this window (i.e. genuinely
# multi-configurational, not just mis-slotted closed/virtual orbitals).
MULTICONFIG_WINDOW = (0.02, 1.98)

# Rule D: how close to 2.0 or 0.0 an active orbital must sit before it counts
# as a *spectator* worth rotating out. Deliberately much tighter than
# MULTICONFIG_WINDOW: being outside that window makes an orbital weakly
# correlating, which is not the same as contributing nothing, and only the
# latter justifies giving up its slot.
#
# Both acrolein rotations looked identical on the old test (mixed sigma/pi
# space, pi dominant 75-80%, an in-plane spectator swapped for a pz). What
# separated them was how hard the spectator was pinned:
#   attempt 1  spectator 1.99735 (0.0027 from 2.0) -- swap HELPED, n->pi* error
#              +0.272 eV -> +0.053 eV
#   attempt 5  spectators 1.98399 / 0.01698 (0.016 / 0.017 out) -- swap COLLAPSED
#              a converged, NEVPT2-complete CAS(8,7) into a degenerate
#              1.99999/1.99997/1.66666/1.66666/0.66669/0.00003/0.00000 solution
#              that would not converge at all
# 0.005 sits between the two. The carbonyl n(O) lone pair is why the character
# test alone cannot separate these cases: an n->pi* space is deliberately mixed
# sigma+pi, so "minority character" is a design feature, not an error, and
# pinning is the only honest evidence that a slot is being wasted.
SPECTATOR_PINNED_TOL = 0.005

# Rule E, root-count sub-check: the gap between the two highest-energy roots
# requested for a single multiplicity, below which the top of that
# multiplicity's window is judged to be sitting inside a near-degenerate
# manifold that nroots cut off mid-way, rather than at a natural gap between
# well-separated states. 0.05 eV is roughly the scale of quasi-degenerate/
# vibronic coupling -- chosen by analogy to that scale, not from a sweep of
# real runs the way EDGE_OCCUPIED_MIN/EDGE_VIRTUAL_MAX were. Revisit once
# there's real data to check it against.
NROOTS_EDGE_GAP_EV = 0.05

SLURM_FAILURE_STATES = {"FAILED", "TIMEOUT", "OUT_OF_MEMORY", "NODE_FAIL", "CANCELLED"}

# ORCA scratch files left behind in an attempt directory (see .gitignore's
# "ORCA scratch files, wherever they land"). *.gbw is deliberately excluded --
# it's the orbital file the next attempt reads back via moinp/last_gbw, even
# from a failed attempt (e.g. a partially-converged SCF guess). "*.tmp*"
# (not just "*.tmp") because parallel/NEVPT2 runs number scratch per rank,
# e.g. "<mol>.propint.tmp.0", "<mol>.nev.a_tv.tmp.proc5.0" -- these contain
# ".tmp." but don't end in it. Deliberately NOT "*.densities*": that would
# also sweep up "<mol>.densitiesinfo", which is a real persistent output
# alongside .out, not scratch. "*.bas0".."*.bas5" are per-shell integral
# scratch, regenerated fresh every run and never read back.
SCRATCH_GLOBS = ("*.tmp*", "*.densities", "*.bas[0-9]")
