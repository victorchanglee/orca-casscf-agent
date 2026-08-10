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

# Raised from 6 to 8 after the QUEST session-2/3 sweep: several molecules
# (allyl, beh, carbon_dimer, criegee_intermediate, ...) legitimately needed
# 4-5 consecutive rule-E active-space expansions -- ordinary, healthy
# convergence toward an adequate space, not a stuck loop -- and exhausted the
# old budget with nothing wrong except needing one or two more attempts. That
# was compounded by a since-fixed bug (_energy_diverging misreading resize
# jumps as divergence) that made it look worse than it was, but the budget
# itself was too tight even accounting for the bug: rule E's root-count
# sub-check (widened below) will now also compete for the same attempts.
DEFAULT_MAX_ATTEMPTS = 8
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
# well-separated states.
#
# Originally 0.05 eV (quasi-degenerate/vibronic scale), chosen by analogy and
# explicitly flagged as "not yet checked against a real sweep". It now has
# one: an external benchmark of the QUEST session-2 sweep against QUEST's own
# CASSCF references found the top root of each SA-CASSCF window scoring far
# worse than the rest (MedAE 0.92 eV vs 0.48 eV for every lower root, n=80
# vs n=246) and 51 of 123 (molecule, multiplicity) blocks requesting FEWER
# roots than QUEST's own curated reference list for that block -- e.g.
# pyrazine's singlet block requested 3 roots against 12 QUEST tabulates. Both
# are exactly what an under-sized root window predicts: the classic
# last-root-in-a-state-average is systematically less accurate, and a tight
# gap threshold was letting most of these through uncaught. Widened to 0.3 eV
# (still comfortably under typical excitation-energy spacing for the valence
# states in this sweep) to request more of the missed roots automatically.
NROOTS_EDGE_GAP_EV = 0.3

# Rule "implausible excitation energy": see decision._implausible_excitation_energy.
# Vertical excitation energies for the light main-group QUEST-set systems
# this sweep covers are never legitimately anywhere near this scale -- found
# via a real, confirmed case (cyclobutadiene's NEVPT2 table reporting DE up
# to 576 eV, a genuine perturbation-theory breakdown, likely an intruder
# state) that a single-molecule manual override caught but nothing in the
# automated ladder would have. 30 eV is generous headroom above even a core-
# level transition, which this sweep never targets, so it only fires on a
# result that is definitely corrupted, not merely surprising.
MAX_PLAUSIBLE_EXCITATION_EV = 30.0

# Rule D, weight-based composition check: the minimum percentage of an active
# orbital's total Loewdin weight that must sit on the elements the sidecar
# declared (expected_active_elements). Below this, the orbital is mostly
# built from atoms the space was never supposed to include.
#
# Deliberately weight-based rather than dominant-row based. "What is this
# orbital mostly?" is ambiguous exactly where it matters: a benzene pi
# orbital spread over six carbons at ~16.5% each has its dominant ATOM
# decided by a few tenths of a percent of numerical noise. Summing is
# unambiguous -- that orbital is 99% carbon however the noise falls, while
# the real H-contaminated carbonyl orbital that motivated this whole check
# is 68% hydrogen and only 32% C+O.
#
# 50% is deliberately permissive: it passes anything with majority declared
# character (so a legitimately polarized or partly-delocalized orbital is
# safe) and only fires when an orbital is built more from undeclared atoms
# than declared ones -- which is not a borderline judgment call. The real
# case sits at 32%, well clear of the line.
MIN_EXPECTED_ELEMENT_WEIGHT_PCT = 50.0

# Rule D, DERIVED shell check. Unlike the element check above there is no
# required sidecar field naming the shells, so the expectation is derived
# from the converged space itself -- but only when the space has an
# unambiguous character to derive. Two guards:
#
# SPACE_SHELL_DOMINANCE_PCT: the space as a whole must draw at least this
# much of its total Loewdin weight from one shell letter before any
# per-orbital judgment is made. A deliberately mixed sigma/pi/n space (a
# carbonyl, say) never reaches it and the check stays silent rather than
# inventing a character for it -- the same reason propose_reallocation
# requires a strict majority before rotating toward a "dominant" shell.
#
# MIN_ORBITAL_SHELL_WEIGHT_PCT: within such a space, an individual orbital
# carrying less than this much of the space's own character is the outlier.
#
# 30%, NOT 50%, because of sp hybridization. A Loewdin decomposition splits
# an sp hybrid ~50/50 between s and p, so at a 50% floor every sigma bonding
# orbital in a linear sp system sits exactly ON the threshold and a few
# points of ordinary numerical scatter decides whether it is flagged --
# a coin-flip false positive on a perfectly legitimate orbital, and this
# sweep is full of sp systems (diacetylene, cyanoacetylene, ethynyl,
# cyanogen, carbon_trimer, CN, CO+, NCO, ...). The real separation needed is
# between an sp hybrid (~50% p) and the s-dominated contaminant this check
# exists to catch (~12% p); 30% sits between them with ~20 points of margin
# on each side instead of zero on one.
#   sp   50% p  -> safe (20 pts clear)      sp2  67% p -> safe
#   pure pi 96% -> safe                     contaminant 12% p -> flagged
#
# KNOWN LIMITATION: a genuine s-type lone pair (~10% p) in a strongly
# p-dominant space is flagged too, and it is legitimate -- exactly the
# "minority-role orbital is a design feature, not corruption" case CLAUDE.md
# warns about. The 70% space bar filters the common mixed spaces (a carbonyl
# sigma/pi/n space pools to ~60% p and never qualifies), but a large pi space
# carrying one n orbital can clear it. Treat a shell flag on a lone-pair-like
# orbital as a hypothesis to check, not a verdict -- same standing as rule E's
# occupied-side expansion -- and revert if the rotation makes things worse.
SPACE_SHELL_DOMINANCE_PCT = 70.0
MIN_ORBITAL_SHELL_WEIGHT_PCT = 30.0

# Rule D, GEOMETRIC spectator check. Distances in Angstrom, taken from the
# .out's own CARTESIAN COORDINATES block so atom indices match the LOEWDIN
# numbering.
#
# BONDED_DISTANCE_ANG: two atoms this close or closer are treated as bonded
# neighbours. 1.9 A covers ordinary single/double bonds across the light
# main-group elements in this sweep (C-C 1.54, C-O 1.43, C=O 1.21, C-S 1.82)
# without linking atoms that merely sit near each other across a ring.
#
# ACTIVE_CORE_WEIGHT_PCT: an atom is part of the "active core" when it
# carries at least this share of the active space's total weight. Set low
# because a core atom's weight is split across many orbitals; the point is
# to separate real participants from atoms contributing almost nothing.
BONDED_DISTANCE_ANG = 1.9
ACTIVE_CORE_WEIGHT_PCT = 5.0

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
