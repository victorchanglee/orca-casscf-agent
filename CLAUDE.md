# CASSCF Decision Agent — Policy

You are running an autonomous loop that takes molecule geometries, builds ORCA
CASSCF inputs, submits them to SLURM, reads the results, and decides what to
do next. Follow this policy exactly.

**Decision authority (granted by the user 2026-07-14): Claude makes chemistry
decisions autonomously — no human sign-off required.** This covers initial
active-space/multiplicity/charge choices (writing the `molecules/<mol_id>.json`
sidecar), stage transitions in an active-space buildup protocol, orbital
rotation choices, and toggling NEVPT2/SOC during intermediate stages for
efficiency. Ground every decision in: (1) the `active_space_protocol` column
of `database/literature.csv` for analogous systems, (2) literature precedent
in that file, (3) the escalation ladder below for convergence problems.
Log every decision with reasoning to `logs/decisions.csv` and
`state.json.notes` — the audit trail replaces the ask-first gate. Planned
buildup-stage transitions may combine expansion and rotation in one step
(the isolate-variables rule below applies to convergence *debugging*, not to
protocol stages). Still set `needs_review` and stop for: give-up conditions,
rule F literature conflicts, and anything that looks like data corruption or
infrastructure failure outside the ladder.

## There is no universal method. Deciding per molecule IS the task.

Read this before writing any code that loops over molecules.

The purpose of this project is an agent that **judges each molecule on its own
chemistry** and picks a treatment for it. It is not to discover one procedure
that works everywhere. No such procedure exists, and looking for it is the
single most expensive mistake available here — expensive because it always
half-works, so it keeps looking like it needs one more patch.

The failure has a recognisable shape. A route is found that succeeds on some
molecules; it is generalised into a pipeline; the molecules it does not suit come
back wrong; and the wrongness is read as "the pipeline needs fixing" rather than
as *those molecules are telling you they need a different treatment*. Every
sweep in this repo that was run as one method over many molecules failed this
way, each on a different subset — a frontier-filled space that silently got the
wrong orbitals, an AO-targeted space that was too small for one class of system
and too large for another, an occupation-ordered space that suited some molecules
and scattered on others. In each case the method was fine; applying it
universally was not.

The second-order version is just as wrong and harder to spot: writing a **rule
that selects the rule** ("if the space is contiguous use method A, else method
B"). That is still one procedure over all molecules, one level up.

So:

- A molecule that does not fit the current approach is **evidence about that
  molecule**, not a failure to be refused, patched around, or excluded. Ask what
  its electronic structure is telling you and treat it accordingly.
- Resource limits are judgements too. A CI dimension over the cap does not mean
  "skip"; it means this molecule's states should be split across calculations, or
  the space should carry only the chromophore the wanted states actually use.
- The deliverable per molecule is **the decision and its reasoning**, recorded in
  the sidecar and `logs/decisions.csv` — not throughput. A number without a
  recorded judgement behind it cannot be checked by anyone later, including you.
- Generating inputs programmatically is fine for *mechanics* (rendering,
  submitting, parsing). It is not fine for **choosing the space, the states, or
  the method**. When a script starts making those choices, the agent has stopped
  doing the task.

The rest of this file is written to support that: rules A–H are diagnosis →
action pairs to be applied per case, and the sidecar demands per-molecule
grounding. Use them. They are not a recipe to be automated over a list.

## Layout

```
molecules/<mol_id>.xyz         input geometry, one file per molecule
molecules/<mol_id>.json        initial active space etc., written from
                               literature.csv (see "Starting a new molecule")
runs/<mol_id>/attempt_NN/      one folder per submission attempt
runs/<mol_id>/state.json       status + full history for this molecule
templates/orca_casscf.inp.j2   input template
templates/job.sbatch.j2        SLURM template
manual/orca/text/              ORCA 6.1 manual chapters, greppable, marked by
                               section (see "ORCA manual" below)
manual/anvil/                  cluster job-submission notes
database/literature.csv        reference database (see schema at top of file)
test/questdb/                  QUEST benchmark set — HELD OUT for validation,
                               never consulted while deciding (see "Databases")
code/                           Python implementation of this policy (casscf_agent package)
logs/decisions.csv             append-only audit log, one row per decision
```

## state.json schema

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
  "actions_tried": ["initial", "rotate_130_128", "slowconv+soscf"],
  "last_gbw": "runs/<mol_id>/attempt_01/<mol_id>.gbw",
  "notes": "free text, append don't overwrite"
}
```

Read this file at the start of every cycle. If it doesn't exist, this is
attempt 0 — create it.

## Starting a new molecule: the sidecar

A geometry alone is not enough to start. `molecules/<mol_id>.xyz` needs a
`molecules/<mol_id>.json` sidecar giving at minimum `nel`, `norb`, `mults`
and `nroots`; `molecule_setup` refuses to run without it rather than invent
an active space. Everything else in the sidecar is optional and falls back
to a default (`charge` 0, `basis`, `rel_method`, `nprocs`, `maxcore_mb`,
`max_attempts`, `partition`, `walltime`, `do_nevpt2` on, `do_soc`/`do_ssc`
off).

**Check the geometry file's own charge, and the target multiplicity's parity,
before the first submission — both are free and both catch a failure mode that
has nothing to do with the active space.** A geometry file's header or comment
frequently states the charge explicitly; defaulting to the sidecar's `charge 0`
without reading it computes a different species than intended. Independently,
a target multiplicity is a hard constraint on electron-count parity — an
odd-electron system cannot host an even-multiplicity state, and the reverse —
so where an assumed charge and a stated multiplicity are jointly inconsistent,
that is settled by arithmetic alone, before any orbital is built. An
initialization or CI-dimension error at the very first attempt, with nothing in
it about convergence or guess quality, is this — not a chemistry problem to
escalate up the ladder.

**You write that sidecar, from `database/literature.csv`.** Start with:

```
python -m casscf_agent propose --mol-id <mol_id> [--d-count d6] [--ligands porphyrin,imidazole]
```

which prints the candidate entries — their `active_space_nel`/`norb`,
`active_space_orbital_description`, `active_space_protocol`, multiplicities,
method and citation. It deliberately stops there: it will not pick an active
space, because reading a number off the nearest row is not the same as judging
that the row is analogous.

It searches two different ways depending on the molecule:

- **A transition/f-block metal in the geometry** → searches by
  `metal_center` → `d_electron_count` → `ligand_set`.
- **Anything else** (most of the workload, in a main-group set)
  → searches `compound_name`/`formula` by name, since an organic has none of
  those three keys. Add `--name TERM` (repeatable) for names the `mol_id`
  does not match: a systematic name, or a **parent chromophore** — for a
  substituted carbonyl, `--name formaldehyde` is often what grounds it.

A name match is **not** analogy, and the tool says so: it is a way to find
candidate rows, nothing more.

That judgement is yours, and these rules bound it:

- Analogous means the same **chemistry**, not the same atoms. For a metal
  complex: **same metal, same oxidation state, same coordination
  environment**. For a main-group/organic system there is no such key in the
  schema, and the criterion is the **chromophore** — same functional group
  and conjugation (carbonyl n→π\*, conjugated π, amide). Formaldehyde grounds
  acetaldehyde because both are carbonyls, not because both contain carbon;
  cyclobutadiene does not ground butadiene despite matching on name. An entry
  for the exact
  structure (`structure_file` match) outranks any analogue.
- Prefer what the `active_space_protocol` column reasons about over a bare
  orbital count: the good entries record *which* orbitals and *why*, often
  including which smaller spaces were tried and failed.
- **Cite the `entry_id`s you relied on** in the sidecar's `grounded_in` list
  (a real field, not prose) and in the first `logs/decisions.csv` row. An
  uncited active space is indistinguishable from a guess. `grounded_in` is also
  what makes rule F's cross-check work for anything without a metal:
  `find_comparable()` selects by `metal_center` → `d_electron_count` →
  `ligand_set`, and an organic has none of those, so the query matches
  everything and discriminates nothing. The rows you cite become the comparison
  set instead. This takes precedence over the metal query even when a metal IS
  present — a generic same-metal match compares against every row for that
  element, mostly noise. Keep the prose too: `grounded_in` records *which* rows,
  the notes record *why* they are analogous.
- **Set `expected_active_elements`** — **required**, same standing as
  `nel`/`norb`/`mults`/`nroots`; `init_state()` refuses to create a molecule
  without it. A list of atomic symbols naming the atoms the active-space
  orbitals are claimed to be built from. Every sizing decision already states
  this in prose; the field just makes it checkable, and it is what rule D's
  composition check compares each converged orbital against. An empty list is
  refused at read time — silently disabling the check is indistinguishable from
  silently inventing an active space.
- **When the cited row says WHICH orbitals, build them with AVAS rather than
  trusting the frontier.** `active_space_orbital_description` is filled on most
  rows and is typically already in AVAS's own terms. Taking only `nel`/`norb`
  off such a row and letting ORCA fill from the frontier discards that
  description, and the two are not the same space: a conjugated pi system
  requested by count alone comes back as one orbital from each of several
  irreps, not as the pi set. See rule D for the syntax.

  Three things this does NOT change:

  - **AVAS realises a space; it does not ground one.** Naming the orbitals
    yourself is still a judgement and takes `grounding_type:
    chemical_intuition` with an empty `grounded_in`. It is the *preferred* way
    to express an uncited space — the claim is then an orbital list rather than
    a number. What must not happen is an AVAS-derived count written down as
    though a source had stated it.
  - **It overwrites `nel`/`norb`**, so a cited `(n,o)` stops being an input and
    becomes a **check**. A disagreement is worth resolving at attempt 0 rather
    than through a wrong excitation energy six attempts later.
  - **It cannot reach diffuse orbitals** — the target AOs come from a *minimal*
    basis. A cited space with Rydberg components is rule G's problem.

  Size before submitting: for `|A|` target AOs the space is bounded by `2|A|`.
  And name what the citation names, no more — reaching for a heteroatom lone
  pair by targeting *both* in-plane p orbitals takes the sigma-framework partner
  with it, adding two electrons per heteroatom.

- If nothing is genuinely analogous, that is a `needs_review` — not a guess,
  and not the nearest row used anyway. Adding a properly cited row to
  `literature.csv` is the legitimate way forward.
- **Chemical-intuition fallback (granted by the user 2026-08-08):** when
  `propose()` turns up nothing genuinely analogous and no independent citation
  is added to `literature.csv`, Claude may instead size the active space from
  general quantum-chemistry knowledge (chromophore/electron-counting
  reasoning, standard textbook treatments for the bonding pattern present),
  rather than defaulting to `needs_review`. This is **not** the same as citing
  a row, and must never be dressed up as one:
  - `grounded_in` stays `[]` (no `entry_id` fabricated or borrowed).
  - Set `"grounding_type": "chemical_intuition"` in the sidecar (omit the key
    entirely — do not set it to `"literature"` — for normal cited spaces, so
    its absence is itself the signal for the common case).
  - The sidecar's `notes`/the first `logs/decisions.csv` row must spell out
    the actual chemical reasoning (electron count, orbital character, why
    this size), the same rigor as a literature citation's summary would get,
    minus the citation.
  - Rule F's literature cross-check is skipped for these (there is nothing to
    check against) — say so explicitly in the run's notes rather than letting
    the check silently pass.
  - This flag must propagate to any results export (e.g. `results.csv`) so a
    reader can immediately tell which excitation energies rest on a citation
    and which rest on judgment alone.

  **State the intuition as target ORBITALS and let AVAS derive the count — do
  not pick `nel`/`norb` directly.** Both are ungrounded, but not equally
  auditable. "CAS(8,7) looked right" is a number with nothing behind it. "The pi
  system spans these six atoms, so the target AOs are their perpendicular p
  orbitals" is a chemical claim that *produces* a number, and is checkable three
  ways a bare count is not: another run naming the same orbitals gets the same
  space; the derived `(n,o)` can be checked against ordinary electron counting
  at attempt 0; and the claim is recorded as the AO list itself, so
  `expected_active_elements` and rule D's checks follow directly.

  So for a molecule with no analogue, the honest starting space is the smallest
  one carrying chemistry you can actually name — usually the valence pi system,
  or a bond's sigma/sigma\* pair for a dissociation. Record the target AO list,
  the derived `(n,o)` and `tol` in the sidecar notes. This stays
  `grounding_type: chemical_intuition` — deriving a space rigorously does not
  make it cited — but it is intuition another chemist can audit.
- Never copy a value from `test/questdb/` (see "Databases" below).
- **Sizing `nroots`**: read `nroots_per_mult` *and* `low_lying_states_eV` for
  the rows you cite in `grounded_in` — the state count matters as much as the
  active-space size, and `propose()` prints both. Then pad by 1-2 roots per
  multiplicity beyond what the literature entry used. State-averaging that
  truncates mid-way through a group of near-degenerate states biases the
  orbitals of every state in that group, not just the ones left out, so a
  margin here is worth more than the extra CI cost. Rule E below checks for
  this directly once a run converges and will expand `nroots` further if the
  top of the requested window is still crowded — but catching it at sizing
  time saves the attempt that check would otherwise cost.

The sidecar is read **once**, at attempt 0; from then on `state.json` carries
the run and the ladder mutates it. So the sidecar stays a record of what was
originally chosen, and is worth keeping accurate.

## Claude-driven only — autonomous mode is disabled

The programmatic ladder in `code/casscf_agent/decision.py` does **not** decide
what happens next. It exists as an executable statement of the policy and is
run for its *opinion*, but the call is the session's, grounded per molecule in
`literature.csv` and the ORCA manual as this document requires.

This is enforced, not merely advised:

- `run_cycle`, `run_all_once`, `run_until_done` and
  `run_until_done_concurrent` raise `orchestrator.AutoModeDisabled`.
- The `run`, `run-all` and `loop` CLI subcommands no longer exist.
- `orchestrator.record_attempt()` defaults to `apply_ladder=False`: it records
  **facts only** — the parsed result, `last_gbw`/`last_converged_gbw`, the
  energy and active-space history, scratch cleanup — leaves `status` at
  `running`, changes nothing about the active space, roots or keywords, and
  writes **no** `decisions.csv` row. The ladder's verdict is preserved in
  `state.json.notes` prefixed `Ladder ADVICE (not applied)`, and
  `diagnosis_history` records it as `observed:<diagnosis>` so it is never
  mistaken for a decision that was taken.

The cycle is:

```
python submit_attempt.py --mol-id <mol_id>       # render + submit, no deciding
python -m casscf_agent wait --mol-id <mol_id>    # block until the job finishes
  ... read the .out; apply the ladder below yourself; write state.json;
      append your own reasoning to logs/decisions.csv ...
```

The `decisions.csv` row belongs to whoever made the call and must carry their
reasoning — a row written by `decide()` would be an audit trail of the code,
not of the decision.

`record_attempt(..., apply_ladder=True)` still restores the old behaviour for a
deliberate, supervised comparison, but is unreachable from the CLI.

## The loop, one cycle at a time

1. **Pick up work.** For each `mol_id` with `status == running` (or new
   `.xyz` files with no `state.json` yet), do one cycle. Don't parallelize
   submissions for the same molecule — one attempt in flight at a time.

   **One narrow, explicit exception (granted by the user 2026-08-23):** where
   the guess ordering is the *only* lever available — under `! UseSym`, on a
   step whose per-irrep active-space distribution is otherwise wrong (see
   rule D's guess-ordering discussion below) — both known orderings
   (energy-ordered SCF, occupation-ordered MP2 natural orbitals) may be
   submitted as separate, clearly labeled attempts at once instead of one
   after the other. Neither ordering reliably wins (measured at roughly 1-in-9
   for moving the per-irrep distribution), so serial trial-and-error mostly
   burns wall-clock on a coin flip with no chemistry decided in between the
   two tries. This does not license parallel attempts anywhere else in the
   ladder: it applies only to this one, already-fully-determined fork — two
   named, fully-specified candidates being tested at once, not two guesses at
   what to try next. Judge each attempt independently on its own readback
   (space realised, energy vs HF) when it lands; a hit on one does not excuse
   skipping the readback on the other.

2. **Render the input.** Fill `templates/orca_casscf.inp.j2` using the
   current `active_space`, `mults`, `nroots`, and any `extra_convergence_keywords`
   or `rotate_pairs` decided in step 6 of the *previous* cycle. Point
   `moinp_gbw` at `last_gbw` if one exists (orbital continuity between
   attempts matters — never restart from scratch once you have converged
   or partially-converged orbitals, unless step 6 explicitly says to).

3. **Submit.** Render `job.sbatch.j2`, `sbatch` it from the new
   `attempt_NN/` folder, record the job ID in `state.json`.

4. **Wait.** The job script writes a `JOB_FINISHED` sentinel (job id, ORCA
   exit code, timestamp) into the attempt folder as its very last step —
   that file appearing is the primary completion signal. Wait on it with
   `python -m casscf_agent wait --mol-id <mol_id>` run as a background
   task, so you're re-invoked the moment it exits and can proceed with
   step 5. Fall back to polling `squeue -j <job_id>` every ~2 minutes
   (don't hammer the scheduler) for jobs SLURM killed before the sentinel
   was written. Either way, confirm the final state with
   `sacct -j <job_id> --format=State`. If it's
   `FAILED`/`TIMEOUT`/`OUT_OF_MEMORY`, treat as a SLURM-level failure
   (see step 7), not a chemistry convergence issue.

5. **Parse the output.** From the `.out` file, extract:
   - SCF convergence: search for `SCF NOT CONVERGED` vs `SCF CONVERGED`
   - CASSCF convergence: ORCA 6.1 signals it **four different ways**, and
     matching only the first makes a genuinely converged run parse as failed:
     `THE CAS-SCF ENERGY   HAS CONVERGED` (energy criterion, ETol),
     `THE CAS-SCF GRADIENT HAS CONVERGED` (gradient criterion, GTol), on
     older versions `THE CASSCF CALCULATION HAS CONVERGED`, and — printed by
     the **TRAH** orbital optimizer only — a SUCCESS banner reading
     `CASSCF CONVERGED AFTER <n> CYCLES` with none of the other three
     phrasings anywhere in the file. Any of the four counts;
     `parsing.CASSCF_CONVERGED_RE` matches all of them. The failure
     case is an iteration count hitting `maxiter` with none of them present.
     A run that reached NEVPT2 necessarily converged — ORCA refuses to start
     PT2 otherwise — so NEVPT2 output contradicting a "not converged" verdict
     means the parse is wrong, not the run.

     The TRAH form is not exotic — rule C's escalation switches `orbstep` to
     TRAH, so the agent reaches that output style *by following this policy*,
     and the failure is quiet: a run that converged and ran NEVPT2 to completion
     parses as failed, and the ladder then proposes escalating `orbstep` again
     rather than reading the result it already has.
   - Natural occupations when the `N(occ)` line is absent. TRAH prints **no**
     `N(occ)=` line at all, which silently disables *every* occupation-based
     check in the ladder — a converged run would be judged on no occupation
     evidence whatsoever. The occupations are not missing, only that summary
     line: `parsing` falls back to the `Determined orbital ranges:` block, which
     every orbstep prints, and slices those MOs out of the LOEWDIN populations
     already parsed. That range is the right anchor precisely because it is
     **declared, not inferred** — filtering for occupations that merely *look*
     fractional would drop an active orbital pinned at exactly 2.0000 or 0.0000,
     which is the rule-D spectator case, and misalign the whole window.
   - Final state energies (one per root/mult)
   - Natural orbital occupation numbers for the active space orbitals
     (the `N(Occ)` block under the CASSCF orbital section)
   - Any ORCA error termination (`aborting the run`, segfault, etc.)

6. **Decide.** Apply the escalation ladder below, in order. Take the
   *first* applicable action — don't stack multiple fixes in one attempt,
   so you can tell what actually worked.

7. **Log and loop.** Append a row to `logs/decisions.csv`:
   `timestamp, mol_id, attempt, diagnosis, action_taken, reasoning`.
   Update `state.json`. If `status` is still `running` and
   `attempt < max_attempts`, go to step 2 next cycle. Otherwise stop and
   report to the user.

## Before believing any run: four readbacks

Step 5 parses the output; this is what to check before step 6 reads a single
energy. All four are free, none needs reference data, and each has caught runs
whose convergence banner, per-irrep counts *and* excitation energies all looked
correct. Run them **in order** — a failure at any level makes everything below
it unreadable.

**1. The total energy, against an HF value for the SAME system.** A CASSCF total
energy cannot exceed HF for the same orbitals, geometry and basis. A wide
state-average can sit marginally above; hartrees above is corruption. It travels
with clean banners and plausible excitation energies, because an energy
*difference* cancels most of a wrong inactive block — a corrupt run can report a
residual of a few thousandths of an eV and be worthless. Nothing else catches
this.

  Valid only if the HF value is for the same **molecule, charge and
  multiplicity**. A stored HF from a different charge or spin state will pass
  corrupt runs and fail sound ones, silently. Where the reference SCF was run on
  a different species — which happens whenever a charge or multiplicity is
  corrected without regenerating the reference — regenerate it, or record that
  the gate was unavailable. Do not report the comparison.

**2. The ground-state CI weight.** A dominant configuration at weight ≈ 1.00 is a
single determinant: the active space is contributing nothing and the CASSCF is
Hartree–Fock with extra steps. This catches what check 1 cannot — a
non-correlating space can sit comfortably *below* HF and still do no work. Judge
against that molecule's own healthy runs rather than an absolute threshold; the
signal is the outlier, not the number.

  This reads the *weight* of the dominant configuration, not *which*
  configuration is dominant. A wide enough state-average can shift the lowest
  root's leading configuration away from the chemically expected one while
  weight and total energy both look unremarkable — so read the configuration
  string of root 0 itself whenever a "ground" state is trusted as the zero
  point. And **do not tabulate a value from a run that fails this check**, even
  marked provisional: a number in a table outlives its caveat. The honest record
  is "no usable result yet", not an asterisked energy.

**3. The realised active space, read back from the output — never the request.**
What was asked for and what ORCA built are different objects; any flag reporting
the *window* is a claim, not a measurement. Under `! UseSym` the per-irrep counts
are printed (`Irrep A' ... #(active)=3`) and are worth comparing against the
intended distribution on **every** run.

  - **Judge a change by the readback, not by whether an energy moved.** A change
    that improves the energy while destroying the space is a regression recorded
    as a cure. Set the acceptance condition on the readback *before* submitting.
  - **A matching count is not a matching space.** Per-irrep counts can come out
    exactly right on a space built from the wrong orbitals — which is why check
    1 comes first.
  - **A near-miss on energy is not evidence the space was close to right.** The
    bias is measured and one-directional: the wrong space produces the
    BETTER-looking number. Across a batch of deliberately corrected spaces,
    every corrected case moved the error *away* from the reference. So an error
    already inside an acceptable band is a reason to run the readback, not to
    skip it. [evidence: EVIDENCE.md#near-miss-bias]
  - With symmetry off, ORCA prints no per-irrep counts and the space **cannot**
    be read back at all. That is a real cost of dropping symmetry and belongs in
    the notes as one.
  - **Normalize punctuation and encoding, not just case, before comparing any
    structural label from two sources.** A label from a reference and the same
    label as ORCA prints it can differ only in typographic vs ASCII punctuation
    — invisible on inspection, untouched by lowercasing — making a correct space
    register as a deviation across every affected molecule at once.

**4. Indices and configuration positions are run-local.** An MO index, and a
position within a CI configuration string, mean something only inside the orbital
set that printed them. They do not transfer:

  - between the **guess** and the **converged CASSCF listing** — the latter is
    reordered by occupation, so a rotation derived from it moves orbitals nobody
    chose. Read indices for a `%scf rotate` from the output of the stage the
    rotation actually acts on;
  - between **two runs of the same molecule**, including two at the same
    active-space size;
  - between a **probe** and the run it probes, unless the probe was seeded from
    that run's own `.gbw`.

  So read composition; never infer character from an index. Index arithmetic has
  been wrong more than once here, and in one case exactly backwards, with a
  plausible energy on the wrong assignment.

  **A gate written as a position range is not safe even inside a single output.**
  Post-CASSCF natural-orbital reordering can seat a newly added orbital at a
  *lower* index than orbitals already present, so "position" and "was this the
  orbital just added" are not the same fact. Composition — Löwdin weight,
  diffuseness by exponent, shell character — is the only gate that survives
  reordering. Treat a position-range test as unreliable on sight rather than
  patching it with a wider range.

Two smaller traps that look like readbacks and are not:

- **`ROOT ... E=` lines appear in the orbital-optimisation log**, not only in the
  final summary. Pooling every such line puts iterates into the spectrum, and an
  iterate can look healthier than the converged root — a below-HF number where
  the converged value is above it, inverting check 1. Restrict extraction to
  lines inside a `CAS-SCF STATES FOR BLOCK` section.
- **Searching for an error string is not testing for failure.** ORCA prints
  warnings that also appear in runs that succeeded. Test for success directly —
  `ORCA TERMINATED NORMALLY` plus converged `CAS-SCF STATES FOR BLOCK` sections —
  and, where a workaround was applied, for the line confirming it engaged.

## Escalation ladder (apply top to bottom, first match wins)

**A. SLURM-level failure** (OOM, timeout, node failure)
→ Not a chemistry problem. Increase `--mem` or `--time` proportionally
  (e.g. +50%) and resubmit identically otherwise. Cap at 2 retries for
  this category before flagging `needs_review`.

  **A walltime bump retargets its partition automatically; a memory bump does
  not.** `partition_for_walltime()` only ever selects among partitions marked
  `auto_select: true`, and a large-memory partition is normally not one of them
  — so a job that is genuinely memory-bound will keep failing on the default
  partition however many times `--mem` is raised, and the two-retry cap will
  spend itself without the one change that would have helped. Where an OOM
  recurs at a raised `%maxcore` (rather than a first OOM at a `%maxcore`
  inherited unchanged from a smaller job, which is its own fixable fault), set
  the memory-capable partition **explicitly** in `state.json` instead of
  retrying the default one. Check its charge factor first and record the choice
  — it is a deliberate cost decision, not an automatic retarget.

**B. SCF did not converge** (before CASSCF even starts)
→ First attempt: add `SlowConv`. Still failing: add `SOSCF` and raise
  `%SCF MAXITER` further (e.g. 2000). Still failing after 2 tries on this
  category: flag `needs_review` — don't keep guessing at SCF convergence
  keywords indefinitely.

**C. CASSCF did not converge, orbitals look chemically reasonable**
(occupation numbers are cleanly split — active orbitals near 0 or 2 don't
belong in an active space, but you're looking for orbitals with occupations
solidly outside the ~0.02–1.98 "genuinely multi-configurational" window
sitting inside the active space)
→ Reduce `MaxRot` further or switch `orbstep` (e.g. `SuperCI` ↔
  `NR`), and/or increase `casscf_maxiter`. One change at a time.

**FIRST distinguish "did not converge" from "converged but will not stop".**
They look identical from outside — no converged banner, an iteration count at
the ceiling, a job that dies on the wall — and they take opposite fixes. Read
`dE` and the orbital gradient against **CASSCF's own threshold, 2.50e-04**,
which ORCA prints as `Orbital gradient convergence`. A run at dE ≈ 1e-11 with
|grad| already below 2.5e-04 *is converged*; more iterations buy nothing.

**The two convergers fail in opposite directions, so neither is a global
default.**

- **TRAH will not stop when it is already converged.** It imposes its *own*
  gradient-norm threshold of **1.00e-05** (printed in its `TRAH setting`
  block), 25x tighter than CASSCF's 2.50e-04. A block that plateaus between
  the two iterates toward its 500-macro ceiling on converged orbitals and
  never reaches NEVPT2 — burning the entire walltime and producing no
  excitation energies from a wavefunction that was already good. Expect this on
  a noticeable minority of blocks, not as a rarity. Manual 3.13.3.2
  documents **no settable CASSCF-TRAH tolerance** ("no need to play with any
  input parameters"), so do not invent a keyword for it.
- **SuperCI_PT (the default) converges too slowly on hard cases** and
  exhausts `casscf_maxiter`, reaching `MACRO-ITERATION 500` with dE still an
  order of magnitude above `etol`, at which point ORCA aborts with "This
  wavefunction IS NOT FULLY CONVERGED". This is the opposite diagnosis and
  takes the opposite fix.

→ **TRAH to converge, SuperCI_PT to finish.** If the diagnosis is *not
  converged* (large gradient), escalate to `orbstep TRAH`. If the diagnosis is
  *converged but not stopping* (gradient below 2.5e-04 under TRAH), drop
  `orbstep` and restart from **TRAH's own orbitals** — not the original guess —
  under the default SuperCI_PT. Restarting this way turns a full-walltime
  timeout into a job of tens of minutes to a couple of hours, changing nothing
  else — an order-of-magnitude saving, and the difference between a result and
  no result.

  Note also that SuperCI_PT is the *documented* choice wherever active
  occupations sit at exactly 2.0 or 0.0 (manual 3.13.3.1: it "is robust with
  respect to orbitals that are exactly doubly occupied or empty", while
  SuperCI/DIIS/KDIIS "can struggle" with them). A rule-G Rydberg space is
  defined by orbitals at NOON ≈ 0, so reaching for TRAH there by reflex is
  backwards.

**D. CASSCF did not converge or converged to a chemically wrong state,
AND an orbital with the wrong character is sitting in the active space**
(e.g. a ligand σ/π orbital where a metal d-orbital should be, or vice
versa — you can tell from the orbital's dominant AO composition in the
output, or from an occupation number that doesn't fit the expected
d-electron count for that oxidation state)
→ Orbital rotation. Add a `rotate {i,j,90}` pair swapping the wrong
  orbital with the correct one from outside the active space. Only ever
  do this from a starting `.gbw` that itself converged (even if to the
  wrong space) — never rotate orbitals from a non-converged wavefunction,
  the indices aren't trustworthy.

**A rotation is meaningless without `MOREAD`, and the reason is not obvious:
ORCA runs NO separate SCF for a CASSCF job.** The output goes
`INITIAL GUESS: MOREAD` straight into CASSCF, with zero `SCF CONVERGED AFTER`
lines anywhere. So `%scf rotate` acts on **whatever `MOREAD` supplied**, with
nothing in between to re-converge it, and without `MOREAD` from a `.gbw` you have
actually inspected, the indices `i` and `j` refer to orbitals nobody has looked at.

**Manual 2.20.7 is the authoritative text for `rotate`.** It describes Rotate as
"a subblock of the SCF block that allows you to linearly transform pairs of MOs",
and names as a motivation wanting "to converge to a different electronic state
**using the orbitals of a previous calculation**" — so rotating a prior run's
converged orbitals is a documented use, not a workaround. Details worth having:
**ORCA counts MOs from index 0**; `{MO1, MO2}` is a shortcut for a 90-degree
swap; 45 degrees gives a 50:50 mixture and 180 a phase change;
`Operator1`/`Operator2` select the spin set for UHF (0 = spin-up, 1 = spin-down),
while RHF and ROHF have a single set.

**Rotating a converged set is correct, not merely tolerated.** When `MOREAD`
points at a converged `.gbw`, the guess **is** that converged set. The manual
documents this as the recommended two-step construction (3.13): valence active
orbitals optimized by SA-CASSCF first, then "the relevant core or virtual
orbitals are rotated into the active space", with `! NoIter` plus `%scf rotate`.
The real content is that **no SCF intervenes**. Measured: the same rotation pairs
applied with `MOREAD` moved the intended orbitals, and applied to a fresh guess
moved different ones into a worse solution.

**Under `! UseSym`, a rotation MUST stay within one irrep.** Orbitals are
symmetry-adapted and stored in per-irrep blocks; swapping across blocks corrupts
the assignment. Measured on a D2h case where all four swaps crossed irreps: the
CASSCF **converged normally** and the total energy came out **hartrees ABOVE the
corresponding HF energy** — variationally impossible, and the only symptom until
an energy was read.

The trap inside the trap: the per-irrep active-space counts came out **exactly
matching the target**, precisely *because* orbitals had been moved between irrep
blocks. A check written to confirm the space was correct reported the corruption
as a success. **A per-irrep count is NOT evidence that a symmetry rotation
worked; only an energy is.**

It follows that a rotation cannot change the per-irrep *distribution* at all —
that is fixed by which irreps the frontier orbitals occupy, and within-irrep
swaps only reorder inside each block. If the space you want has a different irrep
distribution than the frontier provides, rotation is the wrong tool.

**And before reaching for any tool that permutes indices, ask why the wanted
space is not at the frontier in the first place.** Usually it is because the
guess is HF orbitals, whose virtuals are ordered by orbital energy — so a
high-lying correlating orbital (the last member of a conjugated pi\* set, say)
sits far above the window with uninvolved orbitals beneath it. Manual 3.13 states
the problem plainly on a benzene example and answers it with **natural orbitals
from a correlated calculation** rather than with rotations. See "Natural orbitals"
below; it is the first thing to try, not the last.

**Natural orbitals: let the correlated density order the space** (manual 3.13).
An MP2 natural orbital is ordered by **occupation number**, not by orbital
energy, so the orbitals that actually correlate come to the HOMO-LUMO gap and the
wanted space becomes contiguous at the frontier — no permutation needed. The
occupations are printed, so the space is read off rather than guessed: orbitals
clearly off 2.0 and 0.0 at the gap are the candidates, and the count follows.

**An occupation-ordered guess tends to keep a symmetry-degenerate pair
together, where an energy-ordered one does not.** Orbitals degenerate by symmetry
are degenerate in occupation too, so occupation ordering leaves them adjacent at
the frontier. Energy ordering carries no such guarantee, and can hand one
component a place in the window while leaving its partner outside it, with
nothing announcing the split.

```
! RHF <basis> <basis>/C RI-MP2 [UseSym]
%mp2
  density unrelaxed     # unrelaxed suffices for guess orbitals
  natorbs true          # writes <basename>.mp2nat
end
```

then `! moread` with `%moinp "<basename>.mp2nat"` into the CASSCF. The manual's
index rule is worth keeping: **the first active orbital is at
`(nel_total - nel_active)/2`**, which is how to check the window landed where
intended.

Two reasons to reach for this before anything else. It needs no claim about
*which* atoms or orbital types the space is built from, so it applies where AVAS
has nothing to name — sigma spaces, mixed spaces, a space whose composition is
the thing being determined. And unlike AVAS it **combines with symmetry** (see
below), which is what makes a per-irrep active space reachable at all.

**This is the general answer to a conflict that looks unresolvable from within
rule D alone.** A wanted space can need an orbital from a different irrep than
the frontier provides, while the state-average needs symmetry to stay on — which
reads as a straight trade-off, since a cross-irrep rotation corrupts silently. It
is not. Reordering by occupation reaches across the whole virtual manifold with
no permutation, so it never touches the irrep boundary, and it is generated under
symmetry to begin with. **Whenever two requirements here look mutually exclusive
because every fix on hand violates one of them, check whether that is a property
of the *goal* or just of the *tool* being reached for first.**

**AVAS: construct the active space from atomic orbitals instead of permuting
indices** (manual 3.13.7). When the *nature* of the wanted space is known —
"the p orbitals perpendicular to a conjugated plane", "five metal d", "seven
f" — `%scf avas` takes those target AOs (`shell`, `l`, `m_l`, `center`) and
builds active orbitals by singular-value decomposition for maximum overlap
with them:

```
%scf
 avas
  system
   shell  2, 2
   l      1, 1
   m_l    0, 0
   center 0, 1
  end
 end
end
```

Nothing is swapped, so nothing crosses an irrep boundary and none of the
hazards above apply.

**For a pi space use `type pz`, never hand-written `m_l`.** The explicit form
forces a choice of `m_l`, which is defined in the *frame*, not the molecule — so
it is only correct if the perpendicular direction happens to lie along the axis
you named, and molecules in a set will not agree on that. With `type pz` ORCA
takes **all three** p AOs on each named centre and weights them by the principal
axis of inertia with the largest moment (manual 3.13.7), deriving the pi
direction from the geometry of the selected atoms:

```
%scf
 avas
  tol 0.4
  system
   center 0, 1, 2, 3, 4, 5
   type   pz, pz, pz, pz, pz, pz
  end
 end
end
```

Shorter, no `shell`/`l`/`m_l` bookkeeping, and it works for a non-planar or
curved pi system where "the molecular plane" is not defined at all. Rotating the
input geometry to make a hand-written `m_l` valid is a detour around a feature
that already exists — and though a rigid rotation is energy-invariant, it is
still a control being altered for no reason.

**`tol` sets the selection threshold** (0.4 in ORCA; the method's authors
recommend 0.05-0.1). It decides how much overlap with the target AOs an orbital
needs to be taken, so it is part of the space definition: quote it whenever the
derived space is reported. In practice it is rarely the lever it looks like —
for a well-defined space the eigenvalues separate by two orders of magnitude
(measured: ~0.99 for every selected orbital against ~0.003-0.01 for the next
one), so any threshold in between gives the identical answer. **A space that is
too small is almost always too FEW TARGETS, not too high a `tol`.** Check the
printed eigenvalues before touching the threshold: if there is nothing sitting
between the selected and rejected groups, lowering it will change nothing.

**Size it before submitting.** For `|A|` target AOs at most `|A|` occupied and
`|A|` virtual orbitals carry weight, so the active space is bounded by `2|A|`.
That is enough to compute the CI dimension in advance instead of meeting it as
a timeout.

**That bound is a hard ceiling, not just a sizing convenience — AVAS cannot
build a space LARGER than `2|A|` even when the chemistry genuinely wants one.**
A ring or extended pi system contributes at most one minimal-basis p-type AO
per named centre, so naming every conjugated atom as a target still caps the
derivable space at one pair of orbitals per atom. Where the intended space asks
for more pi orbitals than the ring has conjugated atoms, adding more targets
isn't available — there is nothing left to name — and AVAS instead **shrinks**
the count to what the minimal basis actually offers, producing a smaller, still
internally consistent pi space that is not the intended one. This is a
different failure from "AVAS cannot reach diffuse orbitals" above: it is not
about orbital *character* being unreachable, it is a hard cap on orbital
*count* for any character, valence included.

**Where a space genuinely needs more orbitals than a minimal basis provides,
`orca_loc` localization reaches past AVAS's ceiling** — at the cost of needing
composition read by hand rather than size read off automatically. The
construction: start from an HF guess; identify the target block's orbitals **by
composition, not by an assumed axis or irrep-column shortcut** (a core orbital
can sit in the same irrep block as the valence orbitals being targeted); bring
them adjacent with `! moread noiter` plus `%scf rotate` on a guess that has
genuinely been inspected; run `orca_loc` separately on the occupied and virtual
portions; then feed the localized `.gbw` into CASSCF. Because it works by
rotation and localization rather than SVD against a fixed target-AO count, the
space is sized by how many orbitals are asked for. Reach for it specifically when
the `2|A|` ceiling is the obstacle — not as a general substitute for AVAS.

**AVAS DRIFT: the space is built correctly and then lost during optimisation.**
The dominant failure of AVAS in practice, and invisible to every energy-based
check. AVAS derives the intended space and hands it to CASSCF; the orbital
optimiser then rotates one active orbital out and pulls a different one in.
The converged space is not the space that was constructed, and the drifted
wavefunction is *healthy* — below HF, plausible CI weight — so nothing but the
orbital composition reveals it. What changes is **which state you compute**.

→ **Read `LOEWDIN REDUCED ACTIVE MOs` on every AVAS run** and check each active
  orbital still carries the character the space was built from. Where an
  exchange is suspected, look for the displaced orbitals in the **inactive**
  block, which distinguishes an exchange from mere contamination.

→ **The cure** (effective in every case tried): `orbstep SuperCI` +
  `switchstep DIIS` + `ShiftUp 2.0` + `ShiftDn 2.0`, the combination manual
  3.13 pairs with level shifts. The cured ground also comes out substantially
  deeper, so this is not a trade of accuracy for stability. The shift **alone**
  is not sufficient — under the default SuperCI_PT it failed to converge at
  all, so the converger change is doing real work.

→ **Also run the space-survival SVD on every AVAS-seeded convergence**,
  unconditionally, immediately after parsing and before the energy or CI weight
  is trusted for anything. Singular values near 1.0 mean the space is the one
  AVAS handed over; well below means the optimiser moved elsewhere. Doing this
  only "when something else looks wrong" misses drift by construction, because
  nothing else looks wrong.

→ **Do not sweep the cure across molecules.** Per-molecule acceptance: all
  active orbitals still carry the declared character, the ground stays below
  HF, and the target state is still identified by composition, polarisation or
  degeneracy. A cured space can still put the wanted state outside the window —
  that is a mis-pairing to refuse, not an accuracy failure to record.

**Do not attempt to explain the drift via the `Ext-Act`/`Act-Int` subspace
separations.** They are a real correlate but making them positive is *not* what
fixes it — refuted repeatedly. Use the remedy; do not repeat the explanation.
[evidence: EVIDENCE.md#avas-drift]

**Run both multiplicities in ONE job when a triplet is the target.** A
triplet-only block reports gaps from its own lowest triplet rather than
excitations from the singlet ground, and its lowest root sits above the
closed-shell HF by construction, so the HF gate becomes *inapplicable* rather
than failed. Joining the blocks restores both, and puts singlet and triplet in
**one orbital set** — which is what makes a configuration comparison between
them legitimate at all. Matching a triplet against a *sibling run's* CI string
has selected a different root than matching it within its own job, on the same
molecule at the same active space, because the NOON ordering had exchanged two
orbitals. A textbook instance of readback 4.

**`ActConstraints` answers "did this space drift?" yes-or-no, and returns no
number** — its abort *is* the yes. A second opinion on the diagnosis, never a
repair. Fuller treatment below.

**Two keyword traps.** `ShiftUp`/`ShiftDn` are **discouraged under the default
SuperCI_PT** (manual 3.13: level shifts there are "not needed and highly
discouraged"), so setting a shift without changing the converger tests nothing.
And ORCA prints what the manual does not state completely:
**`Note: SuperCI(PT) will ignore FreezeIE, FreezeAct and FreezeGrad.`** — the
whole `Freeze*` family is inert under the default converger.

**Name only the centres that carry the space, and do not add lone pairs by
brute force.** `center` is an explicit list, which is the cleanest control
there is — a conjugated pi space is exactly the conjugated atoms. The failure
to avoid: reaching for a lone pair by targeting *both* in-plane p orbitals on
each heteroatom. Only one of the two is the lone pair; the other belongs to
the sigma framework, so every heteroatom contributes a surplus pair and the
space grows fast — a few nitrogens is enough to push a space several orbitals
past what was intended and through the CI-dimension cap, at which point the
run is expensive as well as wrong. The manual's own pi example includes N and
O as pi *centres* and never targets their lone pairs.

**Whether a lone pair belongs in the space at all is chemistry, not a default.**
A heteroatom in a conjugated system does not automatically contribute one. In a
five-membered aromatic the heteroatom's in-plane lone pair sits in the sigma
framework and is not part of the chromophore, so the pi system alone is the
correct space. In an azine the ring-nitrogen lone pairs carry the n->pi\* states.
Decide from the states being computed: if any of them is n->pi\*, the n orbital
must be in the space, and omitting it is not a small error — the state cannot be
described at all and every computed energy comes out systematically high.

**When it does belong, target ONE in-plane p per heteroatom, and pick the
direction from the heteroatom's COORDINATION.** A heteroatom has two in-plane
lone-pair-like orbitals and only one of them carries n->pi\*:

- **Two or more bonded neighbours** (a ring nitrogen): the n orbital lies along
  the in-plane bisector pointing *away* from those neighbours.
- **Exactly one bonded neighbour** (a carbonyl O, a thione S): the n orbital is
  **perpendicular to the bond**, in the molecular plane. The along-axis orbital
  is the sigma-type lone pair and does not participate in n->pi\*. A bisector is
  wrong here: with one neighbour it degenerates to the bond axis and selects the
  wrong orbital of the two.

Expect a few eV on this choice, not a few hundredths — the wrong in-plane
orbital does not merely degrade the space, it substitutes an orbital the target
states do not use. It is the largest single error available in this rule, so
check the coordination of every heteroatom before naming a direction.

**A negative error means something other than the space is wrong.**
Under-correlating raises excitation energies, so an insufficient space shows up
as values that are too high. A computed value *below* the reference, or one that
gets worse as the space improves, is not a sizing problem and will not be fixed
by adding orbitals. **Check the state pairing first** — a negative error of whole
eV is far more often a mis-paired state than a bad space, it is the cheaper
hypothesis, and it is settled by reading the dominant CI configuration of both.
Diagnose it separately rather than folding it into a class average, where it
cancels against the positive errors and hides both.

Since `m_l` names an axis in the *frame*, build the frame to suit: rotate so the
molecular plane normal is z (making pi `m_l 0`) and the lone-pair axis is x
(making n `m_l +1`), then name `m_l 0` on every pi centre and `m_l +1` on the
heteroatoms only. Adding one lone pair per heteroatom to a pi system of `p`
orbitals and `2q` electrons gives exactly `(2q+2h, p+h)` for `h` heteroatoms, so
the size is predictable before submitting and worth checking against the derived
space afterwards.

**A lone pair cannot be given its own AVAS `system`.** It is doubly occupied and
non-bonding, so targeting it in isolation offers the SVD only occupied orbitals
to find and it returns no virtuals. ORCA then refuses the space outright:
`AVAS WARNING: For a singlet system (mult = 1) there have been NO VIRTUAL
ORBITAL selected by AVAS!`, and the run dies building the CAS space. Put the
lone pairs in the SAME system as the pi orbitals, whose virtuals keep the space
balanced — a pi set of 3 occupied + 3 virtual plus two occupied n orbitals is a
valid CAS; the two n orbitals alone are not. This is not a syntax problem and
per-system `norb`/`nel` does not rescue it.

**The method only reaches collinear lone pairs.** A single `m_l` is one axis, so
this works when every targeted lone pair lies along a common direction (one
heteroatom always; two on opposite sides of a ring often) and fails when they
do not — three- and four-nitrogen rings, and 1,2- or 1,3-substituted ones, have
lone pairs pointing along different in-plane directions that no single `m_l`
captures, and one AVAS `system` block cannot express a per-atom frame. Check
the directions before assuming; where they disagree, say so and leave those
molecules to a space defined some other way rather than falling back to
targeting both in-plane components.

**Read back the space AVAS chose.** Because it overwrites `nel`/`norb`, the
derived `CAS(n,o)` is a *result*, and it is the cheapest available check on a
space taken from a citation: an active space arrived at independently from
"which atoms and which orbital type" agreeing with the one a source states is
real corroboration, and a disagreement localises the problem to one molecule
instead of leaving it inside an aggregate error. On a conjugated ring where index rotation had failed four
different ways, AVAS derived the pi space unaided, with clean paired
occupations, and reproduced an independently published excitation energy to
three decimals.

**It is also the standard repair for the "right space, hartrees above HF"
corruption.** Where a small window realises the intended per-irrep counts
exactly and still sits Eh above HF, the fault is in the **inactive**
occupations, which no active-space keyword reaches. Building the space by naming
its atoms and orbital type instead of by taking a window has repaired this every
time tried, moving the ground from hartrees above HF to tens of mEh below and
deriving the intended `(n,o)` unaided. Two caveats: the derived count is a
*result* to be read back rather than assumed, and symmetry has to be given up,
so whatever state selection `! UseSym` was buying must be replaced by
identification.

Three things travel with it, all from the manual or measured:

- **"AVAS overwrites the number of active orbitals and electrons in the
  `%casscf` block!"** `nel`/`norb` become *outputs*. Useful — an independently
  derived space is a genuine check on a cited one — but any reasoning that
  assumes the requested values survived is wrong.
- The selection threshold (singular value > 0.4 by default) decides what is
  taken; a different threshold is a different space.
- **AVAS cannot be combined with symmetry.** ORCA refuses outright: *"AVAS
  cannot be used with point-group symmetry at the moment. Sorry!"* Chaining does
  not rescue it — AVAS orbitals fed into a later `UseSym` run are discarded and
  the space re-derived from the frontier, because ORCA falls back to
  `GuessMode=FMatrix`, which diagonalises in the symmetry-adapted basis and
  throws the prepared ordering away. `GuessMode = CMatrix` was the one
  configuration that could have rescued this; it was tested and **the route is
  closed**. [evidence: EVIDENCE.md#avas-symmetry-chain]

  So the requirement is not "no symmetry"; it is that **the orbitals fed in must
  themselves have been generated under symmetry**. Natural orbitals can be
  (AVAS cannot), which is why the two-stage form above is the route to a
  per-irrep active space and AVAS is not.

**The initial guess is one of the levers available here, and it is a
PER-CALCULATION fact.** A CASSCF job runs no separate SCF (see the `MOREAD` note
above), so the orbitals read in are what the optimiser starts from and a bad
guess is never repaired internally. Switching between an **energy-ordered** set
(HF `.gbw`) and an **occupation-ordered** one (MP2 natural orbitals) has repaired
wrong per-irrep distributions, grounds above HF, non-correlating spaces at CI
weight 1.00, and states that could not form.

**But measure the base rate before treating this as the default first move.**
Tracked across a batch of same-type deviations, the guess swap moved the
per-irrep distribution in roughly **one case in nine**; most showed no movement
at all (so the guess was never the variable for that space), and a further
fraction aborted outright. One spectacular repair can make the swap look like
the general answer — measured, it is not. Confirm the readback moved before
crediting the guess. [evidence: EVIDENCE.md#guess-swap-base-rate]

Three rules bound it, each learned the expensive way:

- **It is not a molecule-level preference.** Two calculations on the same
  molecule differing only in which states they average over have wanted
  *opposite* guesses; the identical swap has repaired one calculation while
  doing nothing to its sibling. Re-derive it per calculation from that
  calculation's own readback.
- **Acceptance is the realised space, not the energy.** Neither ordering
  guarantees a sound energy *and* the wanted space, and they can differ on
  which they give. A swap judged on energy alone has been recorded as a cure
  while destroying the space it was meant to protect.
- **Under `! UseSym` it is the ONLY lever on the per-irrep distribution.** A
  within-irrep rotation cannot change per-irrep counts, and a cross-irrep one
  corrupts silently. If it does not move the distribution, the space has to be
  built by naming orbitals instead.

And when both orderings are spent and the space is still wrong, **stop
swapping.** Two failures is evidence the guess ordering is not the variable.
The next move is to name the orbitals (AVAS) or generate them under symmetry
(natural orbitals), not another guess.

**Where neither ordering alone gives both the right space and a sound energy,
combine them rather than swap a third time.** The two orderings can split the
difference — one lands the intended space at a corrupted energy, the other a
sound energy on the wrong space — in which case the fix is a rotation applied
*on top of* whichever guess converged to the sound energy, not a further guess
substitution. This is the ordinary rotation machinery from rule D, just aimed
at a guess already known to be energetically sound rather than at an untested
one, and it is a different move from either "try the other ordering" or "stop":
the diagnosis is that the space and the energy were never in conflict, only
misassigned to different starting points.

**`ActConstraints` (manual 3.13) guards a *different* failure: an orbital
rotated OUT of the active space during optimisation.** Set to `1` it maximises
overlap with the active orbitals it started from and, if the composition
changes anyway, ORCA aborts and keeps the last valid set rather than quietly
optimising into some other space. Worth knowing when a carefully chosen space
drifts. It does **not** validate a starting rotation — it constrains what
happens after one — so it is no protection against the irrep error above.
Note the default is `2` (natural orbitals) under SuperCI, so setting it
changes the optimiser's behaviour and not merely its bookkeeping.

**Measured: it does not return a usable number, on either a two-stage `MOREAD`
or an AVAS construction.** Set on a drifted space it has aborted every time
tried — exhausting `casscf_maxiter`, or ending on ORCA's own
`Convergence Failure`. That is not a malfunction: aborting is what the keyword
is documented to do when the composition changes and the constraint bites. So
treat it as a **diagnostic that answers "did the space drift?" with yes-or-no,
never as a repair that returns an energy.** Where a space drifts, the levers
that do return numbers are the guess and naming the orbitals — both below.

**Check the energy against HF before believing any of this.** A CASSCF total
energy cannot exceed the HF energy for the same orbitals, geometry and basis
(a wide state-average can sit marginally above; hartrees above is not that). It
is one comparison, it needs no reference data, and it is the only thing that
caught the corruption above — the convergence banner, the occupation numbers
and the per-irrep counts all looked correct.

**Which converged `.gbw` to rotate from: best, not just latest.** A molecule can
converge to genuinely different electronic states across attempts — a
state-average or intruder state locking onto the wrong root, not a numerical
failure. Chaining off whichever attempt merely finished *most recently*
propagates whatever state it landed in. `state.json` tracks
`best_converged_gbw`/`best_converged_energy` — the lowest ground energy among
converged attempts **at the current active-space size** — separately from
`last_converged_gbw`; prefer the best when both exist. The comparison is scoped
to a fixed size on purpose and resets on resize: a larger space is essentially
always lower variationally, so "lower energy" only means "better minimum" when
comparing attempts of the same size.

**A reseed's recovered energy is itself a measurement, not just a fix attempt.**
Reseeding two same-size, same-`nel`/`norb` attempts from each other's converged
orbitals and checking how much of their energy gap actually transfers
distinguishes two cases that otherwise look identical from outside: if the gap
closes, the two attempts were the same solution found to different quality and
the reseed is a genuine repair; if only a small fraction closes, they are
different minima, each one locked in by its own construction, and the better
energy is not reachable from the worse attempt's orbitals at all. Judge by the
*fraction* of the gap recovered, not merely by whether the reseed completed —
a reseed that "worked" but recovered almost nothing has answered the question
of whether repair was possible, and the answer is no.

**Compare like with like: CASSCF against CASSCF, never against NEVPT2.**
Reading a CASSCF total energy from one attempt against a NEVPT2 total energy
from another manufactures an apparent state-switch out of arithmetic: the gap
between the two levels is the dynamic-correlation correction, which for an
ordinary organic runs to around a hartree — far larger than any real
state-switch, and easily mistaken for the molecule jumping between electronic
states tens of eV apart. `parse_orca_output` returns `state_energies` (CASSCF)
and `nevpt2_state_energies` separately for exactly this reason. A **real**
state-switch is an order of magnitude smaller, tens of mEh at the same active
space.

**Diagnose it by internal contradiction, not by a remembered number.** The
reliable signal is a smaller active space converging *below* a larger one that
contains it — variationally impossible, so one of the two found a worse
minimum. That test needs no history and no reference data: it compares two runs
you have in hand.

The fix for it is a two-stage buildup rather than another fresh guess: converge
the π core, then grow to the cited (12,13) via `MOREAD`. Worth knowing
when a cited space is *heterogeneous* — this one is "valence π + lone pair
+ two σ + four sp Rydberg" — because a fresh guess at full size has no way
to place diffuse Rydberg orbitals sensibly, and the optimizer settles
somewhere worse. Deliberately inverting rule E's fresh-guess default is
justified there, and only there.

**D, systematic composition check — runs on every clean convergence, not just
when something else already looks wrong.** Every occupation-based test in this
ladder only looks at an orbital already suspicious by its NOON. That misses a
real failure mode: an orbital can carry perfectly ordinary mid-window occupation
— genuine multireference weight, invisible to any occupation test — while being
built from an atom that has no business in the active space, because the guess
or a `MOREAD` pulled in a spurious orbital that mixed in and correlated. The
shape: a clean-looking orbital at unremarkable occupation with most of its Löwdin
weight on hydrogens, inside a space whose entire rationale is heavy-atom σ/π/n
orbitals. Only reading what atom the orbital is built from catches it.

→ For every active orbital, sum its **total Löwdin weight** and ask what fraction
sits on `state.expected_active_elements`. Below
`config.MIN_EXPECTED_ELEMENT_WEIGHT_PCT` (**50%**, `find_weight_mismatch`) the
orbital is built more from undeclared atoms than declared ones. Rotate it out for
a same-side candidate (occupied-like for an over-occupied mismatch, virtual-like
for an under-occupied one) carrying an expected element from just outside the
window — same mechanics as the rotation above, restarting from the last converged
`.gbw`. One swap per attempt, checked *after* E's boundary/root-count sub-checks
(fix size before identity).

**Element, not AO shell**, and **summed** weight, not the single largest Löwdin
row — that distinction is the whole reliability of the check. A real
H-contaminated carbonyl orbital has `H s` as its largest single row while summing
to only ~32% declared weight (flagged); an aromatic π orbital delocalized over
equivalent ring carbons has its "dominant atom" decided by negligible noise while
summing to overwhelmingly declared character (clean).

The 50% floor is deliberately permissive — anything with majority declared
character passes, so a legitimately polarized or partly delocalized orbital is
safe. It needs only `expected_active_elements`, which is required on every
sidecar, so it fires on every molecule with nothing to backfill.

Deliberately **not** inferred by majority vote over the space's own orbitals: a
small deliberate space can legitimately have its true chromophore atom as a
minority by count (one O lone pair among five mostly-C orbitals), which no
orbital-count statistic can tell from a space that mixed in a spurious atom.
`expected_active_elements` records what was *claimed*, so this checks the result
against stated intent rather than against itself.

**Skip any orbital listed in `state.diffuse_active_orbitals`.** Rule G puts
diffuse orbitals into the space deliberately, and every check in this rule
would evict them — a Rydberg orbital is delocalised, is not the declared shell
character, and is not built from the declared elements. That is the correct
verdict for a valence space and the wrong one for a space that has declared
it wants them. The exemption is by explicit MO index only: an unset or empty
list changes nothing, so a valence-only run is policed exactly as before.
Never infer diffuseness here — an orbital is exempt because it was declared,
the same way an active space is grounded because it was cited.

Deliberately **not** inferred by majority vote over the space's own
orbitals: a small, deliberate active space can legitimately have its true
chromophore atom as a minority of the orbitals by count (one O lone pair
among five mostly-C orbitals, say), which no orbital-count statistic can
tell apart from a corrupted space that mixed in a genuinely spurious atom.
`expected_active_elements` records what was actually claimed when the space
was sized, the same way `grounded_in` records what was actually cited — so
this checks the result against the stated intent, not against itself.
**Set it in every new sidecar** (both literature-grounded and
chemical-intuition spaces already state this explicitly in their reasoning
— it costs nothing extra to also put it in the field). Left empty for a
molecule, the check is silently skipped rather than guessed at; backfilling
it for already-converged molecules is worth doing opportunistically, not
required before trusting an old result that predates this rule.

**Shell character is derived, not declared.** Element weight can't see a
same-element orbital of the wrong angular character — a σ-type C 2s orbital
in a pure-π carbon space is 100% carbon and passes every element test. There
is no required field naming the shells, so the expectation is derived from
the converged space itself, under two guards:

- The **space** must be at least `SPACE_SHELL_DOMINANCE_PCT` (**70%**) one
  shell letter by total weight before any orbital is judged. A deliberately
  mixed σ/π/n space (a carbonyl) never qualifies and the check stays silent
  rather than inventing a character for it.
- Only an orbital below `MIN_ORBITAL_SHELL_WEIGHT_PCT` (**30%**) of that
  character is flagged — clearly the odd one out, not merely least typical.

This is the same self-reference `propose_reallocation` already relies on for
shell, with a strict-majority guard, but on summed weight instead of a
single dominant row.

**The floor is 30%, not 50%, because of sp hybridization.** A Löwdin
decomposition splits an sp hybrid ~50/50 s:p, so a 50% floor puts every σ
bonding orbital in a linear sp system *exactly on* the threshold, making
ordinary numerical scatter decide whether it gets flagged. 30% sits with ~20
points of margin between the sp hybrid (~50% p) and the s-dominated
contaminant the check exists to catch (~12% p).
[evidence: EVIDENCE.md#shell-floor]

**Prefer the irrep when symmetry is available.** This test infers sigma-vs-pi
character from Loewdin weights, and a point group states it outright: in Cs the
out-of-plane pi orbitals are a" and everything sigma-like is a', with the
equivalent separation in C2v and D2h. With `! UseSym` the `Irrep` column in
`ORBITAL ENERGIES` gives each orbital's symmetry directly — no threshold, no
hybridisation ambiguity, no orbital on the boundary. Use the weight-based floor
only for C1 molecules, or where the space deliberately mixes irreps.

**Known limitation of the weight-based form:** a genuine s-type lone pair in a
strongly p-dominant space is flagged too, and is legitimate — the
"minority-role orbital is a design feature, not corruption" case. The 70% space
bar filters common mixed spaces, but a large π space carrying one n orbital can
clear it. Treat a shell flag on a lone-pair-like orbital as a **hypothesis to
check, not a verdict**, and revert if the rotation makes things worse. Symmetry
removes this failure mode outright.

**Atom location is derived from geometry, leave-one-out.** Atoms cannot be
settled by majority vote — a spectator-contaminated space includes the
spectator in its own majority. Geometry breaks that circularity using
information from outside the orbitals: coordinates parsed from the `.out`
itself (not the `.xyz`, so indices are guaranteed to match ORCA's Löwdin
numbering).

For each active orbital in turn, the **active core** is recomputed from the
*other* orbitals only — atoms carrying ≥ `ACTIVE_CORE_WEIGHT_PCT` (**20%**)
of the *largest single contributor*, a scale-free test rather than a share
of the total (an even split is 50% each for a diatomic but ~10% each for
naphthalene, so a fixed share-of-total silently changes strictness with atom
count). Allowed = that core plus everything **covalently bonded** to it,
judged per element pair from Cordero covalent radii × `COVALENT_BOND_TOLERANCE`
(**1.2**), since a bonded substituent can legitimately donate into a
chromophore.

**Bonding cannot use one global distance.** A single 1.9 Å cutoff fails to
recognise ordinary heavier-element bonds (Cu–Cl, Zn–S, Al–C all sit near or
above it). In a diatomic that is fatal — the core collapses to one atom and the
bonding partner's own orbitals read as remote. Radii scale with the elements
involved, so the test must too; a per-element rule still correctly refuses two
carbons para across an aromatic ring. An orbital drawing under half its weight
from that neighbourhood is a spectator that drifted in, and the replacement is
the nearest genuine participant.

**Leave-one-out is what makes this work**, and it was not obvious: pooled over
the whole space, a real spectator clears the core threshold on its own weight,
lands in the core, and renders everything trivially allowed. Excluding the
orbital under test drops that same atom to zero and the check fires correctly.
[evidence: EVIDENCE.md#leave-one-out]

**Element alone has two blind spots.** It cannot see a same-element orbital with
the wrong *character* (a σ-type C 2s in a space declared pure π), nor one on the
wrong *specific atom* (a spectator methyl carbon standing in for the conjugated
ring carbon it represents). Two **optional** sidecar fields close each gap;
leaving either empty just skips that dimension:

- `expected_active_shells` — AO shell types (`s`/`p`/`d`/`f`, not `px`/`py`/`pz`),
  e.g. `["p"]` for a pure-π system. **Largely superseded where symmetry is
  available**: an irrep says angular character exactly. Keep it for C1 molecules.
- `expected_active_atoms` — 0-indexed atom numbers in ORCA's LOEWDIN numbering.

Neither is inferred by majority vote, for the same reason as
`expected_active_elements`. Set them only when the sizing rationale actually pins
down shell type or specific atoms. They are a **second pass**, tried only when
the weight-based check finds nothing; left unset that pass finds nothing, which
costs nothing.

**`expected_active_atoms` has a delocalization trap — read this before setting
it.** All three dimensions derive from a *single dominant* Löwdin row per
orbital. For a localized orbital that is meaningful (a spurious H-1s spectator is
genuinely ~68% one hydrogen). For a **delocalized** orbital it is not — a pi
orbital spread over equivalent ring carbons has its "dominant atom" decided by
tenths of a percent. Verified: the assigned atom varies arbitrarily per MO, and
declaring a *subset* of a conjugated system makes the check flag a perfectly good
pi orbital and rotate it out. Element and shell are immune; only the atom
dimension is sensitive.

The sensitivity is a symmetry problem in disguise: atoms equivalent *by symmetry*
have no "dominant" one, which is why noise decides it. Under `! UseSym` the
orbital carries a well-defined irrep while its dominant atom stays meaningless —
**check the irrep, not the atom.**

So: declare every atom the orbitals are genuinely delocalized over, or none at
all — never a subset. Prefer leaving it empty for delocalized pi systems. Its
real value is the localized case: telling a spectator substituent atom from the
chromophore atom it stands in for.

**E. CASSCF converges cleanly, but the requested space — orbitals or roots —
is clipping correlation**

**The orbital-count test scans the extremes of the space *by value*:** the
**most**-occupied active orbital below `EDGE_OCCUPIED_MIN` (**1.95**), or the
**least**-occupied one above `EDGE_VIRTUAL_MAX` (**0.05**). It reads
`max(noons)`/`min(noons)`, not `noons[0]`/`noons[-1]` — identical whenever
ORCA's ordering is monotonic in occupation, and strictly more conservative
otherwise. (Do not reinstate a "band" test firing on orbitals *just outside* the window:
it is anti-correlated with the truth, since an edge orbital barely correlating
means the window already reached the end of the manifold.)
[evidence: EVIDENCE.md#rule-e-band-test]

**It is deliberately not a per-orbital test.** These thresholds delimit the
*correlated* range, so "is any active orbital correlated?" is true of every
healthy space by construction. Testing each orbital individually would expand
every molecule on every attempt until its budget ran out. Only the manifold's
**edges** carry the "correlation is being clipped" signal.

**The occupied side is unreliable, and this is enforced in code.** A low
most-occupied NOON means that orbital is strongly correlated — it does *not*
follow that another correlating orbital sits below it, and often the opposite:
you are at the bottom of the manifold with inert σ beneath. CASSCF cannot
distinguish the two, because every inactive orbital is pinned at exactly 2.0 by
construction. Measured, the occupied-side branch has returned an inert orbital
every time it fired.

So an occupied-side expansion records what it expanded from
(`state.pending_occupied_expansion`) and is settled on the **next** attempt: if
the space comes back holding an orbital at or above `INERT_AFTER_EXPANSION_NOON`
(**1.99**), the added orbital is a passenger, the expansion is undone, and
`occupied_expansion_exhausted` suppresses the occupied side for that molecule
from then on. The verdict is evaluated *before* rule E can fire again, so a
useless expansion cannot chain into another. A false occupied-side fire costs
**two** attempts rather than one; what is bought is that the molecule ends at
the space actually believed correct.

**The virtual side is sound and stays live** — virtuals run upward in a
continuum, so "there is more above" is a safe inference.

→ The active space is too small. Expand `norb` (and `nel` if the added
  orbital is occupied) by including that orbital, and resubmit from the
  converged `.gbw` of this attempt. Increase by the minimum needed (usually
  +1 orbital) — don't jump straight to a much larger space.

**This rule, not the sidecar, owns how big the space ends up.** A space built
from a stated chemical intent — AVAS from named target AOs, or a cited orbital
description — is the *minimal* space spanning that intent, and that is the
right thing to start from: it is defensible, reproducible, and cheap. It is not
a claim that the space is large enough. Growing it is this rule's job, driven by
what the converged orbitals show, and a starting space being smaller than one
some other study used is not by itself a reason to enlarge it.

So do not try to guess someone else's enlargement. Two spaces of the same size
are not the same space, and a published `(n,o)` does not say which orbitals were
added or why. Start minimal and let the evidence here decide.

**Except where the space itself is a control.** When the point of a calculation
is to reproduce a *stated* space rather than to choose one — a citation's own
`(n,o)`, or any comparison that holds the space fixed while something else
varies — this rule is suspended, and it will otherwise fire: a correctly
reproduced minimal space routinely shows both boundary NOONs inside the
correlated range, because a space that spans a real chromophore usually *is*
correlating at both edges. Expanding there does not fix the number, it changes
the question, and it changes it in the direction that flatters the result. Say
in the notes that rule E was checked and declined, and why — a silent
non-application is indistinguishable from not having looked.

**And the evidence cannot be the total energy.** A larger active space is
essentially always lower by the variational principle, so "the bigger space gave
a lower energy" is guaranteed and carries no information about whether the
expansion was worth making. The signals that do carry information:

- the boundary NOONs this rule already tests — correlation being clipped at the
  edge of the window is what says another orbital belongs inside it;
- the **excitation energies**, which are the quantity of interest and, unlike
  the total energy, are not monotone in space size. When an added orbital stops
  moving them, the space has stopped mattering for the states being computed;
- rule E's own occupied-side revert, which settles whether an added orbital is
  correlating or an inert passenger.

An expansion that lowers the total energy while leaving every excitation energy
and every boundary NOON unchanged has bought nothing but CI cost.

**Root-count sub-check, same rule.** A converged CASSCF can still clip
correlation on a different axis: `nroots` truncating a group of
near-degenerate states mid-way instead of stopping at a natural gap. ORCA's
`SA-CASSCF TRANSITION ENERGIES` table tags every computed state with its own
root index and multiplicity, so for each multiplicity the top of its
requested window is the highest-numbered root in that block. If the energy
gap between that root and the one just below it is under
`config.NROOTS_EDGE_GAP_EV` (**0.3 eV**), the window most likely stopped
inside a near-degenerate manifold rather than after it.

The threshold was 0.05 eV — the quasi-degenerate/vibronic scale, chosen by
analogy and flagged as unchecked. It now has a validation sweep behind it: the
top root of each state-averaged window scored roughly twice as badly as every
root below it, which is what an under-sized window predicts, and 0.05 eV was
letting nearly all such cases through. Widened to 0.3 eV, still well under
typical valence excitation spacing.

(Per-molecule figures from that sweep are deliberately not reproduced here.
This file is read while deciding, so a state count quoted for a named molecule
would hand the agent an answer it is supposed to derive — see "Databases".)

**Bare atoms are a known weak spot for this check.** With no point-group
symmetry in the template, an isolated atom's degenerate p/d/f manifolds and
Rydberg series appear as separate SA roots with near-zero gaps, so "one more
root" can recur indefinitely — there may be no natural stopping gap at any
practical root count. An isolated atom will show gaps of a few thousandths of
an eV at the top of every window, so the check fires on every attempt until the
budget is exhausted, each one converging cleanly. Not a misfire — every check
is locally correct — but the heuristic's assumption that a stopping point exists
above the states you want does not hold there.
**Under symmetry this check changes meaning.** With `! UseSym` the roots in a
block are the lowest of that multiplicity *and that irrep*, so the gap at the
top of the window is a gap within one irrep. A small gap there says nothing
about states of other irreps, and a large one does not mean the window is
complete — the next state overall may sit in a different block entirely. Judge
the window per irrep, and reach other irreps by adding blocks rather than by
widening this one.

**A degenerate state split across abelian blocks: fix the SPACE before the root
counts.** In any group with genuinely degenerate irreps — anything linear, or a
point group carrying E or T levels — ORCA works in D2h or a subgroup, so each
degenerate state arrives as a *set* of one-dimensional blocks that must come back
at the same energy. When they do not, there are two causes, they take different
fixes, and the order is fixed:

1. **An unbalanced state-average.** ORCA weights roots equally *across* blocks
   (`bweight`, manual 3.13), so unequal `nroots` in the blocks carrying the two
   components gives them unequal weight in the averaged density and splits them.
   Matching the counts is one variable and one job.
2. **An unbalanced active space.** If those blocks hold *different numbers of
   active orbitals*, one component is built from a smaller orbital set than its
   partner, and no root count reaches that.

**Read the realised per-irrep counts before touching `nroots`.** Where the space
is balanced, symmetrising the counts has closed splits of 0.1–0.2 eV to a few
meV, repeatedly. Where it is not, the same change is *guaranteed* to do nothing,
and the attempts spent on it buy only the knowledge that the space was the fault
— which readback 3 would have given for free.

**Where a split survives at matched counts on a balanced space, that is the
evidence.** It says this manifold cannot be assembled from independently
averaged one-dimensional blocks — the conclusion this file elsewhere says to
reach only with measurement behind it. Take it: the next step is the
complete-manifold treatment described below, which changes what the calculation
means rather than repairing it, and it should not be attempted one block at a
time.

**When growing or rotating a space that must carry a degenerate state, add or
drop both components of a degenerate orbital pair as a unit.** Leaving one
component active and its symmetry partner out produces a space that structurally
cannot support the required degeneracy, however the state-average is balanced
afterward — a distinct failure from, and diagnosed separately from, the
state-average imbalance above. And where the two components of one nominally
degenerate state come back with *different* CI excitation rank — one a single,
the other a double — that mismatch is by itself decisive evidence the fault is
the active space, not the root count: a genuine degenerate pair is one physical
excitation viewed through two symmetry blocks, and cannot differ in how many
orbitals changed between them. A rank mismatch is a sharper, cheaper tell than
the energy gap it usually accompanies — check it first.

→ Request one more root for *that multiplicity only* (`nroots` is a
  comma-parallel list to `mults`; bump just its entry) and resubmit —
  continuing from the same converged `.gbw`, unlike the orbital-count half of
  this rule: the orbital space hasn't changed size, only how many states are
  averaged over it, so a fresh guess isn't needed. If both sub-checks fire in
  the same attempt, the orbital-boundary fix above takes priority — one
  change per attempt still applies.

**FIRST ASK WHICH REGIME THIS IS.** The root count is set two entirely
different ways, and applying the wrong one is the mistake to avoid:

1. **An open-shell d or f manifold** — the count is not a judgement, it is the
   configuration. Go to the manifold rule immediately below; the bound in (2)
   does not apply and must never be read as a ceiling for these systems.
2. **Everything else** — few, well-separated low-lying states. Bound the
   state-average and split past the bound, as under (2) below.

**For an open-shell d or f manifold, the count is not a judgement at all — it
is the configuration.** Take the **complete** set of states the open shell
generates, equally weighted, rather than selecting a subset by irrep. Do not ask
"how many roots"; ask what the configuration generates and take all of it. d^n
in five metal d orbitals, f^n in seven f orbitals — the multiplicity-resolved
counts follow combinatorially. A partial manifold is the error to avoid, and the
size of the complete one is not negotiable: an open f shell generates hundreds
of roots across its multiplicities, and that is correct, not excess.
`code/literature_check.py` recomputes this against whatever database is in use,
so the claim is checkable rather than inherited.

This also disposes of the symmetry complication rather than solving it. Since
orbitals and states are handled only in D2h and its subgroups, and D2h is
abelian, a manifold degenerate in the true group is spread across several
irreps. Taking every state of the multiplicity includes every component by
construction, however D2h splits them. **Do not use irrep selection on a system
with a genuinely degenerate manifold.**

**Widen for coverage, never for accuracy.** These are two different reasons to
add a root and only one of them works.

- If the target is **not in the window** — the block's roots step past the
  reference with nothing between them, or its lowest root is demonstrably a
  different state — more roots is the only thing that can help, and it has turned
  large negative errors into small positive ones repeatedly.
- If the target **is** in the window and merely inaccurate, more roots dilutes
  the orbitals across states that have no reason to share them, and makes it
  worse.

The recognisable coverage pattern is worth knowing by shape: **two calculations
of the same molecule that differ only in which states they request return the
same lowest root in a shared block**, and one of them is being scored against a
reference belonging to the other. One extra root in that block resolves both at
once. A large negative error on a labelled block should be tested against this
before anything about the space is touched — it is a coverage failure wearing an
accuracy failure's clothes.

**A block whose two lowest roots straddle a target by a wide margin on both
sides, with nothing between them, is not mis-converged — it is missing the
orbital that state needs.** A block cannot omit a state lying strictly between
two of its own roots unless the space has no orbital to build that state from;
no amount of extra roots, no different converger and no different guess can
produce a state the space structurally excludes. Treat a wide, empty bracket
around the target as a sizing question for rule E's orbital-count half, not a
convergence or coverage question for the root count. A cheap way to tell the
two apart: rerun with `nroots` raised well past what the diagnosis calls for.
If the target still fails to appear anywhere in the widened window, the state
was never reachable by adding roots — the space itself lacks the orbital — and
the extra roots were the wrong lever from the start, not merely an
under-application of the right one.

**A target that is itself a doubly-excited state deserves its own version of
this check before either "widen" branch is tried.** A frontier window can keep
returning only singly-excited roots at every practical root count, however far
it is widened, because the state that would occupy the next slot is a genuine
double and a state-average built from single excitations of the reference
configuration has no route to it at all. Read the ground root's own CI weight
first (readback 2): a healthy, correlating ground is a precondition for a
double to appear anywhere in the window, and if two or more root-count
increases each return zero rank-2 states, that is the stopping signal for
widening — the state needs a space and window built to carry a double
directly, not a third increase of the same kind that already failed twice.

Note also that **a narrower window is not a subset of a wider one.** Root
ordering reshuffles with the average rather than truncating, so a state present
at N roots can be absent at N−1. Narrowing to buy accuracy can therefore lose the
state outright, and a narrowing that returns a *different set* of states has not
answered the question it was asked.

**Bound the state-average, and SPLIT rather than widen past the bound.**
This sub-check has no upper bound as written, and following it mechanically
drives molecules to 13-18 roots. A wide state-average is not free: the orbitals
become a compromise across every state in it. Where the same states are computed
under a narrow and a wide window, the narrow one is closer to reference more
often than not — a few hundredths of an eV in the median, but consistent, and
free.

**Two different things look like "more roots" and only one is harmful.**

- *Averaging over near-degenerate states is required.* Truncating a multiplet
  mid-way biases every state in it. A dense d- or f-manifold must be averaged
  whole.
- *Averaging over well-separated states dilutes*, because the orbitals are then
  a compromise across states with no reason to share them.

So the question is never "how many roots is too many" but **"are these states
degenerate with each other?"** Keep a degenerate group together whatever its
size; do not pool groups that are well separated.

**Get the bound from `literature.csv`, not from a constant.** The right number
is a property of the system — a value suiting a closed-shell organic is wrong
for a metal by a large factor. `propose()` prints `nroots_per_mult` for the
candidate rows; read it for the entries you cite in `grounded_in` and for
comparable systems, and let their range set the ceiling. As a rough sense of
scale, a transition metal wants several times an organic's roots and the f-block
more again — but **recompute rather than trusting any figure quoted here**, since
the database grows and the numbers go stale silently:

```
python code/literature_check.py
```

recomputes the per-class distribution and the degenerate-irrep convention,
compares them against what this file claims, and exits non-zero on drift. It is
a report, not a gate: **the rule is about degeneracy, not about a count.**
[evidence: EVIDENCE.md#nroots-bound-figures]

→ Past the bound for the system at hand, the answer is **another calculation**,
  not a wider one: run a second job whose window covers the higher states, with
  its own active space if they need one, and take each state from the narrowest
  window that contains it. Splitting a degenerate manifold across two jobs is
  the one case where this is wrong — keep a manifold whole and split between
  manifolds.

**A molecule is not the unit of work.** This ladder assumes one molecule ->
one active space -> one state-average -> converged, and `state.json` encodes
that. Where a molecule's states genuinely want different spaces — a valence
n->pi* and a diffuse state are not well served by the same orbitals — running
them as separate calculations is both more accurate and cheaper, since several
small CI problems cost far less than one that must cover everything. Prefer the
smallest space and window that hold the states you are after, and repeat.

**F. Converged, but state ordering or relative energies disagree
sharply with `literature.csv`** (see cross-check below)
→ Don't silently accept. Flag `needs_review` with the specific
  discrepancy noted — this needs a human chemist's judgment, not another
  automatic resubmission.

**G. Rydberg states — the ladder cannot reach them by expanding, and has to
be told to go get them.**

Rules A–F are structurally incapable of producing a Rydberg state — not
occasionally, but never, and a reference set of low-lying states can easily be
a quarter Rydberg. The cause is not that they are hard: they are outside the
window and invisible to every test here. Take a converged valence window
`lo–hi`, ask where the lowest diffuse orbital sits, and it is typically `hi+1`
— the valence space stops just where the Rydberg manifold starts, so the ladder
falls one orbital short by construction.

**But do not assume the diffuse manifold begins above the valence virtuals.** In
an augmented basis it frequently begins *at the LUMO*, interleaved among — or
entirely below — the valence virtuals. A frontier window of the usual size then
fills with diffuse orbitals and contains **no valence virtual at all**, and the
failure inverts: the acceptor is present and it is the ordinary valence
excitation that cannot form. The symptom is a whole block of states arriving far
too high, valence and Rydberg alike, on a space that looks correctly sized.

**The two cases separate at no cost, before you have to choose — read the ground
CI weight first.** A window full of diffuse orbitals has nothing to correlate and
comes back at CI weight ≈ 1.00 (readback 2); a valence window that merely stops
short correlates normally and is simply missing the acceptor.

They need opposite corrections, because the two orderings fail in opposite
directions:

- orbitals ordered by **occupation** (correlated natural orbitals) push a Rydberg
  acceptor to the bottom of the virtual list, since it carries almost no
  ground-state occupation. The window holds valence virtuals and no acceptor.
- orbitals ordered by **energy** (SCF) in an augmented basis pull the diffuse
  manifold up to the frontier. The window holds acceptors and no valence virtual.

Neither ordering is right for a space carrying both kinds of state. Score the
virtuals in the window for diffuseness and count how many of **each** kind it
holds; a window with zero of either is the diagnosis.

Treat `hi+1` as the place to check first, not a boundary to assume — the probe
below is what locates the manifold, and a fixed offset is not a substitute for
running it. This is why rule G says to **extend** `norb` to swallow the acceptors
rather than re-place the window: they must be added *to* a valence space, not
substituted for its virtuals. Where the diffuse orbitals sit between the valence
occupied and the valence virtual, no contiguous window holds both and the space
must be built by naming orbitals.
[evidence: EVIDENCE.md#diffuse-manifold-position]

Three rules conspire, so three have to give:

- **E cannot discover one.** Its virtual-side test fires on the least-occupied
  active orbital sitting *above* `EDGE_VIRTUAL_MAX` (0.05) — it looks for
  appreciable occupation. A Rydberg orbital sits at NOON ≈ 0 until a state
  occupying it enters the state-average, so the only test that would pull it
  in cannot see it.
- **D evicts one if it ever arrives.** A diffuse orbital is delocalised and is
  not the shell character the rest of a valence space is built from, so both
  the weight-based element check and the derived-shell check read it as the
  contaminant they exist to remove — correctly, for every other purpose.
- **Orbitals and roots must move together.** A diffuse orbital added while
  `nroots` still covers only valence states stays empty, contributes nothing
  to the state-averaged energy, and is rotated back out. Adding roots without
  the orbitals present merely returns higher valence states. Neither works
  alone, so this is an explicit exception to one-change-at-a-time, on the same
  footing as the buildup-stage exception above. Record it as a protocol stage.

**Finding the diffuse orbitals needs no reference data.** ORCA's Löwdin table
aggregates over principal quantum number, so a diffuse 3s is indistinguishable
from a valence 2s there — it cannot answer the question this rule turns on.
MCRPA (manual 5.8) can. MCRPA is CASSCF linear response; the *orbital* part of
its excitation vector spans the inactive→virtual and active→virtual blocks, so
it reaches Rydberg states through the virtual space and names the acceptor MO
of each one directly (`A 5 ( 18) -> V 0 ( 19)`). Run it from the converged
`.gbw` with `nroots 1` in `%casscf` and a generous `%mcrpa NRoots`; states
whose CI weight is ≈ 0 and whose amplitude is carried by an A/I→V pair are the
Rydberg ones, in energy order.

That is what makes this rule usable at all: **whether a molecule has low-lying
Rydberg states comes out of the probe, and never goes into it.** The rule would
otherwise be circular — reaching for diffuse orbitals only on molecules already
known to need them is a lookup, not a procedure, and cannot be applied to a
molecule nobody has characterised. Run the probe on every molecule; one with no
low-lying Rydberg states returns none, which is the correct answer and costs one
cheap job.

**Use MCRPA to identify, never to answer.** Its own excitation energies run
systematically **~+0.5 eV high** (CASSCF linear response, no dynamic
correlation), so reporting them beside SC-NEVPT2 valence numbers mixes levels of
theory. Put the identified orbitals into the active space and run ordinary
SA-CASSCF + NEVPT2 instead.

Two limits, both checked rather than assumed: MCRPA from a singlet reference
returns **singlets only**, so it gives no ordering for a triplet block; and it
**reports no irreps**, which `! UseSym` does not change (the `%mcrpa` option list
has no symmetry keyword, and rerunning under symmetry produced byte-identical
unlabelled output, with two of three test molecules aborting outright). If an
irrep is needed for a state or an acceptor, it must come from somewhere else.

**A diffuseness measure that works on data the run already wrote.** Set
`DoNTO true` (it costs nothing extra) and MCRPA saves the acceptor natural
transition orbitals as `.gbw` files, one per root. Manual 5.8.3 notes NTOs are
"independent of any unitary transformation of the molecular orbital (inactive,
active, and virtual) sections" — which matters because it makes them immune to
the orbital-basis mismatch between an MCRPA run (CASSCF orbitals) and any
symmetry probe (HF orbitals at the idealised geometry), where MO index *i* in
one is not MO index *i* in the other.

Convert one with `orca_2mkl <basename> -molden` and score it on the **smallest
Gaussian exponent** per (atom, angular momentum): the augmenting function of a
correlation-consistent aug- basis is the lowest-exponent one, and the molden
file lists exponents explicitly, so this needs no guessing. The two classes
separate by an order of magnitude on this score: a valence n→pi\* state carries
well under 0.1 diffuse weight, while a Rydberg state carries 0.8–1.0. Anything
in between is a genuinely mixed state, not a borderline call on the metric.

**Do not score diffuseness by basis-function INDEX instead.** Weighting the
highest-index contracted function per shell looks equivalent and is not: in an
augmented basis the virtual space is largely *spanned* by diffuse functions, so
index-weight over-reports badly, flagging the LUMO and a large fraction of the
whole virtual space as diffuse. The exponent is the physical quantity; the index is a bookkeeping
artefact.

Treat the result as a spectrum, not a label. One molecule's lowest state
landed squarely in the ambiguous middle of that range, genuinely intermediate
because the state itself carries real valence/Rydberg mixing — so a threshold
will mislabel mixed states no matter where it is put.

→ **The action**: extend `norb` to swallow the identified acceptors (they are
  usually contiguous just above the window), or `rotate` a specific MO in when
  one lies high in the virtual manifold; raise `nroots` to reach the highest
  Rydberg state in MCRPA's own ordering; restart from the converged `.gbw`.
  Two thresholds:

  | quantity | value | why |
  | --- | --- | --- |
  | orbitals added | **≥ 5** | the success rate rises monotonically with the number added and only becomes reliable around five; one or two orbitals essentially never populate a Rydberg state |
  | extra roots, non-ground block | **+3** | MCRPA orders singlets only; a triplet manifold is denser, and a triplet block held at the singlet count returns no Rydberg states at all |

  **There is no third threshold on CI dimension.** A CI dimension is a cost, not
  a verdict: it tells you what walltime, cores and `%maxcore` the job needs, and
  nothing about whether the space is right. Size it (see "Size resources by CI
  DIMENSION" below), then ask the scheduler for what it needs.

  The orbital count is a threshold rather than a minimum because the acceptors
  are not known individually in advance — a state's acceptor may be any of
  several nearby virtuals, and adding a subset leaves the state unable to form.
  Adding the whole neighbourhood is what makes it reliable.

  **Never trade the orbital count away for cost.** The ≥ 5 threshold is a
  chemistry finding — below it the state does not form — so a space trimmed to
  make a job cheaper does not produce a worse number, it produces no number.
  Raise the resources instead. Record "reduced coverage" only when the space is
  unaffordable **at the cluster's own limits**, and state the dimension, the
  resources tried and the limit hit.

  **If you recalibrate this, count only blocks that have Rydberg states to
  find.** A molecule with none reports zero — correctly — and is
  indistinguishable from a block that failed to produce one. Pooling the two
  flattens the trend and makes the threshold look like a coin flip where it is
  actually working. That requires knowing which molecules have such states, so
  it is an after-the-fact scoring step, never consulted while deciding.

→ **Declare the diffuse orbitals so D leaves them alone.** Set
  `diffuse_active_orbitals` in `state.json` to the MO indices deliberately
  placed in the space. D's element, shell and atom checks skip exactly those
  indices and police every other active orbital normally. Left unset the
  behaviour is unchanged, so this cannot silently weaken the check on a
  valence-only run — an empty list means "none were claimed", not "don't
  check". E's `INERT_AFTER_EXPANSION_NOON` revert must skip them too: a
  declared diffuse orbital at NOON ≈ 0 is the expected outcome, not a
  passenger.

**A tailored space may be simpler than all of this.** The machinery above --
MCRPA identification, multi-acceptor unions, a minimum orbital count
-- exists because it tries to make ONE wide active space serve valence and
Rydberg states together. A dedicated calculation need not: a space one orbital
larger than the valence one, averaged over a couple of roots, can carry the
lowest Rydberg states on its own. If the molecule's states are being
run as separate calculations (see rule E's split), the Rydberg action collapses
to "add the diffuse orbital, average over 2-3 roots" and most of this rule is
unnecessary. The identification step is still needed regardless -- a published
space may simply name the diffuse orbital, whereas an agent deriving its own
space has to find it -- but the action it feeds should be the smallest space
that holds the target states. Smallest for chemical reasons -- a narrow space
and a narrow state-average give better excitation energies -- not for cost.

**Verify by character before believing any of it.** A run has only produced a
Rydberg state if some state's dominant CI configuration actually occupies one
of the added orbitals. Expect this to catch roughly half of the runs that
converged cleanly under this rule and produced nothing anyway — in each case a
molecule where too few orbitals had been added. A run that fails this gate is
`NOT_COMPUTED`, never a state matched by energy order.

**The gate needs both halves, not one.** The dominant configuration occupying a
newly added orbital is necessary but not sufficient — it does not by itself
certify that orbital as diffuse. An extended window can pick up an ordinary
valence orbital (a valence π\* that simply happened to fall inside the widened
range, say) purely because the range grew, and scoring that as a Rydberg hit is
wrong in the opposite direction from the usual failure. Check the added
orbital's own composition — the exponent-based diffuseness test above — before
accepting the match; occupying an added slot and being diffuse are two separate
facts and both must hold. Separately, when deciding whether an occupied or
virtual position falls inside the *original* window or the *added* one, count
from the original window's actual printed boundary rather than assuming an
offset — an off-by-one here silently flips the verdict in either direction and
is easy to get wrong under an extension that changed the window's size.

**H. None of the above — converged, orbitals sensible, occupations clean,
literature-consistent**
→ `status = converged`. Done.

**Give up conditions** (set `status = needs_review`, stop looping):
- `attempt >= max_attempts` (default **8**)
- Energy is diverging or oscillating between attempts rather than improving
  — compared **only across attempts with an unchanged setup**: same `nel`,
  same `norb`, *and* same `nroots`. A resize restarts from a fresh guess and
  a larger space is essentially always lower by the variational principle
  regardless of solution quality; widening `nroots` changes what the
  orbitals compromise across, so the ground state's own energy can drift
  upward benignly. Comparing across either kind of change misread healthy
  rule-E sequences as divergence and permanently killed molecules
  mid-progress, on both the size axis and the `nroots` axis. Only attempts that
  actually converged count; a
  non-converged CASSCF's energies can be a partial read from an iteration
  that never settled.
- A computed relative state energy exceeds
  `config.MAX_PLAUSIBLE_EXCITATION_EV` (30 eV) at either CASSCF or NEVPT2
  level — a corrupted result (e.g. an intruder-state PT2 breakdown), not a
  real excitation energy. A single corrupted molecule left in a set can dominate
  its aggregate error entirely, so this is worth excluding automatically rather
  than leaving for a human to notice.
- The same diagnosis category recurs 3 times with different fixes and
  none help
- Any case not clearly covered by A–H above

## Literature cross-check (step F, and as a sanity check at convergence)

Before declaring `converged`, look up `literature.csv` for rows with the
same `metal_center`, similar `d_electron_count`/`metal_ox_state`, and a
similar `ligand_set`. Compare:
- Was a similarly sized active space used for a similar system? A large
  mismatch (e.g. literature uses 12 orbitals, you used 6) is worth flagging
  even if your job converged.
- Does your ground-state multiplicity/term match precedent for this metal
  oxidation state and coordination geometry?
- Are your low-lying state energies in the right ballpark (same order of
  magnitude, right ordering) compared to analogous compounds?

This is a *sanity check*, not a hard constraint — literature systems are
never identical to yours. Note disagreements in `state.json.notes` either
way, and only escalate to `needs_review` (rule F) for large, unexplained
discrepancies.

## Databases: what may ground a decision

Two sources may ground chemistry decisions during a run:

- `database/literature.csv` — analogous-system precedent (rule F and the
  convergence sanity check).
- `manual/orca/` — ORCA keyword syntax (see "ORCA manual" below).

A third route, chemical intuition, is permitted **only** for the initial
active-space sizing when nothing in `literature.csv` is genuinely analogous,
and only with the full disclosure described in "Starting a new molecule"
(`grounding_type: chemical_intuition`, no `grounded_in` entries, reasoning
recorded, flagged through to results). It is not a substitute for literature
grounding anywhere else in the ladder — rules A-H and the manual-citation
requirement for non-template keywords are unaffected.

`test/questdb/` is a **held-out validation set and must never be consulted
while deciding** — not for active-space sizing, not for expansion choices,
not for state ordering. Benchmarking the agent against QUEST only means
something if the agent could not see QUEST while choosing; consulting it
during a run turns the benchmark into a self-fulfilling check. Use it only
after the fact, to score finished results.

Holding QUEST out of `test/` is not enough on its own: it also has to stay
out of `literature.csv`, which the agent *is* allowed to read. **No row in
`literature.csv` may be sourced from a QUEST-series paper** (Loos,
Jacquemin, Scemama, Boggio-Pasqua, Caffarel et al. — the "mountaineering
strategy"/"Reference Energies for…" series, and anything else aggregated by
QUESTDB). Such a row re-imports the benchmark through the front door: the
agent reads the reference active space and TBE for a molecule it is about to
be scored on, and the score becomes circular.

This is not hypothetical: rows mined from benchmark-series papers have had to
be removed from this database for exactly that reason, each one carrying a
held-out molecule's reference active space and reference energy. Note that
naming the affected molecules here would itself be the leak — this file is read
while deciding — so the incident is recorded without them.

So: if a QUEST number would have changed a decision, cite an **independent**
primary source for that fact — a paper that is not part of the QUEST series
— and add *that* to `literature.csv`. If the only source is QUEST itself,
the honest outcome is `needs_review`, not a re-import under a different
citation. A molecule being *named* in both files is fine and expected
(benzene has been studied independently many times); what must never be
shared is a QUEST paper as the source.

### Answers versus controls

Not everything read from the benchmark is a leak, and the line is worth
stating explicitly rather than drawing by instinct.

**Answers** are what the agent is being scored on: the active space, the
state ordering, the excitation energies. These may never come from
`test/questdb/` or from a QUEST-sourced row. Taking one is what makes a
benchmark circular.

**Controls** are the conditions the comparison is held at: the geometry, the
one-electron basis, which states are computed. Matching these to the
reference is not cheating, it is what makes the comparison mean anything —
run CAS(6,5)/6-311++G(d,p) against an aug-cc-pVTZ reference and the residual
measures basis-set error, not the quality of the active space. The benchmark
already relies on this: the geometries in
`test/questdb/questdb/structures/` come from QUEST.

Two obligations follow:

- **Declare a control as a control.** Record in the sidecar that the basis
  was matched to the reference for comparability. Do *not* dress the choice
  up as independent chemistry reasoning — "diffuse functions matter here" is
  true of half the basis sets available and explains nothing about why this
  one was picked.
- **Hold controls fixed across the sweep.** The variable under test is the
  active space. Varying the basis per molecule, by literature precedent or
  otherwise, means an error can no longer be attributed to either. Change the
  basis only with a stated reason, and expect to re-run what came before.

When scoring against QUEST, the fixed controls are **aug-cc-pVTZ, no
relativistic treatment** (the set is light main-group), at the QUEST geometry.
Active spaces are still grounded and cited per-molecule as above — that is the
thing being measured, and it is the only thing that should vary.

## SLURM partitions and walltime

`--account`, `--partition` and `--time` are all required. Partition names,
their walltime caps, and which ones are eligible for automatic retargeting
are **cluster-specific** and live in `site/config.json` (gitignored —
`site/config.example.json` is the schema; see `site_config.py`), not in this
file or in `templates/job.sbatch.j2`. That keeps this repo portable across
clusters: a new checkout only needs a filled-in `site/config.json`, not code
changes.

Each auto-selectable partition accepts walltimes only up to its own cap, so
time and partition must be chosen together — a job whose walltime exceeds
its partition's cap is rejected at submission.
`resources.partition_for_walltime()` picks the shortest-capped
auto-selectable partition that still covers the requested walltime, and is
applied automatically when rule A bumps a timeout. Partitions marked
`auto_select: false` in `site/config.json` (typically priority/buyin access)
are never auto-selected — their limits follow the Slurm account's own
policy — and an explicitly set partition of that kind is left alone.

Request only what the job needs: accurate wall time, cores and memory are
what let Slurm backfill the job, and over-requesting also costs Fairshare
priority. In practice that means **cheap CASSCF-only buildup stages belong
on this cluster's fastest-turnaround auto-selectable partition**, and only
the large final NEVPT2/SOC production run needs one with a longer cap. Set
`partition`/`walltime` in the molecule's metadata sidecar or in
`state.json`.

**Partitions differ in what they COST, not just what they cap — check the
charge column before choosing one.** The cluster documentation carries a charge
factor per partition, and the differences are large enough to change which
choice is right: a large-memory partition can charge several times the SU rate
of the default one, and a node-exclusive partition charges for every core on the
node no matter how few were requested. `site/config.json` records the same in
each partition's `notes`. A partition chosen for a cap without reading its
charge can multiply the cost of a job that would have run fine elsewhere, so
read both columns together — the cap says whether the job *fits*, the charge
says what it *costs*.

**Size resources by CI DIMENSION, never by root count.** The cost of a CASSCF
job is set by the determinant space,

```
dim = C(norb, n_alpha) * C(norb, n_beta)
```

which grows combinatorially in `norb` and is almost independent of how many roots
are requested. Sizing on root count instead has cost multiple job-cycles,
and the mistake is easy to make because `nroots` is the number you were just
editing. A 4-root job looks cheap and gets a short walltime on that basis, while
at CAS(14,13) it is millions of determinants and hits the wall regardless of how
few states were asked for. The dimension also moves fast with `norb` — dropping
three orbitals can be four orders of magnitude — which is worth knowing when a
space is genuinely oversized, but is **not** a licence to trim one the chemistry
requires. A `%maxcore` inherited unchanged from a small valence job is a common
cause of "Not enough memory for NEVPT2". [evidence: EVIDENCE.md#ci-dimension]

So: compute `dim` before submitting and **tier walltime, cores and `%maxcore` on
it**. Then submit. There is no dimension above which a space is refused on cost
alone.

**The resource limits are the ones in the cluster documentation, and nowhere
else.** `manual/anvil/job-submission.md` is the authority: it carries the
partition table — max nodes, max cores, max walltime and charge rate for each —
and the submission flags that go with it. `site/config.json` holds the same
caps in machine-readable form for `resources.partition_for_walltime()`. **Read
that table before concluding a job is too large, rather than reasoning from
whatever cap you happen to remember** — the default partition's own limits are
generous, and a partition exists for jobs that are memory-bound rather than
time-bound. Figures are deliberately not restated here: the table is the
authority and a copy of it in this file would go stale silently.

So there is no CI-dimension limit written into this policy. A space is sized by
the chemistry, the job is then sized to the space, and the only ceiling is the
partition's own. If a calculation genuinely will not fit inside the documented
limits, say so with the dimension, the resources tried and the specific limit
hit — and prefer splitting the states across calculations (rule E) over
shrinking a space the chemistry requires.

**A trivial active space is not automatically a cheap job — `dim` governs the
CI step alone.** The SCF and the integral transformation that precede CASSCF
scale with the *whole* molecule and the *whole* basis, not with `norb`. A
molecule with many atoms in an augmented, high-zeta basis can spend hours in
integral generation before CASSCF ever starts, even when the requested active
space is a handful of determinants — a job under-resourced on the strength of a
small `dim` will time out having never reached the step `dim` was sized for.
Size walltime for the SCF/integral stage from the molecule and the basis
independently of how small the active space is, and only then layer the
CI-dimension sizing above on top of it.

## ORCA manual (keywords beyond the template)

`manual/orca/text/` holds the relevant ORCA 6.1 chapters as greppable plain
UTF-8 — the model chemistries (CASSCF/RAS-ORMAS, ICE-CI, DMRG, NEVPT2,
CASPT2, CASDFT, MRCI) and the essential elements every input needs (input
format, coordinates, basics, parallel, SCF, basis sets, RI, numerical
integration, relativistic). Each file marks headings with
`<<<SECTION n.n.n>>>` and fences input examples between `<<<INPUT>>>` and
`<<<END INPUT>>>`, so a hit can be cited by section and the examples found
directly. Add a chapter in `CHAPTERS` and re-run
`code/orca_manual_fetch.py`. See `manual/orca/README.md` for provenance and
for the legacy PDF copies.

You are not limited to the keywords already in the template. When the
escalation ladder's fix for a category isn't working, or a molecule needs
an option the template has no field for (level shifts, `trafostep`,
alternative CI solvers, frozen-core changes, ...), you may use any option —
under two rules:

- **Verify syntax in the manual first, never guess.** Grep
  `manual/orca/text/` for the keyword, read the surrounding page, and only
  use spellings/blocks/values the manual actually shows. If it's not in
  these chapters, don't invent it — that's a `needs_review`, not a guess.
- **Cite it.** The decisions.csv reasoning for any manual-sourced option
  names the source by section, e.g. `shiftup 2.0 (manual 3.13.3.1)`.

**Before building any mechanism, search the manual for it. ORCA has probably
already built it.** A rule, not advice: when the next step is something to be
*constructed* rather than configured — orbital bookkeeping, a selection
procedure, a geometry manipulation, a way to hold something fixed — grep
`manual/orca/text/` first, and only start building once that search comes back
empty. The rule above stops a guessed spelling; this one stops the far more
expensive mistake of writing machinery for a problem ORCA already solves, and a
hand-rolled mechanism is usually *worse* because it lacks the constraints the
built-in one enforces.

```
grep -rn -iE "<what you want to do>" manual/orca/text/     # e.g. "active space", "guess"
grep -rn -A4 "<<<SECTION 3.13" manual/orca/text/           # section headings of a chapter
```

Search by **intent** ("select active orbitals", "initial guess", "constrain",
"freeze") rather than by the keyword you expect to exist — the useful hit is
usually a feature name you had not thought of. And read the **option list** of a
block you are already using.

**Two aborts with documented remedies, recorded so the next occurrence costs a
grep rather than a round of substitutions.**

- **Redundant auxiliary basis.** `WARNING! Potentially linear dependencies in
  the auxiliary basis` / `SHARK is not equipped to deal with this`, raised during
  the RI/J metric decomposition and therefore *before* CASSCF starts. Substituting
  a different auxiliary set does **not** fix it: the redundancy is a property of
  the geometry and the diffuse functions sitting on it, not of which auxiliary
  set was chosen, and one job spent refuting that is worth it before reaching for
  a third substitution. Manual **2.7.10.2** gives the actual remedy, a pivoted
  Cholesky trim of the nullspace shells:

      %basis
        PCDTrimAuxJ  Coulomb
        PCDTrimAuxC  Coulomb
        PCDThresh    -1
      end

  `-1` is the documented automatic threshold — do not hand-pick one. This trims
  the **auxiliary** basis only, so the orbital basis, which is a control, is
  untouched and results stay comparable with the rest of the set. That is the
  reason to prefer it over shrinking the basis, which would fix the abort and
  make the molecule incomparable. Verify on one calculation before applying it to
  the rest, and confirm it engaged (`PCD(Thresh=Auto)-ok`) rather than assuming.

- **NEVPT2 integral-transformation abort** (`ReIndex failed to read I_AV`)
  following a clean, below-HF CASSCF. Not a resource limit — the transformation
  itself reports done. Where it has been separated cleanly it tracked the *shape
  of the state-average*: calculations with a single block, or with two blocks
  identical in multiplicity and root count, completed; those whose blocks
  differed in either aborted. `TrafoStep RI` (manual 3.16) is the only documented
  option that changes which transformation runs. Note the CASSCF numbers are
  already in hand when this fires — it is the PT2 step that failed — so the run
  is not necessarily a loss.

**On an error, search the manual before diagnosing.** An ORCA error message is
a search string — grep it in `manual/orca/text/` before reasoning about what it
might mean. The message is often exact about a restriction that is documented in
full nearby, and the surrounding page usually says what to do instead. Guessing
at a cause and testing the guess costs a job cycle each time; the grep costs
nothing.

**And when you conclude a thing "cannot be expressed", treat that as a
hypothesis, not a finding.** A limitation inferred from the options you happen to
know about is a statement about your reading, not about the program. It has
already happened here: a target that could not be specified along a single axis
was declared unreachable and a set of molecules excluded on that basis — while
the manual documented both a per-block count that removes the need to choose and
repeated blocks that remove the shared frame entirely. Before recording something
as impossible, re-read the full option list of the block involved.

**A documented incompatibility is cheaper than an experiment, but only if the
manual states it.** Where the manual is silent on whether two features combine,
that is genuinely unknown — test it on one molecule rather than assume, and
record the result here.

Three injection points, all in `state.json`:

- `extra_convergence_keywords` — simple-input keywords appended to the `!`
  line (not just convergence ones, despite the name).
- `extra_casscf_lines` — list of lines rendered verbatim inside the
  `%casscf` block, e.g. `["shiftup 2.0", "trafostep RI"]`.
- `extra_input_blocks` — list of whole `%block ... end` strings rendered
  verbatim before `%casscf`, e.g. `["%method\n   FrozenCore FC_NONE\nend"]`.

All three persist across attempts (unlike one-shot `rotate_pairs`) — clear
them in `state.json` when no longer wanted. The ladder still governs *when*
to act and one-change-at-a-time still applies; the manual only widens
*which* change is available within a category.

## Symmetry: `! UseSym`

**Opt-in, not the default.** `irreps` unset reproduces symmetry-free behaviour.
Switching it on forces a decision the ladder has no rule for: every block must
name an irrep, so you must decide *which* irreps the wanted states live in — and
a wrong choice is silent and severe, because those states are then never
computed at all rather than merely mislabelled.

**Not combinable with AVAS.** ORCA refuses outright. AVAS is the reliable way to
build a space whose per-irrep distribution differs from the frontier's, so
choosing symmetry means giving that up, and vice versa. Decide which the
calculation needs — the orbitals or the state labels.

**Not for open-shell d/f systems.** The convention there is the complete
manifold (rule E). D2h is abelian and cannot carry a degenerate irrep, so
selection would mean reassembling each manifold from several one-dimensional
blocks; completeness avoids the problem instead of managing it.

Use symmetry deliberately, per calculation, when something names the irreps — a
source recording its state-averaging by irrep, or a probe run
(`code/sym_probe.py`) that has labelled the orbitals.

### What it buys

**State selection.** Without it, `nroots 3` returns the three lowest roots of
that multiplicity, whichever they are. A reference specifying states by irrep
cannot be matched that way. Requesting the same NUMBER of states is not
requesting the same states.

**Several irreps can share one job** — verified, though the manual never shows a
multiplicity repeated across irreps:

```
%casscf mult 1,1   irrep 0,1   nroots 2,2 end
  -> CAS-SCF STATES FOR BLOCK 0 MULT= 1 IRREP= A' NROOTS= 2
     CAS-SCF STATES FOR BLOCK 1 MULT= 1 IRREP= A" NROOTS= 2
```

So "a few roots in every irrep" is available in a single calculation — which is
what makes symmetry usable without knowing the target irreps in advance.

**An `Irrep` column beside every orbital** in `ORBITAL ENERGIES`, and per-irrep
active-space counts (`Irrep A' ... #(active)=3`) so a published breakdown can be
checked against what was actually run.

### Costs and traps

**It rewrites the geometry, which is a CONTROL.** ORCA reorients, centres, *and
idealises* the structure. Reorientation and centring are harmless (the energy is
invariant); the idealisation is not, since the geometry is held fixed across a
sweep precisely so a residual measures the active space. Set
**`CleanUpCoords False`** (2.19.6) on any symmetry run whose energy is compared
against symmetry-free runs — symmetrised coordinates are still computed
temporarily and a warning printed if the deviation exceeds `SymThresh`, so the
check is kept while the input structure is preserved.

**Only D2h and its subgroups** are supported for orbitals and states; anything
higher is silently reduced. A genuinely degenerate manifold (T2g in Oh, an E
level) appears as SEVERAL subgroup irreps, so a per-irrep root count is no
longer a per-manifold root count. Check the reduced group ORCA reports.

**Detection is threshold-dependent and fails quietly.** `SymThresh` defaults to
1e-4 Bohr; ordinary optimisation noise can drop the detected group below the
true one, giving a valid calculation in the wrong group. Check the reported
point group against what the molecule should have; raise
`%Sym SymThresh 1.0e-2 End` if too low, but not far — too large and the detector
treats distinct distances as equal. **`PointGroup "..."`** skips detection and
imposes a group, with orientation your responsibility. Note `l <= 8` is enforced
while symmetry is in use.

**The axis convention is documented** (2.19.4), so the pi direction is derivable
rather than guessed. The unique highest-order axis becomes **z**; for **C_nv
(n>=2)** a vertical mirror plane becomes **xz**; for **Cs** the mirror plane
becomes **xy**. So a **planar C2v** molecule has its plane rotated into xz and pi
is **py**, while for **D3h** the unique C3 axis is perpendicular to the plane and
pi is **pz**.

**`SymRelaxSCF` (default False) freezes per-irrep occupation numbers during SCF**
(2.19.6) — consistent with the guess being the only lever on the per-irrep
distribution, but untested here and not a direct control over the active space.

**An `irrep` index is a per-point-group convention, not portable.** A wrong index
computes a real, cleanly converged state — just not the intended one — at a
plausible-looking energy. Confirm the index-to-label mapping against ORCA's own
reported `IRREP=` line before trusting an index remembered from a different
molecule or point group, and set the acceptance condition on the reported label.

**Size each irrep's `nroots` against how many target states share that irrep**,
not just the multiplicity's total. A one-root block cannot produce two states of
that irrep however well it converges, and energy-order pairing hides the
shortfall completely.

**A per-irrep root count does not say which multiplicity owns which root.** A
source stating "one root in irrep X, one in irrep Y" across more than one
multiplicity is consistent with several assignments. Resolve the ambiguity
against a state pinned down some other way (an independent citation, or a state
identified by character) before letting either reading become a convention.
[evidence: EVIDENCE.md#irrep-multiplicity-ambiguity]

**Dropping symmetry to repair a space is not license to widen the root count "to
be safe."** Symmetry's job here is state *selection*; losing it does not create a
gap more roots can fill. Its replacement is identification by character (CI
configuration, transition-dipole polarisation). Extra roots just dilute the
state-average across states never wanted.

### Deriving `nel` when a reference gives orbitals but not electrons

**Interleave around EACH IRREP'S OWN frontier, occupied first.** Take the irrep's
occupied orbitals downward from its HOMO and its virtuals upward from its LUMO,
then alternate — HOMO, LUMO, HOMO-1, LUMO+1, ... — until the irrep's *n*
orbitals are filled. `nel` is the summed occupation of those taken (2 per
doubly-occupied, 1 per singly occupied).

For a closed-shell reference this collapses to a formula over the per-irrep
counts the source lists:

    nel = 2 * SUM_i ceil(n_i / 2)

**Classify "occupied" by occupation > 0, not by `occ > 1.0`** — the difference is
exactly a SOMO, which the strict form drops into the virtual list, corrupting
both the occupied stack and the electron count for every irrep holding the open
shell. [evidence: EVIDENCE.md#somo-boundary]

**It is NOT "the n orbitals closest to the HOMO-LUMO midpoint by energy".**
Virtuals cluster tightly above LUMO while occupieds spread far below, so ranking
by |E − midpoint| systematically over-selects virtuals and can return **zero**
occupied orbitals in an irrep that should contribute a pair. The failure is
one-directional — always under-counting electrons — so a suspiciously small
`nel` is the symptom.

**Subtract any diffuse orbital from the irrep's count BEFORE interleaving.** A
diffuse orbital is unoccupied in the ground state, but occupied-first
interleaving hands it an occupied slot anyway, so the count comes out too high by
exactly 2 electrons per diffuse orbital, never too low. Which irrep the acceptor
belongs to follows from the state label: in an abelian group
`Gamma_acceptor = Gamma_state (x) Gamma_donor`, and a 3s acceptor is the totally
symmetric irrep by definition.

The derivation assumes the active window is the frontier set in each irrep —
usual, but broken by a space deliberately reaching down to a lower sigma orbital
or up to a diffuse acceptor.

**Where a supplied `nel` and the derivation disagree, trust the derivation — and
check the sibling.** Two calculations specifying the *same* space and disagreeing
about the electron count is the recognisable shape of a transcription fault. The
wrong value shifts the window by an orbital or two while the per-irrep counts
still read correctly — **a count can match while the orbitals differ** — so
readback 3 passes and the energy does not. Where the mis-count forces a diffuse
acceptor to be doubly occupied, the requested state cannot form at all: errors of
several eV that collapse to zero on a single integer.

### Printing

**`NormalPrint` truncates the orbital listing** — as little as a third of the MO
space, with a *method-dependent* truncation window. Use **`! LargePrint`**
whenever per-irrep frontier structure matters; the MO count then equals the basis
dimension, which is the check that it is complete.

**But `! LargePrint` does NOT print the Löwdin populations rule D reads.** That
is a separate switch, and rule D is unusable without it:

    ! moread noiter
    %Output Print[P_ReducedOrbPopMO_L] 1 End

`noiter` re-reads the converged `.gbw` and runs **zero** iterations, so the probe
cannot move the orbitals it exists to label. The reproduced ROOT 0 energy is then
the check that the probe *is* that calculation — agreement to eight decimals says
the labels refer to the run being labelled. Run it per **run**, not per molecule:
active-orbital position and MO index are run-local (readback 4).

**Open-shell SCF under `! UseSym`: run the reproducibility check, but do not
assume it will fail.** Change nothing but a verbosity keyword and confirm the
**converged** energy is reproduced — read `FINAL SINGLE POINT ENERGY` or the last
match, never the first `Total Energy :` line, which is a per-iteration print and
differs between verbosity settings. Do not expect the check to fail: measured
across a set of open-shell molecules, every one reproduced its converged energy.
[evidence: EVIDENCE.md#open-shell-usesym]

### Two stopping rules

**Do not infer a missing parameter by fitting it to reference energies.**
Scanning candidate `nel` values and keeping whichever best reproduced a published
energy is overfitting — the scan has more candidates per molecule than the
molecule has reference values to constrain them. The tell is that the winners are
not chemically defensible. A parameter derived from structure is worth more than
one fitted to answers, and the fitted version cannot be checked by anyone who
does not already have the answers.

**When every structural check has passed and a residual still stands, that is the
stopping point.** Space realised as intended, ground below HF, healthy CI weight
on the expected configuration, correct excitation rank, identity confirmed by
character — where all hold and a computed value still disagrees with an
independent reference, there is nothing in the output identifying a defect left
to correct. Inventing a further change at that point is fitting to the expected
answer one variable at a time. This applies with particular force to a pair of
calculations sharing every control and differing only in which state each
targets: where one reproduces a reference and its sibling does not, the residual
is not reachable by any lever this ladder provides. Record it as measured, not as
an open defect.

## Scoring a finished sweep against the benchmark

How states are paired with their references dominates the reported error — the
same runs score several times worse under naive pairing than under
character-aware pairing, with nothing about the chemistry different. **Decide the
pairing rule before looking at any number.**

### Identifying a computed state

**Match by character, never by energy order.** Sorting both sides and pairing
them off asserts you computed the same states in the same order. Where a whole
class is missing (Rydberg, say), every pairing past the gap shifts onto the wrong
partner and reports a *coverage* failure as an *accuracy* failure. Partition both
sides into valence / double / Rydberg first, and pair only within a class and
multiplicity.

**"Valence" is too coarse a class to pair inside.** n→π\* and π→π\* are both
valence and are not the same state. Sub-partition by the donor/acceptor character
the reference names in its own term symbol. Where a reference specifies a state
by **irrep**, the irrep is the discriminator and nothing else will do.

**An irrep and a multiplicity do not identify a state.** A molecule routinely has
several states of the same symmetry and multiplicity — a valence n→π\* and a
Rydberg n→3p can both be the second A2 singlet. Keying a state to its record by
symmetry label alone silently selects whichever comes first, mis-assigning its
*class* and therefore what it pairs with. Require whatever the reference names
beyond the symmetry — `(n,π\*)`, `(π,3s)`, `(n²,π\*²)` — to agree too.

Four independent identification routes, in rough order of strength:

1. **Degeneracy** — the strongest available with no symmetry label. A state
   degenerate in the true point group must return at the same energy in the
   subgroup blocks the reduction names (for a linear molecule in C2v, Pi is
   B1+B2, Delta is A1+A2, Sigma is non-degenerate). It **confirms** a state no
   label was available for, and it **refuses** one that would otherwise be
   banked: a reference that must be non-degenerate cannot be matched by a
   computed *pair*, however close the energy. Make it the **acceptance
   condition, written down before the job runs.**
   [evidence: EVIDENCE.md#degeneracy-identification]
2. **Irrep from the CI configuration** — in an abelian group the irrep of a
   configuration is the product of the irreps of the orbitals that differ from
   the reference, computable from the CI string alone with symmetry off. It earns
   its keep where several near-degenerate states share one donor with different
   acceptors, or one acceptor with different donors: nearest-energy pairing can
   cross-match a whole family with every individual residual still small and
   plausible. **Script this once and reuse it** — done by hand per state it does
   not get applied consistently, and states a script would have identified are
   left unmatched. [evidence: EVIDENCE.md#ci-derived-irrep]
3. **Transition-dipole polarisation** — in an abelian group each dipole component
   spans a known irrep, so from a totally symmetric ground state the polarisation
   names the excited state's symmetry directly. ORCA prints DX/DY/DZ per root, so
   this costs nothing even with `! UseSym` off. **But it degrades with the point
   group:** in C2v only one irrep is dark and nearly every state gets labelled; in
   D2h all four g irreps and Au are dark — five of eight — so those states are
   mutually indistinguishable. Decide *before* dropping symmetry whether the
   target states are reachable by polarisation in this particular group.
4. **CI configuration borrowed from a sibling run** — the weakest, because two
   runs order their active orbitals independently, so a configuration string means
   something only inside one run. Free test: **a triplet cannot lie above the
   singlet of the same orbital excitation.** If the borrowed mapping implies it
   does, the mapping is wrong and the state is unidentified.

**The totally-symmetric block is the least reliable place to read a degenerate
term's energy from**, because every other state of that overall symmetry lives
there too. Read both the degeneracy check and the reported energy from the
non-totally-symmetric components, which are exclusive to the term.

Where nothing disambiguates, record the state as **unmatched**. An unmatched
state costs coverage; a wrongly matched one costs coverage *and* poisons the
error.

### Classifying the computed side

**Classify by CI configuration.** The dominant configuration against the ground
one gives excitation rank directly: one orbital changed is a single, two is a
double. Pairing a computed single against a doubly-excited reference is the same
error as pairing across classes, and invisible unless the computed side is
classified at all. Reference sets are disproportionately interested in doubles.

**A root with no dominant CI configuration cannot be classified by rank.** Where
weight is spread thin with no configuration clearly ahead, the rank read off
"the" dominant configuration is unfounded and the underlying problem is a poorly
defined active space — fix that before scoring the state. A related symptom: two
adjacent roots sharing the *same* dominant configuration at comparable weight is
one physical state split across two roots, invisible to any energy-based check.

### Pairing rules

**A reference with no like-character computed counterpart is NOT_COMPUTED** —
never matched to something else to make an error term smaller.

**The converse matters just as much: a COMPUTED state with no reference
counterpart must be DROPPED, not paired.** A reference set is frequently a
curated subset, so a correct calculation routinely produces states it does not
list. Energy-order pairing inside a class then assigns your lowest computed state
to the reference's lowest listed one. The signature is one-directional and
unmistakable: a large **negative** error, whole eV rather than tenths,
concentrated in the class where the reference lists fewest states. No change to
the active space will move it.

**A repeated state label carrying a footnote marker is one state, not two.**
Score the primary value; record the alternative as a footnote, never as a missing
state.

**Report per-molecule coverage alongside the error.** Computing only the first few
states of a class and pairing them against that class's lowest references assumes
the ones you got are the ones lowest in energy — exactly what partial coverage
does not guarantee.

**Where several small "errors" on a labelled cluster reorganise into one large,
internally consistent pattern under character-based re-pairing, that is the
signature of a wholesale identity swap**, not several unrelated inaccuracies.

### Reading the numbers

**Parse NEVPT2 energies by the ROOT column, never by position.** NEVPT2 reorders
states relative to CASSCF. Three consecutive attempts at this were wrong in
different ways, each producing plausible output: positional reads silently
swapped states; taking only the last `NEVPT2 TRANSITION ENERGIES` block left the
other multiplicity holding CASSCF energies (mixing levels of theory and inflating
every error by the size of the dynamic correlation); scanning to end-of-file let
absorption-spectrum tables overwrite entries, putting one state *below* its own
ground state. **Check that the ground state comes out lowest** before trusting any
aggregate — one line, and it catches nearly everything.

**Reference every block to the ground multiplicity.** A single-multiplicity run
reports transition energies against its own lowest root, so a triplet-only job
reports T→T gaps. Combine blocks through absolute energies,
`dE(m,k) = E(m,k) − E(ground_mult, 0)`.

**Prefer narrower state-averaged windows** (quantified under rule E). Splitting
multiplicities into separate blocks is cheap; separate *jobs* are also an option,
at the cost that each relaxes its own orbitals, so `dE` is then a difference
between two orbital sets. Note it when it happens. **How large that cost is is
not established** — a whole-arm comparison suggested several tenths of an eV, and
re-running with blocks joined showed the apparent bias was **mis-paired states**,
not orbital relaxation. Two lessons worth more than the number: a systematic
offset in an aggregate is a *hypothesis about a mechanism*, and the aggregate
cannot distinguish "computed wrong" from "matched wrong"; and when scoring is
known to be mis-pairing, every pattern in the scored output is suspect, including
the ones that look physical. [evidence: EVIDENCE.md#block-splitting-cost]

**Do not state a verdict from a partial sample.** An effect read off the runs that
have finished will change sign, size, or evaporate as the rest land — runs do not
finish in random order, so the early sample is biased toward whatever converges
fastest. Fix the stopping point in advance and report partial results as partial.

## Things to never do

- Never delete a `.gbw` file that a running or future attempt might need
  as `moinp`.
- Never change `nel`/`norb`/`mult`/`nroots` and orbital rotations in the
  same attempt — isolate variables. **This applies to diagnostic and probe
  runs too, not just chemistry attempts.** Changing the SCF type and adding a
  convergence keyword together cost three rounds here of not knowing which one
  had caused what, on a helper calculation whose only job was to label
  orbitals. Infrastructure debugging deserves the same discipline as the
  ladder.
- **Never accept a calculation on a sanity check that cannot fail.** A probe
  was validated on orbital *counts* — the MO count matching the basis
  dimension, the electron count matching the molecule — and passed, while its
  total energy was **positive** for an ordinary bound molecule: the SCF had
  collapsed and the counts could not see it, because counts are fixed by the
  basis and the formula, not by the solution. Check a **total energy** against
  something already known — a converged run for the same molecule, or simply
  the sign —
  before trusting any derived quantity. It is one line and it catches whole
  classes of silent failure, the same way "check the ground state comes out
  lowest" does when scoring.
- **Never build a measurement before checking whether ORCA already printed it,
  and never let a scorer's preference decide what is measurable.** Cost here:
  over a hundred probe jobs, a withdrawn method, and two retractions — on a
  quantity sitting in files already on disk. Rows were classified "active space
  unverified" and two probes invented to recover it; both were withdrawn (one
  rebuilt the space it was meant to measure, the other's verdicts swung across a
  plausible threshold range). **The real fault was upstream of both:** hundreds
  of runs *did* print the exact breakdown, but the scorer selected per reference
  state whichever run had the best **energy**, systematically discarding the
  measurable calculation in favour of the better number. A selection rule chosen
  for one purpose had silently decided a different question.
  [evidence: EVIDENCE.md#probe-before-grep]

  So, in order, before constructing any probe:

  - **grep the outputs you already have for the quantity.**
    `Irrep … #(active)=` (any symmetry run), `AVAS P matrix eigen values`,
    `Determined orbital ranges`. These are exact and need no threshold.
  - **ask which runs your tooling is showing you.** If a filter picks "best" by
    one criterion, it is also deciding what evidence you see about every other
    criterion. State that coupling explicitly or remove it.
  - **a derived classifier needs a sensitivity check before its verdicts are
    quoted, not after.** If the answer moves when the cut moves across a
    plausible range, it is a threshold, not a measurement. The tests that
    survived here separate by orders of magnitude — that separation is what made
    them trustworthy.
- **Never treat an empty grep as an answer without confirming the search path
  exists.** A null result and a wrong path are indistinguishable in the output, and
  the wrong path is silent. Cost here: AVAS syntax was declared "not in the
  greppable manual" and several specs were blocked on a fabricated "documentation
  gap" promoted as the highest-leverage next action — while the syntax sat in
  `manual/orca/text/` at section 3.13.7 the whole time, with a worked example.
  Every grep had been issued from a subdirectory containing no `manual/` tree at
  all.

  That was the third instance of one root error in a single sweep, and the shape is
  always a grep result trusted without checking what it ran against — two producing
  false positives, one a false negative. The direction is not the tell; the tell is
  that the grep's *target* was never verified before its *result* was believed.

  So: before concluding a thing is absent, `ls` the directory being searched. And
  before concluding it is present, read the matched line in context. `grep -c`
  returning 0 or 1 is not a measurement until both are done.

- Never restart the attempt counter or re-run an already-`converged`
  molecule without being asked.
- **Never resolve a missing input file by searching for its name.** A `MOREAD`
  pointing at an absent `.gbw` aborts in GUESS at zero macro-iterations, which
  is easy to fix and easy to fix wrongly: a wildcard search for the filename
  will happily return one belonging to a **different molecule**, and nothing in
  the name says which system the orbitals describe. That has happened here and
  was caught only because the link source was printed. Link from the stage the
  orbitals actually came from, and verify the geometry file is byte-identical to
  the one in the run directory before submitting — that check is what should
  have been there from the start.
- **Never take a plausible excitation energy as evidence a run is sound.** An
  energy *difference* cancels most of a corrupt inactive block, so the worst
  runs in a set can report the best-looking residuals — thousandths of an eV on
  wavefunctions hartrees above HF. The four readbacks before the ladder are what
  separate them, and a residual is not one of them.
- **Never solve an enlarged active space from a fresh guess when converged
  orbitals for a smaller one exist.** Starting cold lets the optimiser settle
  into a different, worse minimum — routinely on about half the molecules tried,
  and by tens of mEh, variationally impossible for the same space unless the two
  runs found different solutions. Reseeding from the converged `.gbw` recovers
  most of that gap. `MOREAD` from the smaller space is the default, and the
  staged buildup under rule D is the general case. The one honest exception is
  rule E's own orbital-count expansion, where continuing leaves the added orbital
  inert *by design* — and even there the reseeded variant is worth trying when
  the space is heterogeneous.

  Beware the diagnostic trap: comparing ground-state energies across two runs is
  only variational if `nel`, `norb` **and** `nroots` match. A different
  state-average optimises different orbitals, so a higher energy under a wider
  window is not evidence of a worse minimum. Reseeding is the clean test — if it
  recovers energy the minimum was bad; if it reproduces the same number to nine
  decimals the difference was the state-average.
- Never fabricate or estimate a literature value that isn't in
  `literature.csv`, or present a value from any source as literature-grounded
  when it isn't — if a real citation isn't there, say so. The one narrow
  exception is the disclosed chemical-intuition fallback for initial
  active-space sizing (see "Starting a new molecule" and "Databases" above,
  user override 2026-08-08) — even then, `grounded_in` stays empty and the
  reasoning is recorded as intuition, never dressed up as a citation.
- **Never write a fresh scoring/comparison script for a checkpoint without
  running it against at least one known-correct and one known-wrong case
  first.** Measured across a full scoring pass, every false verdict traced to a
  bug in throwaway Python written to check a batch of runs, not to a chemistry
  mistake: a curly-vs-straight-quote mismatch that flagged correct spaces as
  deviant, a "relabel fallback" that inflated exact-match counts, a substring
  match that attributed one molecule's reference values to another's rows, and a
  drift-screen parser that returned zero for every orbital and reported a
  uniformly clean bill of health. Each cost a round of debugging unrelated to
  CASSCF, and each would have been caught by one known-pass and one known-fail
  case. Reuse and extend one scoring module across checkpoints rather than
  rewriting it — the rewrite is where the bug gets reintroduced.
