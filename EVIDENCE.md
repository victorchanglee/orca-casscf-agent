# CASSCF Decision Agent — Evidence Record

This file is the **evidence base** behind `CLAUDE.md`. It is NOT loaded into
context every session; `CLAUDE.md` is. The split exists so the agent reads
actionable rules while deciding, and comes here only when it needs to know
*why* a rule says what it says — or whether a rule has been measured, merely
inferred, or actively refuted.

**How to use it.** Rules in `CLAUDE.md` carry pointers of the form
`[evidence: EVIDENCE.md#anchor]`. Search this file for that anchor.

**Standing of a claim matters more than its presence here.** This record
deliberately keeps refuted and retracted claims visible, because knowing that
something was tested and failed is worth as much as knowing it worked — and
because a claim quietly deleted tends to get re-derived and re-tried. Where a
passage says a mechanism is NOT understood, or that an explanation was
refuted, that standing is part of the finding. Do not promote such a passage
into a rule.

---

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
  (a real field, not prose) and in the first `logs/decisions.csv` row for the
  molecule. An uncited active space is indistinguishable from a guess.
  `grounded_in` is also what makes the rule F cross-check work at all for
  anything without a metal: `find_comparable()` selects rows by
  `metal_center` → `d_electron_count` → `ligand_set`, and an organic has none
  of those — `metal_center` is the literal string `none` on the great majority
  of rows, so the query matches all of them and discriminates nothing. Analogy for
  organics runs on chromophore (carbonyl n→π\*, conjugated π, amide), which
  `literature.csv` has no column for. The rows you cite here become the
  comparison set instead, so the result is checked against the reasoning that
  chose the space. It takes precedence over the metal query even when a metal
  IS present, which is deliberate: a generic same-metal match compares against
  every row for that element, which for a common metal is scores of rows and
  mostly noise. Keep the prose explanation too — `grounded_in` records *which* rows,
  the notes record *why* they are analogous.
- **Set `expected_active_elements`** — a **required** field, same standing as
  `nel`/`norb`/`mults`/`nroots`: `molecule_setup.init_state()` refuses to
  create a new molecule without it, the same way it refuses to invent an
  active space. A list of atomic symbols (e.g. `["C", "O"]`, `["Sc", "F"]`)
  naming the atoms the active-space orbitals are claimed to be built from.
  Every sizing decision already states this in prose (the citation's
  "orbitals:" description, or the chemical-intuition reasoning) — this field
  just makes it checkable. It's what the escalation ladder's rule D
  composition check compares each converged active orbital's actual dominant
  element against, on every convergence, to catch a spurious orbital (e.g.
  one built almost entirely from a spectator H) that slipped into the space
  at an ordinary mid-window occupation where no NOON-based test would ever
  look. An empty list is refused at sidecar-read time for the same reason an
  empty `nel` would be — silently disabling the composition check is
  indistinguishable from silently inventing an active space, and this policy
  doesn't do either. (Molecules already running before this field became
  required keep going with the check silently skipped for them; the
  requirement applies going forward, at `init_state()`, not retroactively.)
- **When the cited row says WHICH orbitals, build them with AVAS rather than
  trusting the frontier.** `active_space_orbital_description` is filled on most
  rows and is typically already written in AVAS's own terms — a count of pi
  orbitals over a named ring system, named shells on a named metal, lone pairs
  on named donor atoms. Taking only `nel`/`norb` off such a row and letting ORCA fill
  the window from the frontier discards that description, and the two are not the
  same space: a conjugated pi system requested by count alone comes back as one
  orbital from each of several irreps, not as the pi set. See rule D for the
  syntax (`type pz`, `center`, `tol`).

  Three things this does NOT change:

  - **AVAS realises a space; it does not ground one.** It builds whatever you
    name and never says what to name, so naming the orbitals yourself is still
    a judgement and takes `grounding_type: chemical_intuition` with an empty
    `grounded_in`. That is not an argument against using it there — it is the
    *preferred* way to express an uncited space, because the claim being made
    is then an orbital list rather than a number (see the fallback above).
    What must not happen is an AVAS-derived count being written down as though
    a source had stated it.
  - **It overwrites `nel`/`norb`**, so a cited `(n,o)` stops being an input and
    becomes a **check**: an active space arrived at independently from "which
    atoms, which orbital type" agreeing with the count a source states is real
    corroboration of the citation, and a disagreement is worth resolving at
    attempt 0 rather than through a wrong excitation energy six attempts later.
  - **It cannot reach diffuse orbitals.** The target AOs come from a *minimal*
    basis, which has no diffuse functions by construction, so a cited space with
    Rydberg components is rule G's problem, not AVAS's.

  Size the space before submitting: for `|A|` target AOs at most `|A|` occupied
  and `|A|` virtual orbitals carry weight, so the result is bounded by `2|A|` —
  enough to compute the CI dimension in advance rather than discovering it as a
  timeout.

  And name what the citation names, no more. The failure here is generous, not
  stingy: reaching for a heteroatom lone pair by targeting *both* in-plane p
  orbitals takes the sigma-framework partner with it, adding two electrons per
  heteroatom — uniformly, and in the same direction, on every molecule it was
  tried on. Read back the space AVAS derived before believing any of it.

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
  not pick `nel`/`norb` directly.** Both are ungrounded, but they are not
  equally auditable. "CAS(8,7) looked right for this chromophore" is a number
  with nothing behind it: a reader cannot check it, and a second attempt at the
  same molecule need not reproduce it. "The pi system spans these six atoms, so
  the target AOs are their perpendicular p orbitals" is a chemical claim that
  *produces* a number — and it is checkable in three ways a bare count is not:

  - Another run naming the same orbitals gets the same space; the choice is
    reproducible rather than remembered.
  - The derived `(n,o)` can be checked against ordinary electron counting. A
    conjugated ring should come back with its pi electron count; if AVAS
    returns something else, either the intent or the naming is wrong, and that
    is visible at attempt 0.
  - What was claimed is recorded as the AO list itself, so `expected_active_elements`
    and rule D's composition checks follow from it directly instead of being
    restated by hand.

  So for a molecule with no analogue, the honest starting space is the smallest
  one that carries the chemistry you can actually name — usually the valence pi
  system, or a bond's sigma/sigma\* pair for a dissociation. Record the target
  AO list, the derived `(n,o)`, and `tol` in the sidecar notes; the reasoning is
  the orbital list, not the number it produced. This stays
  `grounding_type: chemical_intuition` — deriving a space rigorously does not
  make it cited — but it is intuition that another chemist can audit rather than
  take on trust.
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

     The TRAH form is not exotic: rule C's own escalation switches `orbstep`
     to TRAH, so the agent reaches that output style *by following this
     policy*. The failure it causes is self-inflicted and quiet: a run that
     converged in a hundred-odd cycles and ran NEVPT2 to completion parses as
     failed, and the ladder then proposes escalating `orbstep` again rather
     than reading the result it already has.
   - Natural occupations when the `N(occ)` line is absent. TRAH also prints
     **no** `N(occ)=` line at all, which silently disables *every*
     occupation-based check in the ladder (rule E's boundaries, rule C's
     window, rule D's active-window lookup) — a converged run would then be
     judged on no occupation evidence whatsoever. The occupations are not
     missing, only that one summary line: `parsing` falls back to the
     `Determined orbital ranges:` block, which every orbstep prints
     (`Active   9 -   14 (   6 orbitals)`), and slices those MOs out of the
     LOEWDIN populations already parsed. That range is the right anchor
     precisely because it is **declared, not inferred** — filtering for
     occupations that merely *look* fractional would drop an active orbital
     pinned at exactly 2.0000 or 0.0000, which is the rule-D spectator case,
     and misalign the whole window.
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
correct. Run them in order — a failure at any level makes everything below it
unreadable, and there is no point diagnosing a state on a wavefunction that
should not exist.

**1. The total energy, against an HF value for the SAME system.** A CASSCF total
energy cannot exceed HF for the same orbitals, geometry and basis. A wide
state-average can sit marginally above; hartrees above is corruption. It travels
with clean banners and entirely plausible excitation energies, because an energy
*difference* cancels most of a wrong inactive block — a corrupt run can report a
residual of a few thousandths of an eV and be worthless. Nothing else catches
this.

  The comparison is only valid if the HF value is for the same **molecule,
  charge and multiplicity**. A stored HF from a different charge or spin state is
  not a gate in either direction: it will pass corrupt runs and fail sound ones,
  silently. Where the reference SCF was run on a different species than the
  CASSCF — which happens whenever a charge or multiplicity is corrected without
  regenerating the reference — regenerate it, or record that the gate was
  unavailable. Do not report the comparison.

**2. The ground-state CI weight.** A dominant configuration at weight ≈ 1.00 is
a single determinant: the active space is contributing nothing and the CASSCF is
Hartree–Fock with extra steps. No excitation energy from such a run means
anything, however plausible it looks. This catches what check 1 cannot — a
non-correlating space can sit comfortably *below* HF and still be doing no work,
and a calculation can carry the exactly requested space while its ground weight
sits at 0.99 against 0.86–0.88 for sound runs of the same molecule. Judge it
against that molecule's own healthy runs rather than an absolute threshold: the
signal is the outlier, not the number.

  This check reads the *weight* of the ground root's dominant configuration; it
  does not by itself confirm *which* configuration is dominant. A state-average
  wide enough can shift the lowest root's own leading configuration away from
  the chemically expected one — away from the closed-shell pattern for a
  closed-shell reference, for instance — while the weight and the total energy
  both still look unremarkable. Read the configuration string of root 0 itself
  whenever a "ground" state is being trusted as the zero point, not only its
  weight. And do not tabulate a value from a run that fails this check, even
  marked provisional — a number in a table outlives its caveat, gets copied or
  aggregated without the context that flagged it, and the honest record for a
  molecule that has not yet produced a correlating wavefunction is that: no
  usable result yet, not an asterisked energy.

**3. The realised active space, read back from the output — never the request.**
What was asked for and what ORCA built are different objects, and any flag that
reports the *window* is a claim, not a measurement. Under `! UseSym` the
per-irrep counts are printed (`Irrep A' ... #(active)=3`) and are worth comparing
against the intended distribution on **every** run, not only when something else
already looks wrong. Two consequences, both of which have cost jobs:

  - **Judge a change by the readback, not by whether an energy moved.** A change
    that improves the energy while destroying the space is a regression recorded
    as a cure. A change that leaves the energy flat can still be decisive. Set
    the acceptance condition on the readback *before* submitting: where that was
    done, near-identical energies read as a clean refutation, and where it was
    not, the same numbers read as an ambiguous result to interpret further.
  - **A matching count is not a matching space.** Per-irrep counts can come out
    exactly right on a space built from the wrong orbitals — see rule D — which
    is precisely why check 1 comes first.

  <a id="near-miss-bias"></a>

  **A near-miss on energy is not evidence the space was close to right, and
  the bias runs in a specific, measured direction: the wrong space has been
  found to produce the BETTER-looking number, repeatedly and in the same
  sense.** Tracked across a batch of runs whose per-irrep space was
  deliberately corrected and re-scored, every corrected case moved the error
  *away* from the reference relative to the deviating space it replaced — the
  deviating space's small, plausible-looking residual was not a partial
  success being refined, it was a coincidence, and the corrected space's
  larger residual was the honest number. This means an error already inside
  an acceptable band is not a reason to skip the space readback — if anything
  it is a reason to run it, since a run that looks fine on energy alone is
  exactly the population this pattern hides inside.

  With symmetry off, ORCA prints no per-irrep counts and the space **cannot** be
  read back at all. That is a real cost of dropping symmetry and belongs in the
  notes as one: a good agreement on a space nobody can verify is weaker evidence
  than it looks.

  **Normalize punctuation and character encoding, not just case, before
  comparing any structural label pulled from two different sources.** A
  per-irrep or per-state label copied from a reference or manifest and the same
  label as ORCA prints it can differ only in typographic versus ASCII
  punctuation — a curly quote against a straight one, for instance — invisible
  on inspection and untouched by lowercasing. Such a mismatch makes a correct
  space register as a deviation across every affected molecule at once, and a
  structural check that fails on encoding is worse than no check at all: the
  failure reads as evidence of a real problem and sends the diagnosis chasing
  something that isn't there.

**4. Indices and configuration positions are run-local.** An MO index, and a
position within a CI configuration string, mean something only inside the
orbital set that printed them. They do not transfer:

  - between the **guess** and the **converged CASSCF listing** — the latter is
    reordered by occupation, so a rotation derived from it moves orbitals nobody
    chose. Read indices for a `%scf rotate` from the output of the stage the
    rotation actually acts on;
  - between **two runs of the same molecule**, including two runs at the same
    active-space size. The same active-orbital position has been found carrying
    different orbital character in two cleanly converged solutions of one
    molecule;
  - between a **probe** and the run it probes, unless the probe was seeded from
    that run's own `.gbw`.

  So read composition; never infer character from an index. Where an orbital's
  identity is what the decision turns on — is this acceptor diffuse, is this
  orbital sigma or pi — the Löwdin decomposition of that run's own orbitals
  answers it and arithmetic on indices does not. Index arithmetic has been wrong
  more than once here, and in one case exactly backwards, with a plausible
  energy on the wrong assignment.

  **A gate written as a position range — "the dominant configuration must
  occupy position ≥ N" — is not safe even inside a single converged output.**
  Post-CASSCF natural-orbital reordering can seat a newly added orbital at a
  *lower* index than orbitals that were already present before it was added, so
  "position" and "was this the orbital just added" are not the same fact even
  within one run, let alone across two. Composition — Löwdin weight,
  diffuseness by exponent, shell character — is the only gate that survives
  reordering; a position-range acceptance test should be treated as unreliable
  on sight and replaced with one of those, not patched with a wider range.

Two smaller traps in the same spirit, because both look like readbacks and are
not:

- **`ROOT ... E=` lines appear in the orbital-optimisation log, not only in the
  final summary.** Pooling every such line puts iterates into the spectrum, and
  an iterate can look healthier than the converged root it belongs to — a
  below-HF number where the converged value is above it, which inverts check 1
  and can send a reseed to the wrong source. Restrict extraction to lines inside
  a `CAS-SCF STATES FOR BLOCK` section.
- **Searching for an error string is not testing for failure.** ORCA prints
  warnings that also appear in runs that went on to succeed, so the presence of
  a message says nothing about the outcome. Test for success directly —
  `ORCA TERMINATED NORMALLY` plus converged `CAS-SCF STATES FOR BLOCK` sections
  — and, where a workaround was applied, for the line confirming it engaged.

## Escalation ladder (apply top to bottom, first match wins)

**A. SLURM-level failure** (OOM, timeout, node failure)
→ Not a chemistry problem. Increase `--mem` or `--time` proportionally
  (e.g. +50%) and resubmit identically otherwise. Cap at 2 retries for
  this category before flagging `needs_review`.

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

**Manual 2.20.7 is the authoritative text for `rotate`, and it confirms this
directly**. It describes Rotate as
"a subblock of the SCF block that allows you to linearly transform pairs of MOs", and
names as a motivation wanting "to converge to a different electronic state **using the
orbitals of a previous calculation**" — i.e. rotating a prior run's converged orbitals
is a documented use, not a workaround. Details worth having from it, none of which
were available from the scraps in 2.6: **ORCA counts MOs from index 0**;
`{MO1, MO2}` is a shortcut for a 90-degree swap; 45 degrees gives a 50:50 mixture and
180 degrees a phase change; `Operator1`/`Operator2` select the spin set for UHF
(0 = spin-up, 1 = spin-down), while RHF and ROHF have a single set.

**Rotating a converged set is correct, not merely tolerated.** When `MOREAD` points
at a converged `.gbw`, the guess **is** that converged set and `rotate` rotates it.
The manual documents exactly this as the recommended two-step construction (3.13):
*"In a first step the valence active space orbitals are optimized in the framework
of SA-CASSCF... In a second step the relevant core or virtual orbitals are rotated
into the active space"*, with `! NoIter` plus `%scf rotate`. The real content of this
rule is that **no SCF intervenes** — the rotation lands directly on the orbitals read
in, and nothing re-converges them afterwards. Measured: the same rotation pairs
applied with `MOREAD` moved the intended orbitals, and applied to a fresh guess moved
different ones and landed in a different, worse solution. That is why "only from a
converged `.gbw`" above is a hard requirement rather than good practice.

**Under `! UseSym`, a rotation MUST stay within one irrep.** Orbitals are
symmetry-adapted and stored in per-irrep blocks; swapping across blocks
corrupts the assignment. Measured on a D2h case: all four swaps crossed irreps
(B1u↔Ag, Au↔B2u, B3g↔B3u), the CASSCF **converged normally**, and the total
energy came out **16.6 Eh ABOVE the corresponding HF energy** — variationally
impossible, and the only symptom until an energy was read.

The trap inside the trap: the run's per-irrep active-space counts came out
**exactly matching the target**, precisely *because* orbitals had been moved
between irrep blocks. A check written to confirm the space was correct
reported the corruption as a success. So a per-irrep count is NOT evidence
that a symmetry rotation worked; only an energy is.

It follows that a rotation cannot change the per-irrep *distribution* of the
active space at all — that distribution is fixed by which irreps the frontier
orbitals occupy, and within-irrep swaps only reorder inside each block. If the
space you want has a different irrep distribution than the frontier provides,
rotation is the wrong tool.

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

**This is also why an occupation-ordered guess tends to keep a
symmetry-degenerate pair of orbitals together, where an energy-ordered one does
not.** Orbitals degenerate by symmetry are, by construction, degenerate in
occupation as well, so ordering by occupation number leaves them adjacent at
the frontier. Ordering by orbital energy carries no such guarantee — two
components of one degenerate pair can sit at different orbital energies for
reasons unrelated to their symmetry relationship, and an energy-ordered guess
can then hand one component a place in the window while leaving its partner
outside it, with nothing about the guess itself announcing the split.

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
rule D alone.** A wanted space can need an orbital moved in from a different
irrep than the frontier provides, while the state-average that same calculation
needs can only be requested per irrep, which requires symmetry to stay on. Rule
D says a cross-irrep rotation corrupts silently the moment symmetry is active,
so it reads like a straight trade-off — the space or the state labels, pick one.
It is not: rotation is one specific tool for reordering orbitals, and it is not
the only one available. Reordering by occupation reaches across the whole
virtual manifold with no permutation at all, so it never touches the irrep
boundary rotation would have crossed, and it is generated under symmetry to
begin with rather than fed into it afterwards — which is exactly why it
combines with symmetry where AVAS cannot. Whenever two requirements in this
policy look mutually exclusive because every fix on hand happens to violate one
of them, check whether that is a property of the *goal* or just of the *tool*
being reached for first — a different tool aimed at the same goal can dissolve
a conflict that has no resolution within the one tool being used.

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
above forces a choice of `m_l`, which is defined in the *frame*, not the
molecule — so it is only correct if the perpendicular direction happens to lie
along the axis you named, and molecules in a set will not agree on that. ORCA
solves this itself: with `type pz` it takes **all three** p AOs on each named
centre and weights them "by the three components of the principal axis of
inertia with the largest moment ... masses are ignored and only the centers of
the desired target p AO are considered" (manual 3.13.7). So the pi direction is
derived from the geometry of the selected atoms:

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

This is shorter, needs no `shell`/`l`/`m_l` bookkeeping, and works for a
non-planar or curved pi system where "the molecular plane" is not defined at
all. Rotating the input geometry to make a hand-written `m_l` valid is a
detour around a feature that already exists — and while a rigid rotation is
energy-invariant and therefore safe, it is still a control being altered for
no reason.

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

**Where a pi (or other) space genuinely needs more orbitals than a minimal
basis provides, `orca_loc` orbital localization is the tool that reaches past
AVAS's ceiling, at the cost of needing composition read by hand rather than
size read off automatically.** The construction: start from an HF guess;
identify the target block's orbitals **by composition, not by an assumed axis
or irrep-column shortcut** (an irrep label does not reliably mark orbital
character — a core orbital can sit in the same irrep block as the valence
orbitals being targeted, so reading the `Irrep` column and taking "that irrep's
orbitals" without checking composition first can silently include a core
orbital); bring the identified orbitals adjacent with `! moread noiter` plus
`%scf rotate`, acting on a guess that has genuinely been inspected, the same
requirement rule D states elsewhere for any rotation; run `orca_loc` separately
on the occupied and virtual portions of that block to localize them; then feed
the localized `.gbw` into CASSCF. Because it works by rotation and
localization rather than by SVD against a fixed target-AO count, the space it
builds is sized by how many orbitals are asked for, not by how many minimal-
basis functions the target atoms happen to contribute — the tool to reach for
specifically when AVAS's `2|A|` ceiling is the obstacle, not a general
substitute for AVAS elsewhere.

<a id="avas-drift"></a>
## avas-drift

**AVAS DRIFT: the space is built correctly and then lost during optimisation.
Measured across several molecules, and cured in every case it was applied
to.** This is the dominant failure of AVAS in practice, and it is invisible to
every energy-based check.

The shape: AVAS derives the intended space — P-matrix eigenvalues separating by two
orders of magnitude, and the derived `(nel,norb)` matching the citation unaided — hands
it to CASSCF, and the orbital optimiser then rotates one active orbital out and pulls a
different one in. The converged space is not the space that was constructed.

The drift has taken more than one shape across the cases it's been seen in: a
targeted pi orbital replaced outright by a heteroatom lone pair; a targeted
p-type orbital collapsing to essentially zero weight on the atom it was meant
to represent, with an s- or d-type contaminant taking its place instead; and,
in the most severe case observed, two orbitals lost from a single pi space at
once, with both displaced pi orbitals found sitting inactive just below the
window — which is where to look to confirm an exchange rather than merely a
contamination.

**Why it is dangerous rather than merely annoying.** The drifted wavefunctions
are *healthy* — comfortably below HF, with a plausible CI weight. What changes
is **which state you compute**: in the lone-pair case, the excitation starts
from the recruited lone pair instead of the intended pi system, so the
computed state's character is wrong even though nothing else about the run's
own diagnostics says so. Only reading the AO composition of each converged
active orbital catches it. **Read `LOEWDIN REDUCED ACTIVE MOs` on every AVAS
run**, and check that every active orbital still carries the character the
space was built from.

**The drift is chemically motivated, not numerical noise.** The optimiser
minimises the state-averaged energy, so an orbital that correlates better for
the states being averaged gets pulled in. In the lone-pair case observed, the
recruited orbital was exactly what a *different* spec on that same molecule
deliberately puts in its own active space — which is why the drift is hard to
suppress and recurs specifically on heteroatom rings.

**The cure, measured and effective in every case it was tried:**
`orbstep SuperCI` + `switchstep DIIS` + `ShiftUp 2.0` + `ShiftDn 2.0`, the
combination manual 3.13 pairs with level shifts. In every case the ground
state also got substantially deeper under the cure, so this is not a trade of
accuracy for stability — the cured solution is a genuinely better minimum, not
just a different one. In the sharpest case observed, the drifted run's
reported target and the cured run's target differed by far more than any
plausible reassignment could explain, on the identical `nel`/`norb`, with the
cured ground state substantially lower — variationally impossible unless the
two runs had found different solutions, which is itself independent evidence
that a space had been lost.

**Run both multiplicities in ONE job when a triplet is the target.** A triplet-only block
reports gaps from its own lowest triplet rather than excitations from the singlet ground,
and its lowest root sits above the closed-shell HF by construction, so the HF gate becomes
*inapplicable* rather than failed. Joining the blocks restores both, and — the reason that
matters most — it puts singlet and triplet in **one orbital set**, which is what makes a
configuration comparison between them legitimate at all. On one molecule, matching a
triplet root against a *sibling run's* singlet CI string selected a different root than
matching it within its own job did. The two runs were the same molecule at the same active
space, both cleanly converged, and their singlet was demonstrably the same state by
polarisation and oscillator strength — but its CI string differed between the two runs,
because the NOON ordering had exchanged two orbitals. A textbook instance of readback 4.

**The mechanism is NOT understood, and this must not be overstated.** ORCA prints the
subspace separations `Ext-Act` and `Act-Int` every iteration, and manual 3.13 says they
should be positive and above 0.2 Eh, which "will help the program to preserve your
active space composition throughout the iterations". Every drifted run observed showed
them **negative**, so they are a real *correlate*. But **every cured run's converged
separations stayed negative too, while the space held anyway** — so making them positive
is not what fixes it. Multiple refutations, none of them ambiguous. Use the remedy; do not
repeat the explanation.

**One arm of the mechanism IS now settled, by a run that failed.** The shift alone, with
no converger change, was run on one of the drifted cases: `ShiftUp/ShiftDn 2.0` under the
**default SuperCI_PT**, everything else identical. It did not merely fail to hold the
space — it **did not converge at all**, exhausting `maxiter 500` and ending on ORCA's own
`This wavefunction IS NOT FULLY CONVERGED`. So the shift is **not sufficient**, and the
converger change is doing real work rather than riding along. What remains untested, and
is still the run that would finish the job, is `orbstep SuperCI / switchstep DIIS` with
**no** shift.

**`ActConstraints` corroborates the diagnosis from an independent direction, and still
returns no number** — its abort is a **yes** to "did this space drift?", reached without
reading a single Löwdin population. Useful as a second opinion on the diagnosis; never
as a repair. See the fuller treatment under rule D below.

**Two keyword traps found the expensive way.** `ShiftUp`/`ShiftDn` are **discouraged
under the default SuperCI_PT** — manual 3.13 says level shifts there are "not needed
and highly discouraged", and a first attempt that set the shift while leaving the
default converger left the separations unchanged and tested nothing. And ORCA prints,
where the manual does not say so completely: **`Note: SuperCI(PT) will ignore FreezeIE,
FreezeAct and FreezeGrad.`** So the whole `Freeze*` family is inert under the default
converger — a job using them there measures nothing.

**Do not sweep this across molecules.** It is a per-molecule remedy with a per-molecule
acceptance: all active orbitals must still carry the declared character, the ground must
stay below HF, and the target state must still be identified by composition,
polarisation or degeneracy. A cured space can still put the wanted state outside the
window — one cured case came back with its space correct and its only excited root
polarised along the wrong axis against the reference's stated symmetry, which is a
mis-pairing to refuse, not an accuracy failure to record.

**Check the space survived the optimisation, not just that it was built.** An
SVD of the orbital overlaps after CASSCF answers a different question from
whether AVAS chose well: singular values close to 1.0 mean the active space is
essentially the one AVAS handed over, and values well below mean the optimiser
moved somewhere else.

**Run this check on every AVAS-seeded convergence, unconditionally — the same
standing as rule D's composition check, and for the same reason.** Drift
produces a wavefunction that looks entirely healthy from every other signal
(below HF, plausible CI weight, clean banner), which is exactly why it went
undetected across several molecules until read back by hand well after the
fact. Doing the SVD only "when
something else already looks wrong" misses it by construction, because
nothing else does look wrong. Run it immediately after parsing, before the
energy or CI weight is trusted for anything.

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
as computed values that are too high. A computed value *below* the reference, or
one that gets worse as the space improves, is not a sizing problem and will not
be fixed by adding orbitals. Diagnose it separately rather than folding it into
a class average, where it cancels against the positive errors and hides both.

**Check the state pairing before the chemistry.** A negative error of whole eV
is far more often a mis-paired state than a bad space — the calculation computed
a real state the reference does not list, and scoring handed it the reference's
lowest entry anyway. It is the cheaper hypothesis and it is settled by reading
the dominant CI configuration of both, so test it first; see the scoring section
for the full form.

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
occupations, which no active-space keyword reaches — and on one molecule three
different guesses gave either an abort or the *same* wrong solution, which is
what establishes that the guess ordering is not the variable. Building the space
by naming its atoms and orbital type instead of by taking a window has repaired
this every time it has been tried, moving the ground from hartrees above HF to
tens of mEh below and deriving the intended `(n,o)` unaided in each case. Two
caveats travel with it, both stated above and both real: the derived count is a
*result* to be read back rather than assumed, and symmetry has to be given up,
so whatever state selection `! UseSym` was buying must be replaced by
identification.

Three things travel with it, all from the manual or measured:

- **"AVAS overwrites the number of active orbitals and electrons in the
  `%casscf` block!"** `nel`/`norb` become *outputs*. That is useful — a space
  AVAS derives independently is a genuine check on a cited one — but any
  reasoning that assumes the requested values survived is wrong.
- The selection threshold (singular value > 0.4 by default) decides what is
  taken; a different threshold is a different space.
- **AVAS cannot be combined with symmetry.** ORCA refuses outright: *"AVAS
  cannot be used with point-group symmetry at the moment. Sorry!"* Chaining does
  not rescue it: AVAS orbitals fed into a later `UseSym` run are discarded and
  the space re-derived from the frontier. **The mechanism matters, because it
  says what does work.** ORCA warns that symmetry is requested but the input
  `.gbw` was not written with it, then falls back to `GuessMode=FMatrix`, which
  builds an effective Fockian from the guess density and *diagonalises* it in
  the symmetry-adapted basis — which necessarily reorders by orbital energy and
  throws the prepared ordering away.

  So the requirement is not "no symmetry"; it is that **the orbitals fed in must
  themselves have been generated under symmetry**.

  <a id="avas-symmetry-chain"></a>
  **`GuessMode = CMatrix` was the one configuration that could have rescued the
  chain, and it was tested: it does not.** Feeding a fully characterised AVAS
  space into a `! UseSym` run with `GuessMode CMatrix` set returned a **rebuilt**
  space, with the ground rising from below HF to *above* it and both low roots at
  CI weight 1.000 (single determinants). Since CASSCF is variational, an
  optimisation starting from the source space could not have raised the energy
  above HF — so the starting point was not that space. ORCA raised no symmetry
  complaint and assigned irreps cleanly, so this is a verdict on the guess mode
  itself, not on the separate symmetry-adaptation obstacle. **The route is
  closed.**

  Natural orbitals can be generated under symmetry (AVAS cannot), which is why the
  two-stage form above is the route to a per-irrep active space and AVAS is not.

**The initial guess is one of the levers available here, and it is a
PER-CALCULATION fact.** A CASSCF job runs no separate SCF (see the `MOREAD` note
above), so the orbitals read in are what the optimiser starts from and a bad
guess is never repaired internally. Switching between an **energy-ordered** set
(HF `.gbw`) and an **occupation-ordered** one (MP2 natural orbitals) has repaired
wrong per-irrep distributions, grounds above HF, non-correlating spaces at CI
weight 1.00, and states that could not form.

<a id="guess-swap-base-rate"></a>
## guess-swap-base-rate

**But measure the base rate before treating this as the default first move —
it is not the reliable fix a single striking success can make it look like.**
Tracked systematically across a batch of same-type deviations, the guess swap
moved the per-irrep distribution in roughly one case in nine: most of the rest
showed no movement at all (the distribution came back identical, meaning the
guess was never the variable for that space), and a further fraction aborted
outright under the swapped guess. One spectacular repair earlier can make the
swap look like the general answer to a per-irrep deviation — measured against
a tracked set, it is not. Treat a single success as evidence about that one
calculation, not as license to reach for the swap by reflex on the next one;
confirm the readback moved before crediting the guess, and where a tracked
batch shows most swaps doing nothing, that is itself the signal to stop
reaching for this lever and go to naming the orbitals directly instead.

Three rules bound it, each learned the expensive way:

- **It is not a molecule-level preference.** Two calculations on the same
  molecule differing only in which states they average over have wanted
  *opposite* guesses; and the identical swap has repaired one calculation while
  doing nothing at all to its sibling. Never promote a guess that worked into a
  property of the molecule — re-derive it per calculation from that
  calculation's own readback.
- **Acceptance is the realised space, not the energy.** Neither ordering is
  guaranteed to give a sound energy *and* the wanted space, and they can differ
  on which they give: one ordering landing the intended space while sitting
  hartrees above HF, the other landing a sound energy on the wrong space. A swap
  judged on energy alone has been recorded as a cure while it was destroying the
  space it was meant to protect.
- **Under `! UseSym` it is the ONLY lever on the per-irrep distribution.** A
  within-irrep rotation cannot change per-irrep counts, and a cross-irrep one
  corrupts silently. So where the realised distribution is wrong by an orbital
  and symmetry has to stay on, the guess is not the first thing to try — it is
  the only thing, and if it does not move the distribution the space has to be
  built by naming orbitals instead.

And when both orderings are spent and the space is still wrong, **stop
swapping.** Two failures is evidence that the guess ordering is not the
variable; a third substitution is the same lever a third time. The next move is
to name the orbitals (AVAS) or to generate them under symmetry (natural
orbitals), not another guess.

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
(a wide state-average can sit marginally above; 16 Eh above is not that). It
is one comparison, it needs no reference data, and it is the only thing that
caught the corruption above — the convergence banner, the occupation numbers
and the per-irrep counts all looked correct.

**Which converged `.gbw` to rotate from: best, not just latest.** A molecule
can converge to genuinely different electronic states across attempts —
state-averaging or an intruder state locking onto the wrong root, not a
numerical failure. Chaining a rotation off whichever attempt
merely finished *most recently* propagates forward whatever state that
attempt happened to land in, even when an earlier attempt at the same
active-space size had already converged to a better (lower-energy) minimum.
`state.json` tracks `best_converged_gbw`/`best_converged_energy` — the
lowest ground energy seen among converged attempts **at the current active
space size** — separately from `last_converged_gbw`, and a rotation should
prefer the best one when both exist. This comparison is scoped to a fixed
active-space size on purpose and resets whenever the space resizes: a larger
active space is essentially always lower by the variational principle
regardless of solution quality, so "lower energy" only means "found a
better minimum" when comparing attempts of the same size.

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

**D, systematic composition check — runs on every clean convergence, not
just when something else already looks wrong.** Every occupation-based test
in this ladder (the boundary check in E, the "pinned spectator" half of D
above) only looks at an orbital that's already suspicious by its NOON —
sitting near 0, near 2, or right at the window edge. That misses a real
failure mode: an orbital can carry perfectly ordinary mid-window occupation
(genuine multireference weight, invisible to any occupation test) while
still being built from an atom that has no business in the active space,
because the initial guess or a `MOREAD` pulled in a spurious orbital that
happened to mix in and correlate. The shape of it: a converged, clean-looking
orbital sits at an unremarkable mid-window occupation while most of its Löwdin
weight is on hydrogens, inside a space whose entire rationale is heavy-atom
σ/π/n orbitals. Nothing about the occupation is anomalous, so no
occupation-based check in this ladder can catch it; only reading what atom the
orbital is actually built from does.

→ For every active orbital, sum its **total Löwdin weight** and ask what
fraction sits on `state.expected_active_elements` — a sidecar field naming
the atoms the space is declared to be built from (e.g. `["C", "O"]` for a
carbonyl n→π* space, `["Sc", "F"]` for ScF). Below
`config.MIN_EXPECTED_ELEMENT_WEIGHT_PCT` (**50%**, `find_weight_mismatch`) the orbital is built more
from undeclared atoms than declared ones. Rotate it out for a same-side
candidate (occupied-like for an over-occupied mismatch, virtual-like for an
under-occupied one) carrying an expected element from just outside the
window — same mechanics as the rotation above, restarting from the last
converged `.gbw`. One swap per attempt, and checked *after* E's
boundary/root-count sub-checks (fix size before identity).

Element, not AO shell: `s`/`p`/`d` alone cannot tell an H-centered orbital
from a C-centered one. And **summed** weight, not the single largest Löwdin
row — that distinction is the whole reliability of the check:

| | largest single row | total weight |
|---|---|---|
| real H-contaminated carbonyl orbital | `H s` (36%, over another H at 32%) | **32%** declared → flagged |
| aromatic π orbital delocalized over several equivalent ring carbons | dominant atom decided by negligible noise | declared character dominates overwhelmingly → clean |

The 50% floor is deliberately permissive — anything with majority declared
character passes, so a legitimately polarized or partly delocalized orbital
is safe, and only an orbital built mostly from atoms the space was never
meant to include trips it. The real case sits at 32%, well clear. It needs
only `expected_active_elements`, which is **required and already set on
every sidecar**, so it fires on every molecule with nothing to backfill.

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

<a id="shell-floor"></a>
## shell-floor

**The floor is 30%, not 50%, because of sp hybridization.** A Löwdin
decomposition splits an sp hybrid ~50/50 s:p, so at a 50% floor every σ
bonding orbital in a linear sp system sits *exactly on* the threshold and a
few points of ordinary numerical scatter decides whether it gets flagged —
a coin-flip false positive on a perfectly legitimate orbital, and sp systems
are common. The separation actually needed is between an
sp hybrid (~50% p) and the s-dominated contaminant the check exists to catch
(~12% p). 30% sits between them with ~20 points of margin on each side:

| orbital | p-character | verdict |
|---|---|---|
| s-dominated contaminant | ~12% | flagged |
| sp hybrid σ | ~50% | safe |
| sp² | ~67% | safe |
| pure π | ~96% | safe |

**Prefer the irrep when symmetry is available.** This entire test is a way of
inferring sigma-vs-pi character from Loewdin weights, and a point group states
it outright: in Cs the out-of-plane pi orbitals are a" and everything sigma-like
is a', and the equivalent separation holds in C2v and D2h. With `! UseSym` the
`Irrep` column in `ORBITAL ENERGIES` gives each orbital's symmetry directly, so
a pi space is defined by its irrep rather than by a p-character percentage —
no threshold, no hybridisation ambiguity, and no orbital sitting exactly on the
boundary. Use the weight-based floor below only when the molecule has no usable
symmetry (C1), or when the space deliberately mixes irreps.

**Known limitation of the weight-based form:** a genuine s-type lone pair (~10%
p) in a strongly p-dominant space is flagged too, and it is legitimate —
exactly the "minority-role orbital is a design feature, not corruption" case
this policy warns about elsewhere. Symmetry removes this failure mode outright:
a lone pair is a' in a planar molecule, so a space declared as the a" pi system
never contains it and the check has nothing to fire on. The 70% space bar filters the common mixed spaces (a
carbonyl σ/π/n space pools to ~60% p and never qualifies), but a large π
space carrying one n orbital can clear it. Treat a shell flag on a
lone-pair-like orbital as a **hypothesis to check, not a verdict** — same
standing as rule E's occupied-side expansion — and revert if the rotation
makes things worse.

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

<a id="leave-one-out"></a>
## leave-one-out

**Bonding cannot use one global distance.** A 1.9 Å cutoff does not recognise
Cu–Cl or Zn–S (both ≈ 2.07 Å) or Al–C (≈ 1.96 Å). In a diatomic that is fatal —
the core collapses to a single atom and the bonding partner's own orbitals read
as remote — and it is wrong for any heavier element pair. Radii scale with the
elements involved, so the test has to as well; a per-element rule still
correctly refuses two carbons para across a benzene ring at 2.79 Å. An orbital drawing under half its
weight from that neighbourhood is a spectator that drifted in, and the
replacement is the nearest genuine participant — rotating it in to test
whether it actually correlates.

**Leave-one-out is what makes this work**, and it was not obvious: pooling
over the whole space, a real spectator clears the core threshold on its own
weight (measured — a methyl carbon 4.3 Å off the chromophore carried 18.4%
of pooled weight against a 5% bar), lands in the core, and renders
everything trivially allowed. Excluding the orbital under test drops that
same atom to 0% and the check fires correctly.

**Element alone has two blind spots.** It can tell an H-centered orbital
from a C-centered one, but not a same-element orbital with the wrong
*character* (a σ-type C 2s orbital sitting in a space declared pure π), and
not a same-element orbital on the wrong *specific atom* (a spectator methyl
carbon standing in for the conjugated ring carbon it's meant to represent —
indistinguishable from the right carbon by element alone when a molecule
has several atoms of that element). Two **optional** sidecar fields close
each gap, same degrade-gracefully behavior as an unset `metal_center` —
neither is required the way `expected_active_elements` is, and leaving
either empty just skips that one dimension of the check:

- `expected_active_shells` — AO shell types (`s`/`p`/`d`/`f`, not
  `px`/`py`/`pz`) the space's orbitals should carry, e.g. `["p"]` for a
  pure-π conjugated system. **Largely superseded where symmetry is available**:
  this field exists because element weight cannot see angular character, and an
  irrep says it exactly. Set `irreps` in the run (which turns on `! UseSym`) and
  a π space is defined by being the out-of-plane irrep rather than by an AO
  shell label. Keep this field for C1 molecules, where no irrep distinguishes
  anything.
- `expected_active_atoms` — 0-indexed atom numbers (ORCA's own LOEWDIN
  numbering, matching the `.xyz` file's atom order) the space's orbitals
  should be built from.

Like `expected_active_elements`, neither is inferred by majority vote over
the space's own orbitals — a deliberately minority-role orbital (one σ
lone pair among several π orbitals, or the one atom that's genuinely
different from its symmetry-equivalent neighbors) is legitimate, not
evidence of corruption. Set them only when the sizing rationale actually
pins down shell type or specific atoms; most spaces won't have that level
of precision stated, and that's fine — the weight-based check above runs
regardless, on required data.

These two are a **second pass**, tried only when the weight-based check
finds nothing. Their value is catching a shell- or atom-level problem in an
orbital whose overall element weight is fine — e.g. a space that is 100%
carbon by element but has a σ orbital where a π one belongs. Left unset
(as most sidecars leave it) that second pass simply finds
nothing, which costs nothing: the check that matters has already run.

**`expected_active_atoms` has a delocalization trap — read this before
setting it.** All three dimensions are derived from a *single dominant* Löwdin
row per orbital. For a localized orbital that is meaningful: a spurious H-1s
spectator is genuinely ~68% one hydrogen, the case the check was built for. For
a **delocalized** orbital it is not — a pi orbital spread over six equivalent
ring carbons at ~16.5% each has its "dominant atom" decided by which one landed
a few tenths of a percent higher. Verified: the assigned atom varies arbitrarily
per MO, and declaring a *subset* of a conjugated system makes the check flag a
perfectly good pi orbital and rotate it out. Element and shell are immune —
every row is the same element and the same shell, so the dominant pick does not
matter; only the atom dimension is sensitive.

The sensitivity is a symmetry problem in disguise: atoms equivalent *by
symmetry* have no "dominant" one, which is why noise decides it. With
`! UseSym` the orbital carries a well-defined irrep while its dominant atom
stays meaningless, so **the irrep is the thing to check and the atom is not.**

So: declare every atom the orbitals are genuinely delocalized over or none at
all, never a subset; prefer leaving it empty for delocalized pi systems, where
element and shell already pin the space down and this carries the whole
false-positive risk. Its real value is the localized case — telling a spectator
substituent atom from the chromophore atom it stands in for.

**E. CASSCF converges cleanly, but the requested space — orbitals or roots —
is clipping correlation**

<a id="rule-e-band-test"></a>

The band test this rule used to describe — orbitals at roughly 0.02–0.05 or
1.95–1.98 *just outside* the `norb` window — was **removed as anti-correlated
with the truth**. An edge orbital at 1.97 is barely
correlating, which means the window already reached the end of the correlated
manifold; the band fired only where expanding proved harmful. The implemented
test looks at the extremes of the space *by value*, scanning every active
orbital: the **most**-occupied one below `EDGE_OCCUPIED_MIN` (1.95), or the
**least**-occupied one above `EDGE_VIRTUAL_MAX` (0.05).

This reads `max(noons)`/`min(noons)` rather than `noons[0]`/`noons[-1]`.
Those are identical whenever ORCA's energy ordering is monotonic in
occupation (verified equivalent across every ordered case, and over 20 000
randomized spaces the value form never fires where the positional form
didn't — `max >= noons[0]` and `min <= noons[-1]`, so it can only ever be
more conservative). Where the ordering isn't monotonic, the positional form
is simply wrong: on `[1.60, 1.97, 0.01, 0.30]` it fires on *both* sides even
though the space is saturated at 1.97/0.01.

**It is deliberately not a per-orbital test.** These thresholds delimit the
*correlated* range, so "is any active orbital correlated?" is true of every
healthy space by construction — most orbitals of a converged space fall inside
these bounds and are genuinely multireference. Testing each orbital
individually would expand every
molecule on every attempt until its budget ran out. Only the manifold's
edges carry the "correlation is being clipped" signal.

**The occupied-side half of that is unreliable — and is now enforced in code.**
A low most-occupied NOON means that orbital is strongly correlated — it does
*not* follow that another correlating orbital sits below it, and often the
opposite:
you are at the bottom of the manifold with inert σ beneath. CASSCF cannot
distinguish the two, because every inactive orbital is pinned at exactly 2.0
by construction, so the signal this test needs is absent from the output.
Measured over one sweep, the occupied-side branch returned an inert orbital
(≥1.991) every time it fired, each costing an attempt and a manual revert. The virtual side is sound: virtuals
run upward in a continuum, so "there is more above" is a safe inference, and
both virtual-side expansions were productive. An occupied-side expansion records the space it expanded from
(`state.pending_occupied_expansion`) and is settled on the very next
attempt: if the space comes back holding an orbital at or above
`INERT_AFTER_EXPANSION_NOON` (**1.99**), the added orbital is a passenger,
the expansion is undone, and `occupied_expansion_exhausted` suppresses the
occupied side of rule E for that molecule from then on — the direction has
been answered and retrying it only burns attempts. The verdict is evaluated
*before* rule E can fire again, so a useless expansion cannot chain into
another one. A productive expansion (added orbital genuinely correlating)
is kept and the hypothesis simply cleared.

The virtual side is untouched by any of this and stays live.

Note the cost honestly: a false occupied-side fire now spends **two**
attempts (the expansion and its revert) where before it spent one and left
a padded space behind. What is bought is that the molecule ends at the
active space actually believed correct, and that the direction is never
retried across later cycles.
→ The active space is too small. Expand `norb` (and `nel` if the added
  orbital is occupied) by including that orbital, and resubmit from the
  converged `.gbw` of this attempt. Increase active space by the minimum
  needed (usually +1 orbital) — don't jump straight to a much larger space.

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

1. **An unbalanced state-average.** ORCA weights the multiplicity *blocks*
   equally by default, and roots inside a block share that block's weight
   (manual 3.13: "the program by default chooses equal weights for the
   multiplicity blocks. Roots within a given block have equal weight"). So
   unequal `nroots` in the blocks carrying the two components gives their roots
   unequal weight — 1+2 is weighted 0.50/0.25/0.25, not a third each — and
   splits them. Matching the counts is one variable and one job.

   (Corrected 2026-08-24. This previously read "ORCA weights roots equally
   *across* blocks", which is the opposite of what the manual states. The error
   is invisible on balanced blocks and decisive on unbalanced ones — under the
   old reading a 1+2 split would already weight the two components equally and
   matching counts would be unnecessary, so the wrong mechanism happened to sit
   under a correct conclusion.)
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
is the configuration.** Where a source states a convention for such a system it
takes the **complete** set of states the open shell generates, equally weighted,
rather than selecting a subset by irrep. `code/literature_check.py` recomputes
this against whatever database is in use and reports any entry that does select
by irrep, so the claim is checkable rather than inherited — but do not expect it
to come out differently, because irrep selection would require coordinating
counts across subgroup irreps (below) and completeness avoids that problem
instead of managing it.

So for these systems do not ask "how many roots"; ask what the configuration
generates and take all of it. d^n in five metal d orbitals, f^n in seven f
orbitals: the multiplicity-resolved counts follow combinatorially and are what
a citation should be quoting. A partial manifold is the error to avoid, and the
size of the complete one is not negotiable — an open f shell generates hundreds
of roots across its multiplicities, and that is correct, not excess.

This also disposes of the symmetry complication rather than solving it. Because
orbitals and states are handled only in D2h and its subgroups, and D2h is
abelian — all eight irreps one-dimensional — a manifold that is degenerate in
the true group cannot be represented as one irrep and is spread across several.
Selecting by irrep would therefore require coordinating counts across blocks
using the correlation table and the orientation ORCA happened to choose. The
literature convention sidesteps this entirely: take every state of the
multiplicity and every component is included by construction, however D2h
splits them. **Do not use irrep selection on a system with a genuinely
degenerate manifold.**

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

**Bound the state-average, and SPLIT rather than widen past the bound.** This
sub-check has no upper bound as written, and following it mechanically drives
molecules to 13-18 roots. A wide state-average is not free: the orbitals become
a compromise across every state in it. Where the same states are computed under
a narrow and a wide window, the narrow one is closer to reference more often
than not — a modest effect per state, a few hundredths of an eV in the median,
but a consistent one, and it is free.

**Two different things look like "more roots" and only one is harmful.**

- *Averaging over near-degenerate states is required.* Truncating a multiplet
  mid-way biases every state in it — the same argument that motivates padding
  `nroots` at sizing time. A dense d- or f-manifold must be averaged whole.
- *Averaging over well-separated states dilutes*, because the orbitals are then
  a compromise across states that have no reason to share them.

So the question is never "how many roots is too many" but **"are these states
degenerate with each other?"** Keep a degenerate group together whatever its
size; do not pool groups that are well separated.

**Re-derive before trusting, and after every database change.** The figures
below are read off `literature.csv`, which grows — so they go stale silently,
with the policy still asserting them and nothing complaining.

```
python code/literature_check.py
```

recomputes the per-class distribution and the degenerate-irrep convention,
compares them against what this file claims, and exits non-zero on drift. Run
it after adding rows to `literature.csv`, and before quoting any of these
numbers in a writeup. It is a report, not a gate: a handful of new rows can move
a median without the rule being wrong, because **the rule is about degeneracy,
not about a count.** Read the rule before changing the number.

<a id="nroots-bound-figures"></a>

**Get the bound from `literature.csv`, not from a constant.** The right number
is a property of the system, and a value that suits a closed-shell organic is
wrong for a metal by a large factor. `propose()` already prints
`nroots_per_mult` for the candidate rows; read it for the entries you cite in
`grounded_in` and for comparable systems (same `metal_center`, similar
`d_electron_count`), and let their range set the ceiling. Sanity figures from
the database as it stands — recompute rather than trusting these, the file
grows:

```
python - <<'EOF'
import csv, re, statistics, collections
rows = list(csv.DictReader(open("database/literature.csv")))
def roots(r):
    n = [int(x) for x in re.findall(r"\d+", r.get("nroots_per_mult", "") or "")]
    return sum(n) if n else None
g = collections.defaultdict(list)
for r in rows:
    t = roots(r)
    if t and t <= 200:                      # drop prose-parse artifacts
        g[(r.get("metal_center") or "none").strip()].append(t)
for k, v in sorted(g.items(), key=lambda kv: -len(kv[1]))[:12]:
    v = sorted(v)
    print(f"{k:8s} n={len(v):4d} median={statistics.median(v):5.0f} p75={v[int(.75*len(v))-1]}")
EOF
```

At the time of writing that gives a median of ~6 total roots for systems with
no metal centre (p75 10), ~25 for a transition metal (p75 45), and ~21 for the
f-block, whose tail runs much further, since an open-f-shell entry taking a
complete manifold state-averages over hundreds of roots. A metal wants
several times an organic's roots, and that is physics, not slack.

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
an augmented basis it frequently begins *at the LUMO*, with the diffuse orbitals
interleaved among — or entirely below — the valence virtuals. Then a frontier
window of the usual size fills with diffuse orbitals and contains **no valence
virtual at all**, and the failure inverts: the Rydberg acceptor is present, and
it is the ordinary valence excitation that cannot form, because there is nothing
for it to be excited into. The symptom is a whole block of computed states
arriving far too high, valence and Rydberg alike, on a space that looks correctly
sized and contains obvious diffuse character.

<a id="diffuse-manifold-position"></a>

**Both happen, and they separate before you have to choose.** Where the probe
below has been run from a *sound valence* solution, the manifold has usually
begun right at `hi+1` — the valence window stopping close to where the diffuse
one starts — but not invariably: it has also been found starting one orbital
further out, with `hi+1` itself confirmed still valence by the same probe. So
treat `hi+1` as the place to check first, not as a boundary to assume; the
probe below is what actually locates it; a fixed offset is not a substitute for
running it. The inverted case is not a differently ordered manifold; it is what
a window looks like when it was placed at the frontier of an energy-ordered
guess in an augmented basis, so it is a **window** fault, not a manifold fact.
The tell is the ground state: a window full of diffuse orbitals has nothing to
correlate and comes back at CI weight ≈ 1.00 (readback 2), while a valence
window that merely stops short correlates normally and is simply missing the
acceptor. Read the ground weight first and the two cases separate at no cost.

So the two failures are opposites and need opposite corrections:

- orbitals ordered by **occupation** (correlated natural orbitals) push a Rydberg
  acceptor to the very bottom of the virtual list, because it carries almost no
  ground-state occupation. The window then holds valence virtuals and no
  acceptor;
- orbitals ordered by **energy** (SCF) in an augmented basis pull the diffuse
  manifold up to the frontier. The window then holds acceptors and no valence
  virtual.

Neither ordering is right for a space that must carry both kinds of state. Check
which case you are in before choosing — score the virtuals in the window for
diffuseness and count how many of **each** kind the window actually holds. A
window with zero of either is the diagnosis, whichever kind is missing.

This is also why rule G says to **extend** `norb` to swallow the acceptors rather
than to re-place the window: the acceptors must be added *to* a valence space,
not substituted for its virtuals. Where the diffuse orbitals sit between the
valence occupied and the valence virtual, no contiguous window can hold both, and
the space has to be built by naming orbitals rather than by taking a range.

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
otherwise be circular — reaching for diffuse orbitals only on the molecules
already known to need them is not a procedure, it is a lookup, and it cannot be
applied to a molecule nobody has characterised yet. Run the probe on every
molecule; a molecule with no low-lying Rydberg states returns none, which is the
correct answer and costs one cheap job. (Which states to compute is in any case
a control rather than an answer — see "Answers versus controls".)

**Use MCRPA to identify, never to answer.** Its own excitation energies run
systematically **~+0.5 eV high** because it is CASSCF linear response with no
dynamic correlation. Reporting those beside SC-NEVPT2 valence numbers mixes
levels of theory. Put the identified orbitals into the active space and run
ordinary SA-CASSCF + NEVPT2 instead, which brings a Rydberg state back onto
the same footing as the valence ones reported beside it.

Also note MCRPA from a singlet reference returns **singlets only** — every
root came back `1A`. It gives no ordering for a triplet block.

**MCRPA reports no irreps, and `! UseSym` does not change that.** The
documented `%mcrpa` option list (manual 5.8, the settings table) has no
symmetry or irrep keyword at all, and the behaviour was checked rather than
assumed: rerunning with `! UseSym` on — with the CASSCF block confirming
symmetry was active by printing `IRREP= A'` — still produced states labelled
`1A`, byte-identical to the symmetry-free run. Two of three test molecules
additionally aborted outright. So never plan on irrep-resolved MCRPA output;
if an irrep is needed for a state or an acceptor, it has to come from
somewhere else.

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
  are not known individually in advance — MCRPA names them, but a state's
  acceptor may be any of several nearby virtuals, and adding a subset leaves the
  state unable to form. Adding the whole neighbourhood is what makes it reliable.

  **If you recalibrate this, count only blocks that have Rydberg states to
  find.** A block whose molecule simply has no low-lying Rydberg states reports
  zero — correctly — and is indistinguishable from a block that failed to
  produce one. Scoring every finished run pools the two, which flattens the
  trend and makes the threshold look like a coin flip at counts where it is
  actually working. Distinguishing "found nothing" from "there was nothing to
  find" is the whole content of the calibration, and it requires knowing which
  molecules have such states — so it is an after-the-fact scoring step, never
  something to consult while deciding.

  **Never trade the orbital count away for cost.** The ≥ 5 threshold is a
  chemistry finding — below it the state does not form — so a space trimmed to
  make a job cheaper does not produce a worse number, it produces no number.
  If the resulting CI dimension is large, raise the resources: a job needing
  hours and tens of GB is an ordinary job, not an impossible one. Record
  "reduced coverage" only when the space is unaffordable **at the cluster's own
  limits**, and state the dimension, the resources tried and the limit hit —
  a resource claim with no numbers behind it is usually an untested assumption.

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

**Three ways the probe misleads.**

- **Complex RPA roots on open-shell references.** Full RPA aborts with
  `found complex root pair(s). Not handled yet!`, usually after
  `Metric became linearly dependent by N vectors` — a response matrix that is
  not positive definite. Common on open-shell references, unobserved on
  closed-shell ones. **`TDA true` (manual 5.8) is the documented fix.** Do NOT
  conclude open-shell is unsupported: manual 5.8 says MCRPA is *"primarily for
  open-shell and strongly correlated systems"*, and open-shell probes do
  sometimes run cleanly under plain RPA. TDA shifts excitation energies
  slightly and this rule takes no energies from MCRPA, so the cost of setting
  it unnecessarily is nil — use it by default on open-shell probes.
- **Unnormalisable eigenvectors.** A printed contribution is a *squared*
  coefficient and **cannot exceed 1**. A pathological run breaches that by
  orders of magnitude, usually with the Davidson solver restarting repeatedly.
  **Check the largest weight in the whole run before reading any state**, since
  this is invisible per state: an individual state can look entirely reasonable
  while the same run carries an impossible weight elsewhere.
- **Spurious null roots.** Some runs open with states at `E = 0.000000`
  carrying unnormalisable coefficients. Discard them **by energy, never by
  position** — the count varies between runs of the same method, so "skip the
  first two" throws away real states more often than not.

**THE AMPLITUDE TAG DIFFERS BETWEEN RPA AND TDA, and a parser keyed on one
reports the other as empty.** Full RPA prints `(+)` (and `(-)` for the
de-excitation half); **TDA prints `( )`** — it drops that half, so there is no
sign to print. A regex requiring `(+)` matches nothing on a TDA run and
reports every state as carrying zero A/I→V amplitude, which reads exactly like
"this molecule has no Rydberg acceptor" on a run whose output is full of
amplitudes. Since TDA is the recommended setting for open-shell probes above,
this bites precisely where the probe was hardest to get running. Accept both
tags.

**Before recording a null probe as a negative, check the two things that
counterfeit it.** A genuine "no low-lying Rydberg acceptor" is a real and
useful answer, but it has two much likelier impostors: the tag mismatch above,
and an unnormalisable eigenvector set, from which no ordering can be read at
all. A third possibility, if the probe IS sound and still shows
little A/I→V weight, is that the diffuse manifold is already inside the active
window, so there is no active→virtual excitation left to find — **score the
ACTIVE orbitals for diffuseness** to tell that apart from a valence-only
space. Rule out the parser and the normalisability first; they are cheap and
they are what actually happened here.
[evidence: EVIDENCE.md#mcrpa-probe-gates]

**Diffuseness measure, from data the run already wrote.** Set `DoNTO true`
(free) and MCRPA saves each root's acceptor natural transition orbital as a
`.gbw`. Manual 5.8.3: NTOs are basis-independent of any unitary
transformation of the MO sections, immune to the orbital-basis mismatch
between an MCRPA run (CASSCF orbitals) and a symmetry probe (HF orbitals),
where MO index *i* differs between the two. Convert with `orca_2mkl
<basename> -molden` and score by **smallest Gaussian exponent per (atom,
angular momentum)** — the augmenting function of an aug- basis is the
lowest-exponent one, listed explicitly in the molden file, no guessing
needed. The two classes separate by an order of magnitude: valence n→π\*
carries well under 0.1 diffuse weight, Rydberg carries 0.8–1.0; anything
between is a genuinely mixed state, not a borderline metric call. **Do not
score by basis-function INDEX instead** — in an augmented basis the virtual
space is largely *spanned* by diffuse functions, so index-weight
over-reports badly (flags the LUMO and much of the whole virtual space).
Exponent is the physical quantity; index is bookkeeping. Treat the result as
a spectrum: one molecule's lowest state landed squarely in the ambiguous
middle, genuinely mixed — a threshold will mislabel such states wherever
it's put.

**An untested route.** The exponent score above needs `orca_2mkl` and a molden file
because the reduced Löwdin table hides the shell. The **unreduced** table
does not: `LOEWDIN ORBITAL POPULATIONS PER MO` (`Print[P_OrbPopMO_L]`,
manual **5.1.2.1**) gives one row per contracted shell — `0C 1s 2s 3s 4s 5s`,
`0C 1pz 2pz 3pz 4pz` — and `! LargePrint` already prints it, so every
`guess_sym`/`guess_nat`/`guess_rlx` probe in this repo has been writing it
all along. Which row index is the augmenting one is **read, not assumed**:
`BASIS SET IN INPUT FORMAT` in the same output lists the shells in the same
order with their exponents (verified on aug-cc-pVTZ carbon — five S shells,
the fifth at 0.04402 is the augmenting one; four P, the fourth at 0.03569).
It is also a real population, overlap included, which the molden `c²` score
is not.

**But it is not a drop-in for the exponent score, and must not be quoted as
one until calibrated.** Scored both ways on one symmetry-probe run of a small
carbon-containing radical, the two agree on the coarse occupied/virtual split
and disagree materially per MO — a carbon 1s core orbital came out 33.9%
diffuse from the unreduced table against 0.000 from the exponent route, and a
virtual 91.1% against 0.354. At least one of the two is
wrong on those orbitals, and which is not yet established; a throwaway
parser is the likeliest culprit and is exactly what this file warns about.
So MCRPA + the exponent score stand as rule G's method. Anyone picking this
up owes it the sensitivity check every derived classifier here owes: a
known-Rydberg and a known-valence MO, agreement to an order of magnitude,
before a single verdict is quoted.

**Scan every state, not the first few.** One molecule's first four states were
inactive→active (valence) with active→virtual weights of 0.011–0.016, and its
Rydberg signature did not appear until state 7 at 0.357. Stopping early
returns "no low-lying acceptor", which was false. The signature also has two
shapes — several donors into one virtual, and one donor spread over several —
so keying on either alone misses half.

**DIFFUSE IS NOT ENOUGH — THE ANGULAR MOMENTUM HAS TO MATCH THE TARGET.** The
test above asks whether diffuse orbitals are present. That is necessary and
NOT sufficient: a space can pass it on diffuse **s** and **p** orbitals while
containing no diffuse **d** at all, and a `3d` target then cannot form at any
root count. So when the target names
an acceptor TYPE (`3s`, `3p`, `3d`), score the candidates per `l` and require
the matching one — a space can be full of diffuse orbitals and still be unable
to build the state.

That also breaks the "contiguous just above the window" assumption below: the
virtuals immediately above a window can be diffuse but of the wrong `l`, with
the required type sitting several positions further out, so a fixed increment
stops short of the orbitals actually needed. **Size the extension by measuring
where the required orbital TYPE is, not by the increment below.**

Expect the two symmetry cases to behave differently, for a reason worth
knowing. A **totally symmetric** Rydberg acceptor (`3dz2`, `3s`) mixes freely
with the many diffuse s orbitals of its own irrep, so its character comes back
smeared across several roots with no clean assignment available. A
**non-totally-symmetric** one (`3dxy`, `3dx2-y2`) is often the only diffuse
orbital of its symmetry and comes back essentially pure. **A
smeared acceptor is a reason to doubt an identification, not a licence to take
the best-matching energy.** [evidence: EVIDENCE.md#angular-momentum-match]

**WHERE A RECIPE ALREADY EXISTS, THIS WHOLE RULE IS THE WRONG TOOL.** Rule G
is for *discovering* a Rydberg state when nothing tells you it is there or
which orbital carries it. When a source states the space and the
state-average that produced the state — a benchmark table being reproduced,
a cited protocol — then the state IS reachable at that size and the job is to
realise it, not to enlarge it. Extending `norb` there answers a different
question and quietly produces a number from a different calculation.

The construction such sources typically use is worth knowing because it is
much cheaper than this rule: successive Rydberg states along one symmetry are
reached by adding **one orbital of that irrep and one root** per state, so the
target is the *highest* root of its block and the state-average covers every
lower state of that symmetry. It needs the target's symmetry and its position
in the series — which discovery does not have, and which is exactly why this
rule exists for the case where they are unknown. **Take the sizes from the
source being reproduced, never from here**; a worked series would be that
source's data, not policy.

So when a run of a *stated* space fails to contain the state, the defect is
which orbitals fill the window, and the tools are rule D's (guess ordering,
within-irrep rotation, natural orbitals under symmetry), not this rule's.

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

**Size resources by CI DIMENSION, never by root count.** The cost of a CASSCF
job is set by the determinant space,

```
dim = C(norb, n_alpha) * C(norb, n_beta)
```

which grows combinatorially in `norb` and is almost independent of how many
roots are requested. Sizing on root count instead cost four job-cycles in one
sweep and the mistake is easy to make, because `nroots` is the number you were
just editing:

<a id="ci-dimension"></a>

- A **4-root** job looks cheap and gets a short walltime on that basis, but at
  CAS(14,13) it is **2.9 M determinants** and hits the wall regardless of how
  few states were asked for.
- CAS(9,16) is **7.9 M** and died on "Not enough memory for NEVPT2" at
  `%maxcore` 3000 **and again at 7000** — on 8 cores and 32 GB. Read that as a
  data point about *those* resources, not as a ceiling: a `%maxcore` inherited
  unchanged from a small valence job is the actual fault there.
- The dimension moves fast with `norb`: CAS(14,14) → CAS(14,11) is 11.8 M →
  108 k, and CAS(9,16) → CAS(9,12) is 7.9 M → 392 k. Three orbitals and four
  orders of magnitude. That is worth knowing when a space is genuinely
  oversized — it is **not** a licence to trim one the chemistry requires.

So: compute `dim` before submitting and **tier walltime, cores and `%maxcore`
on it**. Then submit. There is no dimension above which a space is refused on
cost alone.

**The resource limits are the ones in the cluster documentation, and nowhere
else.** `manual/anvil/job-submission.md` is the authority: it carries the
partition table — max nodes, max cores, max walltime and charge rate for each —
and the submission flags that go with it. `site/config.json` holds the same
caps in machine-readable form for `resources.partition_for_walltime()`. Read
the table before deciding a job is too large; on this cluster `shared` alone
allows **96 h on up to 128 cores**, and `highmem` exists for jobs that need
memory rather than time.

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
already built it.** This is a rule, not advice: when the next step is something
to be *constructed* rather than configured — orbital bookkeeping, a selection
procedure, a geometry manipulation, a way to hold something fixed — stop and
grep `manual/orca/text/` first. Only start building once that search has come
back empty.

The rule above stops a guessed spelling. This one stops the far more expensive
mistake: writing machinery for a problem ORCA already solves. The cost is not
just wasted effort — a hand-rolled mechanism is usually *worse*, because it
lacks the constraints the built-in one enforces.

```
grep -rn -iE "<what you want to do>" manual/orca/text/     # e.g. "active space", "guess"
grep -rn -A4 "<<<SECTION 3.13" manual/orca/text/           # section headings of a chapter
```

Search by **intent** ("select active orbitals", "initial guess", "constrain",
"freeze") rather than by the keyword you expect to exist — the useful hit is
usually a feature name you had not thought of. And read the **option list** of
a block you are already using: a documented parameter that changes what a
module does is worth more than an undocumented one you infer from behaviour.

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
hypothesis, not a finding.** This is the expensive version of the same mistake.
A limitation inferred from the options you happen to know about is a statement
about your reading, not about the program. It has already happened here: a
target that could not be specified along a single axis was declared unreachable
and a set of molecules excluded on that basis — while the manual documented
both a per-block count that removes the need to choose, and repeated blocks that
remove the shared frame entirely. Before recording something as impossible,
re-read the full option list of the block involved, not the subset already in
use.

**A documented incompatibility is cheaper than an experiment, but only if the
manual states it.** ORCA refuses some combinations outright and says so at
input-check time (AVAS with point-group symmetry, for one). Where the manual is
silent on whether two features combine, that is genuinely unknown — test it on
one molecule rather than assume either way, and record the result here.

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

**Not combinable with AVAS.** ORCA refuses: *"AVAS cannot be used with
point-group symmetry at the moment."* Since AVAS is the reliable way to build a
space whose per-irrep distribution differs from the frontier's (see rule D),
choosing symmetry here means giving that up, and vice versa. Decide which of the
two the calculation actually needs — the orbitals or the state labels — rather
than assuming both are available.

**Status: available, documented and tested — not the default.** `irreps` is
opt-in. Leaving it unset reproduces the symmetry-free behaviour this agent has
always had, and that remains the default for a reason: switching symmetry on
forces a decision the ladder has no rule for.

Without symmetry, "the lowest N states of this multiplicity" needs no choice.
With it, every block must name an irrep, so the agent must decide *which* irreps
the states it wants live in — and a wrong choice is silent and severe, because
those states are then never computed at all rather than merely mislabelled.
"A few roots in every irrep" is the obvious answer and is available in one job
(verified below), but the D2h reduction complicates it exactly where symmetry
is most attractive: a manifold that is degenerate in the true group is spread
over several subgroup irreps, so the per-irrep root counts have to be
coordinated to keep it whole, and there is no measurement here to ground that
on.

**Not for open-shell d/f systems.** `literature.csv` records no entry in a
degenerate-irrep point group that selects states by irrep — the convention
there is the complete manifold (see rule E). Since D2h is abelian and cannot
carry a degenerate irrep, selection would mean reassembling each manifold from
several one-dimensional blocks; completeness avoids the problem instead of
managing it.

So: use symmetry deliberately, per calculation, when something names the irreps
— a source that records its state-averaging by irrep, or a probe run
(`code/sym_probe.py`) that has labelled the orbitals. Do not switch it on
sweep-wide until there is a rule for choosing irreps, and do not treat that rule
as a formality: write it against a case with a real degenerate manifold, not
against a planar organic where every irrep is one-dimensional and the question
never arises.


The template runs without a point group, and that costs more than it saves.

**It makes state selection blind.** Asking for `nroots 3` returns the three
lowest roots of that multiplicity, whichever they are. A reference that
specifies its states by irrep — recording `state_average_irreps` such as
`(1,0,0,2)`, meaning one root in a1 and two in a2 — cannot be matched that
way, and the mismatch surfaces later as a scoring problem that no amount of
clever pairing fixes. Requesting the same NUMBER of states is not requesting
the same states.

**The axis convention is documented, so the pi direction under `! UseSym` is
derivable rather than guessed** (manual 2.19.4). The unique highest-order symmetry axis becomes **z**; for **C_nv
(n>=2)** one of the vertical mirror planes becomes the **xz** plane; for **Cs** the
mirror plane becomes **xy**; and the orientation is changed as little as possible, so
an input already meeting the criteria is not moved. Hence for a **planar C2v**
molecule the molecular plane is rotated into **xz** and pi is **py**, while for
**D3h** the unique C3 axis is perpendicular to the plane, so pi is **pz** — which is
why a planar D3h ring's aromatic pi system comes back entirely pz-dominated. A per-irrep deviation
involving only b1 and b2 is still a frame question, but it is now a **resolvable**
one: read the point group ORCA reports, apply these rules, and the labels are
comparable.

**`CleanUpCoords False` suppresses the geometry rewrite** (2.19.6). The idealisation
is on by default and is what makes a symmetry run's structure incomparable with the
sweep's fixed geometry. With it off, symmetrised coordinates are still computed
temporarily and a warning printed if the deviation exceeds `SymThresh`, so the check
is kept while the input structure is preserved. Set it on any symmetry run whose
energy is to be compared against symmetry-free runs of the same molecule.

**`SymRelaxSCF` (default False) freezes the per-irrep occupation numbers during SCF**
(2.19.6). That is consistent with the measured finding that under `! UseSym` the guess
is the only lever on the per-irrep distribution. It is not a direct control over the
CASSCF *active* space and should not be oversold, but it is untested here.

**`PointGroup "..."`** skips detection entirely and imposes a group, with the user
responsible for the orientation matching the conventions above — the remedy when
noisy coordinates drop the detected group below the true one.

**It rewrites the geometry, which is a CONTROL.** `! UseSym` does not merely
observe symmetry: manual 2.19 says ORCA "reorient[s] and center[s] the molecule"
and will "replace the input structure by a geometry that corresponds exactly to
this point group and which minimizes the sum of square distances between the
atoms of both structures". The geometry is held fixed across a sweep precisely
so a residual measures the active space and not the structure (see "Answers
versus controls"), so silently symmetrising it breaks that. Reorientation and
centring are harmless — the energy is invariant — but the *idealisation* is
not. If a run uses symmetry, say so in the notes, and do not compare its
energies against symmetry-free runs of the same molecule as though the
structures were identical.

**Only D2h and its subgroups are supported for orbitals and states.** The full
point group is used for geometry cleanup, but manual 2.19 is explicit that "for
all other purposes such as the construction of symmetry-adapted molecular
orbitals or to describe electronic states, only D2h and subgroups are currently
supported"; anything higher is silently reduced. This matters most where
symmetry would help most: an octahedral or tetrahedral complex is handled in a
D2h subgroup, so a genuinely degenerate manifold — a T2g set in Oh, an E level
— appears as SEVERAL subgroup irreps rather than one. Keeping a degenerate
manifold whole (see rule E) then means requesting roots in *each* component
irrep, and a per-irrep root count is no longer a per-manifold root count. Check
the reduced group ORCA reports before assuming an irrep corresponds to a
physical degeneracy.

**Detection is threshold-dependent and fails quietly.** `SymThresh` defaults to
1e-4 Bohr, and coordinates carrying ordinary optimisation noise can fall below
the expected group — the manual's own example finds Ci for a structure that is
really D3d. The failure is silent: you get a valid calculation in the wrong
group. Always check the reported point group against what the molecule should
have, and raise `%Sym SymThresh 1.0e-2 End` if it is too low. Do not raise it
far: too large a threshold makes the detector treat distinct distances as equal
and it fails differently (the manual works through an SF6 case).

Also note `l <= 8` is enforced while symmetry is in use.

**Enabling it changes the calculation, not just the output.** Manual 3.13: with
`! UseSym` "each multiplicity block must have an irreducible representation
assigned ... (mandatory!)". So `nroots 4` stops meaning "the 4 lowest states of
this multiplicity" and becomes "the 4 lowest of this multiplicity AND this
irrep" — states of other irreps are then not computed at all, and reaching them
takes another block or another calculation. The template ties the two together:
setting `irreps` emits both `! UseSym` and the `irrep` list, so symmetry cannot
be switched on without saying which states are wanted.

**The mapping from an `irrep` index to a symmetry label is a per-point-group
convention, not something to carry over from another case.** Specifying the
wrong index computes a real, cleanly converged state — just not the intended
one — landing at a plausible-looking energy by coincidence rather than
identity, with nothing about the run announcing the substitution. Confirm the
index-to-label mapping against ORCA's own reported `IRREP=` line for the point
group actually in play before trusting an index remembered from a different
molecule or a different point group, and set the acceptance condition on the
reported label, not on the index that was requested.

**Dropping symmetry to repair a space is not license to widen the root count
"to be safe."** Symmetry's job here is state *selection* — it is what lets a
block ask for exactly the states of one irrep rather than the N lowest
regardless of symmetry. Losing it does not create a gap that more roots can
fill; its replacement is identification by character (CI configuration,
transition-dipole polarisation — see the scoring section), and reaching for
extra roots instead just dilutes the state-average across states that were
never wanted, which can push the ground root above HF as readily as it can
surface the target. Widen the root count for a documented coverage reason, not
as a reflex response to having turned symmetry off.

**Several irreps can share one job.** The manual documents `irrep` as one index
per multiplicity block but never shows a multiplicity repeated across irreps.
It works — verified here, not assumed:

```
%casscf mult 1,1   irrep 0,1   nroots 2,2 end
  -> CAS-SCF STATES FOR BLOCK 0 MULT= 1 IRREP= A' NROOTS= 2
     CAS-SCF STATES FOR BLOCK 1 MULT= 1 IRREP= A" NROOTS= 2
```

So "a few roots in every irrep" is available in a single calculation, which is
what makes symmetry usable without knowing the target irreps in advance: it
buys the labels without the risk of silently omitting the states you wanted.

<a id="irrep-multiplicity-ambiguity"></a>

**A per-irrep root count does not by itself say which multiplicity owns which
root, and that gap is a real ambiguity, not a formatting detail.** A source
that states "one root in irrep X, one in irrep Y" for a calculation spanning
more than one multiplicity is consistent with several different assignments —
both roots could belong to the same multiplicity, or one to each, and which way
round is not fixed by the notation alone. Picking whichever reading looks most
natural and using it is exactly the failure this policy warns about elsewhere:
a wrong reading produces a cleanly converged, entirely plausible calculation
with nothing about the run itself announcing the mistake, because "wrong
assignment of a root to a multiplicity" and "right assignment" both converge,
both pass every structural readback, and only disagree in a number nothing here
can check without outside information. Where a spec is genuinely ambiguous this
way, resolve it once against a state whose identity is pinned down some other
route — an independent citation, or a state already identified here by
character (irrep, CI configuration, degeneracy) rather than by energy order —
before letting either reading become the convention applied to further cases.
Adopting a convention without that check is a guess carrying a citation's
authority it did not earn.

**Where symmetry is on, size each irrep's `nroots` against how many target
states share that irrep, not just against the multiplicity's total.** A
one-root block cannot produce two states of that irrep no matter how well it
converges, and pairing by energy order hides the shortfall completely — the
single computed root matches whichever target is closest and the second is
silently never computed at all. Count target states per irrep, not merely per
multiplicity, before submitting; a block under-provisioned this way is a
coverage failure invisible to every check except that count.

ORCA also reports how it partitions the active space by irrep —
`Irrep A' ... #(active)=3` / `Irrep A" ... #(active)=2` — so a published
per-irrep active-space breakdown can be checked against what was actually run
rather than inferred.

**It also hides information the ladder needs.** `! UseSym` (manual 3.13)
auto-detects the point group and prints an `Irrep` column beside every orbital
in `ORBITAL ENERGIES`:

```
  NO   OCC          E(Eh)            E(eV)    Irrep
   4   2.0000      -0.799116       -21.7451    5-A'
```

That turns several judgement calls into measurements. In particular it is how
an active-electron count is recovered when a reference gives the orbital count
but not the electrons.

**The rule is: interleave around EACH IRREP'S OWN frontier, occupied first.**
Take the irrep's occupied orbitals ordered downward from its HOMO and its
virtuals ordered upward from its LUMO, then alternate — HOMO, LUMO, HOMO-1,
LUMO+1, ... — until the irrep's *n* orbitals are filled. `nel` is the summed
occupation of the ones taken (2 per doubly-occupied orbital; 1 for a singly
occupied one, so the same rule serves an open shell).

Interleaving occupied-first means an irrep given an odd count puts the extra
orbital on the occupied side, so for a closed-shell reference the whole
derivation collapses to a formula over the per-irrep counts the source lists:

    nel = 2 * SUM_i ceil(n_i / 2)

An irrep allotted 3 orbitals contributes 2 occupied, one allotted 2 contributes
1. A singly occupied orbital counts 1 instead of 2, which is the only amendment
an open shell needs.

<a id="somo-boundary"></a>

**Classify "occupied" by occupation greater than zero, not by a strict
inequality against 1.0 — the difference is exactly a SOMO.** A test written as
`occ > 1.0` reads as "doubly occupied", which is the wrong question for this
derivation and silently excludes any orbital sitting at occupancy exactly 1.0:
it falls into the virtual list instead, which corrupts the occupied stack the
interleaving reads from *and* the electron count in the same stroke, for every
irrep that holds the open shell. Checked on a hand-built open-shell case: the
`occ > 1.0` form returned orbitals [1, 2, 3] with `nel` 4; treating the SOMO as
occupied returns [2, 3, 4] with `nel` 3, which is the right answer. One boundary
condition, and the whole derived space shifts by an orbital.

**It is NOT "the n orbitals closest to the HOMO-LUMO midpoint by energy".**
That is a different rule and it is wrong. Virtual orbitals cluster tightly just
above LUMO while occupied ones are spread far below — hundredths of a hartree
up against tenths of a hartree down — so ranking by |E - midpoint| systematically
over-selects virtuals, and will return **zero** occupied orbitals in an irrep
that should contribute a pair. The failure is one-directional: it always
under-counts electrons, never over-counts, so a suspiciously small `nel` is the
symptom. Energy distance is not the right metric; position relative to each
irrep's own frontier is.

Three cautions on the derivation.

It assumes the active window is the frontier set in each irrep, which is the
usual construction but not a guarantee — a space that deliberately reaches down
to a lower sigma orbital breaks it, and so does one that reaches *up* to a
diffuse acceptor, which sits far above LUMO rather than at the frontier (see
rule G).

**Subtract any diffuse orbital from the irrep's count BEFORE interleaving.** The
upward case is not merely a caveat, it is a systematic one-directional error, and
it is the common one because a space quoted for a Rydberg state contains a
diffuse acceptor by construction. A diffuse orbital is unoccupied in the ground
state; occupied-first interleaving hands it an occupied slot anyway, so the count
comes out too high by exactly 2 electrons per diffuse orbital, never too low.
The misses concentrate on odd per-irrep counts, where occupied-first is what puts
the extra orbital on the occupied side.

So: decide which orbitals are diffuse first, drop them from their irrep's count,
interleave over the valence remainder, and add nothing for them. Which irrep the
acceptor belongs to follows from the state label with no calculation at all — in
an abelian group `Gamma_acceptor = Gamma_state (x) Gamma_donor`, and for a 3s
acceptor it is exactly the totally symmetric irrep, since 3s is totally symmetric
by definition. Rule G's identification serves the same purpose when the label
does not name the character.

**Where a supplied `nel` and the derivation disagree, trust the derivation — and
check the sibling.** A per-state parameter set can carry a transcription fault,
and it has a recognisable shape: two calculations specify the *same* active space
and disagree about the electron count. Interleaving settles it, and the value
matching the derivation is the right one. The other shifts the window by an
orbital or two while leaving the per-irrep counts reading correctly, which is
exactly why readback 3 passes and the energy does not — **a count can match while
the orbitals differ.**

The failure is not a small one. Where the mis-counted window forces a diffuse
acceptor to be **doubly occupied**, the requested state cannot form at all and
the block returns something else entirely: errors of several eV that collapse to
zero on a single integer. So a large residual on a space that reads back
correctly is worth testing against the electron count before anything else is
tried, and a sibling calculation sharing that space is the cheapest test there
is.

`NormalPrint` truncates the orbital listing, and by more than "may not cover a
large one" — as little as a third of the MO space may be printed. Worse,
the truncation window is *method-dependent*: UHF and ROHF on the same molecule
and basis reported different per-irrep MO counts, which is impossible for a
quantity symmetry and basis fix completely, so at most one could have been
right and in fact neither was. Use `! LargePrint` whenever the per-irrep
frontier structure matters; it prints the full space — the MO count then equals
the basis dimension, which is the check that it is complete — and the character
table with irrep indices besides.

**RETRACTED 2026-08-26: `! LargePrint` DOES print the Löwdin populations rule
D's composition check reads.** This section previously claimed the opposite —
that LargePrint gives the orbital listing, the `Irrep` column and the character
table and "then only `LOEWDIN ATOMIC CHARGES`", so that the per-MO
decomposition needed a separate switch and "rule D is unusable without it".

The refuting evidence was already on disk when the claim was written. Every
`guess_sym` / `guess_nat` / `guess_rlx` probe under `questdb/runs/` (~60 runs)
has an input of the form

    ! RHF aug-cc-pVTZ AutoAux RIJCOSX UseSym LargePrint TightSCF SlowConv

with **no `%Output` block at all**, and every one of those outputs contains
`LOEWDIN REDUCED ORBITAL POPULATIONS PER MO` *and* the unreduced
`LOEWDIN ORBITAL POPULATIONS PER MO` (and the Mulliken counterparts). Verified
by grep across the tree; e.g. `questdb/runs/c2h__s00/guess_sym/g.out` lines
19030 / 22578 / 25648 against `g.inp`, which is seven lines long and sets no
print flags.

This is the "grep what you already have before concluding" failure in its
false-negative form, and the third recorded instance of one root error — a
grep result trusted without checking what it ran against. The cost was low
here (a redundant keyword, and a belief that a labelling probe was impossible
without it) but the belief was load-bearing for rule D.

The per-MO decomposition is a **population-analysis** print, not a CASSCF one:
`Print[P_ReducedOrbPopMO_L]` in `%output` (manual **5.1.2.1**), or the
simple-input keyword `! ReducedPop`, "prints reduced orbital populations per
MO" (manual **5.1.12**, Table 5.1). Setting it explicitly remains harmless and
is right when a probe is not already `LargePrint`:

    ! moread noiter
    %Output Print[P_ReducedOrbPopMO_L] 1 End

Note also that the CASSCF module prints `LOEWDIN REDUCED ACTIVE MOs` for the
active orbitals with no flag and under `NormalPrint` — confirmed on
`questdb/runs/sch__s07/attempt_01/`, whose input sets no print options. Rule
D's ordinary composition check therefore needs no probe at all; the probe is
for labelling MOs *outside* the active space.

Two things make that the right form for a **labelling probe** rather than a
rerun. `noiter` re-reads the converged `.gbw` and runs **zero** iterations, so
the probe cannot move the orbitals it exists to label even in principle — the
answers stay the original calculation's. And the reproduced ROOT 0 energy is
then the check that the probe *is* that calculation: agreement to eight decimals
says the labels refer to the run being labelled, and a disagreement says they do
not. That check matters because a probe is exactly the kind of helper job whose
own correctness nobody verifies.

Run it per **run**, not per molecule. Active-orbital position and MO index are
run-local (readback 4, before the ladder), so a composition read from one
converged solution does not label another's orbitals — including another
solution of the same molecule at the same active-space size.

<a id="open-shell-usesym"></a>

**Open-shell SCF under `! UseSym`: run the reproducibility check, but do not
assume it will fail.** Changing nothing but a verbosity keyword
(`LargePrint` vs `NormalPrint`) and confirming the **converged** energy is
reproduced is cheap and worth doing before grounding a decision on a
symmetry-constrained open-shell SCF. Do not expect it to fail: tested directly
across a set of open-shell molecules, every one reproduced its converged energy.

**Read the CONVERGED energy, not the first match.** A first pass at that very
check appeared to show every molecule failing by tens of hartrees, because it
read the **first** `Total Energy :` line in each output. An SCF prints one per
iteration and different verbosity emits different iteration sets, so the two
runs were being compared at different points of the same convergence path.
Using `FINAL SINGLE POINT ENERGY` (or the last match) turned a total failure
into a total pass — the reversal itself is the tell that the parse, not the
chemistry, was being measured.

**Do not infer a missing parameter by fitting it to reference energies.**
Scanning candidate `nel` values and keeping whichever best reproduced a
published energy looks like it works — the error drops sharply — and is
overfitting, because the scan has more candidates per molecule than the
molecule has reference values to constrain them with. The tell is that the
winners are not chemically defensible: spaces holding fewer electrons than the
chromophore does will win on a molecule with one or two reference numbers.
A parameter derived from structure is worth more than one fitted to answers,
and the fitted version cannot be checked by anyone who does not already have
the answers.

**When every structural check this file provides has passed and a residual
still stands, that is the stopping point, not a reason to keep changing
things.** Space realised as intended, ground below HF, healthy CI weight on
the expected configuration, correct excitation rank, identity confirmed by
character (irrep, degeneracy, CI configuration) — where all of these hold and
a computed value still disagrees with an independent reference, there is
nothing in the output identifying a defect left to correct. Inventing a
further change at that point is not diagnosis; it is fitting to the expected
answer one variable at a time instead of all at once, and doing it
incrementally does not make it more defensible than doing it in a single
regression — see immediately above. This applies with particular force to a
pair of calculations that already share every control available (space,
guess, state-average, both below HF) and differ only in which state each one
targets: where one reproduces an independent reference and its sibling does
not, the residual on the sibling is not reachable by any lever this ladder
provides, because the ladder's levers are exhausted by construction the moment
the shared controls are confirmed sound. Record such a residual as measured,
not as an open defect.

## Scoring a finished sweep against the benchmark

How states are paired with their references dominates the reported error, and
it can dominate it by more than the calculations themselves do — the same set
of runs will score several times worse under naive pairing than under
character-aware pairing, with nothing about the chemistry different. Decide the
pairing rule before looking at any number.

<a id="degeneracy-identification"></a>

**Degeneracy is an identification, and it is the strongest one available with
no symmetry label.** Where a state is degenerate in the true point group and the
calculation runs in an abelian subgroup, its components must return at the same
energy in different blocks — and the reduction says which blocks. For a linear
molecule handled in C2v, Pi is B1+B2 and Delta is A1+A2 while Sigma is
non-degenerate; the equivalent holds for the E and T levels of higher groups.
It cuts both ways, and the second is the valuable one:

- It **confirms** a state no label was available for. An A1 root and an A2 root
  arriving at exactly the same energy is a Delta, and that settles a term symbol
  a reference may never have supplied.
- It **refuses** a state that would otherwise be banked. A reference that must be
  non-degenerate cannot be matched by a computed *pair*, however close the
  energy — and "however close" has meant agreement to 0.012 eV on a value that
  was correctly refused, then confirmed as a genuine pair by the two components
  tracking together under a changed state-average. A coincidence does not survive
  that test; a real degeneracy does.

**The totally-symmetric block is the least reliable place to read a degenerate
term's energy from, because it is where every other state of that overall
symmetry also lives** — the ground state, other unrelated terms, other
manifolds entirely — so nothing found there is uniquely "this" term without
further identification. The non-totally-symmetric components are exclusive to
it, and are what both the degeneracy check and the reported energy should be
read from. A corroborating check costs nothing extra once the block structure
is trusted: a correct construction tends to reproduce *other*, untargeted
degeneracies elsewhere in the same spectrum, and finding them is independent
evidence the block assignment is sound, beyond the one state being identified.

Make the degeneracy the **acceptance condition, written down before the job
runs**. A single root at the right energy whose partner is split away is not the
state, and deciding that afterwards is exactly where the temptation lives.

**CI configurations do not transfer between runs, and there is a free test for
when they have been borrowed anyway.** Where a state carries no transition
dipole — any state of a different multiplicity from the ground, and every dark
irrep — the obvious substitute is to match its configuration string against a
run that *does* have dipoles. Two runs order their active orbitals
independently, so a configuration string means something only inside one run,
and the borrowed assignment is often wrong.

The test costs nothing and needs no reference data: **a triplet cannot lie above
the singlet of the same orbital excitation.** If the borrowed mapping implies it
does, the mapping is wrong and the state is unidentified. Where the implied
ordering *is* physical the mapping is usable, and has been used successfully —
so this is a condition on the technique, not a ban. Where it fails and nothing
else labels the state, record it as **unidentified**: an unmatched state costs
coverage, a wrongly matched one costs coverage *and* poisons the error.

**The transition-dipole route degrades with the point group, and in D2h it
mostly fails.** In C2v only one irrep is dark, so polarisation labels nearly
every state and a symmetry-free run stays scoreable. In D2h, from a totally
symmetric ground state, **all four g irreps and Au are dark** — five of eight —
so states of those symmetries are mutually indistinguishable and a symmetry-free
run cannot label them at all. Decide *before* dropping symmetry whether the
target states are reachable by polarisation in this particular group. Where they
are not, dropping symmetry to repair a space means accepting that the states it
produces will be unidentifiable, and that trade belongs in the notes rather than
being discovered afterwards.

**A repeated state label carrying a footnote marker is one state, not two.**
Some tabulations give an alternative value for the same state under a footnote
(`[F]` and similar), which reads as two entries sharing one label. Pairing a
single computed state against both manufactures an error out of a bookkeeping
artefact, and an automated nearest-energy screen will do exactly that. Score the
primary value; record the alternative as a footnote, never as a missing state.

**Match by character, never by energy order.** Sort the reference states for a
molecule, sort yours, pair them off, and you are asserting that you computed
the same states in the same order. Where a whole class is missing — Rydberg,
say — every pairing past the gap is shifted onto the wrong partner and reports
a *coverage* failure as an *accuracy* failure. Partition both sides into
valence / double / Rydberg first (the reference's own `double_excitation` flag,
and a diffuse target orbital in the term symbol), and pair only within a class
and multiplicity. A reference with no like-character computed counterpart is
**NOT_COMPUTED** — never matched to something else to make an error term
smaller.

**The converse matters just as much: a COMPUTED state with no reference
counterpart must be DROPPED, not paired.** A reference set is frequently a
curated subset rather than the full low-lying spectrum, so a correct calculation
routinely produces states it does not list. Pair by energy order inside a class
and your lowest computed state is assigned to the reference's lowest listed one
— different states whenever the reference skipped anything below it. The
signature is one-directional and unmistakable: a large **negative** error, whole
eV rather than tenths, concentrated on the class where the reference lists the
fewest states. It is a pairing failure, and no change to the active space will
move it.

**"Valence" is too coarse a class to pair inside.** n→π\* and π→π\* are both
valence and are not the same state; where the reference lists only one of them,
energy order will hand it whichever of yours happens to be lower. Sub-partition
by the donor/acceptor character the reference names in its own term symbol. Where
a reference specifies a state by **irrep**, the irrep is the discriminator and
nothing else will do — an n→π\* and a π→π\* generally differ in symmetry, so
the label settles in one step what a percentage never will. That is a reason to
run such a molecule under symmetry (see `! UseSym`) rather than to reconstruct
the assignment afterwards.

**An irrep and a multiplicity do not identify a state.** A molecule routinely
has several states of the same symmetry and multiplicity — a valence n→π\* and a
Rydberg n→3p can both be, say, the second A2 singlet. Keying a reference state to
its record by symmetry label alone therefore selects whichever record happens to
come first, silently and with no error. That mis-assigns the state's *class*,
which then mis-assigns what it gets paired with, so a single lookup bug corrupts
both coverage and accuracy at once.

Use whatever the reference names beyond the symmetry — most tabulations write the
transition itself, `(n,π\*)`, `(π,3s)`, `(n,3px)`, `(n²,π\*²)`, and carry a
matching per-state character field. Require both to agree before accepting a
match. Where nothing disambiguates, record the state as unmatched rather than
taking the first candidate: an unmatched state costs coverage, a wrongly matched
one costs coverage *and* poisons the error.

**Classify the computed side too, by CI configuration.** A state's dominant
configuration against the ground one gives its excitation rank directly: one
orbital changed is a single, two is a double. Pairing a computed single against
a doubly-excited reference is the same error as pairing across classes, and it
is invisible unless the computed side is classified at all. Reference sets are
disproportionately interested in doubles — they are where single-reference
methods fail — so a molecule whose references are mostly doubles will be scored
almost entirely on states the ladder must be checked to have actually produced.

**A root with no dominant CI configuration cannot be classified by rank at
all.** Where the CI weight is spread thin across several configurations with no
single one clearly ahead of the rest, the excitation rank read off "the"
dominant configuration is unfounded, and pairing that root to a reference by
proximity in energy is a guess dressed as a measurement — the underlying
problem is a poorly defined active space, and that is what needs fixing before
the state is scored at all. A related symptom is two adjacent roots sharing the
*same* dominant configuration at comparable weight: that is one physical state
split across two roots, not two states, and it is invisible to any energy-based
check — only reading the CI configurations of neighbouring roots shows it.

The same artifact recurs *inside* a class when coverage is partial. Computing
only the first few states of a class and pairing them against that class's
lowest references assumes the ones you got are the ones lowest in energy, which
is exactly what partial coverage does not guarantee; the mismatch then reports
as a large positive error on every pair. Report per-molecule coverage alongside
the error so partial coverage is visible rather than absorbed into it.

<a id="ci-derived-irrep"></a>

**A state's symmetry can be derived directly as the product of its CI
configuration's orbital irreps, not only read from a block label or a
transition-dipole polarisation.** In an abelian group the irrep of a
configuration is the product of the irreps of the orbitals that differ from
the reference — donor and acceptor for a single excitation, with each singly
occupied active orbital in an open-shell configuration contributing its own
factor — and this is computable from the CI string alone, with symmetry off.
It is a third, independent identification route alongside the block label and
the dipole polarisation, and it earns its keep exactly where several
near-degenerate states share one donor with different acceptors, or one
acceptor with different donors: nearest-energy pairing can cross-match a whole
family against the wrong partners, with every individual residual still small
and each one individually plausible, while the derived symmetry (or, short of
that, the excitation's donor/acceptor identity) catches the whole family at
once. Where a reference lists such a family explicitly, require the computed
candidates to reproduce the *same* structural relationship — the shared donor
or shared acceptor — before accepting any pairing inside it; two roots at
plausible energies with mismatched donors is not a match, however close the
energy. And where several small "errors" on a labelled cluster reorganise into
one large, internally consistent pattern under character-based re-pairing,
that reorganisation is the signature of a wholesale identity swap, not of
several unrelated inaccuracies — check for it before trusting the individual
residuals.

**Script this derivation once and reuse it — do not re-derive it by hand per
state.** This was the identified blocker for a whole class of molecules (dense azine manifolds under D2h, where most
irreps are dark and energy-order pairing is unusable): the technique above is
sufficient to identify them, but doing it by hand for every root of every
attempt is slow enough that it did not get applied consistently, and states
that a script would have identified were left `NOT_COMPUTED` or unmatched
instead. A small utility that reads a `.out`, pulls each root's dominant CI
configuration, and reports the derived irrep is a one-time cost against a
recurring one.

**Parse NEVPT2 energies by the ROOT column, never by position.** NEVPT2
reorders states relative to CASSCF, so a state listed first under NEVPT2 may be
a higher CASSCF root entirely. The transition table names the root explicitly;
use it. Three consecutive
attempts at this were wrong in different ways, and each produced plausible
output:

- reading energies positionally silently swapped states;
- taking only the last `NEVPT2 TRANSITION ENERGIES` block left the other
  multiplicity's states holding CASSCF energies, which mixes levels of theory
  and inflated every error by ~3.9 eV — the size of the dynamic correlation;
- scanning rows to end-of-file let the absorption-spectrum tables overwrite
  entries, putting one state *below* its own ground state.

That last one is the general lesson: **check that the ground state comes out
lowest** before trusting any aggregate. It is one line and it catches nearly
everything.

**The transition dipole gives a computed state's irrep without symmetry being
on.** In an abelian group the electric-dipole components each span a known irrep,
so from a totally symmetric ground state the polarisation of a transition names
the excited state's symmetry directly: the component along the principal axis
gives the totally symmetric irrep, the two perpendicular components give the
others, and a state with no dipole component at all is the remaining one. ORCA's
absorption-spectrum table prints DX/DY/DZ per root, so this costs nothing and is
available in runs where `! UseSym` was deliberately left off. It is the cleanest
way to check that a computed state really is the reference state it is being
paired with — and, combined with the CI configuration for excitation rank, it
pins character down without ever consulting a reference energy.

**Reference every block to the ground multiplicity.** A single-multiplicity
run reports transition energies against its own lowest root, so a triplet-only
job reports T→T gaps, not excitation energies. Combine blocks through absolute
energies, `dE(m,k) = E(m,k) − E(ground_mult, 0)`.

**Prefer narrower state-averaged windows** (the effect is quantified under rule
E's state-average bound). Splitting the multiplicities into separate blocks is
cheap — ORCA averages over them by default, weighting each *block* equally
and splitting that weight among the roots inside it (`bweight`, manual 3.13) — and
separate *jobs* are also an option, at the cost that each relaxes its own
orbitals, so `dE = E(m,k) - E(ground,0)` is then a difference between two orbital
sets rather than a clean excitation energy. Note it when it happens.

<a id="block-splitting-cost"></a>

**How large that cost is, is not established here, and a plausible estimate of it
was wrong.** A whole-arm comparison showed non-ground-multiplicity states running
high by several tenths of an eV where jointly-run arms did not, which looks
exactly like separately relaxed orbitals. Re-running two molecules with the
blocks joined — one variable, nothing else changed — moved the triplets by
roughly nothing on one and a fraction of the gap on the other, in the opposite
direction to the one predicted. The apparent bias was **mis-paired states**, not
orbital relaxation: the computed triplets were already correct to a few
hundredths of an eV and were being matched to the wrong references.

Two lessons worth more than the number would have been. A systematic offset
visible in an aggregate is a *hypothesis about a mechanism*, and the aggregate
cannot distinguish "computed wrong" from "matched wrong" — only re-running the
one variable can. And when scoring is known to be mis-pairing states, every
pattern in the scored output is suspect, including the ones that look physical.

**Do not state a verdict from a partial sample.** An effect read off the runs
that have finished so far will change sign, change size, or evaporate as the
rest land — a threshold that looks decided on a handful of runs can turn out to
be a coin flip on twice as many, and a difference that looks null early can
resolve to a real one later. The reason is structural, not bad luck: runs do
not finish in a random order, so the early sample is biased toward whatever
converges fastest. Fix the stopping point in advance, report partial results as
partial, and let that stopping point decide rather than the first sample that
looks conclusive.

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
<a id="probe-before-grep"></a>

- **Never build a measurement before checking whether ORCA already printed it,
  and never let a scorer's preference decide what is measurable.** Cost here:
  over a hundred probe jobs, a method that had to be withdrawn, and two public
  retractions — on a quantity that was sitting in files already on disk.

  The shape of it: a large batch of rows was classified "active space
  unverified" because those runs had symmetry off and printed no
  `Irrep … #(active)=` breakdown. Two probes were invented to recover it, and
  both were withdrawn — one because `GuessMode=FMatrix` rebuilds the very space
  it was meant to measure, the other because a sensitivity check showed its
  verdicts swung almost entirely across a plausible threshold range, with the
  median case sitting inside the ambiguous band.

  **The real fault was upstream of both.** Hundreds of runs *did* print the exact
  breakdown. The scorer selected, per reference state, whichever run had the
  best **energy** — which systematically preferred symmetry-*off* fix runs over
  symmetry-*on* base runs, discarding the measurable calculation in favour of the
  better number. The data were never missing; a selection rule chosen for one
  purpose had silently decided a different question. Reading the base runs
  directly took one pass and resolved nearly all of them.

  So, in order, before constructing any probe:

  - **grep the outputs you already have for the quantity.** `Irrep … #(active)=`
    (any symmetry run), `AVAS P matrix eigen values` (names every selected MO,
    separation ~0.99 vs ~0.01), `Determined orbital ranges` (the window itself).
    These are exact and need no threshold.
  - **ask which runs your tooling is showing you.** If a filter picks "best" by
    one criterion, it is also deciding what evidence you see about every other
    criterion. State that coupling explicitly or remove it.
  - **a derived classifier needs a sensitivity check before its verdicts are
    quoted, not after.** If the answer moves when the cut moves across a
    plausible range, it is a threshold, not a measurement. The tests that
    survived here separate by orders of magnitude — total Löwdin weight for
    diffuseness (~17% vs ~89%), shell identity (99.3% d_x²−y²) — and that
    separation is what made them trustworthy, not the fact that they were also
    Löwdin populations.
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
  orbitals for a smaller one exist.** Pre-loading a bigger space and starting
  cold lets the optimiser settle into a different, worse minimum — routinely on
  something like half the molecules it is tried on, and by tens of mEh, which is
  variationally impossible for the same space unless the two runs found
  different solutions. Reseeding from the converged `.gbw` and changing nothing
  else recovers most of that gap. `MOREAD` from the smaller space is the
  default, and the staged buildup described under rule D is the general case,
  not a curiosity. The one honest exception is
  rule E's own orbital-count expansion, where continuing leaves the added
  orbital inert *by design* — and even there the reseeded variant is worth
  trying when the space is heterogeneous.
  Beware the diagnostic trap this creates: comparing ground-state energies
  across two runs is only variational if `nel`, `norb` **and** `nroots` match.
  A different state-average optimises different orbitals, so a higher energy
  under a wider window is not evidence of a worse minimum — a molecule can look
  tens of mEh worse purely because it was averaged over different states.
  Reseeding is the clean test: if it recovers energy the minimum was bad, and
  if it reproduces the same number to nine decimals the difference was the
  state-average.
- Never fabricate or estimate a literature value that isn't in
  `literature.csv`, or present a value from any source as literature-grounded
  when it isn't — if a real citation isn't there, say so. The one narrow
  exception is the disclosed chemical-intuition fallback for initial
  active-space sizing (see "Starting a new molecule" and "Databases" above,
  user override 2026-08-08) — even then, `grounded_in` stays empty and the
  reasoning is recorded as intuition, never dressed up as a citation.
- **Never write a fresh scoring/comparison script for a checkpoint without
  running it against at least one known-correct and one known-wrong case
  first.** Measured across a full scoring pass, every false verdict traced
  to a bug in the throwaway Python written to check a batch of runs, not to a
  chemistry mistake: a curly-vs-straight-quote mismatch that flagged 26
  correct spaces as deviant, a "relabel fallback" that inflated exact-match
  counts from 289 to a false 436, a substring match that silently attributed
  one molecule's reference values to a different molecule's rows, and a
  drift-screen parser that returned zero for every orbital in every run and
  reported a uniformly clean bill of health. Each cost a round of debugging
  unrelated to CASSCF, and each would have been caught immediately by running
  the new script against one case already known to pass and one already known
  to fail before trusting its output on the rest. Reuse and extend one scoring
  module across checkpoints rather than rewriting it each time — the rewrite
  is where the bug gets reintroduced.

<a id="mcrpa-probe-gates"></a>
## mcrpa-probe-gates

Three ways an MCRPA probe misleads, and what each looked like when measured.
All three were hit while running rule G's identification step over a sweep;
each is cheap to gate and none is visible from a single state.

**The amplitude tag differs between RPA and TDA.** Full RPA prints `(+)` for
the excitation half (and `(-)` for de-excitation); TDA drops that half and
prints `( )`. A parser keyed on `(+)` matched nothing on TDA runs whose
outputs carried 5168 and 3991 amplitude lines respectively, and reported a max
active→virtual weight of 0.0000 — indistinguishable from "this molecule has no
Rydberg acceptor". It bit immediately after TDA was adopted as the default for
open-shell probes, so the fix for one problem activated another.

Found by reading a sibling arm's classifier, which had already hit the same
trap and documented it in its module docstring with a known-wrong test case.
That is the "grep before you build" rule failing on its third instance in one
session.

**Complex RPA roots on open-shell references.** Measured across completed
probes: 4 of 5 doublets aborted with `found complex root pair(s). Not handled
yet!` after `Metric became linearly dependent by N vectors`; 0 of 5 singlets
did. Both retried under `TDA true` then ran. One doublet ran cleanly under
plain RPA, so the correlation is strong but not a law — and manual 5.8 states
MCRPA is *"primarily for open-shell and strongly correlated systems"*, which
refutes the tempting inference that open-shell references are unsupported.
TDA was adopted as the default on the grounds that the failure is common, the
remedy is documented, and the cost when unnecessary is nil because rule G
takes no energies from MCRPA.

**Unnormalisable eigenvectors.** A printed contribution is a squared
coefficient and cannot exceed 1. Well-behaved probes peaked at 0.36–0.53.
Pathological ones reported 58 and 60 under full RPA, and 240 and 577 under
TDA, with the Davidson solver restarting repeatedly. This is invisible per
state: one such run's individually-read state showed weights of 0.25/0.18/0.13
and looked entirely reasonable while the same run carried a weight of 58
elsewhere.

**Spurious null roots.** Of five probes, two opened with exactly two states at
`E = 0.000000` carrying unnormalisable coefficients and three had none — so
discarding by position rather than by energy throws away real states more
often than not.

<a id="angular-momentum-match"></a>
## angular-momentum-match

**A space can be full of diffuse orbitals and still be unable to build the
target state.** Measured on two `3d` targets of one light hydride, run as
separate specs. Both spaces held active orbitals scoring 0.86–0.90 on the
exponent-based diffuseness scale (calibrated on that molecule set at valence
0.039 against Rydberg 0.753, a 19x separation) and so passed the ordinary
"are diffuse orbitals present" check. Decomposing that weight **by angular
momentum** showed all of it was diffuse s and p; neither space held a diffuse
d, and neither `3d` state formed at any root count.

**The required orbitals were not contiguous with the window.** In the same
case the four virtuals immediately above the active window were diffuse but
s/p, with d-fractions of 0.003–0.147, while the diffuse d orbitals sat several
positions further out at d-fractions up to 0.96. Rule G's fixed increment
would have stopped short of them.

**Totally symmetric acceptors smear; non-totally-symmetric ones do not.** The
`3dz2` target, being totally symmetric, mixes with its irrep's many diffuse s
orbitals: its d character came back split 0.496/0.305 across two roots with no
clean assignment, and the best-matching *energy* belonged to a root whose
acceptor scored d = 0.000. The `3dxy,x2-y2` target, in irreps where it was the
only diffuse orbital of its symmetry, came back at 0.986 and reproduced its
reference to 0.08 eV once the space reached it. So a smeared acceptor is a
reason to doubt an identification, not a licence to take the closest energy.

<a id="collapsed-guess-scf"></a>
## collapsed-guess-scf

**A guess `.gbw` inherits none of the care taken downstream, and a collapsed
SCF announces itself only in the total energy.** Measured: one symmetry-guess
SCF reported a total energy of **+13.05 Eh** for a molecule whose HF energy is
about −114 Eh, while printing `SCF CONVERGED AFTER` and `ORCA TERMINATED
NORMALLY`. Its MO listing had no core orbitals at all — the lowest was at
−0.26 Eh where a fluorine 1s belongs near −26 — and was not energy-ordered: an
empty orbital at −0.72 Eh sat above a doubly-occupied one at −0.03 Eh.

The CASSCF seeded from it aborted at CI initialisation with `NORB==0`, because
the realised window put zero orbitals in two of the three requested irreps.
That reads as an active-space problem and is not one.

Scanning every guess probe in that sweep found 271 of 279 plausibly negative,
1 positive, and 3 that had *aborted* yet still left a `.gbw` on disk which
`%moinp` read without complaint. Four attempts had been seeded from an
unusable guess; three failed outright and one completed 9.3 Eh above its
siblings. Renaming the bad files rather than deleting them turns a silent
corruption into a loud `MOREAD` abort at zero macro-iterations.

