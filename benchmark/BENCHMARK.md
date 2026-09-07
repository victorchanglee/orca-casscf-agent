# BENCHMARK.md — cross-arm scoring

What this directory answers: does following the CLAUDE.md escalation ladder
(`decision/`) produce more accurate, more complete SC-NEVPT2 excitation spectra
than running CASSCF with no decision policy at all (`baseline/`), against the
same 558-state QUEST reference set, under the same isolation (neither arm
ever reads the reference while deciding)?

**The ladder arm was called `blind` until 2026-09-06 and is now `decision`.**
Directory, arm key, and the `results_/scored_/audit_` filenames all moved
together; regenerating steps 1-3 across the rename reproduced every artefact
byte-for-byte apart from the name, so no number here changed with it. Older
`*_blind.csv` files and any `blind/` path in a run's `verdict.md` or `.out`
predate the rename.


## Pipeline, in order

Each stage reads the previous stage's output; running out of order reads
stale files without any error.

```
1. make_results_csv.py    runs/<mol_id>/attempt_NN/*.out  -> results_<arm>.csv
2. score_arms.py          results_<arm>.csv + reference    -> scored_<arm>.csv, audit_<arm>.csv
3. class_table.py         audit_<arm>.csv                  -> class_summary.csv, class_tables.tex,
                                                               mae_per_molecule.csv
4. parity_plot.ipynb      audit_<arm>.csv                  -> parity_arms_merged.pdf
```

Step 4 was two notebooks (`parity_plots.ipynb`, the per-arm and side-by-side
panels; `parity_merged.ipynb`, both arms on one axes). Only the merged one
survives, renamed `parity_plot.ipynb`, and it now writes the **PDF alone** —
no `.png`, and none of the per-arm or residual figures. The older names and
their outputs are gone from this directory; nothing downstream reads them.

`questdb_sc_nevpt2_reference.csv` is the master reference and is not
regenerated here — it is a copy of `questdb/logs/questdb_sc_nevpt2_reference.csv`
(558 rows, byte-identical as of 2026-09-04). Every arm is scored against the
full 558, never a per-arm subset — a molecule an arm didn't attempt costs it
coverage instead of shrinking its own denominator.

This file used to describe the reference as "551 of the 571 rows of
`questdb/logs/reference_table.csv` with a published SC-NEVPT2 value,
`quest_join == sc_nevpt2_value`". That no longer describes it, and the
description is not repaired by changing the count: the 558 rows carry 502
distinct `mol_id`s against `reference_table.csv`'s 483, 41 of them absent from
that file entirely, so the reference is not a subset of it. `quest_join` is
also not the SC-NEVPT2 filter it was read as — it records QUEST-json
cross-reference status, and only 491 of the 558 rows hold `sc_nevpt2_value`
(48 `no_quest_row`, 17 `molecule_absent_from_quest_json`, 2
`AMBIGUOUS_2_candidates`). How the questdb arm builds that file is the
authority on its provenance; nothing here re-derives it.

## Regenerating from scratch

Steps 1-3 need only a Python 3.7+ interpreter (no third-party packages) —
use the one `env.sh` in each arm already points at:

```
cd benchmark
PY=/apps/spack/anvil/apps/python/3.9.5-gcc-11.2.0-vtey2yv/bin/python3
$PY make_results_csv.py
$PY score_arms.py
$PY class_table.py
```

Step 4 needs matplotlib + nbconvert, which the system Python does not have.
`module load anaconda` on Anvil provides both:

```
module load anaconda
python3 -m nbconvert --to notebook --execute --inplace parity_plot.ipynb
```

The notebook prints its own `n / R2(1:1) / R2(fit) / slope / intercept / MAE`
table per arm — check it against `class_table.py`'s totals, which are computed
independently from the same `audit_<arm>.csv`. They agreed exactly on
2026-09-06 (246 / 0.339 and 139 / 0.373).

**Run the tests before trusting a change to any script here**
(`test_results_csv.py`, `test_score_arms.py` — known-pass/known-fail cases,
per CLAUDE.md's rule against a fresh scoring script that was never checked
against a known-wrong case):

```
$PY test_results_csv.py
$PY test_score_arms.py
```

## What each output file is

| file | produced by | one row per |
|---|---|---|
| `results_<arm>.csv` | `make_results_csv.py` | computed state, every attempt (accepted and rejected) |
| `scored_<arm>.csv` | `score_arms.py` | a pairing outcome (PAIRED / NOT_MATCHED variants) |
| `audit_<arm>.csv` | `score_arms.py` | audit slot: PAIRED, REF_UNMATCHED, or COMPUTED_UNPAIRED |
| `class_summary.csv` | `class_table.py` | arm x class x pairing-basis coverage/MAE |
| `mae_per_molecule.csv` | `class_table.py` | arm x molecule x pairing-basis |
| `parity_arms_merged.pdf` | `parity_plot.ipynb` | — (both arms on one axes, R² reported) |

`results_<arm>.csv` and `audit_<arm>.csv` carry `arm_active_space` **as
realised** (read back from the output), never the requested `nel`/`norb` —
CLAUDE.md readback 3. `arm_banked_match` cross-checks the re-parsed `.out`
against the arm's own `logs/results.csv` bookkeeping (EXACT / AMBIGUOUS /
NONE); a NONE does not mean the state is wrong, only that this scorer
couldn't confirm it against the arm's own log — see the audit notes below.

## Pairing rules (score_arms.py)

Multiplicity is a hard gate, never relaxed. Within that, pairing runs
strongest-evidence-first and each level consumes what it pairs before the
next runs: `irrep+type+mult` > `type+mult` > `class+mult` > `mult only`.
`class_table.py`'s "character-backed pairs only" tables drop the weakest
level (`mult only` — neither side named a character, so only molecule and
spin constrained the match).

A `COMPUTED_UNPAIRED` state and a `REF_UNMATCHED` reference are never forced
together to shrink an apparent error — CLAUDE.md: pairing a computed state
against a reference it doesn't resemble manufactures an accuracy error out of
a coverage gap.

## `make_audit_csv.py` is superseded — do not run it here

An earlier, independent audit script. Its own docstring says "audit flags
are derived here, not taken from the scored files" — a deliberate second,
independent cross-check of the arm's *banked* `logs/results.csv` against the
reference, bypassing the `.out` re-parse entirely. It targets the same
filename, `audit_<arm>.csv`, as `score_arms.py`, and its pairing does not
gate on multiplicity — the exact defect `score_arms.py`'s docstring says it
exists to fix. `__pycache__` timestamps from the original run (10:05, before
`make_results_csv.py` at 10:35 and `score_arms.py` at 10:48/12:14) confirm it
ran first, as the earlier draft, and its output was overwritten by the
current pipeline before anything downstream ever read it.

Left in place for its own value if the banked-vs-reference angle is wanted
again, but: rename its output before running it (it will otherwise silently
clobber the current `audit_<arm>.csv`), and give its pairing the same
multiplicity gate first. `test_audit_csv.py`'s unit checks
(`derive_mult`/`RYD_PAT`/`klass`) still pass; its "generated files" section
fails against today's `audit_<arm>.csv` (`KeyError: 'ref_mol_id'`) because
that file now has `score_arms.py`'s schema — a confirmed schema mismatch,
not a regression to chase.

## Known fix: stale `best_converged_gbw` in 6 baseline molecules

`make_results_csv.py`'s `accepted_attempt()` trusts `state.json`'s
`best_converged_gbw` before `last_converged_gbw` or the attempt counter (see
its own docstring). In 6 of `baseline`'s 86 molecules —
`CuCl`, `ScO`, `ZnH`, `benzene`, `cyclopropene`, `diazomethane_1` — that
field was stale: it pointed at an early attempt (usually attempt 1) while a
*later* attempt had also converged and fixed a real defect the molecule's
own `verdict.md`/`state.json` notes describe (a missing degenerate root, a
wrong orbital in the space, a truncated window) — `last_converged_gbw`,
`last_gbw` and the `attempt` counter all agreed on the later attempt, only
`best_converged_gbw` disagreed. `best_converged_energy` was a second tell:
in all 6 it didn't match *any* attempt's `FINAL SINGLE POINT ENERGY`, off by
0.25-0.8 Hartree — not a stale-but-real energy, just wrong.

Checked against `baseline/logs/results.csv` (the arm's own banked numbers,
which are what should have been "accepted"): re-parsing each molecule's
*later* attempt with `tools/state_table.table()` (decision's own parser, reused
rather than rewritten) reproduced the banked values; the *earlier*, then-
`best_converged_gbw` attempt mostly did not (benzene: 1/8 banked triplet+
singlet energies matched attempt 2, 12/13 matched attempt 3). Confirms the
later attempt is what the arm actually reported as its answer.

Fixed by updating `best_converged_gbw` and `best_converged_energy` in those
6 `state.json` files to the later, already-`last_converged_gbw` attempt (no
other field changed — active space was unchanged across attempts in every
case, only `nroots` or a rotation). `results_baseline.csv` picked up 11 more
accepted-attempt states (711 -> 722) and the banked join's `NONE` count
dropped from 128 to 85. The character-backed headline numbers barely moved
(138 paired, MAE 0.370 eV, both before and after) — the newly-included
states mostly don't have reference counterparts either — but the affected
molecules' individual rows in `mae_per_molecule.csv` and `audit_baseline.csv`
are now built from the run the arm actually accepted, not an earlier
rejected-in-practice one.

If this recurs (a molecule whose `verdict.md`/notes describe a *later*
attempt fixing something, but whose gbw pointers disagree), check
`best_converged_energy` against every attempt's `FINAL SINGLE POINT ENERGY`
first — a value matching none of them is the same tell it was here.

## Removing or adding an arm

`ARMS` is redefined in five places and must be kept in sync: `score_arms.py`,
`class_table.py` (both a bare list), `make_results_csv.py`,
`make_audit_csv.py` (both a dict keyed by arm name, `runs=`/`results=` and
`banked=` pointing at `<arm>/runs` and `<arm>/logs/results.csv`).
`parity_plot.ipynb` defines its own `ARMS` in its first code cell, alongside
`ARM_LABELS` (the legend text, currently `'decision': 'Decision'`,
`'baseline': 'Baseline'`) and `ARM_COLOR`/`ARM_MARKER` — a new arm needs an
entry in all three or it falls back to the bare identifier and raises a
`KeyError` on the colour lookup.

After editing `ARMS` anywhere, delete the removed arm's `audit_<old>.csv`,
`results_<old>.csv` and `scored_<old>.csv` rather than
leaving them stale on disk — nothing in the pipeline overwrites or deletes
an arm's files once it's gone from `ARMS`, so a removed arm's old outputs
would sit alongside the current ones with no marker that they're stale.

## Current headline numbers (regenerated 2026-09-06, against the 558-state reference)

**2026-09-06 regeneration — one decision molecule landed, and the headline did not
move.** Since the 2026-09-04 run, exactly two decision `state.json` files changed:

- **`benzoquinone__s01`** closed `converged` at attempt 06 (`nroots 15 -> 19`),
  moving its accepted attempt **02 -> 06** and its accepted-state count
  **12 -> 19**. Blind's accepted states go 1490 -> 1497.
- **`CON`** went `needs_review` -> `abandoned` on a units fault in the input
  geometry (Bohr, not Angstrom) with **no attempt ever consumed**, so it
  contributes no rows either way. Blind now reports 84 of 86 structures — `CON`
  and `ScH` (budget exhausted at 8/8) are the two without results.

All seven new `benzoquinone__s01` states land **`COMPUTED_UNPAIRED`**, and that
is correct rather than a scoring miss: four of them are the Rydberg states the
arm banked (join `EXACT`, `V_R = R`), and **all six benzoquinone reference rows
are valence** (`V`) — one double at 4.565 eV and five n→π\*/π→π\* singles at
6.0-6.6 eV. A computed state with no like-character reference counterpart is
dropped, never paired. So the arm gained real coverage the reference cannot
score, and `n paired`, coverage, MAE and R² are **unchanged to three decimals
in both arms**; only `mae_per_molecule.csv`'s benzoquinone unpaired count moves
(17 -> 24).

Worth noting for whoever next reads this molecule: the `benzoquinone__s01` run
does hold singlets at 6.013 / 6.018 / 6.458 / 6.501 / 6.539 eV against
references at 6.004 / 6.020 / 6.431 / 6.548 / 6.574 eV. They are unpaired
because the arm banked only the four Rydberg states from that spec, so those
roots reach the scorer with **no character on the computed side**: every level
above `mult only` needs a type, term or irrep from both sides, and `mult only`
itself is gated on the *reference* naming no character either — which these
five do (`npi`/`ppi`, plus a term). So no level can fire, by construction.
That is a labelling gap, not a chemistry one — but repairing it means the arm
characterising those roots in its own `logs/results.csv`, not the scorer
relaxing a pairing rule.


Character-backed pairs only, against the full 558-state reference:

| arm | n paired | coverage | MAE (eV) | R² (1:1 line) |
|---|---:|---:|---:|---:|
| decision | 246 | 44.1% | 0.339 | 0.832 |
| baseline (no policy) | 139 | 24.9% | 0.373 | 0.713 |

The decision ladder arm covers substantially more of the reference (246 vs
139 matched states out of the same 558) and is somewhat more accurate on the
states both arms do reach. Re-run the pipeline above rather than trusting
these numbers as new runs land — they are a snapshot, not tracked here.

Adding a reference row can move an arm's MAE with no calculation changing,
because the pairing ladder zips both sides by ascending energy within a
group: the 558-row reference added `cucl__s14` (³Π) to a group baseline
already had states in, which re-paired baseline's computed ³Π away from
`cucl__s04` and moved its TM MAE 0.408 → 0.393 on an unchanged set of 9
scored states. Compare headline numbers only between runs against the same
reference.

These numbers are a headline only. `mae_per_molecule.csv` and the per-class
breakdown in `class_summary.csv` (Single/Double/Rydberg/TM) are needed to
say *where* the two arms differ — coverage is not uniform across classes in
either arm (e.g. `baseline` has essentially no Rydberg or Double coverage:
6/124 and 0/30), and an aggregate MAE mixes classes with very different
state counts.
