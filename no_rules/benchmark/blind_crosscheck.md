# Blind arm vs `reference_table.csv` — first checkpoint

**Date:** 2026-08-25 · **Scored by:** `score_no_rules.py` (shared module,
extended — see "Scorer defects found") · **Inputs:** `blind/logs/results.csv`
(98 rows) vs `no_rules/benchmark/reference_table.csv` (571 rows, 86 molecules)
· **Outputs:** `blind_report.txt`, `blind_scored_states.csv`

Nothing was written into `blind/`. `blind/TASK.md` states that scoring "does
not happen here… an independent process with access to the reference answer key
does the comparison later, entirely outside this directory" — this is that
process.

## Headline

| | pairs | MAE | MSE | med | max\|e\| |
|---|---|---|---|---|---|
| **blind**, all pairs | 38 | **0.284** | +0.247 | +0.074 | 3.435 |
| **blind**, identity-confirmed | 31 | **0.189** | +0.148 | +0.074 | 1.343 |
| blind, identity-unconfirmed | 7 | 0.704 | +0.688 | +0.068 | 3.435 |
| `no_rules` (same scorer, all 86 molecules) | 286 | 0.231 | −0.006 | +0.011 | 4.060 |
| `no_rules`, identity-confirmed | 164 | 0.170 | +0.010 | +0.010 | 2.811 |

**This is 12 of 86 molecules — 7% of the reference states.** CLAUDE.md: "Do not
state a verdict from a partial sample… runs don't finish in random order, so an
early sample is biased toward whatever converges fastest." Treat the comparison
with `no_rules` as provisional; the two are not yet at the same point.

## Per molecule

| molecule | ref | paired | coverage | MAE | max\|e\| |
|---|---|---|---|---|---|
| BO2 | 3 | 1 | 33% | 0.005 | 0.005 |
| BH2 | 9 | 8 | 89% | 0.029 | 0.068 |
| acetaldehyde | 2 | 2 | 100% | 0.059 | 0.074 |
| acetone | 7 | 3 | 43% | 0.104 | 0.147 |
| BeH | 11 | 3 | 27% | 0.115 | 0.331 |
| BeF | 5 | 2 | 40% | 0.119 | 0.120 |
| acrolein | 9 | 6 | 67% | 0.196 | 0.767 |
| benzene | 10 | 7 | 70% | 0.210 | 0.662 |
| allyl | 12 | 3 | 25% | 0.682 | 1.259 |
| AlCH2 | 14 | 3 | 21% | 1.619 | 3.435 |
| benzoquinone | 6 | 0 | 0% | — | — |
| beryllium | 1 | 0 | 0% | — | — |

## What the numbers say

**Accuracy where blind computed the state is good** — 0.189 eV MAE on the 31
identity-confirmed pairs, and the two strongest tiers are the tightest (term
0.128, character 0.076). Individual matches are sharp: BO2's A²Π_u 2.345 vs
2.350; BH2 across 8 states at 0.029 MAE; acetaldehyde's ³A″/¹A″ at +0.074/+0.044.

**Coverage is the weak axis, and it is structural, not random.**

- **Doubly excited states: 3 of 58 (5%).** An earlier draft of this report said
  **0 of 58, and that blind "has produced no reference double at all". That was
  wrong, and it was a scorer bug, not a chemistry gap** — see defect 7 below.
  Blind computes 6 doubles (`no_rules` 4); they simply could never pair. Of the
  three that now pair, borole's π²→π*² lands at **+0.060 eV** (4.845 vs 4.785).
  The others still miss on character (blind's benzoquinone n²→π*² against a
  π-type reference double) — a genuine, correctly-refused mismatch.
- **Rydberg: 10 of 145 (7%).** Better than doubles, and where blind ran its
  rule-G probe the matches are good (BH2's four Rydberg doublets, BeH's ²Π
  Rydberg at 6.339 vs 6.335).
- The two worst molecules are both *low-coverage*, not inaccurate: AlCH2 (3 of
  14) and allyl (3 of 12). Their large residuals sit in the energy-order tier
  over a sparse leftover set — the pairing is unconfirmed and should not be
  read as an accuracy claim.

**`allyl`'s numbers are not interpretable at all.** `blind/structures/allyl.xyz`
is the corrupt geometry (the two terminal carbons are at ±1.2223 in y but at
*opposite* z, breaking the mirror plane; C1–H4 = 0.9396 Å). It is byte-identical
in `blind/` and `no_rules/`, so it is corrupt at source. Not repaired — the
geometry is a cross-arm control — but every allyl residual in this table is
against a different molecule than the reference computed.

## Scorer defects found (all pre-existing, all fixed and self-tested)

The first run of this cross-check reported **MAE 1.603 eV**. The final number is
**0.284**. *No chemistry changed* — every one of those 1.3 eV was a scoring
defect. All six were one-directional: the module was written against
`no_rules/`'s notation and silently under-matched `blind/`'s.

| # | defect | scale | effect |
|---|---|---|---|
| 1 | `mol_id` carries `__sNN` spec suffixes in blind, bare stems in `no_rules`; join is on stem | all split molecules | would have matched **zero** rows for them (`--strip-spec-suffix` added) |
| 2 | computed character parsed only the arrow form `n -> pi*`, not the reference's own parenthetical `3(n,pi*)` | 19/96 blind rows, 1/633 `no_rules` | acetaldehyde: dropped the correct 4.102 eV n→π\* and paired the reference onto a σ→π\* 4.6 eV higher (+4.654) |
| 3 | arrow *inside* the parenthetical `3(sigma/n_sigma -> pi*)` lost the donor | 22/60 blind parsed rows, 0 `no_rules` | fell through to weak tiers |
| 4 | no handling of spectroscopic prefixes `X2Pi_g`/`A2Pi_u`, or of the reference's ordinal prefix `12B1` | 18 blind rows; **96/571 reference rows** | BO2: paired the 2.350 eV reference onto a 8.941 eV state (+6.591) while its true 2.345 eV partner was dropped |
| 5 | computed multiplicity unreadable from blind's bare-digit form (`2 valence`, `2 RYDBERG`, `1S`) | most blind rows | states could reach neither the character nor the class tier |
| 6 | `docx_is_double` missed the squared notation `(pi2,pi*2)`/`(n2,pi*2)` | **12 reference rows, 9 molecules** | benzene's 8.550 and 10.381 eV doubles energy-paired onto 6.863 eV states (−1.687, −3.518) |
| 7 | `load_computed` never set `CompState.is_double` (defaults False), and built `cls` with `is_double=False` | **every computed state, every arm** | `compatible()`'s rank check refused **every** reference double against **every** computed state. This alone produced the "doubles 0/58" figure, which reads as a chemistry gap and is not one. The module's own self-test constructs `CompState` with the flag set correctly — which is exactly why it never caught the production path. |

Two further corrections made along the way:

- `compatible()` documented itself as "enforced at EVERY tier" but the keyed
  tiers never called it, so a **term conflict** could pair a reference ²Σ⁺ onto
  a computed ²Π (BeF, +2.133 eV). Now enforced, positionally — an earlier
  attempt took "first compatible partner" instead and broke the reference's
  ordinal convention, moving the term tier from 0.128 to 0.761 MAE. Reverted.
- `docx_is_double` read BeH's `2D(s*,3dxy,x2-y2)` — a σ*→3d **single** — as a
  double, because `x2-y2` is half an orbital *name* split by a comma.

Effect on `no_rules`: its aggregate moved from MAE 0.300 (304 pairs) to 0.231
(286 pairs). Pairs fell because conflicting pairs are now refused rather than
scored; the surviving pairs are better identified.

**Method note.** Every fix was justified by a *notation gap* readable in the
data, never by whether it improved a residual, and each carries known-correct
**and** known-wrong cases. Two of those known-wrong cases caught regressions I
had just introduced (the `(MO11 -> MO12)` annotation; beryllium's `1D` double),
and the module's own self-test caught a third — CLAUDE.md's "never write a fresh
scoring script without running it against at least one known-correct and one
known-wrong case first," which is also why this extended the shared module
rather than starting a new one.

## Isolation status

Reading this ends the blind condition **for this session**, for the 12 molecules
inspected. It cannot retroactively contaminate them — every decision was made
and recorded before the reference was opened, in `blind/runs/<mol_id>/verdict.md`.
But any *further* blind-arm chemistry decided in this session is no longer
blind, and must be recorded as label-informed. The clean options are to freeze
the arm at this checkpoint, or to continue it in a session that has not read
this file.

## Two set-level mismatches (not scoring faults)

- `blind/structures/` has `streptocyanine-c3` and `-c5`, which the reference
  table does not list (it has only `-c1`).
- The reference table has `CuF` and `CuH`, for which `blind/structures/` holds
  no geometry.

So 84 of 86 molecules are common to both; those four can never pair.
