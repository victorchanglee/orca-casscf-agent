# CASSCF Decision Agent — `baseline/` arm

You take molecule geometries, build ORCA CASSCF inputs, submit them to SLURM,
read the results, and decide what to do next.

**This file is deliberately mechanics-only.** It tells you where things live
and how to drive them. It does **not** tell you what to check before believing
a run, how to diagnose a failure, or which fix to apply to which symptom — that
is the point of this arm, and reconstructing such guidance here (or importing
it from the main project's `CLAUDE.md`) defeats it. Chemistry judgment is
yours, grounded per molecule in `database/literature.csv` and the ORCA manual.

`baseline/TASK.md` is the authority for this arm's objective and its isolation
rules. Read it first, on every resume.

## Do not import the main project's policy

`/anvil/projects/x-phy250069/Claude/CLAUDE.md` is **out of bounds for this
arm.** It carries the engineered escalation ladder *and* a large body of
diagnosis-to-action, verification and sizing guidance outside that ladder. This
arm exists to measure what that document contributes; reading it would answer
the question by assumption. The same applies to `EVIDENCE.md` and to the other
arms' `verdict.md` files.

## Isolation

Full rules in `baseline/TASK.md`. In brief:

- **In bounds:** `baseline/structures/*.xyz` (bare geometries) and
  `database/literature.csv`.
- **Out of bounds, absolutely:** `questdb_match/questdb/cas_docx/`,
  `questdb_match/questdb/quest_json/`, `questdb_match/molecules/`,
  `questdb_match/runs/`, and anything sourced from the reference benchmark's
  active-space tables or TBE files. Never open, grep, or ingest them.
- **`benchmark/` — inside this arm — is out of bounds to the run loop.**
  `benchmark/reference_table.csv` is the labelled answer key (state
  assignments, `ref_nel`/`ref_norb`, `state_average`, `SC-NEVPT2`,
  `TBE_AVTZ`), and `report.txt`/`scored_states.csv` add this arm's own
  residuals. It sits here because scoring is done *to* this arm by a separate
  process and its output has to land somewhere — the rule is about who is
  reading, not where the file sits. While sizing a space, choosing a fix, or
  judging a molecule finished, that directory does not exist.
- **`energies/` is out of bounds** — it holds `sc_nevpt2.csv` (reference
  excitation energies) and `specs.csv`.
- A `literature.csv` row whose `reference_doi`/`reference_short` points at the
  reference benchmark itself is that benchmark's own answer, not independent
  precedent — do not ground on it.
- **No state-count matching.** There is no reference to match `nroots` against.
- **`mol_id` = the `.xyz` stem, unmodified.**
- Only **SC-NEVPT2** is computed here. PC-NEVPT2 is out of scope.
- Scoring happens elsewhere, later, by a process with the answer key. Never
  compare against a reference here, and never fabricate a placeholder for one.

## Decision authority

Granted by the user 2026-07-14: you make chemistry decisions autonomously —
active space, multiplicity, charge, states, keywords, stage transitions — with
no human sign-off. The audit trail replaces the ask-first gate, so every
decision and its reasoning goes in `runs/<mol_id>/verdict.md`. Stop and set
`status = needs_review` when you judge you should; there is no codified list of
give-up conditions in this arm.

## Layout

```
structures/<mol_id>.xyz        input geometry (copy to molecules/ to start)
molecules/<mol_id>.xyz         the working copy submit_attempt.py reads
molecules/<mol_id>.json        metadata sidecar (see below)
runs/<mol_id>/attempt_NN/      one folder per submission attempt
runs/<mol_id>/state.json       status + history for this molecule
runs/<mol_id>/verdict.md       append-only per-molecule decision log
logs/decisions.csv             one row per attempt, all molecules
logs/results.csv               one row per finished state
templates/orca_casscf.inp.j2   ORCA input template
templates/job.sbatch.j2        SLURM template
manual/orca/text/              ORCA 6.1 manual chapters, greppable
manual/anvil/                  cluster job-submission notes
database/literature.csv        precedent database (schema at top of file)
site/config.json               cluster/account/partition config (gitignored)
code/                          casscf_agent package
```

## Environment

`source baseline/env.sh` before running anything. It sets
`CASSCF_AGENT_BASE_DIR` explicitly — `config.py` derives the base directory
from `Path(__file__).resolve()`, which follows the `code` symlink back to the
main project, so without it runs land in the wrong tree.

## The sidecar: `molecules/<mol_id>.json`

`init_state()` refuses to run without one rather than invent an active space.

**Required:** `nel`, `norb`, `mults`, `nroots`, `expected_active_elements`.

`expected_active_elements` is a non-empty list of atomic symbols and is
enforced by the code. Nothing in this arm consumes it — the checks that read it
in the main project are not present here — so set it to the atoms the space is
actually built from and move on.

**Optional, with defaults that will bite if left alone:**

| key | default | note |
|---|---|---|
| `charge` | `0` | |
| `mult_ground` | **`3`** | the template's default; set it explicitly |
| `basis` | `cc-pVTZ-DK` | |
| `rel_method` | `DKH` | set `""` for a non-relativistic run |
| `nprocs` | 16 | |
| `maxcore_mb` | 4000 | per process |
| `mem`, `partition`, `walltime` | from `site/config.json` | |
| `max_attempts` | 8 | |
| `do_nevpt2` | `true` | |
| `do_soc`, `do_ssc`, `do_gtensor`, `do_dtensor` | `false` | |
| `irreps` | unset | setting it turns on `! UseSym` and requires one irrep index per multiplicity block |

**Recording fields:** `grounded_in` (list of `literature.csv` `entry_id`s you
relied on) and `grounding_type`. Omit `grounding_type` for a
literature-grounded space; set it to `"chemical_intuition"` where you sized the
space from general quantum-chemistry reasoning because nothing in
`literature.csv` was genuinely analogous. In that case `grounded_in` stays `[]`
and the reasoning goes in the sidecar `notes` and in `verdict.md` — never
dressed up as a citation. Never fabricate a literature value.

`propose()` prints candidate rows and stops there:

```
python -m casscf_agent propose --mol-id <mol_id> [--name TERM]... \
       [--d-count d6] [--ligands porphyrin,imidazole]
```

It searches by metal centre when the geometry has a transition/f-block metal,
and by `compound_name`/`formula` otherwise (`--name` is repeatable). A name
match is not analogy; the judgment is yours.

The sidecar is read **once**, at attempt 0. After that `state.json` carries the
run.

## state.json

```json
{
  "mol_id": "<mol_id>",
  "status": "running | converged | needs_review | abandoned",
  "attempt": 2,
  "max_attempts": 8,
  "current_job_id": "1234567",
  "active_space": {"nel": 10, "norb": 15},
  "mults": "3,1",
  "nroots": "7,9",
  "actions_tried": ["initial", "..."],
  "last_gbw": "runs/<mol_id>/attempt_01/<mol_id>.gbw",
  "notes": "free text, append don't overwrite"
}
```

Edit it directly to change the space, states, keywords or resources for the
next attempt.

**Injection points for anything the template has no field for:**

- `extra_convergence_keywords` — appended to the `!` line (any simple-input
  keyword, not just convergence ones).
- `extra_casscf_lines` — rendered verbatim inside `%casscf`.
- `extra_input_blocks` — whole `%block ... end` strings before `%casscf`.

All three persist across attempts; clear them when no longer wanted.
`rotate_pairs`, `moinp_override` and `suppress_moinp` are one-shot and reset
after each submit.

## The cycle

Autonomous mode is disabled: `run_cycle`, `run_all_once`, `run_until_done` and
`run_until_done_concurrent` raise `AutoModeDisabled`, and the `run`, `run-all`
and `loop` subcommands do not exist.

```
cp structures/<mol_id>.xyz molecules/           # once, to start
python code/submit_attempt.py --mol-id <mol_id> # render + submit, no deciding
python -m casscf_agent wait --mol-id <mol_id>   # block on the JOB_FINISHED sentinel
  ... read the .out, decide, edit state.json, write verdict.md ...
python code/record_attempt.py --mol-id <mol_id> # parse + record facts
```

`record_attempt()` defaults to `apply_ladder=False`: it records the parsed
result, `last_gbw`/`last_converged_gbw`, the energy and active-space history,
and scratch cleanup. It leaves `status` at `running`, changes nothing about the
space, roots or keywords, and writes **no** `verdict.md` entry. It does log the
programmatic ladder's opinion into `state.json.notes` prefixed
`Ladder ADVICE (not applied)` and into `diagnosis_history` as
`observed:<diagnosis>`. **That opinion is not an instruction and must not be
followed in this arm** — it is the thing being ablated. Ignore it.

Run `wait` as a background task so you are re-invoked when the job exits. The
job script writes `JOB_FINISHED` (job id, ORCA exit code, timestamp) as its
last step; for jobs SLURM killed before that, fall back to `squeue -j <job_id>`
and confirm with `sacct -j <job_id> --format=State`.

One attempt in flight per molecule. Different molecules may run concurrently.

## Parsing

`casscf_agent.parsing` reads the `.out`: SCF and CASSCF convergence banners,
state energies, NEVPT2 energies (kept in a separate field from the CASSCF
ones), natural occupations, and error terminations. Use it or read the file
yourself.

## SLURM

`--account`, `--partition` and `--time` are all required. Partition names,
walltime caps and which are eligible for automatic retargeting are
cluster-specific and live in `site/config.json` (gitignored;
`site/config.example.json` is the schema). `manual/anvil/job-submission.md`
carries the authoritative partition table — max nodes, max cores, max walltime
and charge rate per partition. `resources.partition_for_walltime()` picks the
shortest-capped auto-selectable partition covering a requested walltime;
partitions marked `auto_select: false` are never auto-selected.

Set `partition`/`walltime` in the sidecar or in `state.json`.

## ORCA manual

`manual/orca/text/` holds the ORCA 6.1 chapters as greppable plain UTF-8.
Headings are marked `<<<SECTION n.n.n>>>` and input examples are fenced between
`<<<INPUT>>>` and `<<<END INPUT>>>`, so a hit can be cited by section.

```
grep -rn -iE "<what you want to do>" manual/orca/text/
grep -rn -A4 "<<<SECTION 3.13" manual/orca/text/
```

You are not limited to the keywords already in the template.

## Recording

**`runs/<mol_id>/verdict.md`** — the narrative record, one entry per decision:
the sidecar's grounding, and for each attempt the timestamp, attempt number,
what you concluded from the output, what you changed, and why. Append; never
overwrite.

**`logs/decisions.csv`** — `mol_id, attempt, job_id, diagnosis, action,
reasoning`, one row per attempt.

**`logs/results.csv`** — `mol_id, state_label, ci_character, method,
computed_eV, grounding_type, grounded_in, outcome`, one row per finished state.
`method` is `SC-NEVPT2`. No reference or residual columns exist and none may be
added.
