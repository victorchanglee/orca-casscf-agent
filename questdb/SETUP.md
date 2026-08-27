# SETUP (once) — spec index and directory layout

Split out of `TASK.md` because it is one-time work and it is **already done**.
Read this only if `logs/spec_index.csv` is missing or the layout below is
broken. `TASK.md` is the file to read on every resume.

Current state: `logs/spec_index.csv` exists (557 rows); `code`, `site` and
`templates` are symlinked into `questdb/`.

## Directory layout

Symlink `code` into `questdb/` (alongside `site`, `templates`) so `BASE_DIR`
resolves here and the existing tooling (`submit_attempt.py`,
`python -m casscf_agent wait`) runs unmodified against
`questdb/{molecules,runs,logs}` — never the main project's. Create those three
dirs if missing.

## Building the spec index

Map every `cas` molecule to its geometry file(s) and its distinct
calculation "specs". Save as `logs/spec_index.csv` so it isn't rebuilt every
wake-up.

- **Name matching isn't literal.** At least 11/86 need resolving by chemical
  identity, not string match: `c2`→likely `carbon_dimer.xyz`, `c2h`→likely
  `ethynyl.xyz`, `c3`→likely `carbon_trimer.xyz`, plus `criegee`,
  `cyanoacetylene`, `cyanogen`, `diazomethane`, `formaldehyde`, `ketene`,
  `nitrosomethane`, `streptocyanine` (several of these have `_1`/`_2` or
  `-c1`/`-c3`/`-c5` geometry variants — pick by formula/connectivity, and
  record the reasoning, or the ambiguity, in the index).
- **Grouping rows into specs.** Each row is one *state*, not one *job* —
  QUESTDB includes the ground state in the state-average even from a different
  irrep. Rows sharing an identical `(Active space, State-average,
  multiplicity)` tuple are roots from one CASSCF block: that tuple is one
  **spec** (one `%casscf` block), possibly scoring multiple states.

## Verifying the index against the source

`spec_index.csv` must reproduce `questdb/cas/json/<name>_mrpt.json`
exactly for the fields it copies. Spot-checked on `beh`, `acetone` and
`thiophene`: per-irrep active spaces and state-averages match. If the index is
ever rebuilt, re-run that check — the whole arm treats those two fields as
controls, so an index error would silently corrupt every downstream result.

## Five molecules with no `quest_json` record

`c2`, `c2h`, `c3`, `criegee`, `streptocyanine` match no file in
`questdb/quest_json/` by name. Their `V/R` / `%T1` / `f` labels are therefore
unavailable and their states must be identified from the run itself (see
TASK.md's identification-strength list).

## The `molecules/` layout — 556 entries, 91 geometries

`molecules/<mol_id>.xyz` is the pipeline's contract: `molecule_setup.py` raises
without it and `state.py` enumerates `mol_id`s from that glob. So there is one
entry per **spec**, not per molecule.

Since 2026-08-27 the 529 entries that were byte-identical to their published
source are **relative symlinks** into `questdb/structures/`. The remaining
**27 are real files and must stay that way** — they carry documented repairs
to errors in the *published* structure files, recorded in the xyz comment line
as `[REPAIRED: ...]`:

| molecule | specs | repair |
| --- | --- | --- |
| `allyl` | 8 | sign of one coordinate flipped — as published, C–H bonds of 0.940 and 1.475 Å, breaking C2v |
| `con` | 7 | coordinates scaled by 1.8897260 — published file carries Å values pre-multiplied by the inverse (bohr) factor |
| `sco` | 4 | same bohr/Å factor |
| `scs` | 8 | same bohr/Å factor |

`runs_voided_geometry/` holds 15 run directories performed with the unrepaired
geometry before this was caught.

**If `molecules/` is ever rebuilt**, link a file only when it hashes equal to
its `spec_index.geometry` source — that rule protects the 27 automatically and
will protect any future repair without a hard-coded exception list. Then check
that every file which differs carries a `[REPAIRED: ...]` note: currently 27
differ and 27 are annotated. **An undocumented divergence is a silent change
to a control** — every downstream number would be wrong with nothing failing.

Note also that nothing writes to `molecules/*.xyz`; `orchestrator.py` reads it
and writes the per-attempt copy. That is what makes the symlinks safe. Do not
introduce a writer.
