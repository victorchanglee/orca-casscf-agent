# Endgame audit: excitation rank on every banked row

**2026-09-01.** All 86 molecules are started and 137 specs are converged, so there is no next molecule
to size. This is what the remaining attention went to: checking that the **excitation rank** recorded on
each of the 989 banked rows agrees with a mechanical recomputation from that row's own run.

Rank matters here for one reason. Scoring happens outside this arm, by something that pairs computed
states to references **by character** — and CLAUDE.md says pairing a computed single against a
doubly-excited reference *"is the same error as pairing across classes, invisible unless the computed
side is classified at all."* A wrong rank on a row is therefore not cosmetic: it is a mis-pairing
waiting to happen in a process that cannot see the output the label came from.

## Method

One module, `tools/rank_census.py`, already written and self-tested, re-run over every converged spec.
`rank = sum(positive occupation differences)` between a root's dominant configuration and the ground
root's — **electrons promoted, not positions changed** (that distinction has been got wrong here
before).

Three things had to be right before any verdict was trusted, and each was wrong on the first try:

1. **Which attempt the row came from.** `best_converged_gbw` is the obvious selector and is **wrong**:
   it tracks the lowest ground energy at the *current* active-space size and goes stale across a
   resize. On `isobutene` it points at attempt 01 while every banked energy comes from attempt 02.
   The selector that works is the run whose NEVPT2 table **reproduces the banked energies** — the
   numbers themselves say where they came from.
2. **Degenerate roots.** Requiring a *unique* energy match silently rejected every degenerate pair —
   `TiN` lost 10 of 10 rows, `ScO` 8 of 9. A degenerate pair legitimately has two roots at one energy;
   the right rule is to accept several candidates and require them to **agree on rank**.
3. **Reading the label off prose.** `"double" in text` matches `doublet`; `UNCLASSIF` misses
   `NOT classifiable by rank`. Both were caught by printing the distinct `ci_character` strings and
   looking, not by reasoning about the regex.

With all three fixed, and after the corrections below were applied, `tools/rank_audit.py` (the auditor,
saved as a file with those three fixes baked in and 8 self-tests on real `ci_character` strings) reports:

    {'specs': 137, 'row_agree': 975, 'row_FLAGGED': 3, 'row_ambiguous': 3, 'row_unmatched': 5}

**Every one of the 11 remaining flags is accounted for below** — 3 deliberate divergences, 3 degenerate
pairs the auditor cannot split, 5 rows drawn from a second attempt by design. Nothing is left open.

## What the disagreements were, and which side was right

The tool was right in every substantive case, and the **mechanism was systematic**: hand labels
compared a root against **its own block's lowest root**, the census compares against the **globally
lowest root across all blocks**. The banked `computed_eV` is already referenced to the global ground
(CLAUDE.md: *"Reference every block to the ground multiplicity"*), so a rank referenced to the block
quotes a different zero point than the energy sitting next to it. Every correction below was
re-derived by hand from the two configuration strings before being written.

| spec | rows | was | now |
| --- | --- | --- | --- |
| `AlCH2` | Q3, Q4, Q5 | quartet single (rank 1) | **DOUBLE (rank 2)** — rank 1 against the quartet block's own lowest root, rank 2 against the doublet ground |
| `acetone__s00` | T4 | triplet single | **DOUBLE** (`221120` vs `222200`) |
| `cyclobutadiene` | T2 | triplet single | **DOUBLE** (`1120` vs `2200`) — this window holds two doubles, not one |
| `cyclopentadienethione__s01` | S5, S7 | no rank recorded | **DOUBLE** (wt 0.296, 0.268) |
| `hexatriene` | T3, T4 | triplet single | **DOUBLE** |
| `hexatriene` | S3 | singlet single (rank 1) | **UNCLASSIFIABLE** — leading config at wt **0.120** |
| `beryllium__s01` | 1D 7.396, 1D 9.819 | no rank recorded | **DOUBLE (2p²)** and **single (2s3d)** |

**`hexatriene` S3 is the one correction that removes a claim rather than adding one**, and it is the
one that mattered most. It is the **only** UNCLASSIFIABLE root in all 137 converged specs, and it had
been banked asserting `rank 1`. Rule E's gap check does not fire on it (1.22 eV to the root below, well
past the 0.3 eV bar), so widening is not indicated — the honest statement is that CAS(6,6) describes
hexatriene's lower four singlets and does not resolve the fifth.

**`beryllium__s01` is the one where the rank changed the state's identity.** Both `1D` rows carried no
rank; re-deriving it showed the row labelled `2s3d 1D` is the **2p² double** (MO14 pz + MO16 px, both
99.9% p) and the row called "second component set" is the 2s3d one. The spec's own closing verdict had
already established this — *"ONE rank-2 double, the lower 1D (2s^2 -> 2p^2, weight 0.580)"* — and the
rows simply never received it. Ordinary spectroscopy agrees: Be 2p² ¹D sits near 7.4 eV, 2s3d ¹D above
it, which is the ordering the configurations give.

## Three deliberate divergences, left standing

Where a **cautious human label** disagrees with a dominance test that merely cleared its threshold, the
prose stands and the mechanical reading is **appended**, not substituted:

| spec | row | census | leading wt |
| --- | --- | --- | --- |
| `BeH__s01` | D4 MIXED valence/Rydberg | single | 0.430 |
| `methylenecyclopropene` | S3 MIXED RANK | single | 0.386 |
| `diacetylene` | unassigned 8.408 eV | DOUBLE | **0.163** |

A classification asserted on a leading weight of 0.163 is not better evidence than the sentence saying
there is no dominant configuration. `octatetraene` S5 also flagged, and on reading is **not** a
disagreement — its label says `NOT classifiable by rank`, which is the same verdict in different words.

## Two limits of the auditor, recorded rather than papered over

- **5 rows are unmatched by design.** `ethylene` (3) and `beryllium__s01` (2) draw their rows from
  **two attempts each** — CLAUDE.md's own rule-E prescription to *"take each state from the narrowest
  window containing it."* One-attempt-per-spec cannot express that, and the specs are right, not the
  auditor.
- **3 rows are ambiguous by degeneracy** (`ScS` D1, Q1, Q2): two roots share an energy and carry
  different ranks. Reading them shows both are already labelled correctly — Q1 single, Q2 DOUBLE — so
  the ambiguity is the auditor's, not the record's.

## The prerequisite audit that came with it

Rule H may not fire without rule G's probe and rule E's rank census on record. The probe half was
checked **by artefact, never by prose** (grepping verdicts for a step's name has been 22/22 false
positives here): all **137 of 137** converged specs have an MCRPA probe directory holding an output
with `ORCA TERMINATED NORMALLY`.

**79 of the censused specs contain zero rank-2 roots.** Per CLAUDE.md that is a finding and not a
silence: for most small valence chromophores it is simply true, and it cost nothing to establish.

---

## 2026-09-04 — re-run after 20 new rows. **Every flag is now accounted for**, and the reasons are three different ones.

    {'specs': 144, 'row_agree': 1031, 'row_FLAGGED': 12, 'row_unmatched': 6, 'row_ambiguous': 3}

`verify_banked.py` separately reports **1052 of 1052** rows matched to the run that produced them.

**The 12 flagged rows fall into two explained groups, not one.**

- **9 rows — the CASSCF/NEVPT2 ground-reference convention** (`ZnS__s01` ×8, `ScF__s01` ROOT 15). These
  specs' `computed_eV` values are SC-NEVPT2 energies, which ORCA measures from the **NEVPT2** ground;
  `rank_census.py` takes the ground as the lowest **CASSCF** root. Where the two differ in multiplicity
  the tool and the record disagree by construction. **The rows are right and the flag is the auditor's
  convention** — worked through in `runs/ScF__s01/verdict.md`, including a correction I made and then
  had to revert.
- **3 rows — cautious human labels** (`BeH__s01` D4, `methylenecyclopropene` S3, `diacetylene`
  unassigned). Unchanged from the 2026-09-02 pass above; the prose stands.

**The 6 unmatched rows are unmatched BY DESIGN, and `NCO__s01` is a new member of that set.** `ethylene`
(3) and `beryllium__s01` (2) draw rows from two attempts each. `NCO__s01` now does too, and **not by
accident**: its committed reconciliation rule kept ROOT 5's energy from attempt 04's narrower 12-root
window while taking the other seven states from attempt 08's 24-root window — CLAUDE.md's *"take each
state from the narrowest window containing it"*, executed deliberately. One-attempt-per-spec cannot
express that. **The spec is right; the auditor cannot see it.**

**The 3 ambiguous rows** (`ScS` D1/Q1/Q2) are unchanged and already shown correct above.

**Why this matters more than the numbers**: a flag list with unexplained entries cannot do its job,
because a *new* fault arrives looking exactly like the standing noise. Every one of the 21
non-agreeing rows now has a written reason, so the next flag that appears without one is a signal.

**Two limitations of the auditor, restated because both were exercised today.** It uses the CASSCF
ground (wrong for the 2 specs whose banked rows sit on a multiplicity flip), and it assumes one attempt
per spec (wrong for the 3 specs that deliberately span two). **Neither was fixed.** The conventions are
defensible, the affected sets are small and enumerated, and a silent edit to a classifier underpinning
1052 rows is not a change to make from a handful of examples.
