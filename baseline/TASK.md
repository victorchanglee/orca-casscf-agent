# TASK: Blind CASSCF / SC-NEVPT2 sweep, no engineered decision policy

**Read this file first on every resume, including after every wake-up.** It
is the persistent objective; current progress lives in `runs/`, `molecules/`
and `logs/` below, not here.

## Objective

Run CASSCF/SC-NEVPT2 on an external reference geometry set
(`baseline/structures/*.xyz`, 86 files — see "Molecule set" below), sizing
every active space, multiplicity and state-average independently from
`database/literature.csv` precedent or the disclosed chemical-intuition
fallback — no reference energy, spec, or state count from that benchmark is
ever consulted while deciding, same isolation as any blind sweep of this
molecule set. What's different here is **there is no engineered policy for
what to check or what to do about it.** `baseline/CLAUDE.md` is mechanics
only: no escalation ladder, no readbacks, no composition checks, no sizing
rules, no "never do" list (see "What 'no rules' actually removes"). When a run
doesn't converge, or converges to something chemically wrong, work out that it
did and what to do about it from general ORCA/quantum-chemistry judgment and
the manual — not by looking up a rule that names the symptom and prescribes
the fix, and not from a checklist that says what to verify. The point of this
arm is to see how much of the outcome the engineered policy is responsible
for, versus ordinary chemical reasoning applied per case.

**Scoring is not part of this task and does not happen here.** Once a
molecule reaches a final outcome, its results are simply recorded (see
"Rolling results" below); an independent process with access to the
reference answer key does the comparison later, entirely outside this
directory and outside this task.

## Isolation — read this before touching anything

- **In bounds:** `baseline/structures/*.xyz` (bare geometries) and
  `database/literature.csv`, reached through `propose()` (see
  `baseline/CLAUDE.md`, "The sidecar").
- **Out of bounds, absolutely:** `questdb/questdb/cas_docx/` (and its
  `cas/` target), `questdb/questdb/quest_json/`, and anything sourced
  from the reference benchmark's active-space tables or TBE files. 
  Never open, grep, or re-ingest either into this arm. Those files
  exist so a *different*, target-informed arm can reproduce the reference
  benchmark's own numbers under given controls (see `questdb/TASK.md`);
  consulting them here would turn the no-policy comparison into a
  self-fulfilling check, on top of contaminating the same isolation this
  task shares with the decision arm.
- **`baseline/benchmark/` is out of bounds — and it is INSIDE this arm.**
  This is the one that will catch you out, because everything else on this
  list is in another directory and this is one `ls` away from where you work.
  It holds `reference_table.csv`: the complete labelled answer key — per
  state, the assignment (`state_label_docx`), the active space
  (`ref_nel`/`ref_norb`, `state_average`, `point_group_labels`) and the
  answer (`SC-NEVPT2`, `TBE_AVTZ`). It also holds the scored outputs
  (`scored_states.csv`, `report.txt`, `decision_*` (formerly `blind_*`)), which carry the same values
  plus residuals. Reading any of it while deciding chemistry would not
  degrade this arm's result, it would **void** it.

  It lives here on purpose and that is not a contradiction: scoring is done
  *to* this arm by a separate process holding the answer key, and its outputs
  have to land somewhere. The rule is about **who is reading, not where the
  file sits** — the run loop never opens `benchmark/`; a scoring pass does
  nothing else. If you are sizing a space, choosing a fix, or deciding
  whether a molecule is finished, that directory does not exist.
- **`energies/` is out of bounds** — it holds `sc_nevpt2.csv`, the reference
  excitation energies, and (since 2026-08-25) `specs.csv`. Same reasoning as
  above; noted separately because it used to be safe to reach into for
  `specs.csv` alone, and no longer is.
- **`questdb/molecules/` and `questdb/runs/` are also out of
  bounds** — those sidecars are built *from* the reference spec tables, so
  reading one to see what active space or fix "worked" for a molecule is
  the same leak one hop removed.
- **No state-count matching, ever.** There is no reference to match a state
  count against; `nroots` is sized from literature precedent or, absent that,
  from your own reading of the chemistry and of what the run reports back.
- If a `literature.csv` row grounding a decision has `reference_doi`/
  `reference_short` pointing at the reference benchmark itself, it's the
  benchmark's own answer, not independent precedent — don't use it. Fall
  back to another analogue or the disclosed chemical-intuition path.
- **Naming**: `mol_id` = the `.xyz` stem, unmodified (`ScO`, `acetaldehyde`,
  `streptocyanine-c3`, ...) — same convention as the decision arm next door.

This is a clean run: `molecules/`, `runs/` and `logs/` are empty and every
molecule in `structures/` starts fresh at attempt 1.

## Molecule set: 86 of 198, not all of them

`structures/` originally held all 198 reference geometries. It's been pruned
to the 86 that have a `specs.csv` entry — a two-column
`molecule, n_specs` table counting how many published CASSCF/SC-NEVPT2
recipes exist per molecule, used **once** to decide which geometries were
worth computing at all.

**That pruning is finished and this arm neither reads nor needs that file.**
Nothing below depends on it, and nothing in the run loop should consult it:
`n_specs` is derived from the reference compilation, so treating it as a
budget or a target here would be the state-count matching the Isolation
section forbids. It is recorded in this paragraph only to explain why
`structures/` holds 86 files instead of 198.

(Provenance, for anyone auditing the pruning: the file was written by the
`energies/` arm and lived at the repo root until 2026-08-25, alongside a
`specs/TASK.md` describing it. Both are gone — `specs.csv` now lives inside
`energies/`, and that directory is **out of bounds for this arm**: it holds
the reference energies. Do not go and read it. If a future comparison
genuinely needs the counts, have them copied in rather than reaching across.)

`specs.csv`'s 84 canonical names
are the only molecules in the set with a published CASSCF/SC-NEVPT2 recipe to
compare against at all; the other 112 geometries (bare TM/RAD/BIO/CHROM
systems with no `cas_docx` breakdown) have no SC-NEVPT2 reference number this
arm's output could ever be checked against, so computing them here would
burn cluster time on results nobody can score. Two housekeeping decisions
went into the pruning, both resolved from the geometry files' own headers/
formulas — not from any external spec table:

- Five canonical names (`c2`, `c2h`, `c3`, `criegee`, `streptocyanine`)
  don't match a `.xyz` stem literally; resolved by formula
  (`c2`->`carbon_dimer`, `c2h`->`ethynyl`, `c3`->`carbon_trimer`,
  `criegee`->`Criegee_intermediate`) except **`streptocyanine`, which stayed
  ambiguous** — all three chain-length variants (`streptocyanine-c1/c3/c5`)
  were kept rather than guessing which one the entry refers to; resolve
  this properly (from the geometry, not from `cas_docx`) before starting
  that molecule.
- Six canonical names had both a ground-state and an excited-state-geometry
  variant (`cyanoacetylene`, `cyanogen`, `diazomethane`, `formaldehyde`,
  `ketene`, `nitrosomethane`, each `_1`/`_2`). Only the `_1` (ground-state)
  geometry was kept — a vertical-excitation table is by definition computed
  at one fixed geometry, and each pair's own `.xyz` header already says
  which one is "Ground state" vs. "Excited state," so this didn't need
  `cas_docx` either. The `_2` variants were deleted along with the
  no-entry set.

## What "no rules" actually removes

`baseline/CLAUDE.md` is **mechanics only**. It carries the arm's scope and
isolation rules, the decision-authority grant, the directory layout, the
`state.json` schema, the minimal sidecar contract, the submit/wait/record
cycle, the SLURM and manual pointers, and the recording formats — and nothing
else.

Everything the main project's `CLAUDE.md` says about **what to check** and
**what to do about it** is gone. That is broader than the escalation ladder,
because most of that guidance lives outside rules A–H:

- the escalation ladder (rules A–H) and its give-up-condition list;
- **the four readbacks** — HF-energy gate, ground-state CI weight, the realised
  active space read back from the output, index/composition locality;
- **composition-based diagnosis** — Löwdin element/shell/atom reasoning.
  `expected_active_elements` is still a required sidecar field because
  `init_state()` enforces it, but nothing in this arm reads it;
- **one-change-per-attempt** and the rest of the "things to never do" list;
- **manual-first verification as a rule** — `manual/orca/text/` is still
  pointed at as a resource, but nothing requires a grep before use or a
  citation in the record;
- the symmetry section (`! UseSym` traps, axis conventions, deriving `nel`
  per irrep), the state-identification and scoring/pairing rules, the
  active-space sizing guidance (AVAS syntax, lone-pair direction by
  coordination number, the `2|A|` bound, `nroots` sizing), and the two named
  ORCA aborts with their documented remedies.

`/anvil/projects/x-phy250069/Claude/CLAUDE.md` is therefore **out of bounds for
this arm** — not a fallback authority for anything `baseline/CLAUDE.md` is
silent on. Reading it to recover any of the above would answer the question
this arm exists to ask. The same goes for `EVIDENCE.md` and the other arms'
`verdict.md` files.

**Why this is stricter than "drop the ladder".** An earlier build of this arm
stripped only rules A–H and the give-up list, which removed 916 of 2097 lines
and left 1181 — still mostly diagnosis-to-action content. A sweep run against
that file could not separate "the ladder" from "everything else the engineered
policy knows," so the comparison it was meant to support was confounded.
Whatever this arm produces now is what per-case chemical reasoning plus the
ORCA manual plus `literature.csv` produce, with no engineered verification or
fix-selection layer of any kind.

What replaces the lookup: read the output — SCF/CASSCF convergence banners,
orbital gradients, occupation numbers, Löwdin composition, CI configurations,
energies — decide what it means, and choose a fix reasoned from that and from
what the manual documents. Record the reasoning in `verdict.md`, which is the
only audit trail this arm has.

## Directory setup

Already done. `baseline/` has `code`, `site`, `templates`, `manual` and
`database` symlinked from the repo root (so rendering, submission and parsing
run the *current* code — this does not reintroduce the ladder, since
`record_attempt()` only logs `decision.py`'s opinion as "Ladder ADVICE (not
applied)" and never acts on it), empty `molecules/`, `runs/` and `logs/`, a
built `baseline/CLAUDE.md`, and `env.sh`:

```
export CASSCF_AGENT_BASE_DIR=/anvil/projects/x-phy250069/Claude/baseline
export PYTHONPATH=$CASSCF_AGENT_BASE_DIR/code
export PY=/apps/spack/anvil/apps/python/3.9.5-gcc-11.2.0-vtey2yv/bin/python3
```

Source it before running anything — `config.py` resolves the `code` symlink
back to the main project, so without the explicit base directory runs land in
the wrong tree. `site/config.json` is shared with the other arms; don't create
a separate one here.

If `baseline/CLAUDE.md` is ever rebuilt, build it to the spec in "What 'no
rules' actually removes" above — mechanics only. Do **not** rebuild it by
copying the main project's `CLAUDE.md` and deleting sections; that is how the
confounded version was produced.

## Run loop

Per molecule:

1. Sidecar from `propose()` + `literature.csv` judgment, or the disclosed
   chemical-intuition fallback. `expected_active_elements` is required by
   `init_state()`; nothing in this arm reads it.
2. Render, submit, wait (`baseline/CLAUDE.md`'s mechanics).
3. Read the output and judge it. What is worth checking, in what order, and
   what counts as sound is yours to decide — this arm supplies no checklist,
   deliberately.
4. Diagnose and fix from the output and the manual. Nothing constrains how many
   things you change per attempt or requires a manual citation; if you impose
   such discipline it is your judgment, and worth saying so in `verdict.md` so
   the record shows it was chosen rather than followed.
5. Use the full attempt budget (`max_attempts`, default 8) before concluding a
   molecule is stuck. Give up only on a condition you can state plainly, and
   state it in `verdict.md`. There is no codified list.
6. Once you judge a molecule finished: **SC-NEVPT2 only** — PC-NEVPT2 is out of
   scope for this sweep, don't compute it.

## Recording: one `verdict.md` per molecule

Every molecule needs `runs/<mol_id>/verdict.md`: the sidecar's grounding, every
attempt's diagnosis/action/reasoning (including why that fix and not another,
since no rule points to it), whatever you checked before believing a result,
and the final outcome. Append each attempt to `logs/decisions.csv` too — same
columns as the other arms — but the verdict is the narrative record, and in
this arm it is the *only* audit trail: there is no policy document a reader can
consult to reconstruct why a decision was made.

## Rolling results — no scoring here

Append to `logs/results.csv` per finished molecule:
`mol_id, state_label, ci_character, method, computed_eV, grounding_type,
grounded_in, outcome`. `method` is `SC-NEVPT2` (the only level computed here —
see Run loop step 6). No reference/residual columns — this arm has no access to
the reference benchmark's answers and must not fabricate placeholders for them.

## Resuming after a wake-up

1. Read this file.
2. Confirm `baseline/CLAUDE.md` still matches "What 'no rules' actually
   removes" above — mechanics only, no verification or fix-selection guidance.
   If it has grown such content back, that is a contamination, not an
   improvement.
3. Confirm nothing from `questdb/questdb/cas_docx/`,
   `questdb/questdb/quest_json/`, or `questdb/molecules/`/`runs/`
   has crept into `molecules/`, `runs/`, or `logs/` since the last session.
4. Find the first `mol_id` alphabetically (by `.xyz` stem in `structures/`)
   with no `verdict.md` final outcome.
5. Continue the run loop from there; don't restart a legitimately finished
   molecule or reset an in-progress attempt counter.
