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
TERMINATED_NORMALLY_RE = re.compile(r"ORCA TERMINATED NORMALLY")

# ORCA 6.1 prints "ROOT   0:  E=   -2126.8120070831 Eh"; older formats use
# "STATE  n: ... E= <energy> Eh". Match both.
STATE_ENERGY_RE = re.compile(
    r"(?:ROOT|STATE)\s+(\d+)\s*:.*?E\s*=\s*(-?\d+\.\d+)\s*Eh", re.IGNORECASE
)

# ORCA 6.1 prints "   N(occ)=  0.60086 0.59290 ..." (lowercase occ) once per
# macro-iteration; only the last line reflects the converged wavefunction.
NOON_LINE_RE = re.compile(r"N\(occ\)\s*[:=]?\s*((?:-?\d+\.\d+\s*)+)", re.IGNORECASE)

# Final state energies: ORCA 6.1 prints one "SA-CASSCF TRANSITION ENERGIES"
# block after convergence with the lowest root and DE for every SA state.
LOWEST_ROOT_RE = re.compile(
    r"LOWEST ROOT \(ROOT \d+\s*,\s*MULT \d+\)\s*=\s*(-?\d+\.\d+)\s*Eh"
)
TRANSITION_ROW_RE = re.compile(
    r"^\s*\d+:\s+\d+\s+\d+\s+(\d+\.\d+)\s+\d+\.\d+", re.MULTILINE
)

# Loewdin/Mulliken-style per-orbital composition rows, e.g.
#   "  12   1.9834   Mo  d  62.3 %   C  p  20.1 % ..."
# Best-effort: capture orbital index and the dominant "<Atom> <l-shell>" token.
COMPOSITION_ROW_RE = re.compile(
    r"^\s*(\d+)\s+(-?\d+\.\d+)\s+([A-Za-z]{1,2})\s+([spdf])\b", re.MULTILINE
)


@dataclass
class OrcaResult:
    scf_converged: bool | None = None
    casscf_converged: bool | None = None
    hit_maxiter: bool = False
    error_termination: bool = False
    error_message: str | None = None
    state_energies: list[float] = field(default_factory=list)
    noons: list[float] = field(default_factory=list)
    # orbital_index -> (atom_symbol, ao_shell), dominant AO character per orbital
    orbital_composition: dict[int, tuple[str, str]] = field(default_factory=dict)
    raw_text: str = ""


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

    abort_match = ABORT_RE.search(text)
    error_match = ERROR_RE.search(text)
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

    # Energies and NOONs are printed once per macro-iteration; everything
    # but the last occurrence is pre-convergence noise (taking the first
    # N(occ) block caused the attempt-4 rule-E misdiagnosis, 2026-07-15).
    lowest = None
    for lowest in LOWEST_ROOT_RE.finditer(text):
        pass
    if lowest:
        e0 = float(lowest.group(1))
        # Only the FIRST contiguous run of rows after the anchor belongs to the
        # transition table. Scanning to end-of-file also swallowed the
        # "NEVPT2 CORRECTION TO THE TRANSITION ENERGY" table further down,
        # whose rows have the identical shape -- so a 3-root run parsed as 5
        # state energies, the two extras being e0 + a correction (~0.2 eV)
        # rather than a state. That matters downstream: the literature
        # cross-check compares the LOWEST nonzero gap, so it would have
        # weighed a 0.18 eV correction against literature excitation energies
        # and flagged a perfectly good result as the wrong ballpark.
        des: list[float] = []
        for line in text[lowest.end():].splitlines():
            if TRANSITION_ROW_RE.match(line):
                des.append(float(TRANSITION_ROW_RE.match(line).group(1)))
            elif des:
                break  # table ended; anything further is a different table
        result.state_energies = [e0] + [e0 + de for de in des]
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

    last_noon = None
    for last_noon in NOON_LINE_RE.finditer(text):
        pass
    result.noons = ([float(x) for x in last_noon.group(1).split()]
                    if last_noon else [])

    for m in COMPOSITION_ROW_RE.finditer(text):
        idx = int(m.group(1))
        atom, shell = m.group(3), m.group(4)
        # Keep the first (usually dominant, since ORCA lists contributions
        # in descending order) match per orbital index.
        result.orbital_composition.setdefault(idx, (atom, shell))

    return result
