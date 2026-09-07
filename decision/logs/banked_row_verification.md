# Verifying `results.csv` against the runs — 2026-08-31

## What was never checked until now

TASK.md requires the verdict and the CSV row be written **in the same step**, and audits that every
molecule with a `decisions.csv` row has a `verdict.md` entry. Nothing checked the CSV against the
**output**. Every one of the 969 banked rows was hand-written from a state table read on screen, and
transcription — not chemistry — is where hand-written rows fail.

`tools/verify_banked.py` recomputes each spec's NEVPT2 state table with the **same parser used when
the row was written** (deliberately not a fresh one; CLAUDE.md records that rewriting a scorer is
where the bug gets reintroduced) and asks whether the banked energy appears among the computed values.
It is a **transcription** check: agreement means the number is one the run produced, nothing more.

## Result: 969 rows, 5 real errors, all corrected

| spec | row | was | is | why |
| --- | --- | --- | --- | --- |
| `streptocyanine-c3` | T1 (π→π\*) | 2.497 | **3.442** | carried `streptocyanine-c5`'s value |
| `streptocyanine-c3` | S1 (π→π\*) | 3.883 | **4.950** | carried `streptocyanine-c5`'s value |
| `streptocyanine-c3` | T2 (π→π\*) | 4.77 | **5.963** | carried `streptocyanine-c5`'s value |
| `CH3` | valence E pair | 7.61 | **7.081** | CASSCF root energy, not SC-NEVPT2 |
| `diazomethane_1__s01` | 1 Rydberg (π→MO18) | 7.139 | **8.717** | SA-CASSCF table, not the NEVPT2 one |

Backup at `logs/results.csv.bak-2026-08-31-preverify`; row count asserted unchanged (969); only
`computed_eV` and `ci_character` touched. Re-run after repair: **969/969 matched.**

**Two distinct failure modes, both worth naming:**

- **Cross-molecule copy.** `streptocyanine-c3` and `-c5` had *identical* values to three decimals for
  three states — impossible for molecules of different length, and invisible until the two were
  compared. `c3`'s own **verdict was already correct** (T1 3.442, S1 4.950, T2 5.963): the chemistry
  was right and only the index drifted, which is precisely what TASK.md's write-both-in-one-step rule
  exists to prevent. Those rows predate that helper.
- **Wrong table, same shape.** `SA-CASSCF TRANSITION ENERGIES` and `NEVPT2 TRANSITION ENERGIES` share
  a column layout (`STATE ROOT MULT DE/a.u. DE/eV DE/cm**-1`), so a row read by shape rather than by
  the header above it is a CASSCF value in an NEVPT2 row's clothes. CLAUDE.md warns about the sibling
  error (taking the *last* NEVPT2 block); this is the same hazard one table earlier.

## A parser limitation found on the way, and NOT a data error

`casscf_agent.parsing.nevpt2_roots_by_mult` keys by `(mult, root)`. Under `! UseSym`, several irrep
blocks can share a multiplicity — `cyanogen_1__s01` runs **four** mult-3 and **five** mult-1 blocks —
so states differing only by irrep **collide and are silently overwritten**. The re-read returned 4 of
17 states there.

**The banked rows are correct**; they were read by hand from ORCA's own NEVPT2 table, which carries an
`IRREP` column. It was the automated re-read that was short. Three specs run this way and all three
were flagged before the checker learned to read the irrep column directly:

`CuCl` (4+4 blocks), `beryllium__s01` (4 blocks), `cyanogen_1__s01` (4+5 blocks).

**This affects `tools/state_table.py` too**, and anything else built on `nevpt2_roots_by_mult`. It is
recorded rather than fixed here because `parsing.py` is shared with other arms; a change there needs
its own verification against those arms' runs. Until then, **read symmetry runs with repeated
multiplicities from ORCA's `NEVPT2 TRANSITION ENERGIES` table directly.**

## The checker was wrong three times before it was right

Recorded because it is the point TASK.md makes about throwaway scripts, and each fix came from a
known-pass/known-fail case rather than from loosening a threshold:

1. **Tolerance 0.0006 was tighter than the rounding.** Two independent roundings to 3 decimals can
   differ by a full 0.001 (`imidazole` 5.004 vs 5.005). Widened to 0.0015 — 6 false positives.
2. **"nearest available" printed the first six values, not the nearest**, making a row whose partner
   sat high in the spectrum look unexplained.
3. **Runs that `state_table` refuses were skipped silently** — and refused runs are exactly where
   several banked rows came from. Now falls back to the raw parse, then to ORCA's own table.

Had any of those been trusted, this pass would have reported 21 errors instead of 5, and "fixing" the
16 false ones would have corrupted good data.

---

## Follow-up 2026-08-31 — targeted search for other copies, and full integrity sweep

The `streptocyanine-c3` error was only visible because two molecules happened to be compared. That is
not a detection method, so the same failure mode was searched for directly: **any two specs sharing
two or more identical `computed_eV` values.**

**One pair flagged, and it is a genuine coincidence, not a copy:** `acrolein__s01` and
`cyclopropene__s01` both carry 7.725 and 7.956 eV. Each value was confirmed present in that
molecule's *own* converged output. With 969 rows spread over ~0–13 eV at 0.001 resolution, a
collision is unremarkable; what matters is that both sides are independently sourced, which the
row-level verification already established.

**Full integrity sweep over all 969 rows — every check clean:**

| check | result |
| --- | --- |
| rows matching their own run's NEVPT2 output | **969 / 969** |
| `chemical_intuition` rows carrying a citation | **0** |
| `literature` rows lacking a citation | **0** |
| rows missing `grounding_type` | **0** |
| `method` other than `SC-NEVPT2` | **0** |
| `outcome` other than `converged` | **0** |
| `computed_eV` outside 0–30 eV | **0** |
| converged specs with **no** banked rows | **0** (134 / 134) |

`grounding_type` splits **538 chemical_intuition / 431 literature**, and the disclosure rule holds in
both directions.

Note the `method` check is now meaningful in a way it was not before: two of the five corrections were
CASSCF energies banked under `method: SC-NEVPT2`, which this column-level check **could never have
caught** — the column said SC-NEVPT2 and was simply wrong about the number beside it. Only comparison
against the output finds that class. A schema check confirms a row is well-formed, not that it is true.

---

# `diffuse_active_orbitals` audit — 2026-08-31

## The check

Rule G says to declare deliberately-placed diffuse orbitals in `state.json` so rule D's
element/shell/atom checks skip exactly those. Nothing had ever cross-checked that declaration against
the **states actually banked**: a spec banking Rydberg states while declaring nothing, or declaring
orbitals while banking no Rydberg state, is an inconsistency in the rule G record.

Matching on the **state label** (`RYDBERG` / `MIXED valence/Rydberg`), tested against two known-pass
and two known-fail labels first. That mattered: a looser first pass searched `ci_character` for
"diffus" and matched every **valence** row that reports an acceptor's diffuseness as a number —
22 false positives, including valence parents like `pyrazine` whose n₊ orbital legitimately carries
0.569 diffuse weight.

## Found: verdict-vs-`state.json` drift on three specs, repaired

| spec | verdict states | `state.json` held | now |
| --- | --- | --- | --- |
| `CH3__s01` | *"declared as [5,6,7]"* | `null` | **[5,6,7]** |
| `cyclopropenone__s01` | *"= [17,18,19,20,21]"* | `null` | **[17,18,19,20,21]** |
| `nitrosomethane_1__s01` | *"It is now set to MO14–20"* | `null` | **[14…20]** |

Same two-step failure class as the `results.csv` drift found earlier today: the value went into the
narrative and the `state.json` write did not follow. Each repair is a faithful transcription of the
verdict's own explicit claim, **bounds-checked** against the realised active window of that spec's
converged attempt (windows 1–7, 11–21, 9–20 respectively — every claimed index inside).

**Operationally inert**: all three are closed, so rule D will not run on them again. Corrected anyway,
because a verdict asserting a fact the disk contradicts is a trap for any later reader.

## Deliberately NOT repaired: `pyrrole`

`pyrrole__s01`'s verdict refers to *"the parent's deliberately placed acceptor, declared in its
`diffuse_active_orbitals`"*, and `pyrrole`'s own verdict states **`diffuse_active_orbitals: [20]`** —
but `pyrrole`'s field is also `null`. It is **not** repaired, because a later entry in the same
verdict records *"the window reordered again: the 3s/σ\* moved MO18 → MO19"*. The acceptor's index
changed between attempts, so `[20]` cannot be copied forward without establishing which attempt it
describes — exactly the run-local-index hazard CLAUDE.md's readback 4 names. Fixing it needs that
spec's converged scan read by composition, not a transcription; recorded here rather than guessed.

## Ten specs bank a Rydberg state and declare nothing, and that is not a defect

`Criegee_intermediate`, `OH__s01`, `beryllium__s01`, `cyclopentadienethione__s01`,
`diazomethane_1__s01`, `octatetraene__s01`, `pyrrole__s01`, `streptocyanine-c1__s01`,
`streptocyanine-c5__s01`, `thioacetone__s01`.

CLAUDE.md makes the field optional — *"unset changes nothing (empty means 'none claimed', not 'don't
check')"* — unlike `expected_active_elements`, which is required. None of these ten's verdicts claims
the field was set, so there is no contradiction to fix; they simply never claimed it. The distinction
worth keeping is between **a field left unset** (fine) and **a verdict asserting it was set when it
was not** (the three above).

`thiopropynal` is the mirror case — declares diffuse orbitals, banked no Rydberg-labelled state — and
is likewise consistent: declaring where the orbitals were placed does not oblige a Rydberg state to
form there.

## `pyrrole` — the deferred case, closed by measurement 2026-08-31

Deferred above because its verdict states `diffuse_active_orbitals: [20]` while a later entry in the
same file records the acceptor moving **MO18 → MO19** between attempts, so the prose value could not
be copied forward.

Re-derived from **attempt_04**, the final converged attempt (window MO14–20). Exponent scan:

| MO | 14 | 15 | 16 | 17 | 18 | **19** | 20 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| diffuse | .019 | .006 | .006 | .013 | .124 | **.695** | .147 |

**MO19 is the sole diffuse orbital**, and its 0.695 matches that attempt's own verdict figure exactly.
Set to **[19]**.

**The deferral was justified, not caution for its own sake**: copying `[20]` would have declared an
orbital measured at **0.147** — not diffuse — as the deliberately-placed acceptor. This is the
run-local index hazard (readback 4) doing real damage in the one case where the record's prose and
the record's measurement disagree.

For a later reader: `pyrrole__s01`'s verdict cites *"MO18 is already 0.694 diffuse … the parent's
deliberately placed acceptor"*. That is the same physical orbital at that spec's own index. The two
numbers do not contradict each other — indices do not transfer between runs.

---

## Rank-label audit of all 986 banked rows — 2026-08-31

Prompted by finding that I had computed excitation rank wrongly on `NCO__s01` (counting *changed
orbital positions* instead of *electrons promoted*, which labels every single a double). Since rank
labels sit in the deliverable's `ci_character` field, any earlier census using the bad method would be
a systematic error. Every row claiming a double was recomputed from the run that produced it.

**Result: zero mislabels.** 37 specs carry a double/rank-2 mention; **34 confirmed** to have a genuine
rank>=2 dominant configuration in the attempt the spec actually closed on, and the other **3 are
correctly labelled `single (rank 1)`** — their prose merely *describes* non-dominant rank-2 admixture
(`naphthalene` "rank-2 weight 0.424", `pyrazine` 0.291, `streptocyanine-c3` 0.332), which is exactly
the distinction CLAUDE.md asks for and not a claim of a double.

**Five successive corrections, all to the checking, none to the data.** Recorded because this is the
failure mode TASK.md warns about — throwaway audit scripts producing false verdicts:

1. `"double" in ci_character` matches **"doublet"**. 34 false positives at a stroke: `BH2`, `BeF`,
   `CH3`, `CN`, `NO`, `OH`, `vinyl`, `allyl` and every other doublet radical. Use `\bdoubl(e|y)\b(?!t)`.
2. That still matched **"rank-2 weight"** inside prose on correctly-labelled rank-1 rows — the 3 above.
   A phrase describing admixture is not a claim.
3. The verifier chose the **newest converged attempt**. Wrong: `formamide` closed on **attempt 01**
   (CAS(6,5)) after attempt 02's rule E occupied-side expansion to CAS(8,6) was found to be a passenger
   and **reverted** — that revert is designed into rule E, so the last attempt is routinely a rejected
   trial. Select the attempt whose space matches `state.json`, per TASK.md's "read every attempt of a
   spec, not just the newest".
4. Matching that attempt by the input's `nel`/`norb` fails on **AVAS** runs, where those keywords are
   pre-AVAS placeholders that AVAS overwrites: `ZnS` input says `nel 6 / norb 7` while the realised and
   recorded space is **CAS(8,8)** (its `N(occ)` has 8 values summing to 8.000). `state.json` was right.
5. The rank definition itself (see `NCO__s01`'s verdict): **electrons promoted**, i.e. the sum of
   positive occupation differences. A single moves one electron and changes *two* orbitals.

**What this audit sees that `verify_banked.py` cannot.** That tool matches each row's *energy* to its
run; this one checks the row's *character*. A row can carry the right number under the wrong label, and
only the second check looks.

---

## 2026-09-01 — whole-set check on the HF references themselves, and a re-verification of every row

Two checks, both on the load-bearing side of the arm's evidence, both clean.

### Every banked row still matches its own run

`tools/verify_banked.py`, self-test first (known-pass, known-fail, known-no-output — the discipline
TASK.md asks for before trusting a classifier):

    banked rows: 1009
      matched to their own run : 1009
      NO output parsed for spec: 0
      UNMATCHED                : 0

That includes the 20 rows added since the last run of this check — 16 on `ZnO__s01` and 4 on
`NO__s01`, both closed in the last two cycles.

### Every HF reference, which readback 1 depends on and which had never been checked as a set

Readback 1 is the only gate that catches a corrupt inactive block — CLAUDE.md: *"Nothing else catches
this"* — and it is only as good as the reference it compares against. All **91** directories under
`hf_ref/` scanned for three things at once: a negative `FINAL SINGLE POINT ENERGY`, `SCF CONVERGED
AFTER`, and `ORCA TERMINATED NORMALLY`.

**89 sound. 0 with no output. 2 flagged — and both flags are the quarantine working, not a defect:**

| flagged | what it actually is |
| --- | --- |
| `BeF` | the *aborted* run, kept as `BeF_hf_startup_abort.out` with its guess renamed **`BeF_hf.gbw.ABORTED_DO_NOT_SEED`**. The sound reference sits beside it: `BeF_hf.out`, **−114.161833632953**. |
| `ZnS_m3_rohf_aborted` | a whole directory renamed to quarantine a failed ROHF. The sound pair are `hf_ref/ZnS` (**−2175.350526055720**, singlet RHF) and `hf_ref/ZnS_m3` (**−2175.375717122553**, triplet ROHF). |

Both are TASK.md's own prescription applied and working: *"Where a guess is unusable, **rename it
rather than deleting it** — an absent `moinp` aborts loudly in GUESS, which is the failure mode you
want."* A naive scan that takes the last `.out` in a directory will flag them, which is the right
behaviour — the rename is what makes the quarantine visible to a check that was never told about it.

**Recorded as a null result deliberately.** Nothing was wrong, and that is worth writing down precisely
because it would otherwise be assumed: 89 references are sound, 2 are deliberately dead with sound
replacements alongside, and no readback 1 anywhere in this arm was compared against a collapsed SCF.

---

## 2026-09-02 — the OTHER direction of verdict/CSV drift, and seven index keys that resolve nowhere

TASK.md warns that verdict and CSV *"drift in both directions"*. `tools/audit_verdicts.py` checks one
direction every cycle (a same-day CSV row with no same-day verdict entry) and has been clean. This is
the direction that had never been checked.

### Orphaned verdict entries: ZERO

`tools/log_decision.log()` writes the `_logged <ts> · attempt N_` marker into `verdict.md` **first** and
the CSV row **second**, deliberately, so a failure can never leave a CSV row with no per-molecule entry.
The failure it *can* leave is the mirror image: a marker with no row.

    specs with a verdict.md : 148        total CSV rows        : 694
    specs with CSV rows     : 155        total verdict markers : 219
    ORPHANED VERDICT ENTRIES (marker but no CSV row): 0

None. The write-order discipline held in the direction it was designed for. (219 markers against 694
rows is expected and not a discrepancy: most verdict blocks are written by hand and then logged, so one
marker often accompanies several rows' worth of narrative.)

### But 155 > 148 — seven `mol_id`s in the index have no `runs/<id>/` at all

Chased rather than assumed, because an index key that resolves nowhere is exactly how a record becomes
unreadable to someone who wasn't here.

| `mol_id` | what it is |
| --- | --- |
| `acetaldehyde`, `acetone`, `acrolein`, `allyl`, `BeF`, `BeH` | the **first six molecules of the sweep**, all logged on **2026-08-28** before the `__sNN` split convention existed. Each was later reorganised into `__s00`/`__s01`, and the directory went with it. |
| `__process` | a deliberate non-molecule entry — a throughput review of the sweep's own pacing, logged into the index on purpose. |

**Nothing is lost, and that was verified rather than assumed.** Every one of the six carries its opening
history forward under its `__s00` name — `runs/acetaldehyde__s00/verdict.md` still begins
`# acetaldehyde — verdict log` and holds ten 2026-08-28 entries including the attempt-0 sizing; the
other five likewise (5, 5, 6, 10 and 3 same-day references). The narrative record is intact; only the
index key is historical.

One row is even self-documenting — `BeH`, 2026-08-28T03:03:41: *"process slip: verdict.md write raised
FileNotFoundError (runs/BeH did not exist) but the …"*. The slip was recorded when it happened, which is
why this audit could resolve in minutes rather than by reconstruction.

**Recorded as a null result with its explanation attached**, which is the useful form: a later reader
grepping `decisions.csv` for `acetaldehyde` and finding no `runs/acetaldehyde/` now has the answer here
instead of a puzzle.

### And the same six molecules explain a second count mismatch — the sidecars

Audited every `molecules/<spec>.json` for the fields TASK.md and CLAUDE.md require (`nel`, `norb`,
`mults`, `nroots`, and `expected_active_elements`, which `init_state()` refuses to run without):

    specs (runs/): 148        sidecars (molecules/): 153
    specs with NO sidecar: 1  ['CON']
    all sidecars carry the required fields

**147 of 148 specs have a complete sidecar**, every one with a non-empty `expected_active_elements` and
a `grounding_type` that is either omitted (the cited case) or `chemical_intuition`. No missing key, no
empty required list, no unparseable file.

**`CON` is the one without a sidecar, and that is correct**: it was set to `needs_review` *before
attempt 0* on the Bohr-geometry finding, so no space was ever chosen for it. The requirement attaches
to molecules that get run.

**The six extra sidecars are the same six molecules as above** — `acetaldehyde`, `acetone`, `acrolein`,
`allyl`, `BeF`, `BeH` — each still holding its original pre-split sidecar (`nel/norb` 6/5, 6/5, 6/5,
3/3, 9/8, 3/5) while its runs live under `__s00`/`__s01`. So **one naming discontinuity accounts for
both count mismatches**, in `decisions.csv` and in `molecules/`, and neither is a defect: 153 sidecars
= 147 in-use + 6 pre-split originals, against 148 specs = 147 with sidecars + `CON`.

Worth stating because the two mismatches look independent and are not. Chasing the second one after the
first would otherwise have been repeated work, and leaving either unexplained invites a later reader to
read a renamed molecule as an unstarted one.
