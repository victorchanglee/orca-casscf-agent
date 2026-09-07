# QUESTDB replication arm — benchmark

Checkpoint of 2026-09-06. Numbers regenerate from
`qtools/benchmark_report.py`; the extraction checks behind them regenerate
from `qtools/verify_banked.py` and `qtools/verify_reference.py`. Raw output
of each is in this directory.

The arm reproduces QUESTDB's own published **SC-NEVPT2** vertical excitation
energies at their published active space, state-average and multiplicity.
SA-CASSCF is the intermediate the PT2 correction is built on and is reported
beside the metric, never as the result. TBE is not a target here and no
progress figure is quoted against it.

---

## 1. Headline

| | |
| --- | --- |
| **Scope** | 558 reference states, 502 specs, 83 molecules |
| **Reproduced** | **378 / 558 states** in **358 / 502 specs** |
| **MAE, fully reproduced specs** | **0.023 eV**, median **0.004 eV**, max **0.207 eV** |
| **Within 50 meV of published** | 290 / 352 (82 %) |
| Same, at SA-CASSCF | MAE 0.082 eV over 350 states, median 0.003 eV |
| Scored but not reproduced | 51 further states carry a value; see §3 |
| Not yet scored | 129 states |

"Reproduced" means the arm graded the value as agreeing with the published one
(`reproduced` or `matched`) **and that grade is on record** — §4a. 429 states
have a number; 378 of them reproduced. Section 3 gives the split, section 4 the
failures, and section 4b establishes that the failures are genuine and not
mis-paired states.

The median is a twelfth of the mean: the distribution is a tight core with a
short tail — 314 of 429 states land within 50 meV of the published value,
while 17 states miss by more than 0.6 eV and pull the mean up by themselves.
Section 4 separates them, because the mean alone reads as if every state were
off by 0.1 eV and almost none is.

### The denominator is 558, not 625

`qtools/benchmark_report.py` previously quoted coverage against
`logs/spec_states.csv` — 625 states over 556 specs — giving 68.8 %. That file
is the **work queue**, and it is wider than the target: **54 queue specs
publish no SC-NEVPT2 column at all** (cuh 18, znh 10, cuf 8, scs 7, zno 7,
tin 3, zns 1), so no run of them can score against this arm's metric.
Counting them understates progress on the thing being measured. TASK.md is
explicit — "Headline progress = scored SC-NEVPT2 rows over 558 references" —
and the report now leads with that and prints the queue figure beneath it,
labelled.

---

## 2. What "reproduced" means here

These describe the **completeness of the replication**, per spec — not
whether the number agreed. A spec is one published calculation; reproducing
it means realising its stated controls and returning its state(s).

| class | definition |
| --- | --- |
| **reproduced** | every reference state of the spec **reproduced** (outcome `reproduced`/`matched`), no published control went unmatched, **and** the grade is on record (§4a) |
| **not reproduced** | anything else. **Not the same as unattempted**: 77 of its states carry a computed value, and 26 of those reproduced individually inside a spec that did not reproduce every state it owns |

**Two classes, not three.** A middle category invited the misreading this file
has had to correct twice — it was read as a second accuracy result, when its
states divide cleanly into ones that reproduced and ones that did not. Dropping
it hides no state: the 26 reproduced states inside otherwise-unreproduced specs
are counted in the sweep-wide reproduced total (378 of 558), which is reported
beside the per-spec figure.

**This definition was corrected on 2026-09-06 and the earlier numbers in this
file were wrong.** It previously keyed `full` on coverage and control flags
alone, so "fully reproduced" really meant *fully attempted with matched
controls* — and **11 specs whose only outcome was `not_reproduced` or
`computed_not_reproduced` were counted as fully reproduced**, `pyridine__s01`,
`pyrazine__s06` and `benzoquinone__s03` among them. That is not a defensible
definition read strictly; it is the word not meaning what it says. The full
class went 377 → 344 specs and its MAE 0.099 → 0.030 eV. A second condition
was added the same day (§4a): the grade must also be **on record**. Together
the full class stands at **333 specs / 352 states, MAE 0.023 eV**.
`classify_specs` carries a known-fail case for each failing grade and for an
unrecorded one.

Three choices worth stating:

- **`reproduced_marginal` does not count as reproduced.** It runs to MAE
  0.49 eV with a 2.9 eV maximum.
- **`matched` does count**, with a caveat: it is `score.py`'s *default*
  outcome, i.e. a value banked without an explicit grade, so this is an
  assumption. Measured, it changes nothing — the full class is 0.0233 eV over
  `reproduced` alone and 0.0231 with `matched` added — and excluding 34 states
  whose median residual is 2.5 meV would be the more arbitrary call. It is a
  weaker claim than `reproduced`, not a wrong one; §4a's rule that the grade be
  recorded applies to it identically.
- **Tested on SC-NEVPT2 only**, because that is the metric. Testing both
  methods would demote specs whose SA-CASSCF was deliberately left unscored
  after a character-based pairing (`pyrrole__s03`) — a judgement, not a
  shortfall.

---

## 3. Coverage and MAE by class

### Coverage

| class | specs | states | scored | **reproduced** |
| --- | ---: | ---: | ---: | ---: |
| reproduced | 333 | 352 | 352 | **352** |
| not reproduced | 169 | 206 | 77 | 26 |
| **total** | **502** | **558** | **429 (76.9 %)** | **378 (67.7 %)** |

429 states carry a number and 378 of them reproduced. The 51 that did not are
the arm's own graded failures, each with a verdict naming what went wrong.

### Accuracy vs the published value

| class | method | n | MAE | median | max abs | ≤ 50 meV |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| **reproduced** | SC-NEVPT2 | 352 | **0.0231** | 0.0040 | 0.2070 | 290 (82 %) |
| **reproduced** | SA-CASSCF | 350 | 0.0818 | 0.0030 | 1.4352 | 231 (66 %) |
| **not reproduced**, all scored | SC-NEVPT2 | 77 | 0.4304 | 0.1290 | 3.7240 | 24 (31 %) |
| **not reproduced**, its 26 reproduced states | SC-NEVPT2 | 26 | 0.0283 | 0.0040 | 0.1890 | 20 (77 %) |

**The reproduced class carries one number, because every state in it
reproduced.** Its **0.023 eV** is the headline, and its worst residual is
0.207 eV — no outlier is left in it. The other class is shown two ways because
26 of its states did reproduce individually, inside specs that fell short on
another state or on a control; those 26 sit at 0.028 eV, right where the
reproduced class does. The remaining 51 are the failure population, kept
visible rather than dropped — they are the specs with work left in them.

Do not read the two rows as a ranking: 26 states cannot be ranked against 352,
and most of those specs fall short for a reason unrelated to accuracy (symmetry
dropped on specs that were otherwise tractable).

### By state class, in the cross-arm table's shape

`qtools/class_table.py`. The class definition is **imported** from
`benchmark/score_arms.py`, not restated, so this is directly comparable with
the `blind` and `baseline` tables: **TM** (molecule in cucl/scf/sco/scs/zno/zns,
wins outright) > **Double** (`type` = `dou`) > **Rydberg** (`V_R` = `R`) >
**Single**. Reference rows come from its `load_reference()`, which takes the
curated `V_R`/`type` columns where filled and parses the state label only where
they are blank — TASK.md's rule that the column is authoritative is preserved,
the derivation just fills silence. That fallback is load-bearing: 53 of the 558
rows have no `V_R`, and reading the column alone gives Single 313 / Double 23 /
Rydberg 121 instead of 356 / 30 / 124.

**Scored** — a computed value exists. This is the column that lines up with the
other arms' `N_scored`:

| Class | N_refs | N_scored | Coverage (%) | MAE (eV) |
| --- | ---: | ---: | ---: | ---: |
| Single | 356 | 300 | 84.3 | 0.084 |
| Double | 30 | 23 | 76.7 | 0.338 |
| Rydberg | 124 | 72 | 58.1 | 0.093 |
| TM | 48 | 34 | 70.8 | 0.044 |
| **Total** | **558** | **429** | **76.9** | **0.096** |

**Reproduced** — the arm graded the value as reproducing the published one and
that grade is on record (§2, §4a). The other arms record no equivalent, so this
table is this arm's own and is **not** comparable across arms:

| Class | N_refs | N_repro | Coverage (%) | MAE (eV) |
| --- | ---: | ---: | ---: | ---: |
| Single | 356 | 266 | 74.7 | 0.023 |
| Double | 30 | 19 | 63.3 | 0.019 |
| Rydberg | 124 | 61 | 49.2 | 0.021 |
| TM | 48 | 32 | 66.7 | 0.037 |
| **Total** | **558** | **378** | **67.7** | **0.023** |

Two things the split shows that the totals hide. **Doubles carry the scored
MAE** — 0.338 eV over 23 states against 0.084 for singles — and drop to 0.019
once the graded failures are removed, i.e. the doubles this arm *claims* are
as good as anything else and the ones it does not claim are what the aggregate
was measuring. And **Rydberg is the least-covered class at 58.1 %** while being
no less accurate than valence once reached, which is where the remaining work
is (§4's V/R breakdown says the same from the reference's own labels).

### Why the other 169 specs did not reproduce

| reason | specs |
| --- | ---: |
| no value computed yet | 100 |
| computed, graded as not reproducing | 42 |
| some states reproduced, others not computed or not reproduced | 12 |
| a published control unmatched — `symmetry_dropped_S51` | 10 |
| a published control unmatched — `symmetry_dropped_to_reach_census` | 3 |
| a published control unmatched — `symmetry_dropped_to_reach_state` | 1 |
| a published control unmatched — `pt2_sign_inverted` | 1 |

Most of it is work not yet done, not work done badly: 100 of the 169 have no
computed value at all. The 15 control-unmatched specs produced a number from a
calculation that did not match the published setup — usually because the
published space has no totally-symmetric orbital and is corrupted under
`! UseSym`, so symmetry had to be dropped — and a number from a different
calculation is not a reproduction of this one, however close it lands.

---

## 4. Where the failures are

40 scored states did not reproduce. They are not spread thinly across the
sweep — they concentrate in 36 specs that reproduced **nothing**, which is why
they now sit in the `none` class rather than being averaged into a headline.

| grade | states | MAE | median | max |
| --- | ---: | ---: | ---: | ---: |
| `reproduced` | 344 | 0.0233 | 0.0042 | 0.2070 |
| `matched` (ungraded default) | 34 | 0.0247 | 0.0025 | 0.2000 |
| `reproduced_nroots4_deviation` | 1 | 0.0010 | 0.0010 | 0.0010 |
| `reproduced_marginal` | 35 | 0.3829 | 0.1580 | 2.9130 |
| `computed_not_reproduced` | 8 | 0.9246 | 0.7805 | 2.0220 |
| `not_reproduced` | 7 | 1.6576 | 1.5330 | 3.7240 |

The first three count as reproduced (378 distinct states); the last three do
not (51 states).

The nine worst are `tetrazine__s09` (+3.72), `cyclopentadienone__s01` (−2.91),
`cyclopentadienethione__s03` (+2.77), `tetrazine__s17` (+2.62),
`benzoquinone__s03` (−2.02), `cyclopropenone__s03` (−1.71),
`tetrazine__s07` (+1.53), `imidazole__s02` (−1.31) and `pyrazine__s06`
(−1.06). Each has a `verdict.md` naming the lever that failed; section 4b
establishes that none of them is a mis-paired state.

**`matched` is bookkeeping, not a verdict.** It is `score.py`'s default
outcome — 37 states banked without an explicit grade. Their residuals would
almost all grade `reproduced` (median 3 meV), and §2 records the sensitivity,
but recording the grade explicitly is open work.

---

### Accuracy by the reference's own V/R label

Read from the reference CSV's `V_R` column, never inferred from a state
label (a label-regex Rydberg classifier was wrong twice in this arm, in
opposite directions).

| V_R | scored | MAE | median | max |
| --- | ---: | ---: | ---: | ---: |
| V — valence | 272 / 320 | 0.1060 | 0.0045 | 3.7240 |
| R — Rydberg | 71 / 121 | 0.0761 | 0.0060 | 1.7050 |
| M — mixed | 9 / 14 | 0.1412 | 0.0940 | 0.6500 |
| unlabelled (`quest_join` not matched) | 77 / 103 | 0.0747 | 0.0180 | 1.3110 |

Rydberg states are the **least**-covered class (59 % against 85 % for
valence) and are not less accurate once reached. Coverage, not accuracy, is
where the Rydberg work remains.

---

## 4a. The banked grade must match the grade on record — corrected

Found by pulling on two visible outliers in the parity figure — both since
removed from the reproduced class by the corrections below. Neither was
chemistry.

| spec | residual | was banked | on record in `decisions.csv` |
| --- | ---: | --- | --- |
| `bh2__s05` | +0.653 | `reproduced` | **nothing** — no outcome ever written |
| `beh__s01` | +0.650 | `reproduced` | **`reproduced_marginal`**, verbatim |

`beh__s01`'s identification is sound and carefully argued: its two states were
paired by character (`V_R` = R vs M) after the analysis was **redone** on the
final attempt, because the active orbitals had been reordered between attempts
and attempt 1's MO indices no longer applied — CLAUDE.md readback 4 exactly.
Its own trail records that "pairing by index would have given it +0.899". Only
the *grade* drifted on the way into the results file.

`qtools/verify_outcomes.py` (new) compares the two records across the sweep. It
reads the grade from a decision cue (`FINAL OUTCOME`, `SCORED`, `CLOSED`,
`status`) onward, never from the whole verdict, so a grade named in
deliberation is not mistaken for a decision.

### What was done

**Ten specs regraded to the outcome they had recorded** — `acrolein__s02`,
`beh__s01` (its valence state only), `c2__s01`, `ch__s05`,
`clo2__s03/s04/s05/s08` and `vinyl__s06` to `reproduced_marginal`, `scf__s04`
to `not_reproduced`. Each was read verbatim first; each was applied through
`qtools/score.py` with `replace=True` and the identical value, so only the
`outcome` column changed and the residual recomputed unchanged; each is logged
to its own `verdict.md` and `decisions.csv` through `qtools/decide.py`. Diffed
against the pre-correction file afterwards: 1116 rows before and after, the
`(mol_id, state_label, method)` key set unchanged, and `outcome` the only field
that differs.

**A grade with no decision behind it no longer counts.** `classify_specs` now
requires the outcome to be *on record*, because TASK.md's resume step 3 says an
outcome must be "earned" before it is accepted and CLAUDE.md says a number
without a recorded judgement "cannot be checked by anyone later, including
you." That put 27 specs into a distinct `unrecorded` class — not `none`,
because nobody judged them, which is a different statement from "judged and
failed".

**Those 27 were then verified against their runs rather than dropped**, and
**all 27 passed**: `qtools/readback.py` returns PASS on all four readbacks for
each (converged, realised per-irrep space matching the published one, ground at
or below the HF gate, healthy ground CI weight — 0.39 to 0.95, none a single
determinant); the banked value is in that spec's own attempt output
(`verify_banked`); and the state identity is confirmed by multiplicity and
irrep (`verify_pairing`). Each now carries a recorded outcome citing that
evidence.

**One was regraded on the arm's own precedent.** Across specs that *did* record
a decision, `reproduced`/`matched` reach at most 0.2070 eV and
`reproduced_marginal` starts at 0.0229 eV. `bh2__s05`'s +0.6530 sits above
every recorded `reproduced` and beside `beh__s01`'s +0.6500, which its own
trail recorded as marginal — so it is now `reproduced_marginal`. Residuals
*inside* that 0.023–0.207 overlap kept the grade already banked: the recorded
decisions do not separate there, and inventing a cut would be fitting a rule to
the answer.

### Effect

| | before | after |
| --- | ---: | ---: |
| full class | 344 specs / 364 states | **333 / 352** |
| full-class MAE | 0.0300 eV | **0.0231 eV** |
| worst residual in the class | 0.653 eV | **0.207 eV** |
| specs with an unrecorded outcome | 35 | **0** |

The two outliers were not the full class behaving badly; they were states that
did not belong in it. `verify_outcomes.py` now reports **no remaining case
where a spec is banked as reproduced but recorded as anything worse**. Eight
specs still carry an unrecorded `reproduced_marginal` — they sit in `none`
either way, so they change no headline — and eight more are multi-state specs
whose single-grade comparison this check cannot make; both sets are listed in
`verify_outcomes_2026-09-06.txt`.

The first version of this check required the literal `FINAL OUTCOME` and
reported 134 specs as having recorded nothing; 111 had recorded a grade in
another phrasing (`SCORED AND CLOSED, outcome ...`, `Close not_reproduced at
3/8`). A second version missed grades written `reproduced_symmetry_dropped_S51`
— `\b` does not fire before an underscore — and so reported three specs as
drift that had in fact been reopened, re-run and scored exactly as banked. Both
are known-pass cases now.

---

## 4b. Are these the same states? — `qtools/verify_pairing.py`

The tail above only means what it says if each banked root really is the state
its reference names. CLAUDE.md is blunt that this dominates everything: "the
same runs score several times worse under naive pairing than under
character-aware pairing, with nothing about the chemistry different." So the
tail was tested for identity, not assumed.

The sharpest test needs no new jobs. The reference's `state_label` names a
**multiplicity and an irrep** — `1B1g(n_π*)` is the first singlet of B1g — and
under `! UseSym` ORCA prints MULT and IRREP for every root. A banked value
sitting on a root of another irrep is not the published state whatever its
energy.

| verdict | rows | |
| --- | ---: | --- |
| `match` | 490 | mult and irrep agree with the label |
| `match_linear` | 226 | linear term symbol correlates to the root's irrep |
| **`irrep_mismatch`** | **0** | |
| **`mult_mismatch`** | **0** | |
| `symmetry_off` | 107 | run printed no irrep; identity rests on character |
| `group_reduction` | 16 | label is in the full group, run in the abelian subgroup |
| `label_unparsed` | 16 | label carries no mult/irrep |
| `root_not_located` | 2 | `con__s03`, the cross-job pair (section 5.4) |

**716 of 857 rows (84 %) verified, zero mismatches.** And the verification rate
does not fall as the residual grows — it is highest where a mis-pairing
explanation would need it to be lowest. Over all 429 scored SC-NEVPT2 states:

| residual band | states | verified by symmetry |
| --- | ---: | ---: |
| ≤ 50 meV | 314 | 81 % |
| 50–300 meV | 91 | 89 % |
| 0.3–1.0 eV | 15 | 87 % |
| **> 1.0 eV** | **9** | **100 %** |

Every one of the nine states above 1 eV sits on a root of exactly the
multiplicity and irrep its reference names. All nine are in the `none` class —
the arm records them as failures, and this is the evidence they are failures of
the calculation rather than of the pairing.

**The linear correlation was derived from the data, not asserted.** 226 rows
label their state as a term symbol (Σ, Π, Δ), which is not an ORCA irrep. Rather
than write a correlation table from memory, the irrep each banked root actually
occupies was tabulated by term across all 226 — and the result reproduces the
textbook correlation exactly, with nothing landing where it forbids:
Σ⁺→a1, Σ⁻→a2, Π→b1+b2, Δ→a1+a2 in C2v; Σg⁺→ag, Σu⁺→b1u, Σg⁻→b1g, Σu⁻→au,
Πg→b2g+b3g, Πu→b2u+b3u, Δu→au/b1u in D2h. Those observed pairs are the
self-test's known-pass cases; the forbidden combinations are its known-fails.

**Rank agrees too.** `qtools/rank_census.py --audit` selects on the reference
label's own notation — `_double`, `(n2,π*2)`, two donors and two acceptors — and
of the 24 scored specs it picks up, **23 have a rank-2 root in the window**. The
four states in the >0.3 eV tail that the reference's `pct_T1_CC3` marks as
genuine doubles (tetrazine `__s07` 0.7 and `__s17` 5.7, cyclopentadienethione
`__s02` 3.4 and `__s03` 4.2) all carry rank-2 weight 0.85–0.98, so those
residuals are not singles matched to doubles.

**The clearest evidence is a case where pairing made the number worse.**
`tetrazine__s09` is the largest residual in the sweep at +3.724 eV. Its
reference is 85.1 % single. The b1g block holds two roots:

| root | NEVPT2 | rank | vs published 6.833 |
| --- | ---: | --- | --- |
| 0 | 6.316 eV | **2 — a double** | −0.52 eV |
| 1 | 10.557 eV | **1 — a single** | **+3.72 eV** |

The energy-nearest root is a double where the reference is a single, so the arm
took root 1 and banked +3.724 rather than the flattering −0.52. That is
character overriding proximity, in the direction that costs it. The same shows
up in aggregate: **56 of 429 SC-NEVPT2 values are not the nearest root** to
their published value — pairing by proximity is forbidden, and those 56 are the
evidence it was not done.

**One identification the evidence does not support.**
`cyclopentadienone__s01` (−2.913 eV) is the one spec of the 24 whose window
contains **no rank-2 root at all** (max rank-2 weight 0.041). Its reference is
labelled `_double`, but its `pct_T1_CC3` is 73.6 — a *partial* double on
TASK.md's scale, not a genuine one, so a dominant single configuration is not by
itself disqualifying. Still, 4 % double character where the reference implies
~26 % is thin. CLAUDE.md's rule is that a reference with no
like-character computed counterpart is `NOT_COMPUTED`, never matched to
something else. Flagged for a decision; not retracted here, since retracting a
scored state is a judgement for the spec's own verdict.

**What this does not establish.** Symmetry cannot see a wrong *ordinal within
the right irrep* — the second B1g root standing in for the first — which is why
the rank and character work in each `verdict.md` still carries the load, and why
`tetrazine__s09` needed its rank census to settle. The 141 unverified rows are
listed above and are gaps, not passes.

---

## 5. Data-extraction verification

Four independent checks, each with known-pass and known-fail cases in its own
`--self-test`. All were run for this checkpoint. Section 4b's pairing audit is
the fifth and answers a different question — identity rather than extraction.

### 5.1 The results file is internally well formed — `qtools/check_results.py`

1116 rows. Field count, numeric parse, `residual == computed − published` to
1 meV, `not_computed` rows carrying no value, and duplicate
`(mol_id, normalised state_label, method)` keys — **all pass**.

126 problems reported, **all of them outcome-vocabulary drift**: four base
outcomes in use that the validator does not know (`matched` 74,
`computed_not_reproduced` 30, `not_reproduced` 12,
`reproduced_nroots4_deviation` 2) and two flags
(`symmetry_dropped_to_reach_census` 6, `pt2_sign_inverted` 2). No structural
or arithmetic failure. The drift runs both ways: of the twelve flags the
validator documents, only two are in use (`symmetry_dropped_S51`,
`symmetry_dropped_to_reach_state`) and **ten appear on no row at all** —
`frozen_core_not_matched`, `realised_space_differs_from_published`,
`state_average_narrowed_vs_published` and seven others — so either they were
never applied or they were applied and later dropped. Left as found:
reconciling the vocabulary is a decision about what those rows should say,
not a transcription repair.

### 5.2 The published side matches the reference — direct join

All 1116 rows carry their reference row's own `published_sa_casscf_eV` /
`published_sc_nevpt2_eV`. **0 mismatches, 0 blanks, 0 orphan keys** — the
results file is keyed exactly onto the 558 reference states, no row extra and
none missing.

### 5.3 The reference matches the published tables — `qtools/verify_reference.py` (new)

This is the one check nothing else could make: `check_results.py` verifies
that `residual == computed − published`, which stays true when `published`
is the wrong number.

**557 / 558 reference rows verify** against
`questdb/cas/docx/<molecule>_mrpt.docx`, the curated source, at the same
active-space alternative and multiplicity.

**One defect: `acetone__s04`.** The reference carries SC-NEVPT2 **6.28**; the
published table says **6.277** for `3A1(π,π*)` — and 6.28 is the only
two-decimal value in a table printed to three. CASSCF (6.218) is correct.
That spec is currently `not_computed`, so **no residual has been contaminated
yet**, but it is the target a future run would be scored against. Not
repaired here: the reference file is the arm's control, and editing a control
is a decision to record deliberately rather than a side effect of an audit.

Getting to 557 needed three fixes to the checker, and each is a case where a
sound row read as a defect:

- **The docx, not the json, is the curated source** (`cas/README.md` says so).
  cucl and cuh publish a **second docx table** the json copy does not contain
  at all — all 12 cucl reference rows come from it. Checking the json alone
  called them unverifiable.
- **Multi-alternative cells.** zno publishes one value per active-space
  alternative in every method cell (`3.810 3.636 3.597`), and the reference
  takes the third. Reading only the first flagged 9 sound zno rows. The
  checker now aligns CASSCF and SC-NEVPT2 by **alternative index**, keeping
  dashes as slots — so a pair taken from two different alternatives, which
  describes a calculation nobody ran, is still refused.
- **First column wins when two headers map to one method.** scf/sch/sco
  publish SC-NEVPT2 at two frozen-core settings and `canon_method` keeps the
  first (the larger core, which ORCA's default reproduces). Overwriting
  instead silently switched all three molecules — 20 reference rows — to the
  second column, and their rows read as unverifiable while the self-test kept
  passing, because nothing in it exercised a duplicated method column. There
  is now a regression guard for it.

Unscoped, the checker's stronger "which row" level reported 104 further
problems, **every one on a multi-state spec** and every one an artefact:
`published_values.resolve()` returns one row per spec and cannot address one
state of several. Scoped to single-state specs it finds **zero** — the
spec-to-row assignment is sound wherever it is checkable.

### 5.4 The computed side matches the runs — `qtools/verify_banked.py` (new)

Every `computed_eV` was read off a state table on screen and handed to
`score.py`, which guards the key but cannot check the number. This
recomputes each spec's state tables from its `.out` files with the arm's own
parser and asks whether the banked energy is one the run produced.

**857 / 857 banked values accounted for**, over 2489 scanned outputs:

| | rows | |
| --- | ---: | --- |
| `own_attempt` | 853 | in the spec's own `attempt_NN/` output |
| `own_probe` | 2 | `n2+__s05`, from `probe_sigma_weighted/` |
| `cross_job_dE` | 2 | `con__s03`, quartet against `con__s00`'s doublet ground |
| `wrong_table` | **0** | |
| `not_found` | **0** | |

**Zero wrong-table hits.** `SA-CASSCF TRANSITION ENERGIES` and
`NEVPT2 TRANSITION ENERGIES` share a column layout, so a row read by shape
rather than by the header above it is a CASSCF value wearing an NEVPT2 row's
clothes — the failure that produced two of five errors in the blind arm's
equivalent audit. Every banked value here was found in the table its `method`
column names.

Two results needed reading in context rather than trusting the classifier:

- **`con__s03`** is a quartet-only run, so its dE is a cross-**job** difference
  against `con__s00`'s doublet ground and appears in no single output by
  construction. Recomputed from absolute energies it reproduces **3.9648 eV**
  (CASSCF) and **2.7712 eV** (NEVPT2) — the banked values exactly. This is
  CLAUDE.md's documented `dE(m,k) = E(m,k) − E(ground_mult, 0)`, and the
  checker now has a tier for it.
- **`n2+__s05`** banks 9.309 / 9.082, identical to the published values. Its
  verdict at one point says the state is NOT_COMPUTED — but that entry is
  superseded later in the same append-only file: attempt 6 reached the state
  through a constructed weighted average, and the probe output does print
  9.309 and 9.082. The row is sound; the exact agreement is genuine at the
  precision ORCA prints.

The checker was **wrong before it was right**, in the way this class of tool
always is. Reading only the transition-energies table, it reported 105 rows
as unverifiable — 104 of them SA-CASSCF, which is a systematic signal, not
transcription noise. The cause: ORCA prints `SA-CASSCF TRANSITION ENERGIES`
only for multi-block runs, and a **single-block run** — very common here —
prints its CASSCF energies only as `ROOT n: E=` lines inside
`CAS-SCF STATES FOR BLOCK`. Both sources are now read, sliced to the next
block header rather than to a character width, and restricted to block
sections so optimiser iterates stay out of the spectrum. That trap is live in
this corpus: `acrolein__s01` prints an iterate listing whose root 3 is
9.035 eV above a converged block value of 8.849 eV, and the banked value is
the converged one.

---

## 6. Tooling defects found and fixed

- **`questdb/cas_docx/` does not exist** — the directory is `questdb/cas/`.
  Three tools pointed at the old path: `published_values.py`,
  `build_reference_table.py`, `extract_footnotes.py`. `resolve()` therefore
  returned `({}, "no docx json")` for **every spec**, and its own self-test
  had been failing 4 of 4 with nobody running it. Path repaired in all three
  (backups `*.bak_pathfix`); the self-test now passes and it correctly
  discriminates `znh__s00` (2.657) from `znh__s01` (2.682), the 25 meV
  bookkeeping error it exists to prevent. **No banked value depended on it** —
  its only caller, `score_nosym.py`, prints the lookup as a display line — so
  nothing needs rescoring. The reference CSV was **not** regenerated.

- **`rank_census.roots()` slices its final block at `m.end() + 20000`.**
  Every earlier block is delimiter-bounded; only the last falls back to a
  width, so a final `CAS-SCF STATES FOR BLOCK` section longer than 20000
  characters loses roots silently. Not changed here — it is used for rank
  verdicts elsewhere and widening it could move existing ones — but
  `verify_banked.py` carries a known-fail case for exactly this shape, and it
  is the first thing to check if a rank census ever comes back short.

- **Coverage denominator**, section 1.

---

## 7. What these numbers do not say

- **Identity is verified by symmetry for 84 % of scored rows, not all of
  them.** Section 4b gives the audit. The 141 rows it cannot reach — 107
  symmetry-free runs, 16 labels in a group ORCA reduced, 16 unparsed labels,
  2 cross-job values — rest on the character work in each `verdict.md`, which
  this document does not re-derive. `cyclopentadienone__s01` is the one
  identification the evidence does not support (section 4b).
- **Coverage is not uniform.** 24 of 83 molecules have every spec fully
  reproduced; 4 (`bef`, `beryllium`, `benzoquinone`, `cyclopentadienone`) have
  none. An aggregate over a partial sweep is provisional, and runs do not
  finish in random order.
- **The 26-state figure in section 3 is a small sample** and is reported for
  completeness, not as a second result.
- **The class sizes rest on the results file's `outcome` column, which is
  known to drift from the recorded decision** (§4a). Nine confirmed cases
  alone would move the full class from 344 to 335 specs and its MAE from
  0.030 to 0.023 eV.
- **TBE columns are empty on new rows by design** and the report now says so
  where it prints those sections, instead of showing a bare header that reads
  like a quiet run.

---

## 8. Regenerating

```bash
source questdb/env.sh
$PY qtools/benchmark_report.py                 # coverage + MAE (self-tests first)
$PY qtools/benchmark_report.py --by-molecule
$PY qtools/check_results.py                    # results file well formed
$PY qtools/verify_reference.py --csv logs/verify_reference_<date>.csv
$PY qtools/verify_banked.py    --csv logs/verify_banked_<date>.csv
$PY qtools/verify_pairing.py   --csv logs/verify_pairing_<date>.csv   # identity
$PY qtools/verify_outcomes.py  --csv logs/verify_outcomes_<date>.csv  # banked vs recorded grade
$PY qtools/class_table.py      --csv logs/class_table_<date>.csv      # per-class, cross-arm shape
$PY qtools/rank_census.py --audit                                     # doubles
```

Each refuses to report an aggregate until its own self-test passes. Extend
these modules rather than writing fresh ones per checkpoint: every false
verdict in this arm's history came from throwaway Python written to check a
batch, and three of the four fixes in section 5.3 were regressions a
self-test case would have caught at the time.

`parity_plot.ipynb` draws the parity figure for the reproduced states
(kernel `p3`, Python 3.11 — matplotlib is not installed under `env.sh`'s `$PY`).
**It reloads `benchmark_report` before using it**, because a Jupyter kernel
caches modules: a kernel started before that file was last edited keeps serving
the old one however many times the cell is re-run. That is not hypothetical —
the figure on disk was found reporting `n = 401, MAE 0.099, max 3.724` from a
stale kernel while a fresh interpreter running the identical cell gave `352 /
0.023 / 0.207`. Measured both ways: with a deliberately staled module the cell
returns the correct numbers with the reload and `392 / 0.081 / 3.724` without
it. An assertion on the module's API makes a failed reload loud rather than
letting it draw a plausible, superseded figure.
It imports `classify_specs` from `qtools/benchmark_report.py` rather than
restating the rule, so the figure and this document cannot disagree — which is
how the definitional error in §2 got fixed in one place rather than two. The
figure plots **every reproduced state — all 378**, selected per STATE, since a
parity point is one state's published value against ours. Selecting on the
per-spec class instead dropped 26 states that had reproduced, 13 of them only
because a *sibling* state of the same spec had not; it also changed nothing
(MAE 0.0231 over 352 against 0.0234 over 378). 13 of the 378 reproduced the
published number from a run that did not match a published control — they are
plotted and the count is printed beneath the figure rather than hidden. There is deliberately no companion panel
for the states that did not: a parity plot of known failures is not an accuracy
figure, and beside the real one it would read as a second result. Those states
are counted in §3 and characterised in §4, which is where they belong. Output
`parity_reproduced.{pdf,png}`.

Raw output for this checkpoint, in this directory: `report_2026-09-06.txt`,
`verify_banked_2026-09-06.txt`, `verify_pairing_2026-09-06.txt`,
`verify_reference_2026-09-06.txt`, `verify_outcomes_2026-09-06.txt`,
`rank_census_audit_2026-09-06.txt`, `class_table_2026-09-06.txt`,
`parity_reproduced.{pdf,png}`; per-row
detail in `../logs/verify_*_2026-09-06.csv`.
