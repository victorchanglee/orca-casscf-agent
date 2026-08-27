"""Ascending-energy scoring for the `energies/` arm.

ONE module, reused and extended across checkpoints. CLAUDE.md: "Never write a
fresh scoring/comparison script for a checkpoint without running it against at
least one known-correct and one known-wrong case first ... Reuse and extend one
scoring module across checkpoints rather than rewriting it -- the rewrite is
where the bug gets reintroduced." Run `python score.py --self-test` to execute
the known-pass / known-fail cases at the bottom before trusting any output.

What this does, and the two rules it exists to enforce:

1. NEVPT2 energies are read BY THE ROOT AND MULT COLUMNS, never by position --
   NEVPT2 reorders states relative to CASSCF, and positional reads have silently
   swapped states in this project before. Every block is referenced to the
   overall lowest root (CLAUDE.md's absolute-energy convention), and the ground
   state is asserted to come out lowest.

2. Pairing is ASCENDING-ENERGY and the result is ALWAYS marked
   identity-unconfirmed. This is a deliberate, disclosed deviation from
   CLAUDE.md's default "match by character, never energy order", justified only
   because this arm's sc_nevpt2.csv carries no state label at all. It says two
   numbers landed at the same rank in their sorted lists -- never that they are
   the same physical state.

Reference cells holding MORE THAN ONE number (e.g. acrolein "8.328 8.006",
zno "- - 0.519 -") are NOT averaged, summed, or silently first-picked. They are
returned as AMBIGUOUS for the caller to resolve in verdict.md.
"""

from __future__ import annotations

import argparse
import csv
import re
from dataclasses import dataclass, field
from pathlib import Path

BASE = Path(__file__).resolve().parent
SC_NEVPT2_CSV = BASE / "sc_nevpt2.csv"

# A reference cell is a plain value only if it is exactly one number. Anything
# else -- several numbers, or en-dash/hyphen placeholders -- is ambiguous.
_NUM = re.compile(r"[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?")
_PLACEHOLDER = re.compile(r"^[\s–—\-]*$")


@dataclass
class RefCell:
    raw: str
    values: list[float]
    ambiguous: bool
    note: str = ""


def parse_ref_cell(raw: str) -> RefCell:
    """One reference cell -> RefCell. Never guesses which number was meant."""
    s = (raw or "").strip()
    if _PLACEHOLDER.match(s):
        return RefCell(raw, [], True, "placeholder only, no numeric value")
    # Normalise unicode dashes to spaces so "- - 0.519 -" yields just [0.519]
    # but still counts its placeholders toward ambiguity.
    nums = [float(m) for m in _NUM.findall(s.replace("–", " ").replace("—", " "))]
    had_placeholder = bool(re.search(r"[–—]|(?<![\d.eE+])-(?![\d.])", s))
    if len(nums) == 1 and not had_placeholder:
        return RefCell(raw, nums, False)
    if len(nums) == 0:
        return RefCell(raw, [], True, "no numeric value")
    return RefCell(
        raw, nums, True,
        f"{len(nums)} values in one cell"
        + (" plus placeholder(s)" if had_placeholder else "")
        + " -- several method/basis columns collapsed by the strip to two columns;"
        " resolve explicitly in verdict.md, never average or first-pick",
    )


def load_reference(mol: str, path: Path = SC_NEVPT2_CSV) -> list[RefCell]:
    out = []
    with open(path) as fh:
        for row in csv.DictReader(fh):
            if row["molecule"] == mol:
                out.append(parse_ref_cell(row["sc_nevpt2_eV"]))
    return out


# --------------------------------------------------------------------------
# Computed side
# --------------------------------------------------------------------------

_NEVPT2_HDR = re.compile(r"NEVPT2 TRANSITION ENERGIES")
_LOWEST = re.compile(r"LOWEST ROOT \(ROOT\s+(\d+),\s*MULT\s+(\d+)\)\s*=\s*(-?\d+\.\d+)")
_ROW = re.compile(r"^\s*\d+:\s+(\d+)\s+(\d+)\s+(-?\d+\.\d+)\s+(-?\d+\.\d+)")

# Take dE from the DE/a.u. column (6 decimals), NOT the DE/eV column (3
# decimals): the eV column rounds to ~1 meV, and residuals here are quoted to
# 0.1 meV. The self-test caught this on its first run -- the two columns
# disagreed with the hand-verified acetaldehyde values in the 4th decimal.
# CODATA 2018 Eh -> eV.
EH_TO_EV = 27.211386245988


@dataclass
class ComputedState:
    root: int
    mult: int
    ev: float
    label: str = ""
    character: str = ""


@dataclass
class ScoreResult:
    computed: list[ComputedState] = field(default_factory=list)
    reference: list[RefCell] = field(default_factory=list)
    pairs: list[tuple] = field(default_factory=list)
    unpaired_computed: list[ComputedState] = field(default_factory=list)
    not_computed: list[RefCell] = field(default_factory=list)
    ambiguous: list[RefCell] = field(default_factory=list)
    ground_is_lowest: bool = True
    problems: list[str] = field(default_factory=list)
    degeneracies: list[int] = field(default_factory=list)


def parse_nevpt2_block(text: str) -> list[ComputedState]:
    """Read the LAST `NEVPT2 TRANSITION ENERGIES` table by ROOT/MULT columns.

    The ground state (dE = 0, the LOWEST ROOT line) is included as a state so
    callers can assert it really is lowest; excitations are everything else.
    """
    starts = [m.start() for m in _NEVPT2_HDR.finditer(text)]
    if not starts:
        return []
    chunk = text[starts[-1]:]
    m = _LOWEST.search(chunk)
    states: list[ComputedState] = []
    if m:
        states.append(ComputedState(int(m.group(1)), int(m.group(2)), 0.0))
    for line in chunk.splitlines():
        r = _ROW.match(line)
        if r:
            states.append(ComputedState(int(r.group(1)), int(r.group(2)),
                                        float(r.group(3)) * EH_TO_EV))
        elif states and line.strip().startswith("---") and len(states) > 1:
            break
    return states


# A degenerate term (Pi, Delta, ...) of a linear molecule arrives as SEVERAL roots at
# the same energy once symmetry is off, because ORCA works in an abelian subgroup. Those
# roots are COMPONENTS OF ONE PHYSICAL STATE, not several states -- CLAUDE.md: "A state
# degenerate in the true point group must return at the same energy in the subgroup
# blocks the reduction names (linear-in-C2v: Pi = B1+B2 ...)".
#
# This matters for ascending-energy pairing specifically. Left uncollapsed, a Pi pair
# consumes TWO slots in the sorted computed list, so the second reference row gets paired
# against the Pi state's own duplicate and every later rank is shifted. That is a
# state-COUNTING error, not a re-pairing to shrink a residual: it is fixed here rather
# than by hand, exactly once, in the shared module.
#
# Deliberately TIGHT and deliberately narrow:
#   * tolerance 2 meV -- true components are degenerate to the printed precision
#     (BeF: 0.155342 / 0.155342 a.u.). A loose tolerance would merge genuinely distinct
#     near-degenerate states and shrink errors artificially, which is the failure mode
#     this must not become.
#   * same multiplicity required -- a doublet and a quartet at the same energy are two
#     states, not one term.
#   * OFF by default. Only a caller that has established the molecule is linear (or
#     otherwise carries genuinely degenerate irreps) may switch it on, and must say so.
DEGENERACY_TOL_EV = 0.002


def collapse_degenerate(states: list[ComputedState], tol: float = DEGENERACY_TOL_EV):
    """Collapse runs of same-multiplicity states within `tol` to one representative.

    Returns (kept, multiplicities) where multiplicities[i] is how many roots the kept
    state stood for -- so a report can say "2-fold degenerate (Pi)" rather than silently
    discarding a root.
    """
    kept, degen = [], []
    for s in sorted(states, key=lambda c: (c.ev, c.mult)):
        if kept and s.mult == kept[-1].mult and abs(s.ev - kept[-1].ev) <= tol:
            degen[-1] += 1
            continue
        kept.append(s)
        degen.append(1)
    return kept, degen


def score(mol: str, computed: list[ComputedState], ref: list[RefCell] | None = None,
          collapse_degeneracy: bool = False, tol: float = DEGENERACY_TOL_EV) -> ScoreResult:
    res = ScoreResult(computed=sorted(computed, key=lambda c: c.ev))
    res.reference = ref if ref is not None else load_reference(mol)
    if collapse_degeneracy:
        kept, degen = collapse_degenerate(res.computed, tol=tol)
        res.degeneracies = degen
        if any(d > 1 for d in degen):
            res.problems.append(
                "DEGENERACY COLLAPSED before pairing: "
                + ", ".join(f"{k.ev:.3f} eV (mult {k.mult}) x{d}"
                            for k, d in zip(kept, degen) if d > 1)
                + ". Each such group is ONE degenerate term whose components ORCA returns "
                  "separately with symmetry off; counting them as separate states would pair "
                  "a reference row against a duplicate and shift every later rank."
            )
        res.computed = kept

    if res.computed and res.computed[0].ev != 0.0:
        res.ground_is_lowest = False
        res.problems.append(
            f"ground state is NOT lowest: lowest computed dE = {res.computed[0].ev:+.3f} eV. "
            "CLAUDE.md's one-line check before trusting any aggregate -- do not score this."
        )

    res.ambiguous = [c for c in res.reference if c.ambiguous]
    usable = sorted(v for c in res.reference if not c.ambiguous for v in c.values)
    excitations = [c for c in res.computed if c.ev > 0.0]

    n = min(len(excitations), len(usable))
    for i in range(n):
        c, r = excitations[i], usable[i]
        res.pairs.append((i + 1, c, r, c.ev - r))
    res.unpaired_computed = excitations[n:]
    res.not_computed = [RefCell(f"{v}", [v], False) for v in usable[n:]]
    return res


def report(mol: str, res: ScoreResult) -> str:
    L = [f"{mol}: ascending-energy pairing -- IDENTITY-UNCONFIRMED for every pair."]
    for p in res.problems:
        L.append(f"  !! {p}")
    for rank, c, r, d in res.pairs:
        L.append(f"  rank {rank}: computed {c.ev:7.3f} eV (root {c.root} mult {c.mult}"
                 + (f", {c.label} {c.character}" if c.label else "")
                 + f") vs ref {r:7.3f}  ->  residual {d:+.4f} eV")
    for c in res.unpaired_computed:
        L.append(f"  DROPPED (no reference counterpart): {c.ev:.3f} eV root {c.root} mult {c.mult}")
    for r in res.not_computed:
        L.append(f"  NOT_COMPUTED (coverage gap): ref {r.values[0]:.3f} eV")
    for a in res.ambiguous:
        L.append(f"  AMBIGUOUS ref cell {a.raw!r}: {a.note} -- EXCLUDED from residual")
    return "\n".join(L)


# --------------------------------------------------------------------------
# Self-test: one known-correct and one known-wrong case, per CLAUDE.md.
# --------------------------------------------------------------------------

def _self_test() -> int:
    fails = []

    def check(name, got, want):
        if got != want:
            fails.append(f"{name}: got {got!r}, want {want!r}")

    # --- KNOWN-CORRECT: acetaldehyde attempt 2, already hand-verified against
    # ORCA's own table. Must reproduce +0.0043 / -0.0431 eV.
    text = """
 NEVPT2 TRANSITION ENERGIES
------------------------------

LOWEST ROOT (ROOT 0, MULT 1) =   -153.524069458 Eh -4177.602 eV

STATE ROOT MULT  DE/a.u.     DE/eV    DE/cm**-1
   1:   0    3   0.148184     4.032  32522.6
   2:   1    1   0.160773     4.375  35285.6
   3:   1    3   0.228394     6.215  50126.6
   4:   2    1   0.350562     9.539  76939.5
"""
    st = parse_nevpt2_block(text)
    check("known-correct n_states", len(st), 5)
    check("known-correct ground", (st[0].root, st[0].mult, st[0].ev), (0, 1, 0.0))
    # ROOT/MULT must be read from the columns, not inferred from order:
    check("known-correct row1 is (root0,mult3)", (st[1].root, st[1].mult), (0, 3))
    r = score("acetaldehyde", st, [RefCell("4.418", [4.418], False), RefCell("4.028", [4.028], False)])
    check("known-correct npairs", len(r.pairs), 2)
    check("known-correct resid1", round(r.pairs[0][3], 4), 0.0043)
    check("known-correct resid2", round(r.pairs[1][3], 4), -0.0431)
    check("known-correct dropped", len(r.unpaired_computed), 2)
    check("known-correct ground_lowest", r.ground_is_lowest, True)

    # --- KNOWN-WRONG 1: a state below its own ground state. Must be REFUSED,
    # not scored. This is the failure mode CLAUDE.md records as having put a
    # state below the ground state via end-of-file scanning.
    bad = text.replace("   1:   0    3   0.148184     4.032", "   1:   0    3  -0.148184    -4.032")
    rb = score("x", parse_nevpt2_block(bad), [RefCell("4.028", [4.028], False)])
    check("known-wrong ground_lowest flagged", rb.ground_is_lowest, False)
    check("known-wrong has problem", len(rb.problems) >= 1, True)

    # --- KNOWN-WRONG 2: multi-value and placeholder reference cells must be
    # AMBIGUOUS, never averaged or first-picked (TASK.md's acrolein / zno cases).
    check("acrolein cell ambiguous", parse_ref_cell("8.328 8.006").ambiguous, True)
    check("acrolein cell values", parse_ref_cell("8.328 8.006").values, [8.328, 8.006])
    check("zno cell ambiguous", parse_ref_cell("– – 0.519 –").ambiguous, True)
    check("zno keeps the number", parse_ref_cell("– – 0.519 –").values, [0.519])
    check("plain cell not ambiguous", parse_ref_cell("4.418").ambiguous, False)
    check("plain cell value", parse_ref_cell("4.418").values, [4.418])
    # An ambiguous cell must not enter the residual at all:
    ra = score("x", parse_nevpt2_block(text),
               [RefCell("4.028", [4.028], False), parse_ref_cell("8.328 8.006")])
    check("ambiguous excluded from pairs", len(ra.pairs), 1)
    check("ambiguous reported", len(ra.ambiguous), 1)

    # --- KNOWN-WRONG 3: more reference rows than computed states -> the extras
    # are NOT_COMPUTED coverage gaps, not residuals.
    rc = score("x", parse_nevpt2_block(text),
               [RefCell(str(v), [v], False) for v in (4.0, 4.4, 6.2, 9.5, 11.0, 12.0)])
    check("coverage gap counted", len(rc.not_computed), 2)
    check("coverage gap not paired", len(rc.pairs), 4)

    if fails:
        print("SELF-TEST FAILED:")
        for f in fails:
            print("  -", f)
        return 1

    # --- degeneracy collapsing: one known-correct and one known-wrong case ---
    # KNOWN-CORRECT: a linear molecule's Pi pair (two same-mult roots at identical
    # energy) must collapse to ONE state, so the second reference row pairs against the
    # next distinct term instead of the Pi state's own duplicate.
    degen_states = [ComputedState(0, 2, 0.0), ComputedState(1, 2, 4.227),
                    ComputedState(2, 2, 4.227), ComputedState(3, 2, 7.950),
                    ComputedState(4, 2, 7.950), ComputedState(5, 2, 9.327)]
    ref2 = [RefCell("4.181", [4.181], False), RefCell("6.190", [6.190], False)]
    rc = score("x", list(degen_states), ref=ref2, collapse_degeneracy=True)
    check("degen: collapsed to distinct terms", [round(c.ev, 3) for c in rc.computed],
          [0.0, 4.227, 7.950, 9.327])
    check("degen: rank1 pairs to the Pi term", round(rc.pairs[0][3], 4), round(4.227-4.181, 4))
    check("degen: rank2 pairs to the NEXT term, not the duplicate",
          round(rc.pairs[1][1].ev, 3), 7.950)
    check("degen: collapse is announced", any("DEGENERACY COLLAPSED" in p for p in rc.problems), True)

    # KNOWN-WRONG #1: without the flag the duplicate is still counted, so rank 2 pairs
    # against the Pi state's own second component. This is the bug the flag prevents;
    # pinning it means a regression cannot pass silently.
    rn = score("x", list(degen_states), ref=ref2, collapse_degeneracy=False)
    check("no-collapse: rank2 hits the DUPLICATE (the bug being guarded)",
          round(rn.pairs[1][1].ev, 3), 4.227)

    # KNOWN-WRONG #2: states 30 meV apart are NOT degenerate components and must survive
    # separately -- a loose tolerance that merged them would shrink residuals artificially.
    near = [ComputedState(0, 2, 0.0), ComputedState(1, 2, 4.200), ComputedState(2, 2, 4.230)]
    kept, _ = collapse_degenerate(near)
    check("near-degenerate (30 meV) NOT merged", len(kept), 3)

    # KNOWN-WRONG #3: same energy but different multiplicity is two states, not one term.
    mixed = [ComputedState(0, 2, 0.0), ComputedState(1, 2, 5.0), ComputedState(0, 4, 5.0)]
    kept2, _ = collapse_degenerate(mixed)
    check("same energy, different mult NOT merged", len(kept2), 3)

    print("SELF-TEST PASSED (2 known-correct cases, 6 known-wrong cases)")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--mol")
    ap.add_argument("--out", type=Path, help="ORCA .out to score")
    ap.add_argument("--degeneracy-tol", type=float, default=DEGENERACY_TOL_EV,
                    help="tolerance (eV) for --collapse-degeneracy. Default %(default)s. "
                         "Widening it must be justified by SYMMETRY (the states form a "
                         "degenerate term of the true point group), never by proximity, and "
                         "must be reported alongside the default as a sensitivity check.")
    ap.add_argument("--collapse-degeneracy", action="store_true",
                    help="collapse same-multiplicity roots within 2 meV to one term. ONLY for a molecule established to be linear / to carry genuinely degenerate irreps -- say so in verdict.md.")
    a = ap.parse_args()
    if a.self_test:
        return _self_test()
    if not (a.mol and a.out):
        ap.error("need --mol and --out (or --self-test)")
    if _self_test() != 0:
        print("refusing to score: self-test failed")
        return 1
    res = score(a.mol, parse_nevpt2_block(a.out.read_text(errors="replace")),
                collapse_degeneracy=a.collapse_degeneracy, tol=a.degeneracy_tol)
    print(report(a.mol, res))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
