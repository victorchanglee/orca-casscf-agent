"""Parse an ORCA CASSCF .out file per step 5 of the loop.

The literal markers below (SCF CONVERGED / SCF NOT CONVERGED / THE CASSCF
CALCULATION HAS CONVERGED / aborting the run) are as specified in CLAUDE.md
and are stable across ORCA versions. The natural-orbital-occupation and AO
composition parsing is best-effort regex over ORCA's free-form text output;
it has not been validated against a real .out file. If it misparses a given
ORCA version's formatting, prefer fixing the regexes here over hand-editing
results downstream.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from . import config

SCF_CONVERGED_RE = re.compile(r"SCF CONVERGED")
SCF_NOT_CONVERGED_RE = re.compile(r"SCF NOT CONVERGED")
# ORCA signals CASSCF convergence with several different nouns depending on
# version and on which criterion was met:
#   "THE CASSCF CALCULATION HAS CONVERGED"  (older versions / CLAUDE.md)
#   "THE CAS-SCF ENERGY   HAS CONVERGED"    (energy criterion, ETol)
#   "THE CAS-SCF GRADIENT HAS CONVERGED"    (gradient criterion, GTol)
# All three mean converged -- manual 3.13.2.1 defines convergence as the
# energy no longer changing OR the orbital gradient reaching GTol, so the
# gradient banner is a success, not a partial result. Missing GRADIENT made
# a real converged 6.1.0 run parse as casscf_converged=False, which sent a
# finished calculation back around the escalation ladder.
CASSCF_CONVERGED_RE = re.compile(
    r"THE CAS-?SCF (?:CALCULATION|ENERGY|GRADIENT)\s+HAS CONVERGED"
    # A FOURTH form, printed by the TRAH orbital optimizer (and not by the
    # default SuperCI_PT): a SUCCESS banner reading "CASSCF CONVERGED AFTER
    # <n> CYCLES" with none of the three "HAS CONVERGED" phrasings anywhere
    # in the file. Rule C's own escalation ladder switches orbstep to TRAH,
    # so the agent reaches this output style by following the policy -- and
    # without this alternative a genuinely converged run parsed as FAILED,
    # sending the ladder on to switch orbstep again (NR) instead of reading
    # the result. Caught on acetaldehyde attempt 3, where NEVPT2 had run to
    # completion in the same file -- which ORCA refuses to do on an
    # unconverged CASSCF, and which CLAUDE.md names as the tell that the
    # parse, not the run, is wrong.
    r"|CAS-?SCF\s+CONVERGED\s+AFTER\s+\d+\s+CYCLES",
    re.IGNORECASE,
)

# "   Active         9 -   14 (   6 orbitals)" from the "Determined orbital
# ranges:" block. Printed by every orbstep, and the anchor the NOON fallback
# below needs: it names the active MO indices outright, so the active window
# never has to be inferred from which occupations "look" fractional. That
# distinction matters -- an active orbital pinned at exactly 2.0000 or 0.0000
# is precisely the rule-D spectator case, and a fractional-looking filter
# would silently drop it and misalign the whole window.
ACTIVE_ORBITAL_RANGE_RE = re.compile(
    r"^\s*Active\s+(\d+)\s*-\s*(\d+)\s*\(", re.MULTILINE
)
# Evidence the CASSCF iterations actually started — the bare word "CASSCF"
# is not enough, it appears in ORCA's contributor banner on every run.
CASSCF_STARTED_RE = re.compile(r"(CAS-?SCF ITERATIONS|MACRO-ITERATION)", re.IGNORECASE)
MAXITER_HIT_RE = re.compile(r"(maximum number of iterations|max.*iter.*exceed)", re.IGNORECASE)
ABORT_RE = re.compile(r"aborting the run", re.IGNORECASE)
# ORCA error styles seen in practice: a line starting with ERROR, C++-style
# "Something::Error", the FATAL ERROR banner, and the explicit terminations.
ERROR_RE = re.compile(
    r"(^\s*ERROR\b|::Error\b|FATAL ERROR|SEGMENTATION FAULT|ORCA finished by error termination)",
    re.IGNORECASE | re.MULTILINE,
)
# Benign, self-recovered CI-solver cache miss: ORCA prints "Error: cannot
# find coupling coefficient file ... ==> computing them on the fly" and then
# continues -- CASSCF/NEVPT2 complete normally afterward (confirmed on a real
# naphthalene run: CASSCF converged with a "HAS CONVERGED" banner and a full
# NEVPT2 transition-energy table followed this message). Matching ERROR_RE
# on this line alone produced a false error_termination that masked a
# perfectly good, fully-converged result. Only this specific, documented
# self-recovery pattern is excluded -- a genuine "cannot find X" without the
# "computing ... on the fly" recovery text still counts as a real error.
BENIGN_CI_CACHE_MISS_RE = re.compile(
    r"Error: cannot find coupling coefficient file.{0,200}?computing them on the fly",
    re.IGNORECASE | re.DOTALL,
)
# Benign, self-recovered MOREAD orthogonalization warning: ORCA prints
# "found <tiny e-10 number> between <i> and <j> - redoing schmidt" one or
# more times while Gram-Schmidt-orthogonalizing orbitals read in via MOREAD,
# occasionally followed by "ERROR IN SCHMIDT-MATRIX IS NOT UNITARY" -- but
# this is a numerical-noise warning during the INITIAL GUESS step, not a
# failure: ORCA proceeds directly to ORBITAL ROTATIONS / INITIAL GUESS DONE
# and CASSCF converges normally afterward (confirmed on a real naphthalene
# run: CAS-SCF ENERGY HAS CONVERGED followed the message by ~6000 lines, full
# NEVPT2 output followed that). Matching ERROR_RE on the "ERROR IN
# SCHMIDT-MATRIX" line alone produced a false error_termination that masked a
# perfectly good, fully-converged result -- the same failure mode the CI
# cache-miss benign pattern above was added for. Only this specific,
# documented self-recovery text is excluded.
BENIGN_SCHMIDT_ORTHOGONALIZATION_RE = re.compile(
    r"(?:found [-\d.e]+ between \d+ and \d+\s*-\s*redoing schmidt\s*)*"
    r"ERROR IN SCHMIDT-MATRIX IS NOT UNITARY",
    re.IGNORECASE,
)
TERMINATED_NORMALLY_RE = re.compile(r"ORCA TERMINATED NORMALLY")

# Geometry, read from the .out rather than the .xyz on purpose: ORCA prints
# it in ITS OWN atom order, which is the same order the LOEWDIN block indexes
# by. Reading the .xyz separately would risk a silent index mismatch if ORCA
# ever reordered. Feeds decision.py's geometric spectator check, which needs
# to know how far an orbital's atom sits from the rest of the active space.
CARTESIAN_HEADER_RE = re.compile(r"CARTESIAN COORDINATES \(ANGSTROEM\)")
# "  C      0.000000    0.000000    1.200000"
CARTESIAN_ROW_RE = re.compile(
    r"^\s*([A-Za-z]{1,2})\s+(-?\d+\.\d+)\s+(-?\d+\.\d+)\s+(-?\d+\.\d+)\s*$"
)

# ORCA 6.1 prints "ROOT   0:  E=   -2126.8120070831 Eh"; older formats use
# "STATE  n: ... E= <energy> Eh". Match both.
STATE_ENERGY_RE = re.compile(
    r"(?:ROOT|STATE)\s+(\d+)\s*:.*?E\s*=\s*(-?\d+\.\d+)\s*Eh", re.IGNORECASE
)

# ORCA 6.1 prints "   N(occ)=  0.60086 0.59290 ..." (lowercase occ) once per
# macro-iteration; only the last line reflects the converged wavefunction.
NOON_LINE_RE = re.compile(r"N\(occ\)\s*[:=]?\s*((?:-?\d+\.\d+\s*)+)", re.IGNORECASE)

# Final state energies: ORCA 6.1 prints a "SA-CASSCF TRANSITION ENERGIES"
# block after convergence with the lowest root and DE for every SA state,
# and -- when do_nevpt2 is on and it succeeds -- a SEPARATE "NEVPT2
# TRANSITION ENERGIES" block afterward with the dynamic-correlation-corrected
# lowest root and DEs (not to be confused with "NEVPT2 CORRECTION TO THE
# TRANSITION ENERGY", a third, differently-shaped table of per-state deltas
# further down still). Each header is followed by its own "LOWEST ROOT" line.
# MULT is captured too -- it's what lets the near-degeneracy check (rule E,
# root-count sub-check) look at one multiplicity's own root window rather
# than the whole SA problem's merged energy ordering.
SA_CASSCF_TRANSITION_HEADER_RE = re.compile(r"SA-CASSCF TRANSITION ENERGIES")
NEVPT2_TRANSITION_HEADER_RE = re.compile(r"\bNEVPT2 TRANSITION ENERGIES")
# The root index is captured, not just discarded, because it is not always 0:
# ORCA numbers roots by their CASSCF energy ordering, but NEVPT2's dynamic
# correlation correction can re-rank them, so the state NEVPT2 reports as
# actually lowest can be a different root index than CASSCF's root 0 (seen on
# a real run, scf attempt 1: "LOWEST ROOT (ROOT 2, MULT 1)" -- root 2, not 0,
# was the true NEVPT2 reference; the transition rows below it correctly never
# list root 2, since it IS the reference DE=0 state, but the old code seeded
# root 0 -- which DOES appear in the table with a nonzero DE here -- as the
# zero point instead, corrupting every state's DE by root 2's actual energy).
# Under `! UseSym` ORCA appends an IRREP field to this line and an IRREP
# COLUMN to the table below it:
#     LOWEST ROOT (ROOT 0, MULT 1, IRREP  A') =  -153.024072984 Eh
#     STATE   ROOT MULT IRREP DE/a.u.    DE/eV
#        1:    0    1   A"   0.166580     4.533
# Without the optional groups below, NEITHER regex matches a symmetry run, so
# state_energies/roots_by_mult/nevpt2_* all come back empty or wrong while the
# run itself is perfectly healthy -- and state.json then records an EXCITED
# root as best_converged_energy, which is what the divergence give-up
# condition and best_converged_gbw selection both read. Measured on
# questdb_match/runs/acetaldehyde__s01/attempt_02.
LOWEST_ROOT_RE = re.compile(
    r"LOWEST ROOT \(ROOT (\d+)\s*,\s*MULT (\d+)"
    r"(?:\s*,\s*IRREP\s+(\S+))?\s*\)\s*=\s*(-?\d+\.\d+)\s*Eh"
)
# "STATE   ROOT MULT  DE/a.u.    DE/eV    DE/cm**-1" (manual 3.13, "SA-CASSCF
# TRANSITION ENERGIES" worked example): state index, root-within-its-own-mult-
# block, mult, then DE/a.u. -- the group this parser has always used, since
# adding it to the LOWEST ROOT energy (in Eh) gives the right absolute energy
# without a unit conversion.
TRANSITION_ROW_RE = re.compile(
    # The optional irrep group MUST start with a letter. Written as (\S+)? it
    # swallows the DE/a.u. column on a symmetry-FREE run and DE/eV is then read
    # as DE/a.u., inflating every excitation energy by a factor of 27.2 -- and
    # the run still parses "successfully". Caught only by keeping a known-good
    # symmetry-free output as a regression case.
    r"^\s*\d+:\s+(\d+)\s+(\d+)\s+(?:([A-Za-z][\w'\"+-]*)\s+)?(\d+\.\d+)\s+\d+\.\d+",
    re.MULTILINE
)

# ORCA 6.1 prints orbital composition as a COLUMN matrix, not one row per
# orbital: MOs run across in chunks of six, and each row is one (atom, AO
# shell) basis grouping.
#
#     LOEWDIN ORBITAL-COMPOSITIONS
#     ----------------------------
#                           0         1         2     <- MO indices
#                      -20.62590 -11.30209 -11.24092  <- orbital energies
#                        2.00000   2.00000   2.00000  <- occupations
#                       --------  --------  --------
#      0 C  s               0.1      93.6       0.1   <- atom idx, element, shell, %
#      0 C  px              0.3       0.0       0.2
#
# The previous regex expected "12  1.9834  Mo  d  62.3 %" -- one row per
# orbital, a shape ORCA does not emit here -- so composition parsed as empty
# on every real run, which in turn left rule D unable to identify a rotation
# partner.
COMPOSITION_HEADER_RE = re.compile(r"LOEWDIN ORBITAL-COMPOSITIONS")
# "  0 C  px      0.3   93.6  ..." -> atom index, element, shell, then values.
COMPOSITION_MATRIX_ROW_RE = re.compile(
    r"^\s*(\d+)\s+([A-Za-z]{1,2})\s+([spdfgh][\w+-]*)\s+((?:-?\d+\.\d+\s*)+)$"
)
# A chunk header is a bare run of ascending integers: "   0   1   2   3".
COMPOSITION_INDEX_ROW_RE = re.compile(r"^\s*\d+(?:\s+\d+)*\s*$")


@dataclass
class OrcaResult:
    scf_converged: bool | None = None
    casscf_converged: bool | None = None
    hit_maxiter: bool = False
    error_termination: bool = False
    error_message: str | None = None
    # CASSCF-level (from the "SA-CASSCF TRANSITION ENERGIES" block
    # specifically, never NEVPT2's own restatement of the same table shape --
    # see the two header regexes above). This is what the escalation ladder
    # reasons about: NOON-based checks, best_converged_gbw, _energy_diverging
    # all concern the CASSCF wavefunction itself, and NEVPT2 is a one-shot
    # perturbative correction on top of it with no "convergence" of its own.
    state_energies: list[float] = field(default_factory=list)
    # multiplicity -> {root index within that mult's block -> DE in eV
    # relative to the global ground state}. The ground multiplicity's own
    # root 0 IS the reference (DE=0) and never gets a row in the transition
    # table, so it's seeded in explicitly rather than left missing. Empty
    # when the transition table can't be found, same as noons/composition.
    roots_by_mult: dict[int, dict[int, float]] = field(default_factory=dict)
    # NEVPT2-corrected counterparts, from the separate "NEVPT2 TRANSITION
    # ENERGIES" block -- empty when do_nevpt2 was off, or NEVPT2 didn't run
    # (e.g. CASSCF itself didn't converge). This is the more accurate number
    # for comparing against literature/experiment (rule F's cross-check
    # prefers it when present -- see orchestrator.record_attempt) and against
    # a QUEST reference column at the matching level of theory (sc_nevpt2_eV,
    # not casscf_eV). Before this field existed, state_energies/roots_by_mult
    # silently became these NEVPT2 numbers whenever NEVPT2 ran (LOWEST_ROOT_RE
    # matched "last occurrence in the file", which was NEVPT2's own restated
    # anchor, not CASSCF's) -- verified against real .out files (acrolein,
    # cyanoformaldehyde) where the exported "CASSCF" excitation energies were
    # actually the NEVPT2-corrected ones, silently mismatching QUEST's
    # bare-CASSCF reference column in the QUEST benchmark comparison.
    nevpt2_state_energies: list[float] = field(default_factory=list)
    nevpt2_roots_by_mult: dict[int, dict[int, float]] = field(default_factory=dict)
    # (mult, irrep, root) -> DE in eV. Under `! UseSym` each irrep block
    # numbers its roots from 0, so (mult, root) is NOT unique and
    # roots_by_mult silently collapses blocks onto each other; this keeps
    # them apart. irrep is None when symmetry is off, where it degenerates
    # to the same information roots_by_mult already carries.
    roots_by_block: dict[tuple, float] = field(default_factory=dict)
    nevpt2_roots_by_block: dict[tuple, float] = field(default_factory=dict)
    noons: list[float] = field(default_factory=list)
    # orbital_index -> (atom_symbol, ao_shell, atom_index), dominant AO
    # character per orbital. atom_index is ORCA's own 0-indexed atom number
    # from the LOEWDIN block (matches the .xyz file's atom order) -- lets a
    # caller distinguish "this orbital is carbon" from "this orbital is THIS
    # specific carbon", which element alone can't (decision.find_element_
    # mismatch's expected_active_atoms check).
    orbital_composition: dict[int, tuple[str, str, int]] = field(default_factory=dict)
    # TOTAL Loewdin weight per MO, aggregated three ways. The dominant-row
    # view above answers "what is this orbital mostly?", which is ambiguous
    # exactly where it matters most: a benzene pi orbital spread over six
    # carbons at ~16.5% each has its dominant ATOM decided by a few tenths of
    # a percent of numerical noise. Summing instead is unambiguous -- that
    # same orbital is 99% carbon however the noise falls, while the real
    # H-contaminated carbonyl orbital is 68% hydrogen / only 32% C+O.
    # These are what decision.find_composition_mismatch reasons about;
    # percentages are ORCA's own, so each MO's values sum to ~100.
    orbital_element_weights: dict[int, dict[str, float]] = field(default_factory=dict)
    # Shell letter only (s/p/d/f) -- ORCA's px/pz/dx2y2/f-3 collapsed, so
    # "how much p character" is one lookup.
    orbital_shell_weights: dict[int, dict[str, float]] = field(default_factory=dict)
    orbital_atom_weights: dict[int, dict[int, float]] = field(default_factory=dict)
    # atom index -> (element, x, y, z) in Angstrom, in ORCA's own atom order
    # so the indices match orbital_atom_weights. Empty if the block is absent.
    geometry: dict[int, tuple[str, float, float, float]] = field(default_factory=dict)
    # Absolute MO index -> occupation, from the same LOEWDIN block. Needed to
    # tell an occupied rotation partner from a virtual one.
    orbital_occupations: dict[int, float] = field(default_factory=dict)
    raw_text: str = ""


def _parse_transition_block(
    text: str, search_from: int,
) -> tuple[float | None, list[float], dict[int, dict[int, float]],
           dict[tuple[int, "str | None", int], float]]:
    """Parse one "LOWEST ROOT (...) = ... Eh" anchor plus its transition-energy
    rows, starting the search at or after search_from (a section header's end
    position -- see SA_CASSCF_TRANSITION_HEADER_RE / NEVPT2_TRANSITION_HEADER_RE).

    Returns (e0 in Hartree, [DE/a.u. per row, in table order], roots_by_mult).
    (None, [], {}) if no LOWEST ROOT line is found from search_from onward.

    Only the FIRST contiguous run of rows after the anchor belongs to this
    table -- stopping at the first non-matching line (rather than scanning to
    end-of-file) is what keeps this from also swallowing a later, differently
    shaped table with the same row format (e.g. "NEVPT2 CORRECTION TO THE
    TRANSITION ENERGY", further down still even after the NEVPT2 TRANSITION
    ENERGIES table this function is also used for).
    """
    lowest = LOWEST_ROOT_RE.search(text, search_from)
    if not lowest:
        return None, [], {}, {}
    ground_root = int(lowest.group(1))
    ground_mult = int(lowest.group(2))
    ground_irrep = lowest.group(3)          # None when symmetry is off
    e0 = float(lowest.group(4))
    des: list[float] = []
    roots_by_mult: dict[int, dict[int, float]] = {ground_mult: {ground_root: 0.0}}
    # Under symmetry a (mult, root) pair no longer identifies a state: each
    # irrep block numbers its own roots from 0, so several blocks share
    # (mult, 0). Keyed by (mult, irrep, root) it stays unique either way.
    roots_by_block: dict[tuple[int, str | None, int], float] = {
        (ground_mult, ground_irrep, ground_root): 0.0
    }
    for line in text[lowest.end():].splitlines():
        m = TRANSITION_ROW_RE.match(line)
        if m:
            root, mult = int(m.group(1)), int(m.group(2))
            irrep, de_au = m.group(3), float(m.group(4))
            des.append(de_au)
            roots_by_mult.setdefault(mult, {})[root] = de_au * config.HARTREE_TO_EV
            roots_by_block[(mult, irrep, root)] = de_au * config.HARTREE_TO_EV
        elif des:
            break  # table ended; anything further is a different table
    return e0, des, roots_by_mult, roots_by_block


def parse_orca_output(out_path: Path) -> OrcaResult:
    text = out_path.read_text(errors="replace")
    result = OrcaResult(raw_text=text)

    if SCF_NOT_CONVERGED_RE.search(text):
        result.scf_converged = False
    elif SCF_CONVERGED_RE.search(text):
        result.scf_converged = True

    if CASSCF_CONVERGED_RE.search(text):
        result.casscf_converged = True
    elif CASSCF_STARTED_RE.search(text):
        result.casscf_converged = False
    # else: None — CASSCF never started (SCF failure or earlier error)

    result.hit_maxiter = bool(MAXITER_HIT_RE.search(text)) and not result.casscf_converged

    benign_spans = (
        [m.span() for m in BENIGN_CI_CACHE_MISS_RE.finditer(text)]
        + [m.span() for m in BENIGN_SCHMIDT_ORTHOGONALIZATION_RE.finditer(text)]
    )
    abort_match = ABORT_RE.search(text)
    error_match = next(
        (m for m in ERROR_RE.finditer(text)
         if not any(start <= m.start() < end for start, end in benign_spans)),
        None,
    )
    if abort_match or error_match:
        result.error_termination = True
        idx = (abort_match or error_match).start()
        result.error_message = text[max(0, idx - 100):idx + 200].strip()
    elif not TERMINATED_NORMALLY_RE.search(text):
        # This parser only runs after the job has left the queue, so a
        # missing "ORCA TERMINATED NORMALLY" means ORCA died even if no
        # recognizable error marker was printed.
        result.error_termination = True
        result.error_message = "output ends without 'ORCA TERMINATED NORMALLY' (no explicit error marker found)"

    casscf_header = SA_CASSCF_TRANSITION_HEADER_RE.search(text)
    e0, des, roots_by_mult, roots_by_block = (
        _parse_transition_block(text, casscf_header.end()) if casscf_header
        else (None, [], {}, {}))
    if e0 is not None:
        result.state_energies = [e0] + [e0 + de for de in des]
        result.roots_by_mult = roots_by_mult
        result.roots_by_block = roots_by_block
    else:
        # No transition-energies block (e.g. non-converged run): fall back
        # to the last macro-iteration's ROOT lines, deduplicated by root
        # index restarting at 0.
        roots: list[float] = []
        for m in STATE_ENERGY_RE.finditer(text):
            if int(m.group(1)) == 0 and roots:
                roots = []
            roots.append(float(m.group(2)))
        result.state_energies = roots

    nevpt2_header = NEVPT2_TRANSITION_HEADER_RE.search(text)
    if nevpt2_header:
        e0_pt2, des_pt2, roots_by_mult_pt2, roots_by_block_pt2 = _parse_transition_block(
            text, nevpt2_header.end())
        if e0_pt2 is not None:
            result.nevpt2_state_energies = [e0_pt2] + [e0_pt2 + de for de in des_pt2]
            result.nevpt2_roots_by_mult = roots_by_mult_pt2
            result.nevpt2_roots_by_block = roots_by_block_pt2

    last_noon = None
    for last_noon in NOON_LINE_RE.finditer(text):
        pass
    result.noons = ([float(x) for x in last_noon.group(1).split()]
                    if last_noon else [])

    (result.orbital_composition, result.orbital_occupations,
     result.orbital_element_weights, result.orbital_shell_weights,
     result.orbital_atom_weights) = parse_orbital_compositions(text)

    # NOON fallback for optimizers that print no "N(occ)=" line at all.
    # TRAH is one: it converges, reports its SUCCESS banner, and never emits
    # the per-macro-iteration occupation summary, leaving result.noons empty
    # -- which silently disables EVERY occupation-based check in the ladder
    # (rule E's boundaries, rule C's window, rule D's active-window lookup),
    # so a converged run would be judged on no occupation evidence whatever.
    #
    # The occupations themselves are not missing, only that one line: the
    # LOEWDIN block above already carries them per MO, and
    # decision.locate_active_window's docstring states the identity this
    # relies on -- "the natural occupations ORCA reports for the active space
    # are the same numbers that appear against those MOs in the LOEWDIN
    # block". So slice the declared active range out of what was just parsed
    # rather than re-deriving anything. Verified on acetaldehyde attempt 3:
    # MOs 9-14 give 1.97311 1.79093 1.33676 0.54312 0.33481 0.02126, summing
    # to exactly 6.000 = the run's own "Number of active electrons ... 6".
    if not result.noons and result.orbital_occupations:
        active_range = ACTIVE_ORBITAL_RANGE_RE.search(text)
        if active_range:
            first, last = int(active_range.group(1)), int(active_range.group(2))
            window = [result.orbital_occupations.get(mo) for mo in range(first, last + 1)]
            # Only if every orbital in the declared range was actually parsed;
            # a partial window would misalign locate_active_window rather than
            # fail loudly.
            if window and all(o is not None for o in window):
                result.noons = window
    result.geometry = parse_geometry(text)

    return result


def parse_geometry(text: str) -> dict[int, tuple[str, float, float, float]]:
    """atom index -> (element, x, y, z) from the LAST CARTESIAN COORDINATES
    (ANGSTROEM) block, in ORCA's own atom order.

    The last block, not the first: a geometry optimization prints one per
    step, and the converged wavefunction the LOEWDIN analysis describes
    belongs to the final geometry. For the single-point runs this project
    submits there is only one block, so this is a no-op safeguard.
    """
    last_header = None
    for last_header in CARTESIAN_HEADER_RE.finditer(text):
        pass
    if last_header is None:
        return {}

    geometry: dict[int, tuple[str, float, float, float]] = {}
    for line in text[last_header.end():].splitlines():
        stripped = line.strip()
        if not stripped or set(stripped) <= {"-", " "}:
            continue
        row = CARTESIAN_ROW_RE.match(line)
        if not row:
            if geometry:
                break  # first contiguous run only; the table has ended
            continue
        element, x, y, z = row.groups()
        geometry[len(geometry)] = (element, float(x), float(y), float(z))
    return geometry


def parse_orbital_compositions(text: str) -> tuple[
    dict[int, tuple[str, str, int]],
    dict[int, float],
    dict[int, dict[str, float]],
    dict[int, dict[str, float]],
    dict[int, dict[int, float]],
]:
    """Per-MO composition from the LOEWDIN ORBITAL-COMPOSITIONS column matrix.

    Returns, all keyed by absolute MO index so they line up with the indices
    `rotate {i,j,angle}` expects:
      (dominant (element, shell, atom_idx),
       occupation,
       total weight by element,
       total weight by shell letter,
       total weight by atom index)

    The dominant tuple is the single largest contribution -- it identifies an
    orbital's character (on a planar molecule a dominant `pz` means pi, while
    `s`/`px`/`py` mean sigma or a lone pair) and is what the older
    positional checks use.

    The three weight dicts sum ORCA's percentages instead of taking the
    maximum, which is what makes a composition judgment robust. "Mostly
    what?" is ambiguous for a delocalized orbital -- a benzene pi spread over
    six carbons at ~16.5% each has its dominant ATOM decided by numerical
    noise -- whereas "how much of this orbital sits on carbon" is 99%
    regardless of how the noise falls. Shell keys are collapsed to the first
    letter (ORCA's px/pz/dx2y2/f-3 -> p/p/d/f).
    """
    header = COMPOSITION_HEADER_RE.search(text)
    if not header:
        return {}, {}, {}, {}, {}

    best: dict[int, tuple[float, str, str, int]] = {}   # mo -> (percent, element, shell, atom_idx)
    occupations: dict[int, float] = {}
    element_weights: dict[int, dict[str, float]] = {}
    shell_weights: dict[int, dict[str, float]] = {}
    atom_weights: dict[int, dict[int, float]] = {}
    columns: list[int] = []
    pending_numeric: list[list[float]] = []

    for line in text[header.end():].splitlines():
        stripped = line.strip()
        # Blank, or the dashed separator -- which is "--------  --------",
        # so the space has to be allowed for as well as the dash.
        if not stripped or set(stripped) <= {"-", " "}:
            continue

        row = COMPOSITION_MATRIX_ROW_RE.match(line)
        if row:
            atom_idx_str, element, shell, values = row.groups()
            atom_idx = int(atom_idx_str)
            shell_letter = shell[:1].lower()
            for col, value in zip(columns, [float(v) for v in values.split()]):
                if value > best.get(col, (0.0, "", "", -1))[0]:
                    best[col] = (value, element, shell, atom_idx)
                # Sum every row, not just the winner: ORCA emits one row per
                # (atom, AO shell), so an orbital's real character is the
                # total across rows, not whichever single row happened to
                # come out largest.
                element_weights.setdefault(col, {})[element] = (
                    element_weights.setdefault(col, {}).get(element, 0.0) + value)
                shell_weights.setdefault(col, {})[shell_letter] = (
                    shell_weights.setdefault(col, {}).get(shell_letter, 0.0) + value)
                atom_weights.setdefault(col, {})[atom_idx] = (
                    atom_weights.setdefault(col, {}).get(atom_idx, 0.0) + value)
            continue

        if COMPOSITION_INDEX_ROW_RE.match(line):
            # New chunk of MO columns. The two numeric rows that follow are
            # orbital energies then occupations.
            columns = [int(x) for x in stripped.split()]
            pending_numeric = []
            continue

        # Energies/occupations rows: bare floats, no leading atom label.
        try:
            pending_numeric.append([float(x) for x in stripped.split()])
        except ValueError:
            # Any other text means the composition block has ended.
            if columns and best:
                break
            continue
        if len(pending_numeric) == 2 and len(pending_numeric[1]) == len(columns):
            occupations.update(dict(zip(columns, pending_numeric[1])))

    composition = {mo: (element, shell, atom_idx) for mo, (_pct, element, shell, atom_idx) in best.items()}
    return composition, occupations, element_weights, shell_weights, atom_weights
